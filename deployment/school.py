"""VS Code / PowerShell 用の公開・設定同期。各操作につき SSH は最大1接続。"""
from __future__ import annotations

import argparse
import base64
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from deployment.build_update import build, check_tests
from deployment.settings import LEGACY_LOGIN, Files, SyncError, database_name, decode, encode, hashes, read_files, validate


def connection(path: Path) -> tuple[str, str]:
    if not path.is_file():
        raise SyncError("deployment/connection.example.json を connection.local.json にコピーして接続先を設定してください。")
    settings = json.loads(path.read_text(encoding="utf-8-sig"))
    target, root = settings["destination"], settings["remote_root"]
    if (not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*@[A-Za-z0-9][A-Za-z0-9.-]*", target)
            or target.lower().endswith(".invalid")):
        raise SyncError("destination に user@host を指定してください。")
    if not re.fullmatch(r"/[A-Za-z0-9_./-]+/remind-bot-centos7", root) or {".", "..", ""} & set(root.split("/")[1:]):
        raise SyncError("remote_root にホーム配下の remind-bot-centos7 の絶対パスを指定してください。")
    return target, root


def ssh(server: tuple[str, str], command: str, data: bytes = b"", *, capture: bool = False) -> bytes:
    target, root = server
    print("SSH 接続中。パスワードを求められたらターミナルに入力してください。", flush=True)
    # PowerShell のパイプを通さずバイナリのまま転送する。秘密値はコマンド行に置かない。
    remote = f"umask 077 && cd '{root}' && test -f bot.sh && {{ {command}; }}"
    result = subprocess.run(["ssh", "-T", target, remote], input=data, stdout=subprocess.PIPE if capture else None)
    if result.returncode:
        raise SyncError("SSH 接続またはサーバー処理に失敗しました。直前の表示を確認してください。")
    return result.stdout or b""


def publish(server: tuple[str, str] | None):
    if server and not check_tests():
        raise SyncError("PCのテストが失敗しました。サーバーには転送していません。")
    name = "update-" + datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid4().hex[:8]
    archive = ROOT / "dist" / f"{name}.tar.gz"
    build(archive)
    data = archive.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    print(f"Update: {archive}\nSHA256: {digest}", flush=True)
    if server:
        stage = f"updates/{name}"
        bundle = f"{stage}/update.tar.gz"
        ssh(server, f"mkdir -p updates && mkdir {stage} && cat > {bundle} && "
            f"printf '%s\\n' '{digest}  {bundle}' | sha256sum -c - && "
            f"tar -xzf {bundle} -C {stage} && rm -f {bundle} && "
            f"./python/bin/python3 -s {stage}/deployment/apply_update.py --root '{server[1]}'", data)


def save_state(folder: Path, server: tuple[str, str], files: Files):
    state = {"server": list(server), "base": hashes(files), "database": database_name(files)}
    temp = folder / f".sync-{uuid4().hex}.tmp"
    temp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    temp.replace(folder / ".sync.json")


def import_snapshot(folder: Path, server: tuple[str, str], response: bytes):
    packet = json.loads(response)
    files = decode(packet["files"])
    db = database_name(files)
    folder.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # 受信・検査が完了するまで編集中のフォルダに触れない。
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        stage = Path(tmp) / "current"
        stage.mkdir(mode=0o700)
        for name, data in files.items():
            (stage / name).write_bytes(data)
        read_files(stage)
        if "database" in packet:
            (stage / "data").mkdir()
            (stage / db).write_bytes(base64.b64decode(packet["database"], validate=True))
        save_state(stage, server, files)
        previous = folder.parent / ("previous-" + datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid4().hex[:8])
        if folder.exists():
            folder.rename(previous)
            print(f"前回の取得内容と編集中のファイルを退避しました。 {previous}")
        try:
            stage.rename(folder)
        except OSError:
            if previous.exists():
                previous.rename(folder)
            raise
    print(f"取得完了 {folder}\n設定 {', '.join(files)}")
    print(f"日誌DB {db}（取得専用）" if "database" in packet else "日誌DBはまだありません。")


def sync(folder: Path, server: tuple[str, str], action: str):
    command = ("test -f deployment/settings.py || { echo 'Run code deployment first.' >&2; exit 1; }; "
               "PYTHONPATH=./vendor:. PYTHONUTF8=1 ./python/bin/python3 -s -m deployment.settings ")
    if folder.parent.is_symlink() or folder.is_symlink():
        raise SyncError("同期先にリンクは使用できません。")
    if action == "pull":
        print("認証情報・名簿・日程・日誌記録を非公開フォルダに取得します。")
        import_snapshot(folder, server, ssh(server, command + "pull", capture=True))
        return
    state = folder / ".sync.json"
    if not state.is_file():
        raise SyncError("先に設定・データの取得タスクを実行してください。")
    saved = json.loads(state.read_text(encoding="utf-8"))
    if saved["server"] != list(server):
        raise SyncError("接続先が取得時と異なります。対象サーバーから設定を取得してください。")
    base = saved["base"]
    files = read_files(folder)
    if database_name(files) != saved["database"]:
        raise SyncError("日誌DBの切り替えは同期対象外です。")
    if base.keys() - files.keys():
        raise SyncError("取得したファイルがありません。削除は反映できません。無効にする場合は設定を変更してください。")
    equivalent = validate(folder)
    if read_files(folder) != files:
        raise SyncError("検査中にファイルが変わりました。もう一度実行してください。")
    changes = {name: files[name] for name, digest in hashes(files).items() if digest != base.get(name)}
    print("設定チェック OK。変更対象 " + (", ".join(changes) or "なし"), flush=True)
    migrate = equivalent and ".env" in changes and LEGACY_LOGIN not in changes
    if migrate:
        print("MyiD の旧JSONはサーバーでバックアップし、反映成功後にPCの current からも取り除きます。", flush=True)
    if action == "push" and changes:
        request = json.dumps({"base": base, "files": encode(changes)}).encode("ascii")
        # 旧サーバーが未対応のオプションを拒否することで、移行処理の片側だけの実行を防ぐ。
        ssh(server, command + ("push --migrate-myid" if migrate else "push"), request)
        if migrate:
            if read_files(folder) != files:
                raise SyncError("反映中にPCの設定が変わりました。旧JSONを残しました。再取得して確認してください。")
            (folder / LEGACY_LOGIN).unlink()
            del files[LEGACY_LOGIN]
        save_state(folder, server, files)
        print("設定を反映しました。日誌DBは変更していません。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("deploy", "prepare", "pull", "check", "push"))
    parser.add_argument("--connection", type=Path, default=ROOT / "deployment/connection.local.json")
    args = parser.parse_args()
    if args.action == "prepare":
        publish(None)
        return
    server = connection(args.connection)
    if args.action == "deploy":
        publish(server)
    else:
        sync(ROOT / "server.local/current", server, args.action)


if __name__ == "__main__":
    try:
        main()
    except SyncError as exc:
        sys.exit(f"エラー: {exc}")
    except Exception as exc:
        sys.exit(f"処理失敗 ({type(exc).__name__})。接続設定・ファイルの形式と権限を確認してください。")
