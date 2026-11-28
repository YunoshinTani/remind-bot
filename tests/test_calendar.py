from __future__ import annotations

import asyncio
from io import BytesIO
import json
from dataclasses import replace
from http.server import ThreadingHTTPServer
from threading import Thread
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from remind_bot.calendar import Calendar, CalendarError, MyiDAuthError

from tests.helpers import DiaryFixture, QuietHandler, START, stamp


MYID_URL = "https://myid-app.net/app/mobile_myid/v3/study-plan/get-class-plan-daily-list"
MYID_ENV = {
    "MYID_AUTHORIZATION": "Basic dGVzdDp0ZXN0",
    "MYID_MOBILE_SESSION_KEY": "example-session-key",
    "MYID_SECURITY_ID": "1234",
}


class CalendarTests(DiaryFixture):
    async def test_invalid_calendar_is_not_treated_as_holiday(self):
        calendar = Calendar(self.config, self.store)
        for payload in [
            {"date": "2026-10-14", "is_school_day": True},
            {"date": "2026-10-15", "is_school_day": "false"},
            {"date": "2026-10-15", "is_school_day": True, "lunch_time": "07:00"},
        ]:
            with self.assertRaises(CalendarError):
                calendar.parse(payload, START)

    async def test_http_get_mapping_cache_and_error(self):
        requests = []
        class Handler(QuietHandler):
            def do_GET(self):
                requests.append(self.path)
                requested = self.path.split("=")[-1]
                payload = {"data": {"day": requested, "open": True, "lunch": "12:00"}}
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(payload).encode())
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        config = replace(self.config, calendar_source="http", calendar_url=f"http://127.0.0.1:{server.server_port}/timetable?date={{date}}", calendar_fields={"date": "data.day", "is_school_day": "data.open", "lunch_time": "data.lunch"})
        calendar = Calendar(config, self.store)
        try:
            first = await calendar.get(START, stamp(clock="11:00"))
            await calendar.get(START, stamp(clock="11:04"))
            self.assertEqual(len(requests), 1)
            self.assertEqual(first.lunch_time.hour, 12)
            self.assertEqual(first.lunch_time.minute, 0)
            await calendar.get(START, stamp(clock="11:05"))
            self.assertEqual(len(requests), 2)
            self.assertEqual(requests[0], "/timetable?date=2026-10-15")
        finally:
            await asyncio.to_thread(server.shutdown)
            server.server_close()
            thread.join()
        failing = Calendar(replace(config, calendar_url="http://127.0.0.1:1/?date={date}"), self.store)
        with self.assertRaises(CalendarError):
            await failing.get(START, stamp(clock="11:10"))

    async def test_myid_get_uses_requested_date_and_excludes_cancelled_lessons(self):
        requests = []
        class Handler(QuietHandler):
            def do_GET(self):
                params = parse_qs(urlsplit(self.path).query)
                requests.append(params)
                requested = params["startDayTos"][0].replace("/", "-")
                payload = {"dailyPlan": [
                    {"classDate": requested, "startTime": "08:40:00", "endTime": "10:10:00", "isCanceled": False, "subjectName": "sample"},
                    {"classDate": requested, "startTime": "14:30:00", "endTime": "16:00:00", "isCanceled": False},
                    {"classDate": requested, "startTime": "16:10:00", "endTime": "17:00:00", "isCanceled": True},
                ]}
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(payload).encode())
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        config = replace(self.config, calendar_source="myid", calendar_url=f"http://127.0.0.1:{server.server_port}/daily?startDayTos=old&endDayTos=old&organizationCd=example")
        calendar = Calendar(config, self.store)
        try:
            result = await calendar.get(START, stamp())
            self.assertTrue(result.is_school_day)
            self.assertEqual(result.dismissal_time.strftime("%H:%M"), "16:00")
            self.assertEqual(requests[0]["startDayTos"], ["2026/10/15"])
            self.assertEqual(requests[0]["endDayTos"], ["2026/10/15"])
            self.assertEqual(requests[0]["organizationCd"], ["example"])
            cached = json.loads(self.store.cached_schedule(START)["payload"])
            self.assertNotIn("dailyPlan", cached)
            self.assertNotIn("subjectName", cached)
            await calendar.get(START, stamp(clock="12:14"))
            self.assertEqual(len(requests), 1)
        finally:
            await asyncio.to_thread(server.shutdown)
            server.server_close()
            thread.join()

    async def test_myid_empty_cancelled_and_invalid_responses(self):
        calendar = Calendar(self.config, self.store)
        self.assertFalse(calendar.normalize_myid({"dailyPlan": []}, START)["is_school_day"])
        self.assertFalse(calendar.normalize_myid({"dailyPlan": [{"classDate": START.isoformat(), "isCanceled": True}]}, START)["is_school_day"])
        for payload in [{}, {"dailyPlan": None}, {"dailyPlan": [{"classDate": "2026-10-14", "isCanceled": False}]}, {"dailyPlan": [{"classDate": START.isoformat(), "isCanceled": "false"}]}]:
            with self.assertRaises(CalendarError):
                calendar.normalize_myid(payload, START)
        # 午前中だけの授業でも登校日として扱う。
        short_day = calendar.normalize_myid({"dailyPlan": [{"classDate": START.isoformat(), "isCanceled": False, "startTime": "08:40:00", "endTime": "10:10:00"}]}, START)
        self.assertTrue(calendar.parse(short_day, START).is_school_day)

    def test_myid_session_headers_take_priority_and_stay_off_redirects(self):
        config = replace(self.config, calendar_source="myid", calendar_url=MYID_URL)
        calendar = Calendar(config, self.store)
        with (
            patch.dict("os.environ", {**MYID_ENV, "TIMETABLE_API_TOKEN": "example-bearer"}),
            patch("remind_bot.calendar.urlopen", return_value=BytesIO(b'{"dailyPlan": []}')) as open_url,
        ):
            calendar.get_http(START)
        request = open_url.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), MYID_ENV["MYID_AUTHORIZATION"])
        self.assertEqual(request.get_header("Mobilesessionkey"), MYID_ENV["MYID_MOBILE_SESSION_KEY"])
        self.assertEqual(request.get_header("Securityid"), MYID_ENV["MYID_SECURITY_ID"])
        self.assertEqual(set(request.headers), {"Accept", "User-agent"})

    def test_myid_session_rejects_missing_settings_and_other_destinations_before_request(self):
        config = replace(self.config, calendar_source="myid", calendar_url=MYID_URL)
        incomplete = {**MYID_ENV, "MYID_MOBILE_SESSION_KEY": ""}
        with patch("remind_bot.calendar.urlopen") as open_url:
            with patch.dict("os.environ", incomplete), self.assertRaisesRegex(MyiDAuthError, "3項目"):
                Calendar(config, self.store).get_http(START)
            with patch.dict("os.environ", MYID_ENV):
                for url in (MYID_URL.replace("https:", "http:"), MYID_URL.replace("myid-app.net", "example.invalid"),
                            MYID_URL + "-other"):
                    with self.subTest(url=url), self.assertRaisesRegex(MyiDAuthError, "calendar.url"):
                        Calendar(replace(config, calendar_url=url), self.store).get_http(START)
            open_url.assert_not_called()

    def test_generic_http_uses_only_its_bearer_token_with_myid_settings_present(self):
        config = replace(self.config, calendar_source="http", calendar_url="https://example.invalid/?date={date}")
        calendar = Calendar(config, self.store)
        with (
            patch.dict("os.environ", {**MYID_ENV, "TIMETABLE_API_TOKEN": "example-bearer"}),
            patch("remind_bot.calendar.urlopen", return_value=BytesIO(b"{}")) as open_url,
        ):
            calendar.request_json(START)
        request = open_url.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer example-bearer")
        self.assertFalse(request.has_header("Mobilesessionkey"))
        self.assertFalse(request.has_header("Securityid"))
