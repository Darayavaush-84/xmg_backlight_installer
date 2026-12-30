"""Backend-neutral models for keyboard backlight control."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class BackendKind(StrEnum):
    TCC = "tcc"
    SYSFS = "sysfs"
    USB = "usb"
    BLOCKED = "blocked"
    UNAVAILABLE = "unavailable"


class ProbeStatus(StrEnum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    BLOCKED = "blocked"
    ERROR = "error"


@dataclass(frozen=True)
class BackendCapabilities:
    brightness: bool = False
    power: bool = False
    static_rgb: bool = False
    per_key_rgb: bool = False
    effects: frozenset[str] = field(default_factory=frozenset)
    max_brightness: int = 50
    zones: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "brightness": self.brightness,
            "power": self.power,
            "staticRgb": self.static_rgb,
            "perKeyRgb": self.per_key_rgb,
            "effects": sorted(self.effects),
            "maxBrightness": self.max_brightness,
            "zones": self.zones,
        }


@dataclass(frozen=True)
class ProbeResult:
    kind: BackendKind
    status: ProbeStatus
    reason: str
    capabilities: BackendCapabilities = field(default_factory=BackendCapabilities)

    @property
    def available(self) -> bool:
        return self.status is ProbeStatus.AVAILABLE

    def to_dict(self) -> dict[str, Any]:
        return {
            "backend": self.kind.value,
            "status": self.status.value,
            "reason": self.reason,
            "capabilities": self.capabilities.to_dict(),
        }


@dataclass(frozen=True)
class KeyboardState:
    brightness: int | None = None
    power: bool | None = None
    mode: str | None = None
    colors: tuple[tuple[int, int, int], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "brightness": self.brightness,
            "power": self.power,
            "mode": self.mode,
            "colors": [list(color) for color in self.colors],
        }


@dataclass(frozen=True)
class ApplyResult:
    success: bool
    backend: BackendKind
    applied: frozenset[str] = field(default_factory=frozenset)
    unsupported: frozenset[str] = field(default_factory=frozenset)
    message: str = ""
    state: KeyboardState | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": self.success,
            "backend": self.backend.value,
            "applied": sorted(self.applied),
            "unsupported": sorted(self.unsupported),
            "message": self.message,
            "state": self.state.to_dict() if self.state else None,
        }


@dataclass(frozen=True)
class BackendStatus:
    kind: BackendKind
    reason: str
    capabilities: BackendCapabilities = field(default_factory=BackendCapabilities)
    probes: tuple[ProbeResult, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "apiVersion": 1,
            "backend": self.kind.value,
            "reason": self.reason,
            "capabilities": self.capabilities.to_dict(),
            "probes": [probe.to_dict() for probe in self.probes],
        }
