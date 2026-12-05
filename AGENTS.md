# HairGuardWin — Agent Guide

HairGuardWin is the Windows 10/11 port of the macOS HairGuard app. It detects hair-pulling (trichotillomania) in real time using the local webcam, MediaPipe HandLandmarker (21 landmarks), and MediaPipe Selfie Multiclass 256×256 hair segmentation. All inference and storage remain 100% on-device.

## Tech Stack

- **Language / Frameworks**: Python 3.10+, PySide6 (Qt6), MediaPipe Tasks Vision, OpenCV (`opencv-python-headless`), NumPy.
- **Packaging**: PyInstaller (`build.ps1`) bundling `models/` and `resources/` into `dist/HairGuard/HairGuard.exe`.
- **Tests**: `pytest` (`tests/`). Core detection modules (`settings.py`, `state_machine.py`, `pose_analyzer.py`, `event_logger.py`) have no Qt dependency so tests run headlessly on any OS.

## Project Layout

- `hairguard/app.py` & `hairguard/__main__.py` — Qt app setup, dark Fusion palette, `QLocalServer` single-instance guard, tray + main window + `ScreenLockObserver` lifecycle.
- `hairguard/app_state.py` — Central `QObject` managing monitoring state, `GuardState`, settings persistence, `CameraController`, and `ScreenLockObserver`.
- `hairguard/settings.py` — `Sensitivity` (low/medium/high), `DetectionSettings.preset()`, and JSON persistence (`%LOCALAPPDATA%\HairGuard\settings.json`).
- `hairguard/state_machine.py` — `GuardState`, `HandZone`, and `DetectionStateMachine` debouncing logic.
- `hairguard/pose_analyzer.py` — `HairMask` (stride-2 disk hit test + RGBA LUT), `HandSample`, `FrameGeometry`, and `PoseAnalyzer` (MediaPipe HandLandmarker + ImageSegmenter).
- `hairguard/camera_controller.py` — Dedicated worker thread owning `cv2.VideoCapture` (DirectShow preferred on Windows), dynamic FPS throttling, and Hand-First background inference.
- `hairguard/overlay_renderer.py` — Shared `QPainter` renderer for hair mask + hand skeleton used by both `CameraWidget` and `PullScreenshotService`.
- `hairguard/event_logger.py` — JSONL store (`%LOCALAPPDATA%\HairGuard\events.jsonl`) with optimistic in-memory updates + async daemon I/O thread.
- `hairguard/screenshot_service.py` — Annotated PNG capture (`%LOCALAPPDATA%\HairGuard\Screenshots\`) with 14-day auto-pruning.
- `hairguard/alert_manager.py` — Sound (`winsound.MessageBeep`), click-through red border flash (`ScreenFlashOverlay`), and tray notification (2.0s rate limit).
- `hairguard/screen_lock_observer.py` — Windows `WTSRegisterSessionNotification` via Qt `QAbstractNativeEventFilter`.
- `hairguard/ui/` — `main_window.py`, `camera_widget.py`, `stats_widget.py`, `screenshots_widget.py`, `tray_icon.py`, `screen_flash_overlay.py`, `icons.py`.

## Key Architecture Invariants

1. **Coordinate System**: All normalized points `(x, y)` use **top-left origin** (`y` down), matching MediaPipe, OpenCV, `HairMask`, and Qt directly. Camera frames are kept **unmirrored**.
2. **Low-CPU Background Monitoring**:
   - Camera opens only when `monitoring` or `preview` is active.
   - Background mode runs Hand-First inference (skips hair segmentation if no hand is detected) and throttles between 6 FPS (hand seen < 2s ago) and 2.5 FPS (idle).
3. **Optimistic In-Memory Updates + Async Disk I/O**: `EventLogger` and `PullScreenshotService` update in-memory lists immediately and offload disk writes/deletes to daemon I/O threads.
4. **Language**: User-facing UI strings are Simplified Chinese; code identifiers and comments are English.
