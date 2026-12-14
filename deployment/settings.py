"""学校サーバーとPCで共有する設定の検証・転送。日誌DBは取得専用。"""
from __future__ import annotations

import base64
from contextlib import closing
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import tomllib
from urllib.request import Request

from dotenv import dotenv_values
from dotenv.parser import parse_stream

from deployment.apply_update import UpdatePlan, install, update_lock
from remind_bot.calendar import Calendar, MyiDAuthError
from remind_bot.config import load_config
from remind_bot.myid import MyiDLoginError, login_settings
from remind_bot.schedule import parse_lessons
from remind_bot.store import Store


LEGACY_LOGIN = "myid-login.local.json"
FILES = ("config.toml", "roster.csv", ".env", "calendar.json", "calendar-overrides.json", LEGACY_LOGIN)
Files = dict[str, bytes]


class SyncError(ValueError):
    """値やファイルの中身を含まない、端末に表示できるエラー。"""


def read_files(root: Path) -> Files:
    files = {}
    for name in FILES:
        path = root / name
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise SyncError(f"{name} は通常ファイルを指定してください。")
        if path.is_file():
            files[name] = path.read_bytes()
    if not {"config.toml", "roster.csv", ".env"} <= files.keys():
        raise SyncError("config.toml・roster.csv・.env が必要です。")
    return files


def hashes(files: Files) -> dict[str, str]:
    return {name: hashlib.sha256(content).hexdigest() for name, content in files.items()}


def encode(files: Files) -> dict[str, str]:
    return {name: base64.b64encode(content).decode("ascii") for name, content in files.items()}


def decode(values: dict[str, str]) -> Files:
    if not isinstance(values, dict) or not values.keys() <= set(FILES):
        raise SyncError("許可されていない設定ファイルがあります。")
    return {name: base64.b64decode(value, validate=True) for name, value in values.items()}


def database_name(files: Files) -> str:
    try:
        raw = tomllib.loads(files["config.toml"].decode("utf-8"))
        calendar = raw["calendar"]
        if (raw["rotation"]["roster_file"] != "roster.csv"
                or calendar.get("file", "") not in ("", "calendar.json")
                or calendar.get("overrides_file", "") not in ("", "calendar-overrides.json")):
            raise SyncError("PC同期は標準の名簿・日程ファイル名に対応します。")
        db = raw["storage"]["database"]
        if not re.fullmatch(r"data/[A-Za-z0-9_][A-Za-z0-9_.-]*\.sqlite3", db) or db.lower() == "data/myid-session.sqlite3":
            raise SyncError("PC同期の日誌DBは data/ 配下の .sqlite3 を指定してください。")
        return db
    except (KeyError, TypeError, AttributeError, UnicodeError, tomllib.TOMLDecodeError):
        raise SyncError("config.toml の形式とファイル指定を確認してください。") from None


def validate(root: Path) -> bool:
    """オフラインで設定を検査し、旧ログインJSONを同じ内容の新設定に移行できるか返す。"""
    files = read_files(root)
    database_name(files)
    equivalent = False
    label = "config.toml / roster.csv"
    try:
        config = load_config(root / "config.toml", live=True)
        label = ".env"
        with (root / label).open(encoding="utf-8") as stream:
            if any(item.error for item in parse_stream(stream)):
                raise SyncError(".env の書式を確認してください。")
        env = dotenv_values(root / label)
        if not (env.get("DISCORD_TOKEN") or "").strip():
            raise SyncError(".env の DISCORD_TOKEN が空です。")
        with closing(Store(":memory:")) as store:
            calendar = Calendar(config, store)
            if config.calendar_source == "myid":
                legacy = (env.get("MYID_LOGIN_FILE") or "").strip()
                if legacy and legacy != LEGACY_LOGIN:
                    raise SyncError("PC同期では MYID_LOGIN_FILE に myid-login.local.json を指定してください。")
                _, login = calendar.prepare_myid(Request(config.calendar_url), env)
                if login and not legacy and LEGACY_LOGIN in files:
                    label = LEGACY_LOGIN
                    equivalent = json.loads(files[LEGACY_LOGIN]) == login_settings(env, config.calendar_url)
            paths = {root / name for name in ("calendar.json", "calendar-overrides.json") if name in files}
            if config.overrides_file:
                paths.add(config.overrides_file)
            if config.calendar_source == "file":
                paths.add(config.calendar_file)
            for path in sorted(paths):
                label = path.name
                for key, day in calendar.load_days(path).items():
                    target = date.fromisoformat(key)
                    calendar.parse(day, target)
                    if "dailyPlan" in day:
                        parse_lessons(calendar, day, target)
    except (MyiDAuthError, MyiDLoginError) as exc:
        raise SyncError(str(exc)) from None
    except SyncError:
        raise
    except Exception:
        raise SyncError(f"{label} の形式・設定値を確認してください。") from None
    return equivalent


def export_snapshot(root: Path) -> bytes:
    files = read_files(root)
    path = root / database_name(files)
    if path.parent.is_symlink() or path.is_symlink():
        raise SyncError("日誌DBのシンボリックリンクは使用できません。")
    result: dict = {"files": encode(files)}
    if path.exists():
        # WAL の未反映分も含めて、単一の SQLite ファイルにする。
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            copy = Path(tmp) / "snapshot.sqlite3"
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as src, \
                    closing(sqlite3.connect(copy)) as dest:
                src.backup(dest)
            result["database"] = base64.b64encode(copy.read_bytes()).decode("ascii")
    if files != read_files(root):
        raise SyncError("取得中に設定が変わりました。再取得してください。")
    return json.dumps(result).encode("ascii")


def apply_settings(root: Path, request: bytes, *, migrate_myid: bool = False) -> None:
    packet = json.loads(request)
    changes = decode(packet["files"])
    original = read_files(root)
    if packet["base"] != hashes(original):
        raise SyncError("取得後にサーバーの設定が変わりました。再取得して変更を統合してください。")
    merged = original | changes
    if database_name(merged) != database_name(original):
        raise SyncError("日誌DBの切り替えは同期対象外です。")
    if migrate_myid and (LEGACY_LOGIN not in original or LEGACY_LOGIN in changes
                         or merged[".env"] == original[".env"]):
        raise SyncError("旧ログインJSONの移行には .env の変更が必要です。")
    if not changes or merged == original:
        print("SETTINGS OK: no changes.")
        return
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp)
        for name, content in merged.items():
            (stage / name).write_bytes(content)
        equivalent = validate(stage)
        if migrate_myid and not equivalent:
            raise SyncError("旧ログインJSONと新しい設定が一致しないため、移行を中止しました。")
        if read_files(root) != original:
            raise SyncError("検証中にサーバーの設定が変わりました。再取得してください。")
        remove = (LEGACY_LOGIN,) if migrate_myid else ()
        install(root, stage, UpdatePlan(tuple(changes), remove), settings=True)
    print("SETTINGS OK")


def main():
    root = Path.cwd().resolve()
    with update_lock(root):
        if sys.argv[1:] == ["pull"]:
            sys.stdout.buffer.write(export_snapshot(root))
        elif sys.argv[1:] in (["push"], ["push", "--migrate-myid"]):
            apply_settings(root, sys.stdin.buffer.read(), migrate_myid="--migrate-myid" in sys.argv)
        else:
            raise SyncError("pull または push を指定してください。")


if __name__ == "__main__":
    try:
        main()
    except SyncError as exc:
        sys.exit(str(exc))
    except BlockingIOError:
        sys.exit("他の更新が実行中です。完了後に再実行してください。")
    except Exception as exc:
        sys.exit(f"同期失敗 ({type(exc).__name__})。サーバーで status とログを確認してください。")
