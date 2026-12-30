"""Strict client for the xmg-backlightd user D-Bus API."""

from __future__ import annotations

import json

from .models import ApplyResult, BackendKind, KeyboardState

SERVICE_NAME = "org.xmg.Backlight"
SERVICE_PATH = "/org/xmg/Backlight1"
SERVICE_INTERFACE = "org.xmg.Backlight1"
MAX_RESPONSE_BYTES = 512 * 1024


class ServiceClientError(RuntimeError):
    pass


class ServiceClient:
    def _call(self, method: str, *arguments) -> dict:
        from PySide6 import QtDBus

        interface = QtDBus.QDBusInterface(
            SERVICE_NAME,
            SERVICE_PATH,
            SERVICE_INTERFACE,
            QtDBus.QDBusConnection.sessionBus(),
        )
        interface.setTimeout(8000)
        if not interface.isValid():
            raise ServiceClientError("xmg-backlightd is unavailable")
        reply = interface.call(method, *arguments)
        if reply.type() == QtDBus.QDBusMessage.ErrorMessage:
            raise ServiceClientError(reply.errorMessage() or f"Service method {method} failed")
        values = reply.arguments()
        if len(values) != 1 or not isinstance(values[0], str):
            raise ServiceClientError(f"Service method {method} returned an invalid reply")
        raw = values[0]
        if len(raw.encode("utf-8")) > MAX_RESPONSE_BYTES:
            raise ServiceClientError("xmg-backlightd returned an oversized reply")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ServiceClientError("xmg-backlightd returned malformed JSON") from exc
        if not isinstance(payload, dict) or payload.get("apiVersion") != 1:
            raise ServiceClientError("xmg-backlightd API version is incompatible")
        if payload.get("error"):
            raise ServiceClientError(str(payload["error"]))
        return payload

    def get_backend_status(self) -> dict:
        return self._call("GetBackendStatus")["result"]

    def get_capabilities(self) -> dict:
        return self._call("GetCapabilities")["result"]

    def get_state(self) -> KeyboardState:
        data = self._call("GetState")["result"]
        colors = tuple(tuple(int(value) for value in color) for color in data.get("colors", []))
        return KeyboardState(
            brightness=data.get("brightness"),
            power=data.get("power"),
            mode=data.get("mode"),
            colors=colors,
        )

    @staticmethod
    def _apply_result(data: dict) -> ApplyResult:
        state_data = data.get("state")
        state = None
        if isinstance(state_data, dict):
            state = KeyboardState(
                brightness=state_data.get("brightness"),
                power=state_data.get("power"),
                mode=state_data.get("mode"),
                colors=tuple(
                    tuple(int(value) for value in color)
                    for color in state_data.get("colors", [])
                ),
            )
        return ApplyResult(
            bool(data.get("success")),
            BackendKind(data.get("backend", "unavailable")),
            frozenset(data.get("applied", [])),
            frozenset(data.get("unsupported", [])),
            str(data.get("message") or ""),
            state,
        )

    def apply_profile(self, profile: dict) -> ApplyResult:
        raw = json.dumps(profile, separators=(",", ":"))
        return self._apply_result(self._call("ApplyProfile", raw)["result"])

    def set_brightness(self, value: int) -> ApplyResult:
        return self._apply_result(self._call("SetBrightness", int(value))["result"])

    def set_power(self, enabled: bool) -> ApplyResult:
        return self._apply_result(self._call("SetPower", bool(enabled))["result"])

    def redetect_backend(self) -> dict:
        return self._call("RedetectBackend")["result"]
