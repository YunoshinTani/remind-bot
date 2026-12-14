"""MyiD のログインと、プロセス間で共有するセッションキー。"""
from __future__ import annotations

from contextlib import closing
import hashlib
import json
import os
import sqlite3
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class MyiDLoginError(ValueError):
    pass


class NoLoginRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # ログインの本文ごと別の接続先へ送信されるのを防ぐ。
        return None


LOGIN_OPENER = build_opener(NoLoginRedirect())
CONTEXT_FIELDS = ("organizationCd", "tenantCd", "tenantId", "processMode", "memberCd", "memberId")
LOGIN_HEADERS = ("authorization", "securityid", "x-requested-by")


class MyiDLogin:
    def __init__(self, path: Path, cache_path: Path, timetable_url: str, timeout: int):
        try:
            raw = path.read_text(encoding="utf-8-sig")
            settings = json.loads(raw)
            client_type, headers, body = (settings[key] for key in ("clientType", "headers", "body"))
            if not isinstance(client_type, str) or not client_type.strip():
                raise ValueError
            values = {name: headers[name] for name in LOGIN_HEADERS}
            if any(not isinstance(value, str) or not value.strip() or
                   any(not " " <= char <= "~" for char in value) for value in values.values()):
                raise ValueError
            authorization = values["authorization"].split()
            if len(authorization) != 2 or authorization[0].lower() != "basic":
                raise ValueError
            if body["isMobile"] is not True or type(body["processMode"]) is not int:
                raise ValueError
            for name in ("id", "password", "systemCd", *CONTEXT_FIELDS):
                if name != "processMode" and not isinstance(body[name], str):
                    raise ValueError
            if not body["id"].strip() or not body["password"].strip():
                raise ValueError
        except (OSError, ValueError, TypeError, KeyError):
            raise MyiDLoginError("MyiD のログイン設定ファイルを読み込めません。設定の形式を確認してください。") from None

        timetable_query = dict(parse_qsl(urlsplit(timetable_url).query, keep_blank_values=True))
        if any(str(body[name]) != timetable_query.get(name) for name in CONTEXT_FIELDS):
            raise MyiDLoginError("MyiD のログイン設定と時間割 URL の利用者・所属情報が一致しません。")

        self.url = "https://myid-app.net/app/login?" + urlencode({"clientType": client_type})
        self.headers = values
        self.body = json.dumps(body).encode("ascii")
        self.cache_path = cache_path
        self.scope = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        self.timeout = timeout

    def login(self) -> str:
        request = Request(self.url, data=self.body, headers={
            "Accept": "application/json", "Content-Type": "application/json",
            "X-Requested-With": "XMLHttpRequest", "User-Agent": "class-diary-remind-bot/0.1",
        })
        for name, value in self.headers.items():
            request.add_unredirected_header(name, value)
        try:
            with LOGIN_OPENER.open(request, timeout=self.timeout) as response:
                key = response.headers.get("MobileSessionKey", "").strip()
        except HTTPError as exc:
            exc.close()
            raise MyiDLoginError(f"MyiD へのログインに失敗しました（HTTP {exc.code}）。") from None
        except (URLError, OSError, ValueError):
            raise MyiDLoginError("MyiD へのログイン通信に失敗しました。") from None
        if not key or len(key) > 512 or any(not "!" <= char <= "~" for char in key):
            raise MyiDLoginError("MyiD のログイン応答に有効な MobileSessionKey がありません。")
        return key

    def session_key(self, *, rejected: str | None = None) -> str:
        login_error = None
        try:
            self.cache_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            # bot.sh 以外から実行しても、POSIX では所有者だけが読めるファイルにする。
            os.close(os.open(self.cache_path, os.O_CREAT | os.O_WRONLY, 0o600))
            with closing(sqlite3.connect(self.cache_path, timeout=max(10, self.timeout + 2))) as db, db:
                db.execute("CREATE TABLE IF NOT EXISTS sessions "
                           "(scope TEXT PRIMARY KEY, key TEXT NOT NULL, retry_at REAL NOT NULL)")
                # Bot と doctor が同時に失効を検知しても、ログインは一度だけ行う。
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("SELECT key, retry_at FROM sessions WHERE scope = ?", (self.scope,)).fetchone()
                if row is not None:
                    cached, retry_at = row
                    if cached and cached != rejected:
                        return cached
                    if retry_at > time.time():
                        raise MyiDLoginError("MyiD の再ログインは直前に試行しました。5分ほど待ってから確認してください。")
                try:
                    key = self.login()
                except MyiDLoginError as exc:
                    login_error = exc
                    key = ""
                db.execute("INSERT OR REPLACE INTO sessions VALUES (?, ?, ?)",
                           (self.scope, key, time.time() + 300))
        except (OSError, sqlite3.Error):
            raise MyiDLoginError("MyiD のセッション保存先を開けません。data フォルダの権限を確認してください。") from None
        if login_error is not None:
            raise login_error
        return key
