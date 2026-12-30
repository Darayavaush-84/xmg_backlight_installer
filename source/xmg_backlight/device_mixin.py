from __future__ import annotations

import time

from PySide6 import QtCore

from .async_tasks import submit_task
from .service_client import ServiceClientError


class DeviceMixin:
    def showEvent(self, event):
        super().showEvent(event)
        self.request_state_sync()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QtCore.QEvent.WindowActivate:
            self.request_state_sync()

    def request_state_sync(self, min_interval=0.5):
        now = time.monotonic()
        if (now - self._last_sync_ts) < min_interval:
            return
        self._last_sync_ts = now
        self.sync_state_from_device()

    def sync_state_from_device(self):
        self.run_hardware_task(
            self.service_client.get_state,
            self._on_state_sync_completed,
            task_key="sync",
            supersede=True,
        )

    def _on_state_sync_completed(self, state):
        brightness = state.brightness
        if brightness is not None:
            prev_suppress = self._suppress
            self._suppress = True
            try:
                self.last_brightness = brightness
                self.b_spin.setValue(brightness)
            finally:
                self._suppress = prev_suppress
        if state.power is not None:
            self.is_off = not state.power
        self.update_power_button()
        parts = []
        if state.power is not None:
            parts.append(f"state={'on' if state.power else 'off'}")
        if brightness is not None:
            parts.append(f"brightness={brightness}")
        suffix = ", ".join(parts) if parts else self.tr("log.unknown_state")
        self.log(self.tr("log.synced_device_state", details=suffix))

    def run_hardware_task(
        self,
        function,
        completed,
        *,
        task_key=None,
        supersede=False,
    ):
        if self._hardware_shutdown:
            return None
        generation = self._hardware_generations.get(task_key, 0)
        if task_key is not None and supersede:
            generation += 1
            self._hardware_generations[task_key] = generation
            for pending in tuple(self._hardware_tasks):
                if pending.task_key == task_key:
                    pending.cancel_if_pending()

        def is_current():
            return (
                not self._hardware_shutdown
                and (
                    task_key is None
                    or self._hardware_generations.get(task_key, 0) == generation
                )
            )

        def completed_if_current(result):
            if is_current():
                completed(result)

        def failed(message):
            if is_current():
                self.set_status(message, level="error")

        task = submit_task(
            self.hardware_pool,
            function,
            completed_if_current,
            failed,
            task_key=task_key,
            auto_start=False,
        )
        self._hardware_tasks.add(task)
        task.signals.finished.connect(
            lambda current=task: self._hardware_tasks.discard(current)
        )
        self.hardware_pool.start(task)
        return task

    def shutdown_hardware_tasks(self):
        if self._hardware_shutdown:
            return
        self._hardware_shutdown = True
        for task in tuple(self._hardware_tasks):
            task.cancel_if_pending()
        self.hardware_pool.waitForDone(15000)
        self._hardware_tasks.clear()

    def detect_device(self):
        self.log("xmg-backlightd: GetBackendStatus", level="cmd")
        self.run_hardware_task(
            self.service_client.get_backend_status,
            self._on_device_detection_completed,
            task_key="detect",
            supersede=True,
        )

    def redetect_backend(self):
        self.log("xmg-backlightd: RedetectBackend", level="cmd")
        self.run_hardware_task(
            self.service_client.redetect_backend,
            self._on_device_detection_completed,
            task_key="detect",
            supersede=True,
        )

    def _on_device_detection_completed(self, status):
        backend = str(status.get("backend") or "unavailable")
        self.active_backend = backend
        reason = str(status.get("reason") or "")
        self.backend_capabilities = dict(status.get("capabilities") or {})
        self.hardware_detected = backend not in {"blocked", "unavailable"}
        if self.hardware_detected:
            label = f"{backend.upper()} — {reason}"
            self.hardware_label.setText(label)
            self.set_status(label)
            self.update_panels()
            self.sync_initial_state()
        else:
            self.hardware_label.setText(reason or self.tr("hero.hardware_unknown"))
            self.set_status(reason or self.tr("hero.hardware_unknown"), level="error")
            self.update_panels()

    def sync_initial_state(self):
        self.sync_state_from_device()
