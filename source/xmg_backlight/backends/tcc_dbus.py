"""TUXEDO Control Center keyboard-backlight backend."""

from __future__ import annotations

import json
import time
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

TCC_SERVICE = "com.tuxedocomputers.tccd"
TCC_PATH = "/com/tuxedocomputers/tccd"
TCC_INTERFACE = "com.tuxedocomputers.tccd"
MAX_ZONES = 512
COLOR_RGB = {
    "white": (255, 255, 255),
    "red": (255, 0, 0),
    "orange": (255, 28, 0),
    "yellow": (255, 119, 0),
    "green": (0, 255, 0),
    "blue": (0, 0, 255),
    "teal": (0, 255, 255),
    "purple": (255, 0, 255),
}


class TccTransport(Protocol):
    def call(self, method: str, *arguments): ...


class QtTccTransport:
    """Small synchronous adapter kept behind a testable protocol."""

    def call(self, method: str, *arguments):
        from PySide6 import QtDBus

        interface = QtDBus.QDBusInterface(
            TCC_SERVICE,
            TCC_PATH,
            TCC_INTERFACE,
            QtDBus.QDBusConnection.systemBus(),
        )
        interface.setTimeout(3000)
        if not interface.isValid():
            raise BackendError("TUXEDO Control Center D-Bus service is unavailable")
        reply = interface.call(method, *arguments)
        if reply.type() == QtDBus.QDBusMessage.ErrorMessage:
            raise BackendError(reply.errorMessage() or f"TCC method {method} failed")
        values = reply.arguments()
        if len(values) != 1:
            raise BackendError(f"TCC method {method} returned an invalid reply")
        return values[0]


def _integer(value, name: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise BackendError(f"TCC {name} is not an integer")
    if not minimum <= value <= maximum:
        raise BackendError(f"TCC {name} is outside the supported range")
    return value


class TccDbusBackend(Backend):
    kind = BackendKind.TCC

    def __init__(self, transport: TccTransport | None = None):
        self._transport = transport or QtTccTransport()
        self._capabilities: BackendCapabilities | None = None
        self._raw_capabilities: dict | None = None
        self._last_nonzero_brightness = 40

    def _json_call(self, method: str):
        raw = self._transport.call(method)
        if not isinstance(raw, str) or len(raw) > 256 * 1024:
            raise BackendError(f"TCC method {method} returned an invalid payload")
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise BackendError(f"TCC method {method} returned malformed JSON") from exc

    def _load_capabilities(self) -> BackendCapabilities:
        data = self._json_call("GetKeyboardBacklightCapabilitiesJSON")
        if not isinstance(data, dict) or not data:
            raise BackendError("TCC reports no keyboard-backlight capabilities")
        zones = _integer(data.get("zones"), "zones", 1, MAX_ZONES)
        maximum = _integer(data.get("maxBrightness"), "maxBrightness", 1, 255)
        _integer(data.get("maxRed"), "maxRed", 1, 255)
        _integer(data.get("maxGreen"), "maxGreen", 1, 255)
        _integer(data.get("maxBlue"), "maxBlue", 1, 255)
        modes = data.get("modes")
        if not isinstance(modes, list) or not all(
            isinstance(mode, int) and not isinstance(mode, bool) for mode in modes
        ):
            raise BackendError("TCC reports invalid keyboard-backlight modes")
        self._raw_capabilities = data
        self._capabilities = BackendCapabilities(
            brightness=True,
            power=True,
            static_rgb=0 in modes,
            per_key_rgb=zones > 1,
            effects=frozenset(),
            max_brightness=maximum,
            zones=zones,
        )
        return self._capabilities

    def probe(self) -> ProbeResult:
        try:
            capabilities = self._load_capabilities()
        except BackendError as exc:
            message = str(exc)
            unavailable = "unavailable" in message or "no keyboard-backlight" in message
            return ProbeResult(
                self.kind,
                ProbeStatus.UNAVAILABLE if unavailable else ProbeStatus.ERROR,
                message,
            )
        return ProbeResult(
            self.kind,
            ProbeStatus.AVAILABLE,
            f"TCC exposes {capabilities.zones} keyboard RGB zones",
            capabilities,
        )

    def capabilities(self) -> BackendCapabilities:
        return self._capabilities or self._load_capabilities()

    def _read_raw_states(self) -> list[dict]:
        capabilities = self.capabilities()
        data = self._json_call("GetKeyboardBacklightStatesJSON")
        if not isinstance(data, list) or len(data) != capabilities.zones:
            raise BackendError("TCC returned an invalid keyboard state count")
        result: list[dict] = []
        for index, state in enumerate(data):
            if not isinstance(state, dict):
                raise BackendError(f"TCC zone {index} is not an object")
            result.append(
                {
                    "mode": _integer(state.get("mode"), "mode", 0, 1),
                    "brightness": _integer(
                        state.get("brightness"),
                        "brightness",
                        0,
                        capabilities.max_brightness,
                    ),
                    "red": _integer(state.get("red"), "red", 0, 255),
                    "green": _integer(state.get("green"), "green", 0, 255),
                    "blue": _integer(state.get("blue"), "blue", 0, 255),
                }
            )
        return result

    def read_state(self) -> KeyboardState:
        states = self._read_raw_states()
        brightness_raw = states[0]["brightness"]
        maximum = self.capabilities().max_brightness
        brightness = round(brightness_raw * 50 / maximum)
        if brightness > 0:
            self._last_nonzero_brightness = brightness
        colors = tuple((row["red"], row["green"], row["blue"]) for row in states)
        return KeyboardState(
            brightness=brightness,
            power=brightness_raw > 0,
            mode="static" if states[0]["mode"] == 0 else "breathing",
            colors=colors,
        )

    def _scaled_brightness(self, value: int) -> int:
        normalized = clamp_int(value, 0, 50, 40)
        return round(normalized * self.capabilities().max_brightness / 50)

    def _set_states(
        self,
        states: list[dict],
        *,
        expected_brightness: int,
        expected_color: tuple[int, int, int] | None = None,
    ) -> KeyboardState:
        payload = json.dumps(states, separators=(",", ":"))
        accepted = self._transport.call("SetKeyboardBacklightStatesJSON", payload)
        if accepted is not True:
            raise BackendError("TCC rejected the keyboard-backlight update")
        last_state: KeyboardState | None = None
        for delay in (0.0, 0.08, 0.16):
            if delay:
                time.sleep(delay)
            last_state = self.read_state()
            color_matches = expected_color is None or (
                len(last_state.colors) == self.capabilities().zones
                and all(color == expected_color for color in last_state.colors)
            )
            if last_state.brightness == expected_brightness and color_matches:
                return last_state
        raise BackendError(
            "TCC accepted the update but did not report the requested state"
        )

    def apply_profile(self, profile: dict) -> ApplyResult:
        unsupported = unsupported_profile_fields(profile, self.capabilities())
        if unsupported:
            return ApplyResult(
                False,
                self.kind,
                unsupported=unsupported,
                message=(
                    "The profile is preserved, but its firmware effect is not "
                    "supported by TCC."
                ),
            )
        brightness = clamp_int(profile.get("brightness"), 0, 50, 40)
        color = COLOR_RGB.get(str(profile.get("static_color") or "white"), COLOR_RGB["white"])
        assert self._raw_capabilities is not None
        color = (
            round(color[0] * self._raw_capabilities["maxRed"] / 255),
            round(color[1] * self._raw_capabilities["maxGreen"] / 255),
            round(color[2] * self._raw_capabilities["maxBlue"] / 255),
        )
        raw_brightness = self._scaled_brightness(brightness)
        states = [
            {
                "mode": 0,
                "brightness": raw_brightness,
                "red": color[0],
                "green": color[1],
                "blue": color[2],
            }
            for _ in range(self.capabilities().zones)
        ]
        try:
            state = self._set_states(
                states,
                expected_brightness=brightness,
                expected_color=color,
            )
        except BackendError as exc:
            return ApplyResult(False, self.kind, message=str(exc))
        if brightness > 0:
            self._last_nonzero_brightness = brightness
        return ApplyResult(
            True,
            self.kind,
            applied=frozenset({"brightness", "power", "static_color"}),
            message="Profile applied through TUXEDO Control Center.",
            state=state,
        )

    def set_brightness(self, value: int) -> ApplyResult:
        brightness = clamp_int(value, 0, 50, 40)
        try:
            states = self._read_raw_states()
            raw = self._scaled_brightness(brightness)
            for state in states:
                state["brightness"] = raw
            current = self._set_states(states, expected_brightness=brightness)
        except BackendError as exc:
            return ApplyResult(False, self.kind, message=str(exc))
        if brightness > 0:
            self._last_nonzero_brightness = brightness
        return ApplyResult(
            True,
            self.kind,
            applied=frozenset({"brightness", "power"}),
            message=f"Brightness set to {brightness} through TCC.",
            state=current,
        )

    def set_power(self, enabled: bool) -> ApplyResult:
        return self.set_brightness(self._last_nonzero_brightness if enabled else 0)
