"""Webcam capture and background detection pipeline with dynamic FPS throttling."""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
import time

import cv2
import numpy as np
from PySide6.QtCore import QObject, QTimer, Qt, Signal, Slot
from PySide6.QtGui import QImage

try:
    from PySide6.QtMultimedia import (
        QCamera,
        QMediaCaptureSession,
        QMediaDevices,
        QVideoFrame,
        QVideoSink,
    )

    HAS_QT_MULTIMEDIA = True
except Exception:  # pragma: no cover - optional fallback if QtMultimedia missing
    HAS_QT_MULTIMEDIA = False

from .alert_manager import AlertManager
from .event_logger import EventLogger
from .pose_analyzer import FrameGeometry, PoseAnalyzer
from .screenshot_service import PullScreenshotService
from .settings import DetectionSettings
from .state_machine import DetectionStateMachine, GuardState

logger = logging.getLogger(__name__)


def _qimage_to_rgb_array(qimg: QImage) -> np.ndarray:
    """Convert any QImage into a detached contiguous (H, W, 3) uint8 RGB array."""
    rgb = qimg.convertToFormat(QImage.Format.Format_RGB888)
    w = rgb.width()
    h = rgb.height()
    bpl = rgb.bytesPerLine()
    buf = np.frombuffer(rgb.constBits(), dtype=np.uint8)
    return buf[: h * bpl].reshape((h, bpl))[:, : w * 3].reshape((h, w, 3)).copy()


class CameraController(QObject):
    """Owns webcam capture and runs `PoseAnalyzer` + `DetectionStateMachine`
    on a dedicated worker thread.

    On Windows, prefers `PySide6.QtMultimedia.QCamera` (which uses the native
    Windows Media Foundation / Camera FrameServer stack, matching the built-in
    Windows Camera app and VM virtual webcams like Parallels FaceTime Camera),
    with automatic fallback to `cv2.VideoCapture` (`MSMF` -> `DSHOW` MJPG ->
    `DSHOW` native) verified to deliver non-black frames.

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
    QT_CAMERA_STARTUP_TIMEOUT_MS = 4000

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

        # Shared state between QtMultimedia main-thread sink and worker thread.
        self._use_qt_camera = HAS_QT_MULTIMEDIA
        self._pending_qt_rgb_frame: tuple[np.ndarray, bool] | None = None
        self._analysis_busy = False
        self._last_hand_seen_time = 0.0
        self._last_qt_analysis_submit = 0.0
        self._qt_received_nonblack = False

        self._video_dims: tuple[int, int] | None = None
        self._camera_denied = False

        self._qt_camera: QCamera | None = None
        self._qt_session: QMediaCaptureSession | None = None
        self._qt_sink: QVideoSink | None = None
        self._qt_watchdog: QTimer | None = None

        if self._use_qt_camera:
            self._qt_sink = QVideoSink(self)
            self._qt_sink.videoFrameChanged.connect(self._on_qt_video_frame)
            self._qt_session = QMediaCaptureSession(self)
            self._qt_session.setVideoSink(self._qt_sink)
            self._qt_watchdog = QTimer(self)
            self._qt_watchdog.setSingleShot(True)
            self._qt_watchdog.timeout.connect(self._on_qt_camera_watchdog)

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
                self._pending_qt_rgb_frame = None
        if not enabled:
            self.geometry_updated.emit(None)
        self._sync_qt_camera()
        self._wakeup.set()

    def set_preview_active(self, enabled: bool) -> None:
        with self._lock:
            self._preview_requested = enabled
        if not enabled:
            self.geometry_updated.emit(None)
        self._sync_qt_camera()
        self._wakeup.set()

    def shutdown(self) -> None:
        with self._lock:
            self._stop_requested = True
            self._monitoring_requested = False
            self._preview_requested = False
            self._pending_qt_rgb_frame = None
        self._stop_qt_camera()
        self._wakeup.set()
        if self._worker.is_alive():
            self._worker.join(timeout=2.0)

    # ------------------------------------------------------------------
    # QtMultimedia primary capture path (native Windows Media Foundation)
    # ------------------------------------------------------------------

    def _sync_qt_camera(self) -> None:
        with self._lock:
            if not self._use_qt_camera or self._stop_requested:
                should_run = False
            else:
                should_run = self._monitoring_requested or self._preview_requested

        if should_run:
            if self._qt_camera is None:
                self._start_qt_camera()
        else:
            self._stop_qt_camera()

    def _start_qt_camera(self) -> None:
        if not HAS_QT_MULTIMEDIA or self._qt_session is None:
            self._fallback_to_opencv("QtMultimedia unavailable")
            return

        devices = QMediaDevices.videoInputs()
        logger.info(
            "QtMultimedia found %d camera device(s): %s",
            len(devices),
            [d.description() for d in devices],
        )
        if not devices:
            self._fallback_to_opencv("QtMultimedia found no video inputs")
            return

        default_dev = QMediaDevices.defaultVideoInput()
        chosen = default_dev if not default_dev.isNull() else devices[0]
        logger.info("Starting QtMultimedia QCamera on device: %s", chosen.description())

        self._qt_received_nonblack = False
        camera = QCamera(chosen, self)
        camera.errorOccurred.connect(self._on_qt_camera_error)
        self._qt_session.setCamera(camera)
        self._qt_camera = camera
        camera.start()

        if self._qt_watchdog is not None:
            self._qt_watchdog.start(self.QT_CAMERA_STARTUP_TIMEOUT_MS)

    def _stop_qt_camera(self) -> None:
        if self._qt_watchdog is not None:
            self._qt_watchdog.stop()
        if self._qt_camera is not None:
            cam = self._qt_camera
            self._qt_camera = None
            try:
                cam.stop()
                if self._qt_session is not None:
                    self._qt_session.setCamera(None)
                cam.deleteLater()
            except Exception:
                pass

    def _fallback_to_opencv(self, reason: str) -> None:
        logger.warning("Switching from QtMultimedia to OpenCV capture (%s).", reason)
        self._stop_qt_camera()
        with self._lock:
            self._use_qt_camera = False
            self._pending_qt_rgb_frame = None
        self._wakeup.set()

    @Slot()
    def _on_qt_camera_watchdog(self) -> None:
        if self._qt_camera is not None and not self._qt_received_nonblack:
            self._fallback_to_opencv("QCamera produced no non-black frames within timeout")

    def _on_qt_camera_error(self, error, error_string: str) -> None:
        logger.warning("QCamera error (%s): %s", error, error_string)
        self._fallback_to_opencv(f"QCamera error: {error_string}")

    def _on_qt_video_frame(self, video_frame: QVideoFrame) -> None:
        with self._lock:
            if not self._use_qt_camera or self._stop_requested:
                return
            monitoring = self._monitoring_requested
            preview = self._preview_requested
            busy = self._analysis_busy
            last_hand = self._last_hand_seen_time

        if not (monitoring or preview) or not video_frame.isValid():
            return

        now = time.monotonic()
        recently_active = preview or ((now - last_hand) < self.IDLE_COOLDOWN_DURATION)
        target_interval = (
            self.ACTIVE_ANALYSIS_INTERVAL if recently_active else self.IDLE_ANALYSIS_INTERVAL
        )
        want_analysis = (
            monitoring and (not busy) and ((now - self._last_qt_analysis_submit) >= target_interval)
        )

        # In background tray mode (preview=False), drop unneeded frames before pixel conversion.
        if not preview and not want_analysis and self._qt_received_nonblack:
            return

        qimg = video_frame.toImage()
        if qimg.isNull():
            return

        if qimg.width() > 960:
            qimg = qimg.scaledToWidth(640, Qt.TransformationMode.SmoothTransformation)

        if not self._qt_received_nonblack:
            probe_rgb = _qimage_to_rgb_array(qimg)
            max_px = int(probe_rgb.max()) if probe_rgb.size > 0 else 0
            if max_px == 0:
                # Still warming up (e.g. Mac FaceTime green LED powering on); wait for real pixels.
                return
            self._qt_received_nonblack = True
            if self._qt_watchdog is not None:
                self._qt_watchdog.stop()
            logger.info(
                "QtMultimedia first live frame received: %dx%d (max_pixel=%d)",
                qimg.width(),
                qimg.height(),
                max_px,
            )
            if self._camera_denied:
                self._camera_denied = False
                self.camera_error_changed.emit(False, "")
        else:
            probe_rgb = None

        w, h = qimg.width(), qimg.height()
        if self._video_dims != (w, h):
            self._video_dims = (w, h)
            self.video_dimensions_changed.emit(w, h)

        if preview:
            self.frame_ready.emit(qimg)

        if want_analysis:
            rgb_frame = probe_rgb if probe_rgb is not None else _qimage_to_rgb_array(qimg)
            self._last_qt_analysis_submit = now
            with self._lock:
                self._pending_qt_rgb_frame = (rgb_frame, preview)
                self._analysis_busy = True
            self._wakeup.set()

    # ------------------------------------------------------------------
    # Main-thread alert & screenshot slots
    # ------------------------------------------------------------------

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

    # ------------------------------------------------------------------
    # OpenCV fallback capture + worker inference loop
    # ------------------------------------------------------------------

    @staticmethod
    def _probe_capture(cap: cv2.VideoCapture, attempts: int = 25) -> np.ndarray | None:
        """Verify the opened capture device delivers a non-empty, non-black frame."""
        saw_black_frame = False
        for _ in range(attempts):
            ok, frame = cap.read()
            if ok and frame is not None and frame.size > 0:
                if int(frame.max()) > 0:
                    return frame
                saw_black_frame = True
            time.sleep(0.06)
        if saw_black_frame:
            logger.warning("Capture device returned only all-zero black frames during probe.")
        return None

    def _open_camera_opencv(self) -> tuple[cv2.VideoCapture, np.ndarray] | None:
        backends = (
            [
                (cv2.CAP_MSMF, "MSMF"),
                (cv2.CAP_DSHOW, "DSHOW"),
                (cv2.CAP_ANY, "ANY"),
            ]
            if sys.platform == "win32"
            else [(cv2.CAP_ANY, "ANY")]
        )
        device_indices = (0, 1) if sys.platform == "win32" else (0,)
        mjpg_fourcc = cv2.VideoWriter_fourcc(*"MJPG")

        for index in device_indices:
            for backend, backend_name in backends:
                modes = ("mjpg_640", "640", "native") if backend_name == "DSHOW" else ("640", "native")
                for mode in modes:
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
                        break

                    if mode == "mjpg_640":
                        cap.set(cv2.CAP_PROP_FOURCC, mjpg_fourcc)
                        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
                        cap.set(cv2.CAP_PROP_FPS, 30)
                    elif mode == "640":
                        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
                        cap.set(cv2.CAP_PROP_FPS, 30)
                        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

                    first_frame = self._probe_capture(cap)
                    if first_frame is not None:
                        logger.info(
                            "Opened OpenCV camera index=%s backend=%s mode=%s shape=%s max_px=%d",
                            index,
                            backend_name,
                            mode,
                            first_frame.shape,
                            int(first_frame.max()),
                        )
                        return cap, first_frame

                    logger.warning(
                        "OpenCV camera index=%s backend=%s (%s) produced no live frames.",
                        index,
                        backend_name,
                        mode,
                    )
                    cap.release()
        return None

    def _run_analysis_step(
        self,
        analyzer: PoseAnalyzer,
        rgb_frame: np.ndarray,
        preview: bool,
        auto_save: bool,
        now: float,
    ) -> None:
        result = analyzer.analyze(
            rgb_frame,
            always_segment_hair=preview,
            settings=self.state_machine.settings,
        )
        if result.has_hands:
            with self._lock:
                self._last_hand_seen_time = now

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

    def _run_loop(self) -> None:
        com_initialized = False
        if sys.platform == "win32":
            try:
                hr = ctypes.windll.ole32.CoInitializeEx(None, 0x0)
                com_initialized = hr in (0, 1)
            except Exception:
                pass

        analyzer: PoseAnalyzer | None = None
        cap: cv2.VideoCapture | None = None
        pending_first_frame: np.ndarray | None = None
        last_analysis_time = 0.0
        models_notified = False
        consecutive_read_failures = 0

        try:
            while True:
                with self._lock:
                    if self._stop_requested:
                        break
                    use_qt = self._use_qt_camera
                    qt_item = self._pending_qt_rgb_frame
                    self._pending_qt_rgb_frame = None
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
                        self._last_hand_seen_time = 0.0

                # Path A: QtMultimedia is driving camera capture on the Qt thread;
                # worker thread only runs MediaPipe inference on submitted frames.
                if use_qt:
                    if cap is not None:
                        cap.release()
                        cap = None
                        pending_first_frame = None

                    if monitoring and analyzer is None:
                        analyzer = PoseAnalyzer()
                        if analyzer.missing_models and not models_notified:
                            models_notified = True
                            self.models_missing.emit(list(analyzer.missing_models))

                    if qt_item is not None and monitoring and analyzer is not None:
                        rgb_frame, frame_preview = qt_item
                        try:
                            self._run_analysis_step(
                                analyzer=analyzer,
                                rgb_frame=rgb_frame,
                                preview=frame_preview,
                                auto_save=auto_save,
                                now=time.monotonic(),
                            )
                        finally:
                            with self._lock:
                                self._analysis_busy = False
                        continue
                    else:
                        with self._lock:
                            self._analysis_busy = False
                        self._wakeup.wait(timeout=0.5)
                        self._wakeup.clear()
                        continue

                # Path B: OpenCV fallback capture loop.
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
                    opened = self._open_camera_opencv()
                    if opened is None:
                        if not self._camera_denied:
                            self._camera_denied = True
                            self.camera_error_changed.emit(
                                True,
                                "无法读取摄像头画面（摄像头未就绪、被其他应用占用或权限受限）。\n"
                                "1. 请先关闭 Windows「相机」等正在占用摄像头的应用；\n"
                                "2. 检查 Windows「设置 > 隐私和安全性 > 摄像头 > 允许桌面应用访问摄像头」是否开启。",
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

                if not ok or bgr_frame is None or bgr_frame.size == 0 or int(bgr_frame.max()) == 0:
                    consecutive_read_failures += 1
                    if consecutive_read_failures >= 15:
                        logger.warning(
                            "OpenCV camera read failed or stayed black (%d); reopening device.",
                            consecutive_read_failures,
                        )
                        cap.release()
                        cap = None
                        if not self._camera_denied:
                            self._camera_denied = True
                            self.camera_error_changed.emit(
                                True,
                                "摄像头画面全黑或读取中断，正在尝试重新连接…\n"
                                "请确认未同时打开 Windows「相机」应用占用摄像头。",
                            )
                    self._wakeup.wait(timeout=0.1)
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
                        int(rgb_frame.strides[0]),
                        QImage.Format.Format_RGB888,
                    ).copy()
                    self.frame_ready.emit(qimg)

                now = time.monotonic()
                if monitoring and analyzer is not None:
                    with self._lock:
                        last_hand = self._last_hand_seen_time
                    recently_active = preview or ((now - last_hand) < self.IDLE_COOLDOWN_DURATION)
                    target_interval = (
                        self.ACTIVE_ANALYSIS_INTERVAL
                        if recently_active
                        else self.IDLE_ANALYSIS_INTERVAL
                    )
                    if (now - last_analysis_time) >= target_interval:
                        last_analysis_time = now
                        self._run_analysis_step(
                            analyzer=analyzer,
                            rgb_frame=rgb_frame,
                            preview=preview,
                            auto_save=auto_save,
                            now=now,
                        )

                # Pace the loop: 30 FPS when preview is open, else match analysis cadence.
                if preview:
                    target_period = 1.0 / self.PREVIEW_CAPTURE_FPS
                else:
                    with self._lock:
                        last_hand = self._last_hand_seen_time
                    recently_active = (time.monotonic() - last_hand) < self.IDLE_COOLDOWN_DURATION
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
