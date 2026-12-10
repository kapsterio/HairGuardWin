from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from hairguard.settings import AlertMode, DetectionSettings, Sensitivity, UserSettings


class TestSettings(unittest.TestCase):
    def test_presets_match_expected_ordering(self) -> None:
        low = DetectionSettings.preset(Sensitivity.LOW)
        med = DetectionSettings.preset(Sensitivity.MEDIUM)
        high = DetectionSettings.preset(Sensitivity.HIGH)

        self.assertGreater(low.pull_hold_time, med.pull_hold_time)
        self.assertGreater(med.pull_hold_time, high.pull_hold_time)

        self.assertGreater(low.hair_pixel_threshold, med.hair_pixel_threshold)
        self.assertGreater(med.hair_pixel_threshold, high.hair_pixel_threshold)

        self.assertLess(low.hair_hit_radius, med.hair_hit_radius)
        self.assertLess(med.hair_hit_radius, high.hair_hit_radius)

    def test_user_settings_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            s = UserSettings(
                sensitivity=Sensitivity.HIGH,
                alert_mode=AlertMode.GEIGER,
                auto_save_screenshots=False,
            )
            s.save(path)

            loaded = UserSettings.load(path)
            self.assertEqual(loaded.sensitivity, Sensitivity.HIGH)
            self.assertEqual(loaded.alert_mode, AlertMode.GEIGER)
            self.assertFalse(loaded.auto_save_screenshots)

    def test_user_settings_invalid_json_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            path.write_text("not-json", encoding="utf-8")

            loaded = UserSettings.load(path)
            self.assertEqual(loaded.sensitivity, Sensitivity.MEDIUM)
            self.assertEqual(loaded.alert_mode, AlertMode.GENTLE)
            self.assertTrue(loaded.auto_save_screenshots)


if __name__ == "__main__":
    unittest.main()
