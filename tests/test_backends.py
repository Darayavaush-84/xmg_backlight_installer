import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import bootstrap  # noqa: F401

from xmg_backlight.backend_manager import BackendManager
from xmg_backlight.backends.direct_usb import DirectUsbBackend
from xmg_backlight.backends.sysfs import SysfsBackend
from xmg_backlight.backends.tcc_dbus import TccDbusBackend
from xmg_backlight.models import (
    ApplyResult,
    BackendCapabilities,
    BackendKind,
    KeyboardState,
    ProbeResult,
    ProbeStatus,
)


class FakeBackend:
    def __init__(self, kind, status):
        self.kind = kind
        self.probe_result = ProbeResult(kind, status, f"{kind.value}: {status.value}")
        self.closed = False

    def probe(self):
        return self.probe_result

    def capabilities(self):
        return self.probe_result.capabilities

    def read_state(self):
        return KeyboardState(40, True)

    def apply_profile(self, _profile):
        return ApplyResult(True, self.kind)

    def set_brightness(self, _value):
        return ApplyResult(True, self.kind)

    def set_power(self, _enabled):
        return ApplyResult(True, self.kind)

    def close(self):
        self.closed = True


class BackendManagerTests(unittest.TestCase):
    def test_priority_is_tcc_then_sysfs_then_usb(self):
        backends = [
            FakeBackend(BackendKind.TCC, ProbeStatus.UNAVAILABLE),
            FakeBackend(BackendKind.SYSFS, ProbeStatus.AVAILABLE),
            FakeBackend(BackendKind.USB, ProbeStatus.AVAILABLE),
        ]
        status = BackendManager(backends).redetect()
        self.assertEqual(status.kind, BackendKind.SYSFS)
        self.assertEqual(
            [probe.kind for probe in status.probes],
            [BackendKind.TCC, BackendKind.SYSFS],
        )

    def test_blocked_kernel_backend_never_falls_through_to_usb(self):
        backends = [
            FakeBackend(BackendKind.TCC, ProbeStatus.UNAVAILABLE),
            FakeBackend(BackendKind.SYSFS, ProbeStatus.BLOCKED),
            FakeBackend(BackendKind.USB, ProbeStatus.AVAILABLE),
        ]
        status = BackendManager(backends).redetect()
        self.assertEqual(status.kind, BackendKind.BLOCKED)
        self.assertEqual(len(status.probes), 2)


class FakeTccTransport:
    def __init__(self, zones=3):
        self.capabilities = {
            "modes": [0],
            "zones": zones,
            "maxBrightness": 50,
            "maxRed": 255,
            "maxGreen": 255,
            "maxBlue": 255,
        }
        self.states = [
            {"mode": 0, "brightness": 20, "red": 1, "green": 2, "blue": 3}
            for _ in range(zones)
        ]
        self.set_calls = []

    def call(self, method, *arguments):
        if method == "GetKeyboardBacklightCapabilitiesJSON":
            return json.dumps(self.capabilities)
        if method == "GetKeyboardBacklightStatesJSON":
            return json.dumps(self.states)
        if method == "SetKeyboardBacklightStatesJSON":
            self.states = json.loads(arguments[0])
            self.set_calls.append(self.states)
            return True
        raise AssertionError(method)


class TccBackendTests(unittest.TestCase):
    def test_static_profile_is_written_to_every_zone(self):
        transport = FakeTccTransport()
        backend = TccDbusBackend(transport)
        self.assertTrue(backend.probe().available)
        result = backend.apply_profile(
            {"mode": "static", "brightness": 40, "static_color": "purple"}
        )
        self.assertTrue(result.success)
        self.assertEqual(len(transport.set_calls[-1]), 3)
        self.assertTrue(all(row["red"] == 255 and row["blue"] == 255 for row in transport.states))

    def test_effect_is_preserved_and_no_partial_write_occurs(self):
        transport = FakeTccTransport()
        backend = TccDbusBackend(transport)
        backend.probe()
        result = backend.apply_profile({"mode": "rainbow", "brightness": 40})
        self.assertFalse(result.success)
        self.assertIn("effect:rainbow", result.unsupported)
        self.assertFalse(transport.set_calls)


class FakeBrightness:
    def __init__(self):
        self.value = 25

    def available(self):
        return True

    def maximum(self):
        return 50

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class SysfsBackendTests(unittest.TestCase):
    def _tree(self, root: Path, zones=3):
        device = root / "0003:048D:6004.0001"
        controls = device / "controls"
        controls.mkdir(parents=True)
        (controls / "buffer_input").write_text("0", encoding="ascii")
        leds = device / "leds"
        for index in (0, 2, 1)[:zones]:
            name = "rgb:kbd_backlight" if index == 0 else f"rgb:kbd_backlight_{index}"
            zone = leds / name
            zone.mkdir(parents=True)
            (zone / "multi_intensity").write_text("1 2 3", encoding="ascii")
            (zone / "brightness").write_text("25", encoding="ascii")
            (zone / "max_brightness").write_text("50", encoding="ascii")
            (zone / "device").symlink_to(device, target_is_directory=True)
        return controls / "buffer_input"

    def test_zones_are_numeric_and_buffer_is_restored(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            buffer_path = self._tree(root)
            backend = SysfsBackend(driver_root=str(root), brightness_control=FakeBrightness())
            self.assertTrue(backend.probe().available)
            self.assertEqual([path.name for path in backend._zones], [
                "rgb:kbd_backlight", "rgb:kbd_backlight_1", "rgb:kbd_backlight_2"
            ])
            result = backend.apply_profile(
                {"mode": "static", "brightness": 35, "static_color": "red"}
            )
            self.assertTrue(result.success)
            self.assertEqual(buffer_path.read_text(encoding="ascii"), "0")

    def test_buffer_is_restored_after_intermediate_write_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            buffer_path = self._tree(root, zones=2)
            backend = SysfsBackend(driver_root=str(root), brightness_control=FakeBrightness())
            backend.probe()
            with mock.patch.object(Path, "write_text", autospec=True) as writer:
                def write(path, value, **kwargs):
                    if path.name == "multi_intensity":
                        raise OSError("simulated")
                    return len(value)
                writer.side_effect = write
                result = backend.apply_profile(
                    {"mode": "static", "brightness": 30, "static_color": "blue"}
                )
            self.assertFalse(result.success)
            calls = [(call.args[0], call.args[1]) for call in writer.call_args_list]
            self.assertTrue(
                any(
                    path.resolve() == buffer_path.resolve() and value == "0"
                    for path, value in calls
                )
            )


class DirectUsbTests(unittest.TestCase):
    @staticmethod
    def _device_tree(root: Path):
        device = root / "1-2"
        device.mkdir()
        (device / "idVendor").write_text("048d", encoding="ascii")
        (device / "idProduct").write_text("6004", encoding="ascii")
        (device / "bcdDevice").write_text("0003", encoding="ascii")
        return device

    @staticmethod
    def _runner_with_state(brightness, power):
        def run(command, **_kwargs):
            output = ""
            if "query" in command:
                output = f"{brightness}\n{'on' if power else 'off'}\n"
            return SimpleNamespace(returncode=0, stdout=output, stderr="")

        return mock.Mock(side_effect=run)

    @staticmethod
    def _bind_interface(root: Path, interface: int, driver_name: str):
        driver = root / "drivers" / driver_name
        driver.mkdir(parents=True, exist_ok=True)
        interface_path = root / f"1-2:1.{interface}"
        interface_path.mkdir()
        (interface_path / "driver").symlink_to(driver)

    def test_kernel_owner_blocks_usb_without_detach(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._device_tree(root)
            self._bind_interface(root, 1, "ite_8291")
            runner = mock.Mock()
            backend = DirectUsbBackend(usb_root=str(root), runner=runner)
            probe = backend.probe()
            self.assertEqual(probe.status, ProbeStatus.BLOCKED)
            self.assertIn("1 (ite_8291)", probe.reason)
            runner.assert_not_called()

    def test_generic_usbhid_owner_does_not_block_usb(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._device_tree(root)
            self._bind_interface(root, 1, "usbhid")
            backend = DirectUsbBackend(usb_root=str(root), runner=mock.Mock())
            self.assertEqual(backend.probe().status, ProbeStatus.AVAILABLE)

    def test_non_generic_owner_blocks_even_next_to_usbhid(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._device_tree(root)
            self._bind_interface(root, 0, "ite_8291")
            self._bind_interface(root, 1, "usbhid")
            backend = DirectUsbBackend(usb_root=str(root), runner=mock.Mock())
            probe = backend.probe()
            self.assertEqual(probe.status, ProbeStatus.BLOCKED)
            self.assertIn("0 (ite_8291)", probe.reason)
            self.assertNotIn("usbhid", probe.reason)

    def test_static_profile_uses_only_the_isolated_driver_process(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch(
            "xmg_backlight.backends.direct_usb.hardware_lock"
        ) as lock:
            root = Path(tmp)
            self._device_tree(root)
            lock.return_value.__enter__.return_value = None
            runner = self._runner_with_state(30, True)
            backend = DirectUsbBackend(
                usb_root=str(root),
                runner=runner,
                python_executable="/managed/python",
            )
            result = backend.apply_profile(
                {"mode": "static", "brightness": 30, "static_color": "blue"}
            )
            self.assertTrue(result.success)
            commands = [call.args[0] for call in runner.call_args_list]
            self.assertEqual(
                commands,
                [
                    ["/managed/python", "-m", "ite8291r3_ctl", "off"],
                    [
                        "/managed/python",
                        "-m",
                        "ite8291r3_ctl",
                        "monocolor",
                        "-b",
                        "30",
                        "--name",
                        "blue",
                    ],
                    [
                        "/managed/python",
                        "-m",
                        "ite8291r3_ctl",
                        "brightness",
                        "30",
                    ],
                    [
                        "/managed/python",
                        "-m",
                        "ite8291r3_ctl",
                        "query",
                        "--brightness",
                        "--state",
                    ],
                ],
            )

    def test_all_nine_firmware_effects_keep_the_previous_command_semantics(self):
        profile = {
            "brightness": 33,
            "speed": 8,
            "color": "teal",
            "direction": "left",
            "reactive": True,
        }
        expected = {
            "breathing": ["effect", "-b", "33", "-s", "8", "-c", "teal", "breathing"],
            "wave": ["effect", "-b", "33", "-s", "8", "-d", "left", "wave"],
            "random": ["effect", "-b", "33", "-s", "8", "-c", "teal", "-r", "random"],
            "rainbow": ["effect", "-b", "33", "rainbow"],
            "ripple": ["effect", "-b", "33", "-s", "8", "-c", "teal", "-r", "ripple"],
            "marquee": ["effect", "-b", "33", "-s", "8", "marquee"],
            "raindrop": ["effect", "-b", "33", "-s", "8", "-c", "teal", "raindrop"],
            "aurora": ["effect", "-b", "33", "-s", "8", "-c", "teal", "-r", "aurora"],
            "fireworks": ["effect", "-b", "33", "-s", "8", "-c", "teal", "-r", "fireworks"],
        }
        for mode, command in expected.items():
            with self.subTest(mode=mode):
                self.assertEqual(
                    DirectUsbBackend._effect_command({**profile, "mode": mode}),
                    command,
                )

    def test_default_effect_speed_is_left_to_the_driver_default(self):
        command = DirectUsbBackend._effect_command(
            {"mode": "breathing", "brightness": 40, "speed": 5, "color": "red"}
        )
        self.assertNotIn("-s", command)

    def test_invalid_effect_options_are_not_forwarded_to_the_driver(self):
        command = DirectUsbBackend._effect_command(
            {
                "mode": "wave",
                "brightness": 40,
                "speed": 7,
                "color": "invalid-color",
                "direction": "invalid-direction",
            }
        )
        self.assertNotIn("-c", command)
        self.assertNotIn("-d", command)

    def test_zero_brightness_only_turns_the_keyboard_off(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch(
            "xmg_backlight.backends.direct_usb.hardware_lock"
        ) as lock:
            root = Path(tmp)
            self._device_tree(root)
            lock.return_value.__enter__.return_value = None
            runner = self._runner_with_state(0, False)
            backend = DirectUsbBackend(
                usb_root=str(root),
                runner=runner,
                python_executable="/managed/python",
            )
            result = backend.apply_profile(
                {"mode": "fireworks", "brightness": 0, "color": "red"}
            )
            self.assertTrue(result.success)
            self.assertEqual(
                [call.args[0] for call in runner.call_args_list],
                [
                    ["/managed/python", "-m", "ite8291r3_ctl", "off"],
                    [
                        "/managed/python",
                        "-m",
                        "ite8291r3_ctl",
                        "query",
                        "--brightness",
                        "--state",
                    ],
                ],
            )

    def test_profile_apply_fails_when_usb_state_verification_mismatches(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch(
            "xmg_backlight.backends.direct_usb.hardware_lock"
        ) as lock:
            root = Path(tmp)
            self._device_tree(root)
            lock.return_value.__enter__.return_value = None
            backend = DirectUsbBackend(
                usb_root=str(root),
                runner=self._runner_with_state(12, True),
            )
            result = backend.apply_profile(
                {"mode": "static", "brightness": 30, "static_color": "blue"}
            )
            self.assertFalse(result.success)
            self.assertIn("verification mismatch", result.message)
