"""Kernel LED-class backend for ITE 8291 keyboards."""

from __future__ import annotations

import glob
import os
import re
from pathlib import Path
from typing import Protocol

from ..models import (
    ApplyResult,
    BackendCapabilities,
    BackendKind,
    KeyboardState,
    ProbeResult,
    ProbeStatus,
)
from ..validation import clamp_int
from .base import Backend, BackendError, unsupported_profile_fields
from .tcc_dbus import COLOR_RGB

ZONE_NAME = re.compile(r"^rgb:kbd_backlight(?:_(\d+))?$")


class BrightnessControl(Protocol):
    def available(self) -> bool: ...
    def maximum(self) -> int: ...
    def get(self) -> int: ...
    def set(self, value: int) -> None: ...


class UPowerBrightnessControl:
    SERVICE = "org.freedesktop.UPower"
    PATH = "/org/freedesktop/UPower/KbdBacklight"
    INTERFACE = "org.freedesktop.UPower.KbdBacklight"

    def _call(self, method: str, *arguments) -> int:
        from PySide6 import QtDBus

        interface = QtDBus.QDBusInterface(
            self.SERVICE,
            self.PATH,
            self.INTERFACE,
            QtDBus.QDBusConnection.systemBus(),
        )
        interface.setTimeout(3000)
        if not interface.isValid():
            raise BackendError("UPower keyboard-backlight interface is unavailable")
        reply = interface.call(method, *arguments)
        if reply.type() == QtDBus.QDBusMessage.ErrorMessage:
            raise BackendError(reply.errorMessage() or f"UPower {method} failed")
        values = reply.arguments()
        if method == "SetBrightness":
            return 0
        if len(values) != 1 or isinstance(values[0], bool):
            raise BackendError(f"UPower {method} returned an invalid reply")
        return int(values[0])

    def available(self) -> bool:
        try:
            return self.maximum() > 0
        except (BackendError, TypeError, ValueError):
            return False

    def maximum(self) -> int:
        return self._call("GetMaxBrightness")

    def get(self) -> int:
        return self._call("GetBrightness")

    def set(self, value: int) -> None:
        self._call("SetBrightness", int(value))


class FileBrightnessControl:
    """Used when the LED brightness attribute is safely writable."""

    def __init__(self, brightness: Path, maximum: Path):
        self.brightness_path = brightness
        self.maximum_path = maximum

    def available(self) -> bool:
        return self.brightness_path.is_file() and os.access(self.brightness_path, os.W_OK)

    def maximum(self) -> int:
        return int(self.maximum_path.read_text(encoding="ascii").strip())

    def get(self) -> int:
        return int(self.brightness_path.read_text(encoding="ascii").strip())

    def set(self, value: int) -> None:
        self.brightness_path.write_text(str(int(value)), encoding="ascii")


def _zone_number(path: Path) -> int:
    match = ZONE_NAME.match(path.name)
    if not match:
        return 2**31 - 1
    return int(match.group(1) or 0)


class SysfsBackend(Backend):
    kind = BackendKind.SYSFS

    def __init__(
        self,
        *,
        driver_root: str = "/sys/bus/hid/drivers/ite_8291",
        brightness_control: BrightnessControl | None = None,
    ):
        self.driver_root = Path(driver_root)
        self._brightness_control = brightness_control
        self._zones: tuple[Path, ...] = ()
        self._buffer_path: Path | None = None
        self._capabilities: BackendCapabilities | None = None
        self._last_nonzero_brightness = 40

    def _discover(self) -> tuple[Path, ...]:
        candidates: dict[str, Path] = {}
        pattern = str(self.driver_root / "*" / "leds" / "rgb:kbd_backlight*")
        for raw_path in glob.glob(pattern):
            path = Path(raw_path)
            if ZONE_NAME.match(path.name) and (path / "multi_intensity").is_file():
                candidates[str(path.resolve())] = path
        zones = tuple(sorted(candidates.values(), key=_zone_number))
        self._zones = zones
        self._buffer_path = (
            zones[0] / "device" / "controls" / "buffer_input" if zones else None
        )
        return zones

    def _select_brightness_control(self, zones: tuple[Path, ...]) -> BrightnessControl:
        if self._brightness_control is not None:
            return self._brightness_control
        upower = UPowerBrightnessControl()
        if upower.available():
            self._brightness_control = upower
        else:
            self._brightness_control = FileBrightnessControl(
                zones[0] / "brightness", zones[0] / "max_brightness"
            )
        return self._brightness_control

    def probe(self) -> ProbeResult:
        zones = self._discover()
        if not zones:
            return ProbeResult(
                self.kind,
                ProbeStatus.UNAVAILABLE,
                "The ite_8291 kernel driver exposes no RGB keyboard zones",
            )
        try:
            maximum = int((zones[0] / "max_brightness").read_text(encoding="ascii").strip())
        except (OSError, ValueError) as exc:
            return ProbeResult(
                self.kind,
                ProbeStatus.ERROR,
                f"Invalid sysfs brightness data: {exc}",
            )
        brightness = self._select_brightness_control(zones)
        paths = [zone / "multi_intensity" for zone in zones]
        if self._buffer_path is None or not self._buffer_path.is_file():
            return ProbeResult(
                self.kind,
                ProbeStatus.BLOCKED,
                "ite_8291 is bound, but buffered RGB writes are not exposed",
            )
        writable = all(os.access(path, os.W_OK) for path in paths)
        writable = writable and os.access(self._buffer_path, os.W_OK) and brightness.available()
        capabilities = BackendCapabilities(
            brightness=True,
            power=True,
            static_rgb=True,
            per_key_rgb=len(zones) > 1,
            effects=frozenset(),
            max_brightness=maximum,
            zones=len(zones),
        )
        self._capabilities = capabilities
        if not writable:
            return ProbeResult(
                self.kind,
                ProbeStatus.BLOCKED,
                "ite_8291 owns the keyboard, but the secure sysfs write channel is unavailable",
                capabilities,
            )
        return ProbeResult(
            self.kind,
            ProbeStatus.AVAILABLE,
            f"ite_8291 exposes {len(zones)} writable RGB zones",
            capabilities,
        )

    def capabilities(self) -> BackendCapabilities:
        if self._capabilities is None:
            probe = self.probe()
            if not probe.available:
                raise BackendError(probe.reason)
        assert self._capabilities is not None
        return self._capabilities

    def _brightness(self) -> BrightnessControl:
        if not self._zones:
            self._discover()
        if not self._zones:
            raise BackendError("No sysfs keyboard zones are available")
        return self._select_brightness_control(self._zones)

    def _scale_from_hardware(self, value: int) -> int:
        maximum = self._brightness().maximum()
        if maximum <= 0:
            raise BackendError("Invalid kernel maximum brightness")
        return round(value * 50 / maximum)

    def _scale_to_hardware(self, value: int) -> int:
        maximum = self._brightness().maximum()
        if maximum <= 0:
            raise BackendError("Invalid kernel maximum brightness")
        return round(clamp_int(value, 0, 50, 40) * maximum / 50)

    def read_state(self) -> KeyboardState:
        brightness = self._scale_from_hardware(self._brightness().get())
        colors: list[tuple[int, int, int]] = []
        for zone in self._zones or self._discover():
            raw = (zone / "multi_intensity").read_text(encoding="ascii").strip().split()
            if len(raw) != 3:
                raise BackendError(f"Invalid RGB data in {zone}")
            color = tuple(int(component) for component in raw)
            if any(component < 0 or component > 255 for component in color):
                raise BackendError(f"RGB data outside range in {zone}")
            colors.append(color)
        if brightness > 0:
            self._last_nonzero_brightness = brightness
        return KeyboardState(
            brightness=brightness,
            power=brightness > 0,
            mode="static",
            colors=tuple(colors),
        )

    def _write_frame(self, color: tuple[int, int, int]) -> None:
        if not self._zones or self._buffer_path is None:
            raise BackendError("No sysfs keyboard zones are available")
        try:
            self._buffer_path.write_text("1", encoding="ascii")
            for zone in self._zones:
                (zone / "multi_intensity").write_text(
                    f"{color[0]} {color[1]} {color[2]}", encoding="ascii"
                )
        finally:
            self._buffer_path.write_text("0", encoding="ascii")

    def apply_profile(self, profile: dict) -> ApplyResult:
        unsupported = unsupported_profile_fields(profile, self.capabilities())
        if unsupported:
            return ApplyResult(
                False,
                self.kind,
                unsupported=unsupported,
                message=(
                    "The profile is preserved, but its firmware effect is not "
                    "supported by sysfs."
                ),
            )
        brightness = clamp_int(profile.get("brightness"), 0, 50, 40)
        color = COLOR_RGB.get(str(profile.get("static_color") or "white"), COLOR_RGB["white"])
        try:
            self._write_frame(color)
            self._brightness().set(self._scale_to_hardware(brightness))
            state = self.read_state()
        except (BackendError, OSError, ValueError) as exc:
            return ApplyResult(False, self.kind, message=f"sysfs update failed: {exc}")
        if brightness > 0:
            self._last_nonzero_brightness = brightness
        return ApplyResult(
            True,
            self.kind,
            applied=frozenset({"brightness", "power", "static_color"}),
            message="Profile applied through the ite_8291 kernel interface.",
            state=state,
        )

    def set_brightness(self, value: int) -> ApplyResult:
        brightness = clamp_int(value, 0, 50, 40)
        try:
            self._brightness().set(self._scale_to_hardware(brightness))
            state = self.read_state()
        except (BackendError, OSError, ValueError) as exc:
            return ApplyResult(False, self.kind, message=f"sysfs brightness update failed: {exc}")
        if brightness > 0:
            self._last_nonzero_brightness = brightness
        return ApplyResult(
            True,
            self.kind,
            applied=frozenset({"brightness", "power"}),
            message=f"Brightness set to {brightness} through sysfs.",
            state=state,
        )

    def set_power(self, enabled: bool) -> ApplyResult:
        return self.set_brightness(self._last_nonzero_brightness if enabled else 0)
