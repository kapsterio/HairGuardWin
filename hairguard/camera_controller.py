"""Webcam capture and background detection pipeline with dynamic FPS throttling."""

from __future__ import annotations

import ctypes
import logging
import os
import sys
import threading
import time

# Disable Media Foundation GPU hardware transforms before importing OpenCV;
# in Windows VMs (Parallels / VMware / VirtualBox / Hyper-V) HW transforms often
# cause CAP_MSMF to hang or return empty frames.
os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")

import cv2
import numpy as np
from PySide6.QtCore import QObject, Signal, Slot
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

    @Slot()
    def _on_pull_alert_main(self) -> None:
        AlertManager.shared().fire_pull_alert()

    def _on_pull_ended(self, duration: float) -> None:
        EventLogger.shared().log("pull", duration)

    @Slot(object, object, object)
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

    @staticmethod
    def _probe_capture(cap: cv2.VideoCapture, attempts: int = 8) -> np.ndarray | None:
        """Verify the opened capture device actually delivers a non-empty frame."""
        for _ in range(attempts):
            ok, frame = cap.read()
            if ok and frame is not None and frame.size > 0:
                return frame
            time.sleep(0.05)
        return None

    def _open_camera(self) -> tuple[cv2.VideoCapture, np.ndarray] | None:
        backends = (
            [
                (cv2.CAP_DSHOW, "DSHOW"),
                (cv2.CAP_MSMF, "MSMF"),
                (cv2.CAP_ANY, "ANY"),
            ]
            if sys.platform == "win32"
            else [(cv2.CAP_ANY, "ANY")]
        )
        device_indices = (0, 1) if sys.platform == "win32" else (0,)

        for index in device_indices:
            for backend, backend_name in backends:
                # Try preferred 640x480@30 first; if the device opens but rejects
                # custom resolution/FPS (common on VM virtual webcams), retry with
                # the camera's native default stream format.
                for request_640x480 in (True, False):
                    try:
                        cap = cv2.VideoCapture(index, backend)
                    except Exception as exc:
                        logger.debug(
                            "VideoCapture(index=%s, backend=%s) raised: %s",
                            index,
                            backend_name,
                            exc,
                        )
                        break

                    if not cap.isOpened():
                        cap.release()
                        # If opening itself failed for this (index, backend),
                        # skipping the native-format retry avoids redundant waits.
                        break

                    if request_640x480:
                        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
                        cap.set(cv2.CAP_PROP_FPS, 30)
                        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

                    first_frame = self._probe_capture(cap)
                    if first_frame is not None:
                        logger.info(
                            "Opened camera index=%s backend=%s mode=%s shape=%s",
                            index,
                            backend_name,
                            "640x480" if request_640x480 else "native",
                            first_frame.shape,
                        )
                        return cap, first_frame

                    logger.warning(
                        "Camera index=%s backend=%s (%s) opened but produced no frames.",
                        index,
                        backend_name,
                        "640x480" if request_640x480 else "native",
                    )
                    cap.release()
        return None

    def _run_loop(self) -> None:
        com_initialized = False
        if sys.platform == "win32":
            try:
                # COINIT_MULTITHREADED = 0x0
                hr = ctypes.windll.ole32.CoInitializeEx(None, 0x0)
                com_initialized = hr in (0, 1)  # S_OK or S_FALSE
            except Exception:
                pass

        analyzer: PoseAnalyzer | None = None
        cap: cv2.VideoCapture | None = None
        pending_first_frame: np.ndarray | None = None
        last_analysis_time = 0.0
        last_hand_seen_time = 0.0
        models_notified = False
        consecutive_read_failures = 0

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
                        pending_first_frame = None
                    self._wakeup.wait(timeout=0.5)
                    self._wakeup.clear()
                    continue

                if cap is None:
                    opened = self._open_camera()
                    if opened is None:
                        if not self._camera_denied:
                            self._camera_denied = True
                            self.camera_error_changed.emit(
                                True,
                                "无法打开摄像头或读取画面。\n"
                                "1. 若在虚拟机中运行，请确认已在虚拟机菜单中将宿主机摄像头连接/共享给 Windows，且 macOS 已授予虚拟机摄像头权限；\n"
                                "2. 请检查 Windows「设置 > 隐私和安全性 > 摄像头」，确保已开启「摄像头访问权限」及「允许桌面应用访问摄像头」。",
                            )
                        self._wakeup.wait(timeout=2.0)
                        self._wakeup.clear()
                        continue
                    cap, pending_first_frame = opened
                    consecutive_read_failures = 0
                    if self._camera_denied:
                        self._camera_denied = False
                        self.camera_error_changed.emit(False, "")

                if monitoring and analyzer is None:
                    analyzer = PoseAnalyzer()
                    if analyzer.missing_models and not models_notified:
                        models_notified = True
                        self.models_missing.emit(list(analyzer.missing_models))

                loop_start = time.monotonic()
                if pending_first_frame is not None:
                    ok, bgr_frame = True, pending_first_frame
                    pending_first_frame = None
                else:
                    ok, bgr_frame = cap.read()

                if not ok or bgr_frame is None or bgr_frame.size == 0:
                    consecutive_read_failures += 1
                    logger.warning(
                        "Camera frame read failed (%d); reopening device.",
                        consecutive_read_failures,
                    )
                    cap.release()
                    cap = None
                    if consecutive_read_failures >= 3 and not self._camera_denied:
                        self._camera_denied = True
                        self.camera_error_changed.emit(
                            True,
                            "摄像头已连接但无法持续读取画面，正在重试…\n"
                            "若在虚拟机中运行，请尝试在虚拟机菜单中断开并重新连接摄像头。",
                        )
                    self._wakeup.wait(timeout=0.5)
                    self._wakeup.clear()
                    continue

                consecutive_read_failures = 0
                if self._camera_denied:
                    self._camera_denied = False
                    self.camera_error_changed.emit(False, "")

                h, w = bgr_frame.shape[:2]
                if w > 960:
                    scale = 640.0 / float(w)
                    new_w = 640
                    new_h = max(1, int(round(h * scale)))
                    bgr_frame = cv2.resize(bgr_frame, (new_w, new_h), interpolation=cv2.INTER_AREA)
                    h, w = new_h, new_w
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
            if com_initialized and sys.platform == "win32":
                try:
                    ctypes.windll.ole32.CoUninitialize()
                except Exception:
                    pass
