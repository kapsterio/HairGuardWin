"""Windows screen lock / unlock observer via WTSRegisterSessionNotification."""

from __future__ import annotations

import ctypes
import logging
import sys
from typing import Callable

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication

logger = logging.getLogger(__name__)

WM_WTSSESSION_CHANGE = 0x02B1
WTS_SESSION_LOCK = 0x7
WTS_SESSION_UNLOCK = 0x8
NOTIFY_FOR_THIS_SESSION = 0


class _WinSessionEventFilter(QAbstractNativeEventFilter):
    def __init__(
        self,
        on_lock: Callable[[], None],
        on_unlock: Callable[[], None],
    ) -> None:
        super().__init__()
        self._on_lock = on_lock
        self._on_unlock = on_unlock

    def nativeEventFilter(self, event_type, message):  # type: ignore[override]
        if sys.platform != "win32":
            return False, 0
        if bytes(event_type) != b"windows_generic_MSG":
            return False, 0
        try:
            from ctypes import wintypes

            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_WTSSESSION_CHANGE:
                if msg.wParam == WTS_SESSION_LOCK:
                    self._on_lock()
                elif msg.wParam == WTS_SESSION_UNLOCK:
                    self._on_unlock()
        except Exception:
            pass
        return False, 0


class ScreenLockObserver:
    """Watches Windows session lock/unlock events so monitoring auto-pauses
    while the workstation is locked and resumes on unlock.

    Safely no-ops on non-Windows platforms.
    """

    def __init__(self) -> None:
        self.on_lock: Callable[[], None] | None = None
        self.on_unlock: Callable[[], None] | None = None
        self._hwnd: int | None = None
        self._filter: _WinSessionEventFilter | None = None

    def start(self, hwnd: int) -> None:
        if sys.platform != "win32" or hwnd <= 0:
            return
        if self._hwnd is not None:
            return

        try:
            wtsapi32 = ctypes.windll.wtsapi32
            if not wtsapi32.WTSRegisterSessionNotification(hwnd, NOTIFY_FOR_THIS_SESSION):
                logger.warning("WTSRegisterSessionNotification failed for hwnd=%s", hwnd)
                return
        except Exception as exc:
            logger.warning("Failed to register WTS session notification: %s", exc)
            return

        self._hwnd = hwnd
        self._filter = _WinSessionEventFilter(
            on_lock=lambda: self.on_lock() if self.on_lock else None,
            on_unlock=lambda: self.on_unlock() if self.on_unlock else None,
        )
        app = QCoreApplication.instance()
        if app is not None:
            app.installNativeEventFilter(self._filter)

    def stop(self) -> None:
        if self._filter is not None:
            app = QCoreApplication.instance()
            if app is not None:
                app.removeNativeEventFilter(self._filter)
            self._filter = None

        if sys.platform == "win32" and self._hwnd is not None:
            try:
                ctypes.windll.wtsapi32.WTSUnRegisterSessionNotification(self._hwnd)
            except Exception:
                pass
            self._hwnd = None
