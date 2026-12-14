from __future__ import annotations

from contextlib import nullcontext
from dataclasses import replace
from email.message import Message
from io import BytesIO
import json
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit

from remind_bot.calendar import Calendar, MyiDAuthError
from remind_bot.myid import MyiDLogin, login_settings
from tests.helpers import DiaryFixture, START


TIME_TABLE_URL = "https://myid-app.net/app/mobile_myid/v3/study-plan/get-class-plan-daily-list"


class MyiDLoginTests(DiaryFixture):
    def setUp(self):
        super().setUp()
        context = {
            "organizationCd": "sample-school", "tenantCd": "sample", "tenantId": "sample",
            "processMode": 0, "memberCd": "sample-code", "memberId": "sample-member",
        }
        self.path = self.config.path.parent / "myid-login.local.json"
        self.path.write_text(json.dumps({
            "clientType": "sample-app",
            "headers": {"authorization": "Basic bG9naW46dGVzdA==", "securityid": "login-sec", "x-requested-by": "app"},
            "body": {**context, "id": "sample-id", "password": "sample-password", "isMobile": True, "systemCd": ""},
        }), encoding="utf-8")
        self.config = replace(self.config, calendar_source="myid",
                              calendar_url=TIME_TABLE_URL + "?" + urlencode({**context, "systemCd": "2"}))
        self.env = {
            "MYID_LOGIN_FILE": self.path.name,
            "MYID_AUTHORIZATION": "Basic dGFibGU6dGVzdA==",
            "MYID_SECURITY_ID": "timetable-sec",
            "MYID_MOBILE_SESSION_KEY": "",
        }
        self.integrated = {
            "MYID_LOGIN_ID": "sample-id", "MYID_LOGIN_PASSWORD": "sample-password",
            "MYID_AUTHORIZATION": self.env["MYID_AUTHORIZATION"], "MYID_SECURITY_ID": self.env["MYID_SECURITY_ID"],
        }

    def test_env_only_login_reuses_the_timetable_headers_and_query(self):
        self.path.unlink()
        response = nullcontext(SimpleNamespace(headers={"MobileSessionKey": "issued"}))
        with (
            patch.dict("os.environ", self.integrated, clear=True),
            patch("remind_bot.myid.LOGIN_OPENER.open", return_value=response) as login,
            patch("remind_bot.calendar.urlopen", return_value=BytesIO(b'{"dailyPlan": []}')) as get,
        ):
            Calendar(self.config, self.store).get_http(START)
        post = login.call_args.args[0]
        self.assertEqual(post.full_url, "https://myid-app.net/app/login?clientType=mobile-myid")
        self.assertEqual(post.get_header("X-requested-by"), "true")
        self.assertEqual(json.loads(post.data), {
            "id": "sample-id", "password": "sample-password", "isMobile": True,
            "organizationCd": "sample-school", "systemCd": "", "tenantCd": "sample",
            "tenantId": "sample", "processMode": 0, "memberCd": "sample-code", "memberId": "sample-member",
        })
        request = get.call_args.args[0]
        for key in ("Authorization", "Securityid"):
            self.assertEqual(post.get_header(key), request.get_header(key))
            self.assertIsNotNone(post.get_header(key))
            self.assertNotIn(key, post.headers)
        self.assertEqual(request.get_header("Mobilesessionkey"), "issued")
        self.assertNotIn("sample-password", request.full_url)

    def test_standard_json_and_env_reuse_a_session(self):
        settings = login_settings(self.integrated, self.config.calendar_url)
        self.path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
        legacy = {**self.env, **{key: self.integrated[key] for key in ("MYID_AUTHORIZATION", "MYID_SECURITY_ID")}}
        with patch.object(MyiDLogin, "login", return_value="same") as login, patch(
            "remind_bot.calendar.urlopen", side_effect=lambda *a, **kw: BytesIO(b'{"dailyPlan": []}')
        ):
            for env in (legacy, self.integrated):
                with patch.dict("os.environ", env, clear=True):
                    Calendar(self.config, self.store).get_http(START)
        login.assert_called_once()

    def test_incomplete_env_or_invalid_context_fails_before_login(self):
        url = self.config.calendar_url
        for env, endpoint in [
            ({**self.integrated, "MYID_LOGIN_ID": ""}, url),
            ({**self.integrated, "MYID_LOGIN_PASSWORD": ""}, url),
            ({**self.integrated, "MYID_LOGIN_FILE": self.path.name}, url),
            ({**self.integrated, "MYID_SECURITY_ID": ""}, url),
            (self.integrated, url.replace("memberCd=", "missing=")),
            (self.integrated, url + "&memberId=other"),
            (self.integrated, url.replace("processMode=0", "processMode=bad")),
            (self.integrated, url.replace("myid-app.net", "example.invalid")),
        ]:
            with (
                self.subTest(endpoint=endpoint),
                patch.dict("os.environ", env, clear=True),
                patch("remind_bot.calendar.urlopen") as get,
                patch("remind_bot.myid.LOGIN_OPENER.open") as login,
            ):
                with self.assertRaises(MyiDAuthError) as error:
                    Calendar(replace(self.config, calendar_url=endpoint), self.store).get_http(START)
                self.assertNotIn("sample-password", str(error.exception))
                login.assert_not_called()
                get.assert_not_called()

    def test_login_and_expired_session_retry_share_the_key_across_calendars(self):
        received = []

        def timetable(request, timeout):
            key = request.get_header("Mobilesessionkey")
            received.append(key)
            if received == ["original", "original"]:
                raise HTTPError(request.full_url, 401, "Unauthorized", Message(), None)
            self.assertEqual(request.get_header("Securityid"), self.env["MYID_SECURITY_ID"])
            return BytesIO(b'{"dailyPlan": []}')

        def login_response(key):
            return nullcontext(SimpleNamespace(headers={"MobileSessionKey": key}))

        with (
            patch.dict("os.environ", self.env, clear=True),
            patch("remind_bot.calendar.urlopen", side_effect=timetable),
            patch("remind_bot.myid.LOGIN_OPENER.open", side_effect=[login_response("original"), login_response("renewed")]) as login,
            patch("remind_bot.myid.time") as clock,
        ):
            clock.time.return_value = 1000
            Calendar(self.config, self.store).get_http(START)
            clock.time.return_value = 1301
            Calendar(self.config, self.store).get_http(START)
            Calendar(self.config, self.store).get_http(START)
        self.assertEqual(received, ["original", "original", "renewed", "renewed"])
        self.assertEqual(login.call_count, 2)
        request = login.call_args.args[0]
        url = urlsplit(request.full_url)
        self.assertEqual((url.scheme, url.netloc, url.path), ("https", "myid-app.net", "/app/login"))
        self.assertEqual(parse_qs(url.query), {"clientType": ["sample-app"]})
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Securityid"), "login-sec")
        self.assertNotIn("Authorization", request.headers)
        self.assertEqual(json.loads(request.data)["systemCd"], "")

    def test_failed_login_is_rate_limited_and_does_not_leak_credentials(self):
        response = nullcontext(SimpleNamespace(headers={}))
        with (
            patch.dict("os.environ", self.env, clear=True),
            patch("remind_bot.calendar.urlopen") as timetable,
            patch("remind_bot.myid.LOGIN_OPENER.open", return_value=response) as login,
        ):
            with self.assertRaisesRegex(MyiDAuthError, r"MobileSessionKey") as error:
                Calendar(self.config, self.store).get_http(START)
            self.assertNotIn("sample-password", str(error.exception))
            with self.assertRaisesRegex(MyiDAuthError, "5分"):
                Calendar(self.config, self.store).get_http(START)
        login.assert_called_once()
        timetable.assert_not_called()

    def test_rejects_account_mismatch_before_any_network_request(self):
        config = replace(self.config, calendar_url=self.config.calendar_url.replace("sample-member", "other-member"))
        with (
            patch.dict("os.environ", self.env, clear=True),
            patch("remind_bot.calendar.urlopen") as timetable,
            patch("remind_bot.myid.LOGIN_OPENER.open") as login,
        ):
            with self.assertRaisesRegex(MyiDAuthError, "一致しません"):
                Calendar(config, self.store).get_http(START)
        login.assert_not_called()
        timetable.assert_not_called()
