import ast
import unittest
from pathlib import Path

import bootstrap  # noqa: F401

from xmg_backlight.capabilities import EFFECTS
from xmg_backlight.effects_mixin import EffectsMixin, supported_effect_modes


class Toggle:
    def __init__(self):
        self.enabled = None

    def setEnabled(self, enabled):
        self.enabled = bool(enabled)


class ModelItem(Toggle):
    pass


class Combo(Toggle):
    def __init__(self, values, current):
        super().__init__()
        self.values = list(values)
        self.current = current
        self.items = [ModelItem() for _value in self.values]

    def count(self):
        return len(self.values)

    def itemData(self, index):
        return self.values[index]

    def currentData(self):
        return self.current

    def model(self):
        return self

    def item(self, index):
        return self.items[index]


class EffectsLogicTests(unittest.TestCase):
    def test_tcc_capabilities_allow_only_static_configuration(self):
        capabilities = {
            "brightness": True,
            "power": True,
            "staticRgb": True,
            "perKeyRgb": True,
            "effects": [],
        }
        self.assertEqual(supported_effect_modes(capabilities), ("static",))

        harness = type("Harness", (), {})()
        harness.backend_capabilities = capabilities
        harness.mode = Combo(EFFECTS, "static")
        for name in (
            "static_color",
            "static_label",
            "b_slider",
            "b_spin",
            "brightness_value_label",
            "btn_power",
        ):
            setattr(harness, name, Toggle())

        EffectsMixin._update_capability_controls(harness)

        self.assertFalse(harness.mode.enabled)
        self.assertTrue(harness.mode.items[0].enabled)
        self.assertTrue(all(not item.enabled for item in harness.mode.items[1:]))
        self.assertTrue(harness.static_color.enabled)
        self.assertTrue(harness.b_slider.enabled)
        self.assertTrue(harness.btn_power.enabled)

    def test_unsupported_saved_effect_can_be_changed_to_static(self):
        capabilities = {"staticRgb": True, "effects": []}
        harness = type("Harness", (), {})()
        harness.backend_capabilities = capabilities
        harness.mode = Combo(EFFECTS, "rainbow")
        for name in (
            "static_color",
            "static_label",
            "b_slider",
            "b_spin",
            "brightness_value_label",
            "btn_power",
        ):
            setattr(harness, name, Toggle())

        EffectsMixin._update_capability_controls(harness)

        self.assertTrue(harness.mode.enabled)
        self.assertTrue(harness.mode.items[0].enabled)
        self.assertFalse(
            harness.mode.items[harness.mode.values.index("rainbow")].enabled
        )

    def test_brightness_slider_reapplies_full_profile_when_keyboard_is_off(self):
        class Harness:
            is_off = True

            def __init__(self):
                self.power_on_calls = 0

            def on_power_on(self):
                self.power_on_calls += 1

        harness = Harness()
        EffectsMixin.apply_brightness_only(harness)
        self.assertEqual(harness.power_on_calls, 1)

    def test_gui_constructor_never_applies_a_profile(self):
        source_path = Path(__file__).resolve().parents[1] / "source" / "xmg_backlight" / "app.py"
        tree = ast.parse(source_path.read_text(encoding="utf-8"))
        main_class = next(
            node
            for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "Main"
        )
        constructor = next(
            node
            for node in main_class.body
            if isinstance(node, ast.FunctionDef) and node.name == "__init__"
        )
        called_methods = {
            node.func.attr
            for node in ast.walk(constructor)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        }
        self.assertNotIn("apply_saved_profile", called_methods)


if __name__ == "__main__":
    unittest.main()
