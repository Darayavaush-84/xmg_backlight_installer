import tempfile
import unittest
from pathlib import Path
from unittest import mock

import bootstrap  # noqa: F401

from xmg_backlight import services


class ServiceTests(unittest.TestCase):
    def test_managed_disabled_autostart_can_be_reenabled(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            services,
            "AUTOSTART_ENTRY",
            str(Path(tmp) / "keyboard-backlight-restore.desktop"),
        ):
            target = Path(services.AUTOSTART_ENTRY)
            target.write_text(
                services.autostart_entry_contents(enabled=False),
                encoding="utf-8",
            )
            self.assertFalse(services.is_autostart_enabled())

            services.create_autostart_entry()

            self.assertTrue(services.is_autostart_enabled())
            self.assertEqual(
                target.read_text(encoding="utf-8"),
                services.autostart_entry_contents(enabled=True),
            )

    def test_managed_disabled_autostart_can_be_removed(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            services,
            "AUTOSTART_ENTRY",
            str(Path(tmp) / "keyboard-backlight-restore.desktop"),
        ):
            target = Path(services.AUTOSTART_ENTRY)
            target.write_text(
                services.autostart_entry_contents(enabled=False),
                encoding="utf-8",
            )

            self.assertTrue(services.remove_autostart_entry())
            self.assertFalse(target.exists())

    def test_unowned_autostart_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            services,
            "AUTOSTART_ENTRY",
            str(Path(tmp) / "keyboard-backlight-restore.desktop"),
        ):
            target = Path(services.AUTOSTART_ENTRY)
            target.write_text(
                "[Desktop Entry]\nExec=/another/program\n",
                encoding="utf-8",
            )

            with self.assertRaisesRegex(OSError, "unowned"):
                services.create_autostart_entry()
            self.assertEqual(
                target.read_text(encoding="utf-8"),
                "[Desktop Entry]\nExec=/another/program\n",
            )

    def test_unit_runs_the_single_backend_coordinator(self):
        unit = services.backlight_service_contents()
        self.assertIn("xmg_backlight.service", unit)
        self.assertIn("WantedBy=default.target", unit)
        self.assertNotIn("automation_daemon", unit)
        self.assertNotIn("sleep.target", unit)

    def test_reconcile_enables_and_starts_the_coordinator(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            services, "BACKLIGHT_SERVICE_PATH", str(Path(tmp) / "xmg-backlight.service")
        ), mock.patch.object(
            services, "RESUME_SERVICE_PATH", str(Path(tmp) / "old-resume.service")
        ), mock.patch.object(
            services, "POWER_MONITOR_SERVICE_PATH", str(Path(tmp) / "old-power.service")
        ), mock.patch.object(services, "systemctl_user") as systemctl:
            systemctl.return_value = (0, "", "")
            ok, _ = services.reconcile_backlight_service()
            self.assertTrue(ok)
            self.assertTrue(Path(services.BACKLIGHT_SERVICE_PATH).is_file())
            self.assertIn(
                mock.call(["enable", "--now", services.BACKLIGHT_SERVICE_NAME]),
                systemctl.call_args_list,
            )

    def test_unowned_service_file_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            services, "BACKLIGHT_SERVICE_PATH", str(Path(tmp) / "xmg-backlight.service")
        ), mock.patch.object(
            services, "RESUME_SERVICE_PATH", str(Path(tmp) / "old-resume.service")
        ), mock.patch.object(
            services, "POWER_MONITOR_SERVICE_PATH", str(Path(tmp) / "old-power.service")
        ), mock.patch.object(services, "systemctl_user") as systemctl:
            target = Path(services.BACKLIGHT_SERVICE_PATH)
            target.write_text("[Service]\nExecStart=/another/program\n", encoding="utf-8")
            ok, detail = services.reconcile_backlight_service()
            self.assertFalse(ok)
            self.assertIn("unowned", detail)
            self.assertIn("/another/program", target.read_text(encoding="utf-8"))
            systemctl.assert_not_called()

    def test_operational_status_error_is_not_reported_as_disabled(self):
        with mock.patch.object(
            services,
            "systemctl_user",
            return_value=(1, "", "Failed to connect to bus"),
        ):
            enabled, detail = services.backlight_service_status()
        self.assertFalse(enabled)
        self.assertEqual(detail, "Failed to connect to bus")
