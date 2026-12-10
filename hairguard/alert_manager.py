"""Three-channel pull alert manager: sound, screen-edge flash, and Windows notification."""

from __future__ import annotations

import sys
import time
from typing import Callable

from PySide6.QtWidgets import QApplication

from .i18n import tr
from .ui.screen_flash_overlay import FlashIntensity, ScreenFlashOverlay


class AlertManager:
    """Fans a detected hair-pulling event out to sound, screen-edge red flash,
    and Windows system tray notification (rate-limited).
    """

    MIN_NOTIFICATION_GAP = 2.0
    _shared: AlertManager | None = None

    def __init__(self) -> None:
        self._last_notification_at = 0.0
        self._notifier: Callable[[str, str], None] | None = None

    @classmethod
    def shared(cls) -> AlertManager:
        if cls._shared is None:
            cls._shared = cls()
        return cls._shared

    def set_notifier(self, notifier: Callable[[str, str], None]) -> None:
        self._notifier = notifier

    def fire_pull_alert(self) -> None:
        self._play_sound()
        ScreenFlashOverlay.shared().flash(intensity=FlashIntensity.STRONG)
        self._notify(tr("alert.pull.title"), tr("alert.pull.body"))

    def _play_sound(self) -> None:
        if sys.platform == "win32":
            try:
                import winsound

                winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
                return
            except Exception:
                pass
        QApplication.beep()

    def _notify(self, title: str, body: str) -> None:
        now = time.monotonic()
        if (now - self._last_notification_at) < self.MIN_NOTIFICATION_GAP:
            return
        self._last_notification_at = now
        if self._notifier is not None:
            self._notifier(title, body)
