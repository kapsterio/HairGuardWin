"""Webcam capture and background detection pipeline with dynamic FPS throttling."""

from __future__ import annotations

import logging
import sys
import threading
import time

import cv2
import numpy as np
from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage

from .alert_manager import AlertManager
from .event_logger import EventLogger
from .pose_analyzer import FrameGeometry, PoseAnalyzer
from .screenshot_service import PullScreenshotService
from .settings import DetectionSettings
from .state_machine import DetectionStateMachine, GuardState

logger = logging.getLogger(__name__)


class CameraController(QObject):
    """Owns webcam capture (`cv2.VideoCapture`) and runs `PoseAnalyzer` +
    `DetectionStateMachine` on a dedicated worker thread.

    Low-CPU invariants (matching macOS HairGuard):
    - Camera stays closed when neither monitoring nor preview is active.
    - Preview active: ~30 FPS video display, 6 FPS full analysis (hand + hair mask).
    - Background monitoring (preview hidden): capture throttles to 6 FPS when a
      hand was seen recently (< 2s) and drops to 2.5 FPS during idle, using
      Hand-First inference (skips hair segmentation when no hand is detected).
    - Frames are kept unmirrored so overlay markers and saved screenshots align
      with detection coordinates.
    """

    frame_ready = Signal(QImage)
    geometry_updated = Signal(object)  # FrameGeometry | None
    video_dimensions_changed = Signal(int, int)
    guard_state_changed = Signal(object)  # GuardState
    camera_error_changed = Signal(bool, str)
    models_missing = Signal(list)
    _pull_alert_requested = Signal()
    _screenshot_requested = Signal(object, object, object)  # np.ndarray, FrameGeometry, GuardState

    PREVIEW_CAPTURE_FPS = 30.0
    ACTIVE_ANALYSIS_INTERVAL = 1.0 / 6.0
    IDLE_ANALYSIS_INTERVAL = 1.0 / 2.5
    IDLE_COOLDOWN_DURATION = 2.0

    def __init__(
        self,
        settings: DetectionSettings,
        auto_save_screenshots: bool = True,
    ) -> None:
        super().__init__()
        self.state_machine = DetectionStateMachine(settings)

        self._lock = threading.Lock()
        self._wakeup = threading.Event()
        self._stop_requested = False

        # State flags mirrored safely between main thread and worker thread.
        self._monitoring_requested = False
        self._preview_requested = False
        self._auto_save_screenshots = auto_save_screenshots
        self._pending_settings: DetectionSettings | None = None
        self._reset_detection_requested = False

        self._video_dims: tuple[int, int] | None = None
        self._camera_denied = False

        # Marshal alerts and screenshot compositing onto the Qt main thread.
        self._pull_alert_requested.connect(self._on_pull_alert_main)
        self._screenshot_requested.connect(self._on_screenshot_main)

        self.state_machine.on_pull_alert = self._pull_alert_requested.emit
        self.state_machine.on_pull_ended = self._on_pull_ended
        self.state_machine.on_state_change = self.guard_state_changed.emit

        self._worker = threading.Thread(
            target=self._run_loop, name="hairguard.camera.worker", daemon=True
        )
        self._worker.start()

    @property
    def camera_denied(self) -> bool:
        return self._camera_denied

    def update_settings(self, settings: DetectionSettings) -> None:
        with self._lock:
            self._pending_settings = settings
        self._wakeup.set()

    def set_auto_save_screenshots(self, enabled: bool) -> None:
        with self._lock:
            self._auto_save_screenshots = enabled

    def set_monitoring(self, enabled: bool) -> None:
        with self._lock:
            self._monitoring_requested = enabled
            if not enabled:
                self._reset_detection_requested = True
        if not enabled:
            self.geometry_updated.emit(None)
        self._wakeup.set()

    def set_preview_active(self, enabled: bool) -> None:
        with self._lock:
            self._preview_requested = enabled
        if not enabled:
            self.geometry_updated.emit(None)
        self._wakeup.set()

    def shutdown(self) -> None:
        with self._lock:
            self._stop_requested = True
            self._monitoring_requested = False
            self._preview_requested = False
        self._wakeup.set()
        if self._worker.is_alive():
            self._worker.join(timeout=2.0)

    def _on_pull_alert_main(self) -> None:
        AlertManager.shared().fire_pull_alert()

    def _on_pull_ended(self, duration: float) -> None:
        EventLogger.shared().log("pull", duration)

    def _on_screenshot_main(
        self,
        rgb_frame: np.ndarray,
        geometry: FrameGeometry,
        state: GuardState,
    ) -> None:
        with self._lock:
            if not (self._monitoring_requested and self._auto_save_screenshots):
                return
        PullScreenshotService.shared().capture(rgb_frame, geometry, state)

    def _open_camera(self) -> cv2.VideoCapture | None:
        backends = (
            [cv2.CAP_DSHOW, cv2.CAP_MSMF, cv2.CAP_ANY]
            if sys.platform == "win32"
            else [cv2.CAP_ANY]
        )
        for backend in backends:
            cap = cv2.VideoCapture(0, backend)
            if cap.isOpened():
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
                cap.set(cv2.CAP_PROP_FPS, 30)
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                return cap
            cap.release()
        return None

    def _run_loop(self) -> None:
        analyzer: PoseAnalyzer | None = None
        cap: cv2.VideoCapture | None = None
        last_analysis_time = 0.0
        last_hand_seen_time = 0.0
        models_notified = False

        try:
            while True:
                with self._lock:
                    if self._stop_requested:
                        break
                    monitoring = self._monitoring_requested
                    preview = self._preview_requested
                    auto_save = self._auto_save_screenshots
                    if self._pending_settings is not None:
                        self.state_machine.settings = self._pending_settings
                        self._pending_settings = None
                    if self._reset_detection_requested:
                        self._reset_detection_requested = False
                        self.state_machine.reset()
                        if analyzer is not None:
                            analyzer.reset()
                        last_analysis_time = 0.0
                        last_hand_seen_time = 0.0

                should_run = monitoring or preview
                if not should_run:
                    if cap is not None:
                        cap.release()
                        cap = None
                    self._wakeup.wait(timeout=0.5)
                    self._wakeup.clear()
                    continue

                if cap is None:
                    cap = self._open_camera()
                    if cap is None:
                        if not self._camera_denied:
                            self._camera_denied = True
                            self.camera_error_changed.emit(
                                True,
                                "无法打开摄像头，请检查摄像头连接或 Windows 隐私设置中的摄像头权限。",
                            )
                        self._wakeup.wait(timeout=2.0)
                        self._wakeup.clear()
                        continue
                    if self._camera_denied:
                        self._camera_denied = False
                        self.camera_error_changed.emit(False, "")

                if monitoring and analyzer is None:
                    analyzer = PoseAnalyzer()
                    if analyzer.missing_models and not models_notified:
                        models_notified = True
                        self.models_missing.emit(list(analyzer.missing_models))

                loop_start = time.monotonic()
                ok, bgr_frame = cap.read()
                if not ok or bgr_frame is None:
                    logger.warning("Camera frame read failed; reopening device.")
                    cap.release()
                    cap = None
                    self._wakeup.wait(timeout=0.5)
                    self._wakeup.clear()
                    continue

                h, w = bgr_frame.shape[:2]
                if self._video_dims != (w, h):
                    self._video_dims = (w, h)
                    self.video_dimensions_changed.emit(w, h)

                rgb_frame = cv2.cvtColor(bgr_frame, cv2.COLOR_BGR2RGB)

                if preview:
                    qimg = QImage(
                        rgb_frame.data,
                        w,
                        h,
                        w * 3,
                        QImage.Format.Format_RGB888,
                    ).copy()
                    self.frame_ready.emit(qimg)

                now = time.monotonic()
                if monitoring and analyzer is not None:
                    recently_active = preview or ((now - last_hand_seen_time) < self.IDLE_COOLDOWN_DURATION)
                    target_interval = (
                        self.ACTIVE_ANALYSIS_INTERVAL
                        if recently_active
                        else self.IDLE_ANALYSIS_INTERVAL
                    )
                    if (now - last_analysis_time) >= target_interval:
                        last_analysis_time = now
                        result = analyzer.analyze(
                            rgb_frame,
                            always_segment_hair=preview,
                            settings=self.state_machine.settings,
                        )
                        if result.has_hands:
                            last_hand_seen_time = now

                        was_pulling = self.state_machine.state == GuardState.PULLING
                        self.state_machine.update(result.zone, now=now)
                        new_state = self.state_machine.state
                        did_start_pulling = (not was_pulling) and (new_state == GuardState.PULLING)

                        if preview and result.geometry is not None:
                            self.geometry_updated.emit(result.geometry)

                        if did_start_pulling and auto_save and result.geometry is not None:
                            self._screenshot_requested.emit(
                                rgb_frame.copy(),
                                result.geometry,
                                new_state,
                            )

                # Pace the loop: 30 FPS when preview is open, else match analysis cadence.
                if preview:
                    target_period = 1.0 / self.PREVIEW_CAPTURE_FPS
                else:
                    recently_active = (time.monotonic() - last_hand_seen_time) < self.IDLE_COOLDOWN_DURATION
                    target_period = (
                        self.ACTIVE_ANALYSIS_INTERVAL
                        if recently_active
                        else self.IDLE_ANALYSIS_INTERVAL
                    )

                elapsed = time.monotonic() - loop_start
                sleep_time = target_period - elapsed
                if sleep_time > 0.002:
                    self._wakeup.wait(timeout=sleep_time)
                    self._wakeup.clear()
        finally:
            if cap is not None:
                cap.release()
            if analyzer is not None:
                analyzer.close()
