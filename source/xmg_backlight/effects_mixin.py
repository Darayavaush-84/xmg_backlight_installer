from __future__ import annotations

from .capabilities import EFFECTS, capability_for
from .ui_helpers import set_combo_by_data


def supported_effect_modes(capabilities):
    supported = []
    if capabilities.get("staticRgb", False):
        supported.append("static")
    declared_effects = set(capabilities.get("effects", []))
    supported.extend(
        effect
        for effect in EFFECTS
        if effect != "static" and effect in declared_effects
    )
    return tuple(supported)


class EffectsMixin:
    def _mode_supported(self, mode=None):
        mode = mode or self.mode.currentData() or "static"
        capabilities = getattr(self, "backend_capabilities", {})
        if mode == "static":
            return bool(capabilities.get("staticRgb", False))
        return mode in set(capabilities.get("effects", []))

    def update_panels(self):
        self._update_capability_controls()
        is_static = self.mode.currentData() == "static"
        self.static_label.setVisible(is_static)
        self.static_color.setVisible(is_static)
        self.effect_panel.setVisible(not is_static)
        capability = capability_for(self.mode.currentData() or "static")
        backend_supports_mode = self._mode_supported()
        if backend_supports_mode:
            self.mode_caption.setText(self.tr("effects.subtitle"))
        else:
            self.mode_caption.setText(
                self.tr(
                    "effects.unsupported",
                    effect=self.mode.currentText(),
                    backend=getattr(self, "active_backend", "unavailable").upper(),
                )
            )
        self.speed.setEnabled(backend_supports_mode and capability.speed)
        self.color.setEnabled(backend_supports_mode and capability.color)
        self.reactive.setEnabled(backend_supports_mode and capability.reactive)
        self.direction.setEnabled(
            backend_supports_mode
            and capability.direction
            and not self.reactive.isChecked()
        )
        if self.reactive.isChecked():
            set_combo_by_data(self.direction, "none")
        self.update_profile_save_state()

    def _update_capability_controls(self):
        capabilities = getattr(self, "backend_capabilities", {})
        supported_modes = set(supported_effect_modes(capabilities))
        model = self.mode.model()
        for index in range(self.mode.count()):
            item = model.item(index)
            if item is not None:
                item.setEnabled(self.mode.itemData(index) in supported_modes)

        current_supported = self.mode.currentData() in supported_modes
        self.mode.setEnabled(
            bool(supported_modes)
            and (len(supported_modes) > 1 or not current_supported)
        )

        static_supported = bool(capabilities.get("staticRgb", False))
        self.static_color.setEnabled(static_supported)
        self.static_label.setEnabled(static_supported)

        brightness_supported = bool(capabilities.get("brightness", False))
        self.b_slider.setEnabled(brightness_supported)
        self.b_spin.setEnabled(brightness_supported)
        self.brightness_value_label.setEnabled(brightness_supported)
        self.btn_power.setEnabled(bool(capabilities.get("power", False)))

    def update_power_button(self):
        if not hasattr(self, "btn_power"):
            return
        label = self.tr("buttons.turn_on") if self.is_off else self.tr("buttons.turn_off")
        self.btn_power.setText(label)
        self.btn_power.setProperty("powerState", "off" if self.is_off else "on")
        self.btn_power.style().unpolish(self.btn_power)
        self.btn_power.style().polish(self.btn_power)

    def on_reactive_toggled(self, checked):
        self.direction.setEnabled(not checked and self._mode_supported())
        if checked:
            set_combo_by_data(self.direction, "none")

    def on_mode_changed(self):
        self.update_panels()
        self.schedule_apply()

    def on_brightness_changed(self, value):
        if self._suppress:
            return
        value = int(value)
        self.last_brightness = value
        self.refresh_profile_dirty_state()
        if value <= 0:
            self.brightness_timer.stop()
            self.on_power_off()
            return
        self.brightness_timer.start()

    def _complete_apply(self, result, on_success=None):
        self.set_status(result.message, level="info" if result.success else "error")
        if result.success and result.state is not None and result.state.power is not None:
            self.is_off = not result.state.power
            self.update_power_button()
        if result.success and on_success:
            on_success()

    def on_power_on(self, on_success=None):
        value = self.last_brightness if self.last_brightness > 0 else 40
        self._suppress = True
        self.b_spin.setValue(value)
        self._suppress = False
        self.apply_current_mode(allow_when_off=True, on_success=on_success)

    def on_power_off(self, on_success=None):
        self.log("xmg-backlightd: SetPower(false)", level="cmd")
        self.run_hardware_task(
            lambda: self.service_client.set_power(False),
            lambda result: self._complete_apply(result, on_success),
            task_key="write",
            supersede=True,
        )

    def on_power_toggle(self):
        if self.is_off:
            self.on_power_on()
        else:
            self.on_power_off()

    def schedule_apply(self):
        self.refresh_profile_dirty_state()
        if self.is_off or not self._mode_supported():
            return
        self.apply_timer.start()

    def apply_brightness_only(self):
        if self.is_off:
            self.on_power_on()
            return
        value = int(self.b_spin.value())
        self.run_hardware_task(
            lambda: self.service_client.set_brightness(value),
            self._complete_apply,
            task_key="write",
            supersede=True,
        )

    def apply_static(self, on_success=None):
        self._apply_profile_to_service(on_success=on_success)

    def apply_effect(self, on_success=None):
        self._apply_profile_to_service(on_success=on_success)

    def _apply_profile_to_service(self, on_success=None):
        profile = self.capture_profile_state()
        self.log("xmg-backlightd: ApplyProfile", level="cmd")
        self.run_hardware_task(
            lambda: self.service_client.apply_profile(profile),
            lambda result: self._complete_apply(result, on_success),
            task_key="write",
            supersede=True,
        )

    def apply_current_mode(self, *, allow_when_off=False, on_success=None):
        if self.is_off and not allow_when_off:
            return
        self._apply_profile_to_service(on_success=on_success)
