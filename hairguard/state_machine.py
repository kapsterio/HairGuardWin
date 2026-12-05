"""Debounced hair-pulling detection state machine."""

from __future__ import annotations

from enum import Enum, IntEnum
import time
from typing import Callable

from .settings import DetectionSettings


class HandZone(IntEnum):
    NONE = 0
    HAIR = 1


class GuardState(str, Enum):
    IDLE = "idle"
    PULLING = "pulling"


class DetectionStateMachine:
    """Consumes per-frame hand zone classifications and turns them into a
    debounced 'pulling' state, firing alert callbacks and reporting completed
    pull episodes for logging.
    """

    def __init__(self, settings: DetectionSettings) -> None:
        self.settings: DetectionSettings = settings
        self._state: GuardState = GuardState.IDLE

        self._hair_entered_at: float | None = None
        self._hair_last_seen_at: float | None = None
        self._last_pull_alert_at: float | None = None
        self._pull_confirmed: bool = False

        self.on_pull_alert: Callable[[], None] | None = None
        self.on_pull_ended: Callable[[float], None] | None = None
        self.on_state_change: Callable[[GuardState], None] | None = None

    @property
    def state(self) -> GuardState:
        return self._state

    def _set_state(self, new_state: GuardState) -> None:
        if new_state != self._state:
            self._state = new_state
            if self.on_state_change is not None:
                self.on_state_change(new_state)

    def reset(self) -> None:
        self._set_state(GuardState.IDLE)
        self._hair_entered_at = None
        self._hair_last_seen_at = None
        self._last_pull_alert_at = None
        self._pull_confirmed = False

    def update(self, zone: HandZone, now: float | None = None) -> None:
        timestamp = time.monotonic() if now is None else now
        self._update_hair_tracking(zone, timestamp)
        self._evaluate_state(timestamp)

    def _update_hair_tracking(self, zone: HandZone, now: float) -> None:
        if zone == HandZone.HAIR:
            if self._hair_entered_at is None:
                self._hair_entered_at = now
            self._hair_last_seen_at = now
            return

        if (
            self._hair_last_seen_at is None
            or (now - self._hair_last_seen_at) <= self.settings.zone_exit_grace
        ):
            return

        if self._hair_entered_at is not None and self._pull_confirmed:
            if self.on_pull_ended is not None:
                self.on_pull_ended(now - self._hair_entered_at)

        self._hair_entered_at = None
        self._hair_last_seen_at = None
        self._pull_confirmed = False

    def _evaluate_state(self, now: float) -> None:
        if (
            self._hair_entered_at is not None
            and (now - self._hair_entered_at) >= self.settings.pull_hold_time
        ):
            self._set_state(GuardState.PULLING)
            self._pull_confirmed = True
            if (
                self._last_pull_alert_at is None
                or (now - self._last_pull_alert_at) >= self.settings.pull_alert_repeat_interval
            ):
                self._last_pull_alert_at = now
                if self.on_pull_alert is not None:
                    self.on_pull_alert()
        else:
            self._set_state(GuardState.IDLE)
