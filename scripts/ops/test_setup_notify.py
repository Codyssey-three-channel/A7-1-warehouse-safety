from __future__ import annotations

import contextlib
import io
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import setup_notify as s


class SetupNotifyTest(unittest.TestCase):
    def test_only_slack_and_discord_addresses(self) -> None:
        slack, discord = "https://hooks.slack.com/services/T0/B0/x", "https://discord.com/api/webhooks/1/x"
        self.assertEqual(s.webhook_url(f" {slack}\n"), slack)
        self.assertEqual(s.webhook_url(discord), discord + "/slack")
        self.assertEqual(s.webhook_url(discord + "/slack"), discord + "/slack")
        for bad in ("http://hooks.slack.com/services/a", "https://hooks.slack.com.evil.test/services/a", "https://example.com/api/webhooks/1", ""):
            with self.assertRaises(ValueError):
                s.webhook_url(bad)

    def test_values_are_kept_private_and_read_back(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path, values = Path(tmp) / ".env.notify", {"SMTP_PASSWORD": "a=b#c", "SMTP_USER": "safety"}
            s.write_values(path, values)
            self.assertEqual(s.read_values(path), values)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            with self.assertRaises(ValueError):
                s.write_values(path, {"SMTP_FROM": "a@b.c\nDATABASE_URL=x"})
            self.assertEqual(s.read_values(path), values)

    def test_asks_saves_and_sends_without_printing_secrets(self) -> None:
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(s, "FILE", Path(tmp) / ".env.notify"), mock.patch.object(s, "send_test", return_value=0) as send, \
                mock.patch.object(s.getpass, "getpass", side_effect=["https://discord.com/api/webhooks/1/hook-secret", "key-secret"]), \
                mock.patch("builtins.input", side_effect=["mail.corp.test", "", "", "", "safety", "safety@demo.test", "me@demo.test"]), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.assertEqual(s.main([]), 0)
        self.assertEqual(send.call_args.args[0], {
            "SLACK_WEBHOOK_URL": "https://discord.com/api/webhooks/1/hook-secret/slack", "SMTP_HOST": "mail.corp.test", "SMTP_PORT": "587", "SMTP_SECURITY": "auto", "SMTP_CA_FILE": "",
            "SMTP_USER": "safety", "SMTP_PASSWORD": "key-secret", "SMTP_FROM": "safety@demo.test", "SMTP_TEST_TO": "me@demo.test"})
        self.assertNotIn("secret", out.getvalue())

    def test_relay_without_encryption_does_not_ask_for_a_password(self) -> None:
        with mock.patch("builtins.input", side_effect=["mail.corp.test", "25", "none", "safety@demo.test", "me@demo.test"]), mock.patch.object(s.getpass, "getpass", side_effect=AssertionError):
            got = s.ask_mail({})
        self.assertEqual((got["SMTP_PORT"], got["SMTP_SECURITY"], got["SMTP_USER"], got["SMTP_PASSWORD"]), ("25", "none", "", ""))

    def test_gmail_asks_only_for_address_and_app_password(self) -> None:
        with mock.patch("builtins.input", side_effect=["gmail", "me@demo.test"]), mock.patch.object(s.getpass, "getpass", return_value="abcd efgh ijkl mnop"):
            got = s.ask_mail({})
        self.assertEqual((got["SMTP_HOST"], got["SMTP_PORT"], got["SMTP_PASSWORD"]), ("smtp.gmail.com", "587", "abcdefghijklmnop"))
        self.assertEqual({got["SMTP_USER"], got["SMTP_FROM"], got["SMTP_TEST_TO"]}, {"me@demo.test"})
        with mock.patch("builtins.input", side_effect=["gmail", "me@demo.test"]), mock.patch.object(s.getpass, "getpass", return_value="my-login-pw"), self.assertRaises(ValueError):
            s.ask_mail({})  # 로그인 비밀번호를 넣었을 때

    def test_uses_certifi_only_when_the_computer_has_no_certificates(self) -> None:
        with tempfile.TemporaryDirectory() as empty, mock.patch.dict(s.os.environ), mock.patch.dict(sys.modules, certifi=mock.Mock(where=lambda: "/ca.pem")):
            s.os.environ.pop("SSL_CERT_FILE", None)
            for cafile, capath, want in (("/etc/ca.pem", None, {}), (None, None, {"SSL_CERT_FILE": "/ca.pem"}), (None, empty, {"SSL_CERT_FILE": "/ca.pem"})):
                with mock.patch.object(s.ssl, "get_default_verify_paths", return_value=mock.Mock(cafile=cafile, capath=capath)):
                    self.assertEqual(s.ca_env(), want)


if __name__ == "__main__":
    unittest.main()
