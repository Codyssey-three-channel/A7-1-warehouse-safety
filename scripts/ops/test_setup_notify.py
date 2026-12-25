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
            path, values = Path(tmp) / ".env.notify", {"SMTP_PASSWORD": "a=b#c", "SMTP_USER": "resend"}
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
                mock.patch("builtins.input", side_effect=["", "safety@demo.test", "me@demo.test"]), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.assertEqual(s.main([]), 0)
        self.assertEqual(send.call_args.args[0], {
            "SLACK_WEBHOOK_URL": "https://discord.com/api/webhooks/1/hook-secret/slack", "SMTP_HOST": "smtp.resend.com", "SMTP_PORT": "465",
            "SMTP_USER": "resend", "SMTP_PASSWORD": "key-secret", "SMTP_FROM": "safety@demo.test", "SMTP_TEST_TO": "me@demo.test"})
        self.assertNotIn("secret", out.getvalue())


if __name__ == "__main__":
    unittest.main()
