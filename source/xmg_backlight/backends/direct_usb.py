"""Exclusive direct USB backend using the isolated GPLv2 driver process."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from ..capabilities import (
    DIRECTIONS,
    DYNAMIC_COLORS,
    EFFECT_CAPABILITIES,
    STATIC_COLORS,
    capability_for,
)
from ..driver import HardwareBusyError, hardware_lock
from ..models import (
    ApplyResult,
    BackendCapabilities,
    BackendKind,
    KeyboardState,
    ProbeResult,
    ProbeStatus,
)
from ..validation import clamp_int, sanitize_choice
from .base import BackendError

SUPPORTED_DEVICES = {
    ("048d", "6004", "0003"),
    ("048d", "6006", "0003"),
    ("048d", "600b", "0003"),
    ("048d", "ce00", "0003"),
}
COMMAND_TIMEOUT_SECONDS = 6.0
# Generic HID binds to the controller on every stock system; the isolated driver
# detaches only this owner. Any other kernel owner (e.g. ite_8291) blocks USB.
DETACHABLE_KERNEL_DRIVERS = frozenset({"usbhid"})


class DirectUsbBackend:
    kind = BackendKind.USB

    def __init__(
        self,
        *,
        usb_root: str = "/sys/bus/usb/devices",
        runner=None,
        python_executable: str | None = None,
    ):
        self.usb_root = Path(usb_root)
        self._runner = runner or subprocess.run
        self._python = python_executable or sys.executable
        self._last_nonzero_brightness = 40
        self._capabilities = BackendCapabilities(
            brightness=True,
            power=True,
            static_rgb=True,
            per_key_rgb=False,
            effects=frozenset(EFFECT_CAPABILITIES),
            max_brightness=50,
            zones=1,
        )

    @staticmethod
    def _read_identifier(device: Path, name: str) -> str | None:
        try:
            return (device / name).read_text(encoding="ascii").strip().lower()
        except OSError:
            return None

    def _discover_devices(self) -> tuple[Path, ...]:
        devices = []
        try:
            entries = tuple(self.usb_root.iterdir())
        except OSError:
            return ()
        for device in entries:
            identifiers = (
                self._read_identifier(device, "idVendor"),
                self._read_identifier(device, "idProduct"),
                self._read_identifier(device, "bcdDevice"),
            )
            if identifiers in SUPPORTED_DEVICES:
                devices.append(device)
        return tuple(sorted(devices, key=lambda path: path.name))

    @staticmethod
    def _blocking_kernel_owners(device: Path) -> tuple[str, ...]:
        try:
            configuration = (
                (device / "bConfigurationValue").read_text(encoding="ascii").strip() or "1"
            )
        except OSError:
            configuration = "1"
        owners = []
        for interface in (0, 1):
            driver = device.parent / f"{device.name}:{configuration}.{interface}" / "driver"
            if not driver.exists():
                continue
            name = driver.resolve().name
            if name not in DETACHABLE_KERNEL_DRIVERS:
                owners.append(f"{interface} ({name})")
        return tuple(owners)

    def probe(self) -> ProbeResult:
        devices = self._discover_devices()
        if not devices:
            return ProbeResult(
                self.kind,
                ProbeStatus.UNAVAILABLE,
                "No supported ITE 8291 USB controller was found",
            )
        owners = self._blocking_kernel_owners(devices[0])
        if owners:
            interfaces = ", ".join(owners)
            return ProbeResult(
                self.kind,
                ProbeStatus.BLOCKED,
                f"Kernel driver owns USB interface(s) {interfaces}; direct USB will not detach it",
            )
        return ProbeResult(
            self.kind,
            ProbeStatus.AVAILABLE,
            "Supported ITE 8291 controller is free for exclusive USB access",
            self._capabilities,
        )

    def capabilities(self) -> BackendCapabilities:
        return self._capabilities

    def _run_unlocked(self, arguments: list[str]):
        command = [self._python, "-m", "ite8291r3_ctl", *arguments]
        try:
            process = self._runner(
                command,
                text=True,
                capture_output=True,
                timeout=COMMAND_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired as exc:
            raise BackendError(
                f"Direct USB command timed out after {COMMAND_TIMEOUT_SECONDS:.1f}s"
            ) from exc
        except OSError as exc:
            raise BackendError(f"Cannot start the isolated direct USB driver: {exc}") from exc
        stdout = (process.stdout or "").strip()
        stderr = (process.stderr or "").strip()
        if process.returncode != 0:
            detail = stderr or stdout or f"exit code {process.returncode}"
            raise BackendError(f"Direct USB driver failed: {detail}")
        return stdout

    def _operate(self, commands: list[list[str]]) -> list[str]:
        try:
            with hardware_lock():
                probe = self.probe()
                if not probe.available:
                    raise BackendError(probe.reason)
                return [self._run_unlocked(command) for command in commands]
        except HardwareBusyError as exc:
            raise BackendError(str(exc)) from exc

    @staticmethod
    def _parse_state(output: str) -> KeyboardState:
        brightness = None
        power = None
        for raw_line in output.splitlines():
            line = raw_line.strip().lower()
            if line in {"on", "off"}:
                power = line == "on"
            else:
                try:
                    brightness = int(line)
                except ValueError:
                    continue
        if brightness is None or power is None or not 0 <= brightness <= 50:
            raise BackendError("Direct USB driver returned an invalid keyboard state")
        return KeyboardState(brightness=brightness, power=power)

    def read_state(self) -> KeyboardState:
        output = self._operate([["query", "--brightness", "--state"]])[0]
        state = self._parse_state(output)
        if state.power and state.brightness:
            self._last_nonzero_brightness = state.brightness
        return state

    @staticmethod
    def _effect_command(profile: dict) -> list[str]:
        mode = str(profile.get("mode") or "static")
        capability = capability_for(mode)
        command = ["effect", "-b", str(clamp_int(profile.get("brightness"), 0, 50, 40))]
        if capability.speed:
            speed = clamp_int(profile.get("speed"), 0, 10, 5)
            if speed != 5:
                command.extend(["-s", str(speed)])
        if capability.color:
            color = str(profile.get("color") or "none")
            if color != "none":
                color = sanitize_choice(color, DYNAMIC_COLORS, "none")
            if color != "none":
                command.extend(["-c", color])
        if capability.reactive and bool(profile.get("reactive")):
            command.append("-r")
        elif capability.direction:
            direction = sanitize_choice(profile.get("direction"), DIRECTIONS, "none")
            if direction != "none":
                command.extend(["-d", direction])
        command.append(mode)
        return command

    def apply_profile(self, profile: dict) -> ApplyResult:
        brightness = clamp_int(profile.get("brightness"), 0, 50, 40)
        mode = str(profile.get("mode") or "static")
        commands = [["off"]]
        if brightness > 0:
            if mode == "static":
                name = sanitize_choice(profile.get("static_color"), STATIC_COLORS, "white")
                commands.append(["monocolor", "-b", str(brightness), "--name", name])
            elif mode in EFFECT_CAPABILITIES:
                commands.append(self._effect_command(profile))
            else:
                return ApplyResult(
                    False,
                    self.kind,
                    message=f"Unsupported firmware effect: {mode}",
                )
            commands.append(["brightness", str(brightness)])
        try:
            outputs = self._operate(
                [*commands, ["query", "--brightness", "--state"]]
            )
            state = self._parse_state(outputs[-1])
        except BackendError as exc:
            return ApplyResult(False, self.kind, message=str(exc))
        state_matches = (
            not state.power
            if brightness == 0
            else state.power and state.brightness == brightness
        )
        if not state_matches:
            return ApplyResult(
                False,
                self.kind,
                message=(
                    "Direct USB state verification mismatch: "
                    f"wanted brightness={brightness}, got "
                    f"power={'on' if state.power else 'off'}, "
                    f"brightness={state.brightness}"
                ),
                state=state,
            )
        if brightness > 0:
            self._last_nonzero_brightness = brightness
        applied = {"brightness", "power", "mode"}
        applied.add("static_color" if mode == "static" else f"effect:{mode}")
        return ApplyResult(
            True,
            self.kind,
            applied=frozenset(applied),
            message="Profile applied and verified through exclusive direct USB access.",
            state=KeyboardState(
                brightness=state.brightness,
                power=state.power,
                mode=mode,
            ),
        )

    def set_brightness(self, value: int) -> ApplyResult:
        brightness = clamp_int(value, 0, 50, 40)
        command = ["off"] if brightness == 0 else ["brightness", str(brightness)]
        try:
            self._operate([command])
        except BackendError as exc:
            return ApplyResult(False, self.kind, message=str(exc))
        if brightness > 0:
            self._last_nonzero_brightness = brightness
        return ApplyResult(
            True,
            self.kind,
            applied=frozenset({"brightness", "power"}),
            message=f"Brightness set to {brightness} through direct USB.",
            state=KeyboardState(brightness=brightness, power=brightness > 0),
        )

    def set_power(self, enabled: bool) -> ApplyResult:
        if not enabled:
            return self.set_brightness(0)
        profile = {
            "mode": "static",
            "brightness": self._last_nonzero_brightness,
            "static_color": "white",
        }
        return self.apply_profile(profile)

    def close(self) -> None:
        return None
