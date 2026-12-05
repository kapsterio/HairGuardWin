from __future__ import annotations

import unittest

try:
    import numpy as np
    from hairguard.pose_analyzer import FrameGeometry, HairMask, HandSample, classify_zone
    from hairguard.state_machine import HandZone

    HAS_NUMPY = True
except ImportError:
    HAS_NUMPY = False


@unittest.skipUnless(HAS_NUMPY, "numpy not installed in test environment")
class TestHairMask(unittest.TestCase):
    def test_neighborhood_hit_and_miss(self) -> None:
        mask = np.zeros((256, 256), dtype=np.uint8)
        # Fill a 20x20 patch centered around (128, 64) -> normalized (0.5, 0.25)
        mask[54:74, 118:138] = 200

        hair_mask = HairMask(
            values=mask,
            pixel_threshold=115,
            hit_radius=8,
            min_neighborhood_hits=4,
        )

        self.assertTrue(hair_mask.is_in_hair_zone((0.5, 0.25)))
        self.assertFalse(hair_mask.is_in_hair_zone((0.1, 0.9)))

    def test_classify_zone_detects_fingertip_in_hair(self) -> None:
        mask = np.zeros((256, 256), dtype=np.uint8)
        mask[20:50, 100:140] = 220

        hair_mask = HairMask(
            values=mask,
            pixel_threshold=115,
            hit_radius=8,
            min_neighborhood_hits=4,
        )
        hand = HandSample(
            wrist=(0.5, 0.8),
            thumb=((0.45, 0.7),),
            index=((0.48, 0.5), (0.47, 0.14)),  # tip inside hair patch
            middle=(),
            ring=(),
            little=(),
        )
        geom = FrameGeometry(hair_mask=hair_mask, hands=(hand,))
        self.assertEqual(classify_zone(geom), HandZone.HAIR)

    def test_make_overlay_rgba_respects_threshold_and_state(self) -> None:
        mask = np.zeros((16, 16), dtype=np.uint8)
        mask[4:8, 4:8] = 200
        mask[0, 0] = 50  # below threshold

        hair_mask = HairMask(
            values=mask,
            pixel_threshold=115,
            hit_radius=4,
            min_neighborhood_hits=2,
        )
        idle_rgba = hair_mask.make_overlay_rgba(is_pulling=False)
        pull_rgba = hair_mask.make_overlay_rgba(is_pulling=True)

        self.assertEqual(idle_rgba.shape, (16, 16, 4))
        self.assertEqual(tuple(idle_rgba[0, 0]), (0, 0, 0, 0))
        # Idle is orange (255, 130, 0, alpha>0); pulling is red (255, 45, 45, alpha>0)
        self.assertEqual(tuple(idle_rgba[5, 5, :3]), (255, 130, 0))
        self.assertGreater(int(idle_rgba[5, 5, 3]), 0)
        self.assertEqual(tuple(pull_rgba[5, 5, :3]), (255, 45, 45))
        self.assertGreater(int(pull_rgba[5, 5, 3]), int(idle_rgba[5, 5, 3]))


if __name__ == "__main__":
    unittest.main()
