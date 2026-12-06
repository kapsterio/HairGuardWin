"""Hair segmentation + hand landmark analysis using MediaPipe Tasks.

Coordinate convention:
- All normalized points `(x, y)` in `HandSample` and `HairMask` use a top-left
  origin (`x` right in [0, 1], `y` down in [0, 1]), matching MediaPipe, OpenCV,
  and Qt painting coordinates directly.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import logging
import time
from typing import Sequence

import numpy as np

from .paths import HAIR_SEGMENTER_FILENAME, HAND_LANDMARKER_FILENAME, locate_model
from .settings import DetectionSettings, Sensitivity
from .state_machine import HandZone

logger = logging.getLogger(__name__)

# MediaPipe Selfie Multiclass 256x256 class index for hair.
HAIR_CLASS_INDEX = 1
# Max long-edge dimension fed into the 256x256 hair segmenter so MediaPipe does
# not upsample its 256x256 confidence mask back to full webcam resolution.
HAIR_SEGMENTER_MAX_DIM = 256


@lru_cache(maxsize=16)
def _get_overlay_lut(is_pulling: bool, pixel_threshold: int) -> np.ndarray:
    """Build and cache a (256, 4) uint8 RGBA lookup table with threshold baked in."""
    max_alpha = 150 if is_pulling else 120
    # Orange (255, 130, 0) when idle, red (255, 45, 45) when pulling.
    r_val = 255
    g_val = 45 if is_pulling else 130
    b_val = 45 if is_pulling else 0

    lut = np.zeros((256, 4), dtype=np.uint8)
    values = np.arange(256, dtype=np.int32)
    alpha = (values * max_alpha) // 255
    lut[:, 0] = r_val
    lut[:, 1] = g_val
    lut[:, 2] = b_val
    lut[:, 3] = alpha.astype(np.uint8)
    if pixel_threshold > 0:
        cutoff = min(256, int(pixel_threshold))
        lut[:cutoff] = 0
    return lut


@dataclass(frozen=True)
class HairMask:
    """Per-frame 2D hair probability mask (uint8 0..255, row-major top-left)."""

    values: np.ndarray  # shape (height, width), dtype uint8
    pixel_threshold: int
    hit_radius: int
    min_neighborhood_hits: int

    @property
    def height(self) -> int:
        return int(self.values.shape[0])

    @property
    def width(self) -> int:
        return int(self.values.shape[1])

    @staticmethod
    def is_point_in_hair_zone(
        point: tuple[float, float],
        mask: np.ndarray,
        pixel_threshold: int,
        hit_radius: int,
        min_neighborhood_hits: int,
    ) -> bool:
        """Check whether `point` (normalized top-left x, y) has at least
        `min_neighborhood_hits` stride-2 hair pixels within a disk of radius
        `hit_radius` in `mask`.
        """
        if mask.ndim != 2:
            return False
        height, width = mask.shape
        if width <= 0 or height <= 0:
            return False

        cx = int(point[0] * width)
        cy = int(point[1] * height)
        r = hit_radius
        r2 = r * r

        min_x = max(0, cx - r)
        max_x = min(width - 1, cx + r)
        min_y = max(0, cy - r)
        max_y = min(height - 1, cy + r)
        if min_x > max_x or min_y > max_y:
            return False

        hits = 0
        for y in range(min_y, max_y + 1, 2):
            dy = y - cy
            dy2 = dy * dy
            row = mask[y]
            for x in range(min_x, max_x + 1, 2):
                dx = x - cx
                if dx * dx + dy2 <= r2 and int(row[x]) >= pixel_threshold:
                    hits += 1
                    if hits >= min_neighborhood_hits:
                        return True
        return False

    def is_in_hair_zone(self, point: tuple[float, float]) -> bool:
        return self.is_point_in_hair_zone(
            point,
            self.values,
            pixel_threshold=self.pixel_threshold,
            hit_radius=self.hit_radius,
            min_neighborhood_hits=self.min_neighborhood_hits,
        )

    def make_overlay_rgba(self, is_pulling: bool) -> np.ndarray:
        """Return a contiguous (H, W, 4) uint8 straight-alpha RGBA overlay image."""
        lut = _get_overlay_lut(is_pulling, self.pixel_threshold)
        return np.ascontiguousarray(lut[self.values])


@dataclass(frozen=True)
class HandSample:
    """One detected hand as finger joint chains (knuckle -> fingertip) in
    normalized top-left coordinates.
    """

    wrist: tuple[float, float]
    thumb: tuple[tuple[float, float], ...]
    index: tuple[tuple[float, float], ...]
    middle: tuple[tuple[float, float], ...]
    ring: tuple[tuple[float, float], ...]
    little: tuple[tuple[float, float], ...]

    @property
    def finger_chains(self) -> tuple[tuple[tuple[float, float], ...], ...]:
        return (self.thumb, self.index, self.middle, self.ring, self.little)

    @property
    def fingertips(self) -> list[tuple[float, float]]:
        return [chain[-1] for chain in self.finger_chains if chain]


@dataclass(frozen=True)
class FrameGeometry:
    hair_mask: HairMask | None
    hands: tuple[HandSample, ...]


@dataclass(frozen=True)
class AnalysisResult:
    zone: HandZone
    has_hands: bool
    geometry: FrameGeometry | None


def classify_zone(frame: FrameGeometry) -> HandZone:
    if frame.hair_mask is None:
        return HandZone.NONE
    for hand in frame.hands:
        for point in hand.fingertips:
            if frame.hair_mask.is_in_hair_zone(point):
                return HandZone.HAIR
    return HandZone.NONE


class PoseAnalyzer:
    """Runs MediaPipe HandLandmarker (max 1 hand) and ImageSegmenter
    (Selfie Multiclass 256x256, hair channel) on RGB frames.

    In background mode (`always_segment_hair=False`), uses Hand-First
    inference: hair segmentation is skipped completely when no hand is present.
    """

    def __init__(self) -> None:
        self._mp = None
        self._cv2 = None
        self._hand_landmarker = None
        self._hair_segmenter = None
        self._last_timestamp_ms: int = 0
        self.missing_models: list[str] = []
        self._init_models()

    @property
    def is_ready(self) -> bool:
        return self._hand_landmarker is not None and self._hair_segmenter is not None

    def _init_models(self) -> None:
        try:
            import mediapipe as mp
            from mediapipe.tasks import python as mp_python
            from mediapipe.tasks.python import vision as mp_vision
        except Exception as exc:  # pragma: no cover - runtime dependency
            logger.error("Failed to import mediapipe: %s", exc)
            return

        self._mp = mp
        try:
            import cv2

            self._cv2 = cv2
        except Exception:  # pragma: no cover - optional in headless test envs
            self._cv2 = None

        hand_path = locate_model(HAND_LANDMARKER_FILENAME)
        if hand_path is None:
            self.missing_models.append(HAND_LANDMARKER_FILENAME)
            logger.warning("Hand landmarker model not found: %s", HAND_LANDMARKER_FILENAME)
        else:
            hand_options = mp_vision.HandLandmarkerOptions(
                base_options=mp_python.BaseOptions(model_asset_path=str(hand_path)),
                running_mode=mp_vision.RunningMode.VIDEO,
                num_hands=1,
                min_hand_detection_confidence=0.35,
                min_hand_presence_confidence=0.35,
                min_tracking_confidence=0.35,
            )
            self._hand_landmarker = mp_vision.HandLandmarker.create_from_options(hand_options)

        hair_path = locate_model(HAIR_SEGMENTER_FILENAME)
        if hair_path is None:
            self.missing_models.append(HAIR_SEGMENTER_FILENAME)
            logger.warning("Hair segmenter model not found: %s", HAIR_SEGMENTER_FILENAME)
        else:
            hair_options = mp_vision.ImageSegmenterOptions(
                base_options=mp_python.BaseOptions(model_asset_path=str(hair_path)),
                running_mode=mp_vision.RunningMode.IMAGE,
                output_category_mask=False,
                output_confidence_masks=True,
            )
            self._hair_segmenter = mp_vision.ImageSegmenter.create_from_options(hair_options)

    def _next_timestamp_ms(self, timestamp_ms: int | None) -> int:
        ts_ms = int(time.monotonic() * 1000) if timestamp_ms is None else int(timestamp_ms)
        if ts_ms <= self._last_timestamp_ms:
            ts_ms = self._last_timestamp_ms + 1
        self._last_timestamp_ms = ts_ms
        return ts_ms

    def analyze(
        self,
        rgb_frame: np.ndarray,
        always_segment_hair: bool = True,
        settings: DetectionSettings | None = None,
        timestamp_ms: int | None = None,
    ) -> AnalysisResult:
        active_settings = settings or DetectionSettings.preset(Sensitivity.MEDIUM)
        if self._mp is None or self._hand_landmarker is None:
            return AnalysisResult(
                zone=HandZone.NONE,
                has_hands=False,
                geometry=FrameGeometry(hair_mask=None, hands=()) if always_segment_hair else None,
            )

        mp_image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb_frame)
        ts_ms = self._next_timestamp_ms(timestamp_ms)

        try:
            hand_result = self._hand_landmarker.detect_for_video(mp_image, ts_ms)
        except Exception as exc:
            logger.debug("Hand detection failed: %s", exc)
            return AnalysisResult(
                zone=HandZone.NONE,
                has_hands=False,
                geometry=FrameGeometry(hair_mask=None, hands=()) if always_segment_hair else None,
            )

        hands = self._extract_hands(hand_result.hand_landmarks)

        if always_segment_hair:
            hair_mask = self._segment_hair(rgb_frame, mp_image, active_settings)
            geometry = FrameGeometry(hair_mask=hair_mask, hands=hands)
            return AnalysisResult(
                zone=classify_zone(geometry),
                has_hands=bool(hands),
                geometry=geometry,
            )

        # Background mode (Hand-First): skip hair segmentation if no hand was found.
        if not hands:
            return AnalysisResult(zone=HandZone.NONE, has_hands=False, geometry=None)

        raw_mask = self._segment_hair_raw(rgb_frame, mp_image)
        if raw_mask is None:
            return AnalysisResult(zone=HandZone.NONE, has_hands=True, geometry=None)

        if not self._is_any_fingertip_in_hair(hands, raw_mask, active_settings):
            return AnalysisResult(zone=HandZone.NONE, has_hands=True, geometry=None)

        hair_mask = HairMask(
            values=raw_mask,
            pixel_threshold=active_settings.hair_pixel_threshold,
            hit_radius=active_settings.hair_hit_radius,
            min_neighborhood_hits=active_settings.hair_min_neighborhood_hits,
        )
        return AnalysisResult(
            zone=HandZone.HAIR,
            has_hands=True,
            geometry=FrameGeometry(hair_mask=hair_mask, hands=hands),
        )

    def reset(self) -> None:
        """Preserve monotonic VIDEO timestamps across pause/resume; tracker
        automatically re-detects if the hand is no longer in the prior ROI.
        """

    def close(self) -> None:
        if self._hand_landmarker is not None:
            self._hand_landmarker.close()
            self._hand_landmarker = None
        if self._hair_segmenter is not None:
            self._hair_segmenter.close()
            self._hair_segmenter = None

    def _prepare_hair_mp_image(self, rgb_frame: np.ndarray, fallback_mp_image):
        """Downscale frames larger than HAIR_SEGMENTER_MAX_DIM before segmentation
        so MediaPipe outputs a compact ~256px mask instead of upsampling to full res.
        """
        if self._cv2 is None or self._mp is None:
            return fallback_mp_image
        h, w = rgb_frame.shape[:2]
        long_edge = max(h, w)
        if long_edge <= HAIR_SEGMENTER_MAX_DIM:
            return fallback_mp_image
        scale = HAIR_SEGMENTER_MAX_DIM / float(long_edge)
        new_w = max(1, int(round(w * scale)))
        new_h = max(1, int(round(h * scale)))
        small_rgb = self._cv2.resize(
            rgb_frame,
            (new_w, new_h),
            interpolation=self._cv2.INTER_AREA,
        )
        return self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=small_rgb)

    def _segment_hair_raw(self, rgb_frame: np.ndarray, fallback_mp_image) -> np.ndarray | None:
        if self._hair_segmenter is None:
            return None
        seg_input = self._prepare_hair_mp_image(rgb_frame, fallback_mp_image)
        try:
            seg_result = self._hair_segmenter.segment(seg_input)
        except Exception as exc:
            logger.debug("Hair segmentation failed: %s", exc)
            return None

        masks = seg_result.confidence_masks
        if not masks or len(masks) <= HAIR_CLASS_INDEX:
            return None

        hair_float = masks[HAIR_CLASS_INDEX].numpy_view()
        if hair_float.ndim == 3:
            hair_float = hair_float[:, :, 0]
        return np.ascontiguousarray(np.clip(hair_float * 255.0, 0.0, 255.0).astype(np.uint8))

    def _segment_hair(
        self,
        rgb_frame: np.ndarray,
        fallback_mp_image,
        settings: DetectionSettings,
    ) -> HairMask | None:
        raw_mask = self._segment_hair_raw(rgb_frame, fallback_mp_image)
        if raw_mask is None:
            return None
        return HairMask(
            values=raw_mask,
            pixel_threshold=settings.hair_pixel_threshold,
            hit_radius=settings.hair_hit_radius,
            min_neighborhood_hits=settings.hair_min_neighborhood_hits,
        )

    @staticmethod
    def _is_any_fingertip_in_hair(
        hands: Sequence[HandSample],
        raw_mask: np.ndarray,
        settings: DetectionSettings,
    ) -> bool:
        for hand in hands:
            for tip in hand.fingertips:
                if HairMask.is_point_in_hair_zone(
                    tip,
                    raw_mask,
                    pixel_threshold=settings.hair_pixel_threshold,
                    hit_radius=settings.hair_hit_radius,
                    min_neighborhood_hits=settings.hair_min_neighborhood_hits,
                ):
                    return True
        return False

    @staticmethod
    def _extract_hands(hand_landmarks_list) -> tuple[HandSample, ...]:
        if not hand_landmarks_list:
            return ()
        samples: list[HandSample] = []
        for landmarks in hand_landmarks_list:
            if len(landmarks) < 21:
                continue

            def pt(idx: int) -> tuple[float, float]:
                lm = landmarks[idx]
                return (float(lm.x), float(lm.y))

            samples.append(
                HandSample(
                    wrist=pt(0),
                    thumb=(pt(1), pt(2), pt(3), pt(4)),
                    index=(pt(5), pt(6), pt(7), pt(8)),
                    middle=(pt(9), pt(10), pt(11), pt(12)),
                    ring=(pt(13), pt(14), pt(15), pt(16)),
                    little=(pt(17), pt(18), pt(19), pt(20)),
                )
            )
        return tuple(samples)
