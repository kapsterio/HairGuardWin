"""Sensitivity presets, detection thresholds, and persisted user settings."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import json
from pathlib import Path

from .i18n import tr
from .paths import settings_file_path


class Sensitivity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"

    @property
    def short_name(self) -> str:
        return tr(
            {
                Sensitivity.LOW: "sensitivity.low.short",
                Sensitivity.MEDIUM: "sensitivity.medium.short",
                Sensitivity.HIGH: "sensitivity.high.short",
            }[self]
        )

    @property
    def display_name(self) -> str:
        return tr(
            {
                Sensitivity.LOW: "sensitivity.low.full",
                Sensitivity.MEDIUM: "sensitivity.medium.full",
                Sensitivity.HIGH: "sensitivity.high.full",
            }[self]
        )

    @classmethod
    def from_raw(cls, value: str | None) -> Sensitivity:
        if value is not None:
            for member in cls:
                if member.value == value:
                    return member
        return cls.MEDIUM


class AlertMode(str, Enum):
    GENTLE = "gentle"
    GEIGER = "geiger"

    @property
    def display_name(self) -> str:
        return tr(
            {
                AlertMode.GENTLE: "alertMode.gentle",
                AlertMode.GEIGER: "alertMode.geiger",
            }[self]
        )

    @classmethod
    def from_raw(cls, value: str | None) -> AlertMode:
        if value is not None:
            for member in cls:
                if member.value == value:
                    return member
        return cls.GENTLE


@dataclass(frozen=True)
class DetectionSettings:
    pull_hold_time: float
    pull_alert_repeat_interval: float
    zone_exit_grace: float
    # Probability threshold (0..255) above which a segmentation pixel counts as hair.
    hair_pixel_threshold: int
    # Neighborhood radius (in 256x256 mask pixels) sampled around each fingertip.
    hair_hit_radius: int
    # Minimum stride-2 hair samples in that disk to count as touching hair.
    hair_min_neighborhood_hits: int

    @classmethod
    def preset(cls, level: Sensitivity) -> DetectionSettings:
        if level == Sensitivity.LOW:
            return cls(
                pull_hold_time=0.7,
                pull_alert_repeat_interval=4.0,
                zone_exit_grace=0.25,
                hair_pixel_threshold=145,
                hair_hit_radius=6,
                hair_min_neighborhood_hits=6,
            )
        if level == Sensitivity.HIGH:
            return cls(
                pull_hold_time=0.3,
                pull_alert_repeat_interval=2.0,
                zone_exit_grace=0.35,
                hair_pixel_threshold=90,
                hair_hit_radius=10,
                hair_min_neighborhood_hits=3,
            )
        return cls(
            pull_hold_time=0.45,
            pull_alert_repeat_interval=3.0,
            zone_exit_grace=0.3,
            hair_pixel_threshold=115,
            hair_hit_radius=8,
            hair_min_neighborhood_hits=4,
        )


@dataclass
class UserSettings:
    sensitivity: Sensitivity = Sensitivity.MEDIUM
    alert_mode: AlertMode = AlertMode.GENTLE
    auto_save_screenshots: bool = True

    @classmethod
    def load(cls, path: Path | None = None) -> UserSettings:
        target = path or settings_file_path()
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        if not isinstance(data, dict):
            return cls()
        return cls(
            sensitivity=Sensitivity.from_raw(data.get("sensitivity")),
            alert_mode=AlertMode.from_raw(data.get("alert_mode")),
            auto_save_screenshots=bool(data.get("auto_save_screenshots", True)),
        )

    def save(self, path: Path | None = None) -> None:
        target = path or settings_file_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "sensitivity": self.sensitivity.value,
            "alert_mode": self.alert_mode.value,
            "auto_save_screenshots": self.auto_save_screenshots,
        }
        tmp_path = target.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp_path.replace(target)
