"""Backend contract and shared validation helpers."""

from __future__ import annotations

from abc import ABC, abstractmethod

from ..models import ApplyResult, BackendCapabilities, BackendKind, KeyboardState, ProbeResult


class BackendError(RuntimeError):
    """A bounded hardware/backend operation failed."""


class Backend(ABC):
    kind: BackendKind

    @abstractmethod
    def probe(self) -> ProbeResult:
        raise NotImplementedError

    @abstractmethod
    def capabilities(self) -> BackendCapabilities:
        raise NotImplementedError

    @abstractmethod
    def read_state(self) -> KeyboardState:
        raise NotImplementedError

    @abstractmethod
    def apply_profile(self, profile: dict) -> ApplyResult:
        raise NotImplementedError

    @abstractmethod
    def set_brightness(self, value: int) -> ApplyResult:
        raise NotImplementedError

    @abstractmethod
    def set_power(self, enabled: bool) -> ApplyResult:
        raise NotImplementedError

    def close(self) -> None:
        return None


def unsupported_profile_fields(profile: dict, capabilities: BackendCapabilities) -> frozenset[str]:
    mode = str(profile.get("mode") or "static")
    unsupported: set[str] = set()
    if mode != "static" and mode not in capabilities.effects:
        unsupported.add("mode")
        unsupported.add(f"effect:{mode}")
    if mode == "static" and not capabilities.static_rgb:
        unsupported.add("static_color")
    return frozenset(unsupported)
