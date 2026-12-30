"""Single-owner backend selection and operation serialization."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterable

from .backends.base import Backend, BackendError
from .models import (
    ApplyResult,
    BackendCapabilities,
    BackendKind,
    BackendStatus,
    KeyboardState,
    ProbeResult,
    ProbeStatus,
)


class BackendManager:
    def __init__(
        self,
        backends: Iterable[Backend] | None = None,
        *,
        preference: str = "auto",
    ):
        if backends is None:
            from .backends import DirectUsbBackend, SysfsBackend, TccDbusBackend

            backends = (TccDbusBackend(), SysfsBackend(), DirectUsbBackend())
        self._backends = tuple(backends)
        self._preference = preference if preference in {"auto", "tcc", "sysfs", "usb"} else "auto"
        self._lock = threading.RLock()
        self._active: Backend | None = None
        self._status = BackendStatus(BackendKind.UNAVAILABLE, "Backend detection has not run")

    @property
    def status(self) -> BackendStatus:
        with self._lock:
            return self._status

    def _candidates(self) -> tuple[Backend, ...]:
        if self._preference == "auto":
            return self._backends
        wanted = BackendKind(self._preference)
        return tuple(backend for backend in self._backends if backend.kind is wanted)

    def redetect(self) -> BackendStatus:
        with self._lock:
            probes: list[ProbeResult] = []
            selected: Backend | None = None
            terminal: ProbeResult | None = None
            for backend in self._candidates():
                probe = backend.probe()
                probes.append(probe)
                if probe.status is ProbeStatus.AVAILABLE:
                    selected = backend
                    terminal = probe
                    break
                if probe.status in {ProbeStatus.BLOCKED, ProbeStatus.ERROR}:
                    terminal = probe
                    break
            if self._active is not None and self._active is not selected:
                self._active.close()
            self._active = selected
            if selected is not None and terminal is not None:
                self._status = BackendStatus(
                    selected.kind,
                    terminal.reason,
                    terminal.capabilities,
                    tuple(probes),
                )
            elif terminal is not None and terminal.status in {
                ProbeStatus.BLOCKED,
                ProbeStatus.ERROR,
            }:
                self._status = BackendStatus(
                    BackendKind.BLOCKED,
                    terminal.reason,
                    terminal.capabilities,
                    tuple(probes),
                )
            else:
                reason = (
                    probes[-1].reason
                    if probes
                    else "No backend matches the selected preference"
                )
                self._status = BackendStatus(
                    BackendKind.UNAVAILABLE,
                    reason,
                    probes=tuple(probes),
                )
            return self._status

    def _with_backend(self, operation: Callable[[Backend], object]):
        with self._lock:
            if self._active is None:
                if self._status.kind is BackendKind.UNAVAILABLE and not self._status.probes:
                    self.redetect()
                if self._active is None:
                    raise BackendError(self._status.reason)
            return operation(self._active)

    def capabilities(self) -> BackendCapabilities:
        return self._with_backend(lambda backend: backend.capabilities())

    def read_state(self) -> KeyboardState:
        return self._with_backend(lambda backend: backend.read_state())

    def apply_profile(self, profile: dict) -> ApplyResult:
        try:
            return self._with_backend(lambda backend: backend.apply_profile(profile))
        except BackendError as exc:
            return ApplyResult(False, self.status.kind, message=str(exc))

    def set_brightness(self, value: int) -> ApplyResult:
        try:
            return self._with_backend(lambda backend: backend.set_brightness(value))
        except BackendError as exc:
            return ApplyResult(False, self.status.kind, message=str(exc))

    def set_power(self, enabled: bool) -> ApplyResult:
        try:
            return self._with_backend(lambda backend: backend.set_power(enabled))
        except BackendError as exc:
            return ApplyResult(False, self.status.kind, message=str(exc))

    def close(self) -> None:
        with self._lock:
            if self._active is not None:
                self._active.close()
                self._active = None
