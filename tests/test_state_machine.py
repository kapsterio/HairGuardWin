from __future__ import annotations

import unittest

from hairguard.settings import DetectionSettings, Sensitivity
from hairguard.state_machine import DetectionStateMachine, GuardState, HandZone


class TestDetectionStateMachine(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = DetectionSettings.preset(Sensitivity.MEDIUM)
        self.sm = DetectionStateMachine(self.settings)
        self.alerts: int = 0
        self.ended_durations: list[float] = []
        self.states: list[GuardState] = []

        self.sm.on_pull_alert = self._on_alert
        self.sm.on_pull_ended = self.ended_durations.append
        self.sm.on_state_change = self.states.append

    def _on_alert(self) -> None:
        self.alerts += 1

    def test_brief_touch_does_not_trigger_pull(self) -> None:
        self.sm.update(HandZone.HAIR, now=1.0)
        self.sm.update(HandZone.HAIR, now=1.3)
        self.sm.update(HandZone.NONE, now=1.4)
        self.sm.update(HandZone.NONE, now=2.0)

        self.assertEqual(self.sm.state, GuardState.IDLE)
        self.assertEqual(self.alerts, 0)
        self.assertEqual(self.ended_durations, [])

    def test_sustained_touch_triggers_pull_repeat_and_end(self) -> None:
        # Enter hair at t=10.0; hold time is 0.45s
        self.sm.update(HandZone.HAIR, now=10.0)
        self.assertEqual(self.sm.state, GuardState.IDLE)

        self.sm.update(HandZone.HAIR, now=10.50)
        self.assertEqual(self.sm.state, GuardState.PULLING)
        self.assertEqual(self.alerts, 1)

        # Brief dropout inside exit grace (0.3s) stays pulling
        self.sm.update(HandZone.NONE, now=10.70)
        self.assertEqual(self.sm.state, GuardState.PULLING)

        # Back in hair, repeat alert fires after >= 3.0s
        self.sm.update(HandZone.HAIR, now=13.60)
        self.assertEqual(self.alerts, 2)

        # Leave hair for longer than grace (0.3s) -> episode ends
        self.sm.update(HandZone.NONE, now=14.00)
        self.assertEqual(self.sm.state, GuardState.IDLE)
        self.assertEqual(len(self.ended_durations), 1)
        self.assertAlmostEqual(self.ended_durations[0], 4.0, places=3)
        self.assertEqual(self.states, [GuardState.PULLING, GuardState.IDLE])

    def test_reset_clears_pull_state(self) -> None:
        self.sm.update(HandZone.HAIR, now=1.0)
        self.sm.update(HandZone.HAIR, now=2.0)
        self.assertEqual(self.sm.state, GuardState.PULLING)

        self.sm.reset()
        self.assertEqual(self.sm.state, GuardState.IDLE)
        self.assertEqual(self.ended_durations, [])


if __name__ == "__main__":
    unittest.main()
