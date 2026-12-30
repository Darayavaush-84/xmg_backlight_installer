import json
import subprocess
import sys
import tempfile
import unittest
import venv
import zipfile
from pathlib import Path

import bootstrap  # noqa: F401


class BundledDriverTests(unittest.TestCase):
    def test_wheel_contains_only_driver_package(self):
        manifest = json.loads(Path("vendor/manifest.json").read_text())
        driver_name = next(
            row["filename"]
            for row in manifest["artifacts"]
            if row["filename"].startswith("ite8291r3_ctl-")
        )
        with zipfile.ZipFile(Path("vendor") / driver_name) as archive:
            names = archive.namelist()
        self.assertTrue(any(name.startswith("ite8291r3_ctl/") for name in names))
        self.assertFalse(any(name.startswith("xmg_backlight/") for name in names))
        self.assertFalse(any("__pycache__" in name or name.endswith(".pyc") for name in names))

    def test_bundled_driver_detaches_only_generic_usbhid(self):
        manifest = json.loads(Path("vendor/manifest.json").read_text())
        driver_name = next(
            row["filename"]
            for row in manifest["artifacts"]
            if row["filename"].startswith("ite8291r3_ctl-")
        )
        with zipfile.ZipFile(Path("vendor") / driver_name) as archive:
            source = archive.read("ite8291r3_ctl/ite8291r3.py").decode("utf-8")
        self.assertEqual(source.count(".detach_kernel_driver("), 1)
        self.assertIn('DETACHABLE_KERNEL_DRIVERS = frozenset({"usbhid"})', source)
        self.assertIn("KernelDriverActiveError", source)
        self.assertEqual(
            source, Path("driver/src/ite8291r3_ctl/ite8291r3.py").read_text("utf-8")
        )

    def _run_get_with_owners(self, drivers):
        """Open a fake device whose interfaces are bound to the given drivers."""
        script = r'''
import json, os, sys, tempfile, types
drivers = {int(k): v for k, v in json.loads(sys.argv[1]).items()}
usb = types.ModuleType("usb")
usb.core = types.ModuleType("usb.core")
usb.util = types.ModuleType("usb.util")
sys.modules["usb"] = usb
sys.modules["usb.core"] = usb.core
sys.modules["usb.util"] = usb.util
root = tempfile.mkdtemp()
os.makedirs(os.path.join(root, "1-2"))
for interface, name in drivers.items():
    os.makedirs(os.path.join(root, "drivers", name), exist_ok=True)
    os.makedirs(os.path.join(root, f"1-2:1.{interface}"))
    os.symlink(os.path.join(root, "drivers", name), os.path.join(root, f"1-2:1.{interface}", "driver"))
detached = []
class Device:
    idVendor, idProduct, bcdDevice, bus, port_numbers = 0x048D, 0x6004, 0x0003, 1, (2,)
    def is_kernel_driver_active(self, interface):
        return interface in drivers and interface not in detached
    def detach_kernel_driver(self, interface):
        detached.append(interface)
    def get_active_configuration(self):
        raise SystemExit("opened:" + json.dumps(detached))
usb.core.find = lambda **_kwargs: Device()
from ite8291r3_ctl import ite8291r3
ite8291r3.SYSFS_USB_DEVICES = root
try:
    ite8291r3.get()
except ite8291r3.KernelDriverActiveError as exc:
    print("blocked:" + json.dumps(detached) + ":" + str(exc))
'''
        environment = dict(__import__("os").environ)
        environment["PYTHONPATH"] = "driver/src"
        process = subprocess.run(
            [sys.executable, "-c", script, json.dumps(drivers)],
            env=environment,
            capture_output=True,
            text=True,
        )
        return (process.stdout + process.stderr).strip()

    def test_driver_detaches_generic_usbhid_owner(self):
        self.assertEqual(self._run_get_with_owners({"1": "usbhid"}), "opened:[1]")

    def test_driver_refuses_non_generic_owner_without_detaching(self):
        output = self._run_get_with_owners({"0": "ite_8291", "1": "usbhid"})
        self.assertTrue(output.startswith("blocked:[]:"), output)
        self.assertIn("0 (ite_8291)", output)

    def test_source_declares_600b_revision_0003(self):
        script = r'''
import sys, types
usb = types.ModuleType("usb")
usb.core = types.ModuleType("usb.core")
usb.util = types.ModuleType("usb.util")
sys.modules["usb"] = usb
sys.modules["usb.core"] = usb.core
sys.modules["usb.util"] = usb.util
from ite8291r3_ctl.ite8291r3 import SUPPORTED_DEVICES, is_supported_revision
assert SUPPORTED_DEVICES[(0x048D, 0x600B)] == frozenset({0x0003})
assert is_supported_revision(0x048D, 0x600B, 0x0003)
assert not is_supported_revision(0x048D, 0x600B, 0x0004)
assert not is_supported_revision(0x048D, 0xFFFF, 0x0003)
'''
        environment = dict(__import__("os").environ)
        environment["PYTHONPATH"] = "driver/src"
        subprocess.run([sys.executable, "-c", script], env=environment, check=True)

    def test_driver_cli_rejects_invalid_rgb_before_hardware_access(self):
        script = r'''
import runpy, sys, types
usb = types.ModuleType("usb")
usb.core = types.ModuleType("usb.core")
usb.util = types.ModuleType("usb.util")
sys.modules["usb"] = usb
sys.modules["usb.core"] = usb.core
sys.modules["usb.util"] = usb.util
sys.argv = ["ite8291r3-ctl", "monocolor", "--rgb", "256,-1,20"]
runpy.run_module("ite8291r3_ctl", run_name="__main__")
'''
        environment = dict(__import__("os").environ)
        environment["PYTHONPATH"] = "driver/src"
        process = subprocess.run(
            [sys.executable, "-c", script],
            env=environment,
            capture_output=True,
            text=True,
        )
        self.assertEqual(process.returncode, 2)
        self.assertIn("between 0 and 255", process.stderr)

    def test_headless_core_does_not_import_qt(self):
        script = r'''
import sys
import xmg_backlight.storage
import xmg_backlight.automation_core
import xmg_backlight.backend_manager
assert not any(name.startswith("PySide6") for name in sys.modules)
'''
        environment = dict(__import__("os").environ)
        environment["PYTHONPATH"] = "source"
        subprocess.run([sys.executable, "-c", script], env=environment, check=True)

    def test_bundled_wheels_install_offline_in_clean_venv(self):
        manifest = json.loads(Path("vendor/manifest.json").read_text())
        wheels = [str(Path("vendor") / row["filename"]) for row in manifest["artifacts"]]
        with tempfile.TemporaryDirectory() as tmp:
            venv.EnvBuilder(with_pip=True).create(tmp)
            python = Path(tmp) / "bin" / "python"
            subprocess.run(
                [python, "-m", "pip", "install", "--no-index", "--no-deps", *wheels],
                check=True,
                capture_output=True,
                text=True,
            )
            output = subprocess.run(
                [python, "-m", "ite8291r3_ctl", "--version"],
                check=True,
                capture_output=True,
                text=True,
            ).stdout
            self.assertIn("0.4.post2", output)
            subprocess.run(
                [
                    python,
                    "-c",
                    (
                        "from ite8291r3_ctl.ite8291r3 import is_supported_revision; "
                        "assert is_supported_revision(0x048D, 0x600B, 0x0003); "
                        "assert not is_supported_revision(0x048D, 0x600B, 0x0004)"
                    ),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
