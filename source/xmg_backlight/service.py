"""Authoritative user service for XMG keyboard-backlight control."""

from __future__ import annotations

import json
import signal
import sys
import time

from PySide6 import QtCore, QtDBus

from .automation_core import AutomationController
from .backend_manager import BackendManager
from .service_client import SERVICE_INTERFACE, SERVICE_NAME, SERVICE_PATH
from .storage import (
    active_profile_from_raw_store,
    load_settings,
    read_profile_file,
    sanitize_profile_state,
    switch_active_profile,
)

MAX_REQUEST_BYTES = 64 * 1024


def log(message: str) -> None:
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{stamp}] {message}", flush=True)


def _response(result=None, error: str | None = None) -> str:
    payload = {"apiVersion": 1, "result": result}
    if error:
        payload["error"] = error
    return json.dumps(payload, separators=(",", ":"))


@QtCore.ClassInfo({"D-Bus Interface": SERVICE_INTERFACE})
class BacklightService(QtCore.QObject):
    def __init__(self, manager: BackendManager):
        super().__init__()
        self.manager = manager
        status = self.manager.redetect()
        log(f"Selected backend {status.kind.value}: {status.reason}")

    @QtCore.Slot(result=str)
    def GetBackendStatus(self):
        return _response(self.manager.status.to_dict())

    @QtCore.Slot(result=str)
    def GetCapabilities(self):
        try:
            result = self.manager.capabilities().to_dict()
        except Exception as exc:
            return _response(error=str(exc))
        return _response(result)

    @QtCore.Slot(result=str)
    def GetState(self):
        try:
            result = self.manager.read_state().to_dict()
        except Exception as exc:
            return _response(error=str(exc))
        return _response(result)

    @QtCore.Slot(str, result=str)
    def ApplyProfile(self, profile_json):
        if (
            not isinstance(profile_json, str)
            or len(profile_json.encode("utf-8")) > MAX_REQUEST_BYTES
        ):
            return _response(error="Invalid or oversized profile payload")
        try:
            raw = json.loads(profile_json)
            if not isinstance(raw, dict):
                raise ValueError("Profile payload must be a JSON object")
            profile = sanitize_profile_state(raw)
            result = self.manager.apply_profile(profile).to_dict()
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            return _response(error=str(exc))
        return _response(result)

    @QtCore.Slot(int, result=str)
    def SetBrightness(self, value):
        if isinstance(value, bool) or not 0 <= int(value) <= 50:
            return _response(error="Brightness must be between 0 and 50")
        return _response(self.manager.set_brightness(int(value)).to_dict())

    @QtCore.Slot(bool, result=str)
    def SetPower(self, enabled):
        return _response(self.manager.set_power(bool(enabled)).to_dict())

    @QtCore.Slot(result=str)
    def RedetectBackend(self):
        status = self.manager.redetect()
        log(f"Selected backend {status.kind.value}: {status.reason}")
        return _response(status.to_dict())


def load_active_profile():
    return active_profile_from_raw_store(read_profile_file())


class SystemEventAdapter(QtCore.QObject):
    """Subscribe once; feature preferences are evaluated for every event."""

    def __init__(self, controller: AutomationController):
        super().__init__()
        self.controller = controller
        self.bus = QtDBus.QDBusConnection.systemBus()

    def connect_signals(self) -> bool:
        if not self.bus.isConnected():
            log("System D-Bus is unavailable; hardware API remains available")
            return False
        sleep_ok = self.bus.connect(
            "org.freedesktop.login1",
            "/org/freedesktop/login1",
            "org.freedesktop.login1.Manager",
            "PrepareForSleep",
            self,
            QtCore.SLOT("on_prepare_for_sleep(bool)"),
        )
        power_ok = self.bus.connect(
            "org.freedesktop.UPower",
            "/org/freedesktop/UPower",
            "org.freedesktop.DBus.Properties",
            "PropertiesChanged",
            self,
            QtCore.SLOT("on_properties_changed(QString,QVariantMap,QStringList)"),
        )
        if not sleep_ok:
            log("Unable to subscribe to login1 PrepareForSleep")
        if not power_ok:
            log("Unable to subscribe to UPower PropertiesChanged")
        return sleep_ok and power_ok

    def read_initial_power_state(self) -> None:
        settings = load_settings()
        if not settings.get("power_monitor_enabled", False):
            return
        interface = QtDBus.QDBusInterface(
            "org.freedesktop.UPower",
            "/org/freedesktop/UPower",
            "org.freedesktop.UPower",
            self.bus,
        )
        if interface.isValid():
            on_battery = interface.property("OnBattery")
            if on_battery is not None:
                self.controller.on_power_state(not bool(on_battery))

    @QtCore.Slot(bool)
    def on_prepare_for_sleep(self, sleeping):
        self.controller.on_prepare_for_sleep(bool(sleeping))

    @QtCore.Slot(str, "QVariantMap", "QStringList")
    def on_properties_changed(self, interface_name, changed, _invalidated):
        if interface_name == "org.freedesktop.UPower" and "OnBattery" in changed:
            self.controller.on_power_state(not bool(changed["OnBattery"]))


def main() -> int:
    app = QtCore.QCoreApplication([])
    manager = BackendManager(preference=load_settings().get("backend_preference", "auto"))
    service = BacklightService(manager)
    bus = QtDBus.QDBusConnection.sessionBus()
    if not bus.isConnected():
        log("The user D-Bus session is unavailable")
        return 1
    if not bus.registerService(SERVICE_NAME):
        log(f"Cannot own {SERVICE_NAME}: {bus.lastError().message()}")
        return 1
    if not bus.registerObject(
        SERVICE_PATH,
        service,
        QtDBus.QDBusConnection.RegisterOption.ExportAllSlots,
    ):
        log(f"Cannot export {SERVICE_PATH}: {bus.lastError().message()}")
        bus.unregisterService(SERVICE_NAME)
        return 1

    def apply_for_automation(profile):
        result = manager.apply_profile(profile)
        return result.success, result.message

    controller = AutomationController(
        settings_loader=load_settings,
        profile_switcher=switch_active_profile,
        active_profile_loader=load_active_profile,
        profile_applier=apply_for_automation,
        logger=log,
    )
    events = SystemEventAdapter(controller)
    events.connect_signals()
    events.read_initial_power_state()
    controller.on_service_startup()

    redetect_timer = QtCore.QTimer(app)
    redetect_timer.setInterval(10000)
    redetect_timer.timeout.connect(manager.redetect)
    redetect_timer.start()

    previous_sigterm_handler = signal.getsignal(signal.SIGTERM)
    signal.signal(signal.SIGTERM, lambda _signum, _frame: QtCore.QTimer.singleShot(0, app.quit))
    signal_timer = QtCore.QTimer(app)
    signal_timer.setInterval(250)
    signal_timer.timeout.connect(lambda: None)
    signal_timer.start()
    try:
        return app.exec()
    finally:
        signal.signal(signal.SIGTERM, previous_sigterm_handler)
        manager.close()
        bus.unregisterObject(SERVICE_PATH)
        bus.unregisterService(SERVICE_NAME)


if __name__ == "__main__":
    sys.exit(main())
