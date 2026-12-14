from __future__ import annotations

from contextlib import closing, redirect_stdout
import io
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from deployment import school
from deployment.school import ssh as school_ssh
from deployment.apply_update import apply_update
from deployment.settings import SyncError, apply_settings, encode, export_snapshot, hashes, read_files, validate


class SchoolTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "remote"
        self.folder = Path(tmp.name) / "server.local/current"
        self.server = ("student@school.test", "/home/student/remind-bot-centos7")
        (self.root / "data").mkdir(parents=True)
        self.db = self.root / "data/remind-bot.sqlite3"
        self.token = "private-sample-token"
        config = (school.ROOT / "config.example.toml").read_text(encoding="utf-8")
        (self.root / "config.toml").write_text(config.replace("channel_id = 0", "channel_id = 20"), encoding="utf-8")
        (self.root / "roster.csv").write_bytes(b"number,discord_id,active\n1,10,true\n")
        (self.root / ".env").write_text("DISCORD_TOKEN=" + self.token, encoding="utf-8")
        (self.root / "calendar.json").write_bytes(b'{"days":[{"date":"2026-11-30","is_school_day":true}]}')
        (self.root / "data/myid-session.sqlite3").write_bytes(b"session")
        (self.root / "data/bot.log").write_bytes(b"log")
        self.messages = io.StringIO()
        self.enterContext(redirect_stdout(self.messages))
        self.enterContext(patch("deployment.apply_update.wait_for_connection"))
        self.control = self.enterContext(patch("deployment.apply_update.run_bot", return_value=0))
        self.transport = self.enterContext(patch("deployment.school.ssh", side_effect=self.transfer))

    def transfer(self, server, command, data=b"", *, capture=False):
        if capture:
            self.assertTrue(command.endswith(" pull"))
            return export_snapshot(self.root)
        self.assertTrue(command.endswith((" push", " push --migrate-myid")))
        apply_settings(self.root, data, migrate_myid=command.endswith("--migrate-myid"))
        return b""

    def sync(self, action):
        school.sync(self.folder, self.server, action)

    def prepare_myid_migration(self):
        path = self.root / "config.toml"
        url = ("https://myid-app.net/app/mobile_myid/v3/study-plan/get-class-plan-daily-list?"
               "organizationCd=001&tenantCd=t&tenantId=i&memberCd=m&memberId=123&processMode=0&systemCd=2")
        path.write_text(path.read_text(encoding="utf-8").replace('source = "file"', 'source = "myid"')
                        .replace('url = ""', f'url = "{url}"'), encoding="utf-8")
        env = b"DISCORD_TOKEN=x\nMYID_AUTHORIZATION=Basic sample\nMYID_SECURITY_ID=test\n"
        (self.root / ".env").write_bytes(env + b"MYID_LOGIN_FILE=myid-login.local.json\n")
        (self.root / "myid-login.local.json").write_text(json.dumps({
            "clientType": "mobile-myid",
            "headers": {"authorization": "Basic sample", "securityid": "test", "x-requested-by": "true"},
            "body": {"id": "sample", "password": "fake-password", "isMobile": True, "systemCd": "",
                     "organizationCd": "001", "tenantCd": "t", "tenantId": "i",
                     "memberCd": "m", "memberId": "123", "processMode": 0},
        }), encoding="utf-8")
        self.sync("pull")
        (self.folder / ".env").write_bytes(env + b"MYID_LOGIN_ID=sample\nMYID_LOGIN_PASSWORD=fake-password\n")

    def test_migration_only_removes_a_matching_login_file_after_backup(self):
        self.prepare_myid_migration()
        before = read_files(self.root)
        self.sync("check")
        self.assertIn("myid-login.local.json", read_files(self.folder))
        self.sync("push")
        self.assertNotIn("myid-login.local.json", read_files(self.folder))
        self.assertEqual(read_files(self.folder), read_files(self.root))
        backup, = (self.root / "backups").iterdir()
        for name in [".env", "myid-login.local.json"]:
            self.assertEqual((backup / name).read_bytes(), before[name])
        self.assertEqual(json.loads((self.folder / ".sync.json").read_text())["base"], hashes(read_files(self.root)))
        self.assertNotIn("fake-password", self.messages.getvalue())
        self.sync("push")
        self.assertEqual(self.transport.call_count, 2)

    def test_failed_migration_preserves_legacy_file_on_both_sides(self):
        self.prepare_myid_migration()
        before = read_files(self.root)
        with patch("deployment.apply_update.wait_for_connection", side_effect=RuntimeError("timeout")):
            with self.assertRaises(RuntimeError):
                self.sync("push")
        self.assertEqual(before, read_files(self.root))
        self.assertEqual(before["myid-login.local.json"], (self.folder / "myid-login.local.json").read_bytes())

    def test_server_rejects_migration_when_login_contents_differ(self):
        self.prepare_myid_migration()
        before = read_files(self.root)
        modified = (self.folder / ".env").read_bytes().replace(b"fake-password", b"other")
        payload = {"base": hashes(before), "files": encode({".env": modified})}
        with self.assertRaises(SyncError):
            apply_settings(self.root, json.dumps(payload).encode(), migrate_myid=True)
        self.control.assert_not_called()
        self.assertEqual(before, read_files(self.root))

    def test_snapshot_includes_wal_but_never_writes_back_database_or_session(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE events (n INTEGER)")
            db.execute("INSERT INTO events VALUES (1)")
            db.commit()
            self.sync("pull")
            local_db = self.folder / "data" / self.db.name
            self.assertEqual(list(local_db.parent.iterdir()), [local_db])
            with closing(sqlite3.connect(local_db)) as local:
                self.assertEqual(local.execute("SELECT n FROM events").fetchone(), (1,))
                local.execute("DELETE FROM events")
                local.commit()
            db.execute("INSERT INTO events VALUES (2)")
            db.commit()
            (self.folder / "calendar-overrides.json").write_bytes(b'{"days":[]}')
            config = self.folder / "config.toml"
            config.write_text(config.read_text(encoding="utf-8").replace(
                'overrides_file = ""', 'overrides_file = "calendar-overrides.json"'), encoding="utf-8")
            self.sync("check")
            self.assertEqual(self.transport.call_count, 1)
            self.sync("push")
            sent = json.loads(self.transport.call_args.args[2])
            self.assertEqual(set(sent["files"]), {"config.toml", "calendar-overrides.json"})
            self.assertEqual(db.execute("SELECT n FROM events").fetchall(), [(1,), (2,)])
        self.assertEqual(read_files(self.root), read_files(self.folder))
        self.assertNotIn(self.token, self.messages.getvalue())
        self.assertNotIn(self.token, (self.folder / ".sync.json").read_text())
        self.assertEqual((self.root / "data/myid-session.sqlite3").read_bytes(), b"session")
        backup, = (self.root / "backups").iterdir()
        self.assertEqual([p.name for p in backup.iterdir()], ["config.toml"])
        self.assertEqual([call.args[1] for call in self.control.call_args_list], ["status", "stop", "start", "status"])
        self.sync("push")
        self.assertEqual(self.transport.call_count, 2)

    def test_conflict_retains_remote_and_retrieval_archives_unsent_edits(self):
        self.sync("pull")
        (self.folder / ".env").write_bytes(b"DISCORD_TOKEN=local-change")
        (self.root / "roster.csv").write_bytes(b"changed remotely")
        with self.assertRaisesRegex(SyncError, "取得後"):
            self.sync("push")
        self.control.assert_not_called()
        self.assertIn(self.token, (self.root / ".env").read_text())
        self.sync("pull")
        old, = self.folder.parent.glob("previous-*")
        self.assertEqual((old / ".env").read_bytes(), b"DISCORD_TOKEN=local-change")
        self.assertEqual((self.folder / "roster.csv").read_bytes(), b"changed remotely")

    def test_disconnected_push_rolls_back_changes_and_new_files(self):
        self.sync("pull")
        original = read_files(self.root)
        (self.folder / ".env").write_bytes(b"DISCORD_TOKEN=changed")
        (self.folder / "calendar-overrides.json").write_bytes(b'{"days":[]}')
        with patch("deployment.apply_update.wait_for_connection", side_effect=RuntimeError("timeout")):
            with self.assertRaisesRegex(RuntimeError, "timeout"):
                self.sync("push")
        self.assertEqual(original, read_files(self.root))
        self.assertEqual(self.control.call_args.args[1], "start")
        self.assertEqual(json.loads((self.folder / ".sync.json").read_text())["base"], hashes(original))

    def test_no_restart_when_already_stopped_or_republishing_identical_code(self):
        self.sync("pull")
        self.control.return_value = 1
        (self.folder / ".env").write_bytes(b"DISCORD_TOKEN=new")
        self.sync("push")
        self.control.assert_called_once_with(self.root, "status")
        stage = self.root / "payload"
        stage.mkdir()
        for folder in (stage, self.root):
            (folder / "README.md").write_bytes(b"same")
        entry = {"path": "README.md", "sha256": hashes({"file": b"same"})["file"]}
        (stage / "update-manifest.json").write_text(json.dumps({"files": [entry]}))
        self.assertIsNone(apply_update(self.root, stage))
        self.assertEqual(self.control.call_count, 1)

    def test_offline_validation_and_server_reject_bad_values_before_stopping(self):
        self.sync("pull")
        with self.assertRaisesRegex(SyncError, "接続先"):
            school.sync(self.folder, ("other", "home"), "push")
        base = hashes(read_files(self.root))
        for name, content in [
            (".env", b"DISCORD_TOKEN="), ("roster.csv", b"broken"),
            ("calendar.json", b'{"days":[{"date":"2026-10-20","is_school_day":"true"}]}'),
            ("config.toml", b"broken"), ("config.toml", (self.root / "config.toml").read_bytes().replace(
                b"data/remind-bot.sqlite3", b"data/new.sqlite3")),
            ("data/remind-bot.sqlite3", b"db"), ("../file", b"escape"), ("deployment/control.py", b"code"),
        ]:
            with self.subTest(name=name), self.assertRaises(SyncError):
                apply_settings(self.root, json.dumps({"base": base, "files": encode({name: content})}).encode())
        (self.folder / ".env").write_bytes(b"DISCORD_TOKEN=")
        with self.assertRaisesRegex(SyncError, "DISCORD_TOKEN"):
            self.sync("push")
        self.assertEqual(self.transport.call_count, 1)
        self.control.assert_not_called()
        self.assertEqual(base, hashes(read_files(self.root)))

    def test_pull_rejects_unexpected_paths_or_corruption_without_replacing_current(self):
        self.sync("pull")
        old = read_files(self.folder)
        packet = json.loads(export_snapshot(self.root))
        packet["files"]["../file"] = "dGVzdA=="
        with self.assertRaises(SyncError):
            school.import_snapshot(self.folder, self.server, json.dumps(packet).encode())
        with self.assertRaises(ValueError):
            school.import_snapshot(self.folder, self.server, b"incomplete")
        self.assertEqual(read_files(self.folder), old)
        (self.folder / "calendar.json").unlink()
        with self.assertRaises(SyncError):
            self.sync("push")

    def test_myid_login_must_match_config_without_contacting_service(self):
        path = self.root / "config.toml"
        path.write_text(path.read_text(encoding="utf-8").replace('source = "file"', 'source = "myid"').replace(
            'url = ""', 'url = "https://myid-app.net/app/mobile_myid/v3/study-plan/get-class-plan-daily-list"'),
            encoding="utf-8")
        (self.root / ".env").write_bytes(b"DISCORD_TOKEN=x\nMYID_LOGIN_FILE=myid-login.local.json\n"
                                         b"MYID_AUTHORIZATION=Basic sample\nMYID_SECURITY_ID=x\n")
        with patch("remind_bot.myid.LOGIN_OPENER.open") as login, self.assertRaisesRegex(SyncError, "ログイン設定"):
            validate(self.root)
        login.assert_not_called()

    def test_upload_uses_one_binary_ssh_connection_after_tests(self):
        self.transport.side_effect = None
        with patch.object(school, "ROOT", self.root), patch("deployment.school.check_tests", return_value=False) as tests:
            with self.assertRaises(SyncError):
                school.publish(self.server)
            self.transport.assert_not_called()
            tests.return_value = True
            (self.root / "dist").mkdir()
            with patch("deployment.school.build", side_effect=lambda path: path.write_bytes(b"\x00\xfe\r\n")):
                school.publish(self.server)
        self.transport.assert_called_once()
        _, command, data = self.transport.call_args.args
        self.assertIn("sha256sum -c", command)
        self.assertIn("apply_update.py", command)
        self.assertEqual(data, b"\x00\xfe\r\n")

    def test_ssh_failure_does_not_print_private_response_or_save_files(self):
        self.transport.side_effect = school_ssh
        failure = subprocess.CompletedProcess([], 1, stdout=self.token.encode())
        with patch("deployment.school.subprocess.run", return_value=failure) as run, self.assertRaises(SyncError):
            self.sync("pull")
        self.assertEqual(run.call_args.args[0][:3], ["ssh", "-T", self.server[0]])
        self.assertIs(run.call_args.kwargs["stdout"], subprocess.PIPE)
        self.assertFalse(self.folder.exists())
        self.assertNotIn(self.token, self.messages.getvalue())
