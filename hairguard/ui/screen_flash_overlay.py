"""Click-through full-screen colored border flash overlay for Windows."""

from __future__ import annotations

import ctypes
from enum import Enum
import sys

from PySide6.QtCore import QPropertyAnimation, QTimer, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget


class FlashIntensity(str, Enum):
    SOFT = "soft"
    STRONG = "strong"


class ScreenFlashOverlay(QWidget):
    """Shows a brief, click-through red border flash over the primary screen
    as a visual nudge. Runs above normal windows and never steals focus or
    intercepts mouse/keyboard input.
    """

    _shared: ScreenFlashOverlay | None = None

    def __init__(self) -> None:
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._color = QColor(255, 59, 48)
        self._border_width = 18
        self._max_opacity = 0.85

        self._fade_in = QPropertyAnimation(self, b"windowOpacity")
        self._fade_out = QPropertyAnimation(self, b"windowOpacity")
        self._fade_out.finished.connect(self.hide)

        self._hold_timer = QTimer(self)
        self._hold_timer.setSingleShot(True)
        self._hold_timer.timeout.connect(self._start_fade_out)

    @classmethod
    def shared(cls) -> ScreenFlashOverlay:
        if cls._shared is None:
            cls._shared = cls()
        return cls._shared

    def flash(
        self,
        color: QColor | None = None,
        intensity: FlashIntensity = FlashIntensity.STRONG,
    ) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return

        self._color = color or QColor(255, 59, 48)
        self._border_width = 18 if intensity == FlashIntensity.STRONG else 8
        self._max_opacity = 0.85 if intensity == FlashIntensity.STRONG else 0.50
        hold_ms = 500 if intensity == FlashIntensity.STRONG else 300

        self.setGeometry(screen.geometry())
        self._apply_win32_click_through()

        self._fade_in.stop()
        self._fade_out.stop()
        self._hold_timer.stop()

        self.setWindowOpacity(0.0)
        self.show()
        self.raise_()
        self.update()

        self._fade_in.setDuration(150)
        self._fade_in.setStartValue(0.0)
        self._fade_in.setEndValue(self._max_opacity)
        self._fade_in.start()

        self._hold_timer.start(150 + hold_ms)

    def _start_fade_out(self) -> None:
        self._fade_out.setDuration(350)
        self._fade_out.setStartValue(self.windowOpacity())
        self._fade_out.setEndValue(0.0)
        self._fade_out.start()

    def _apply_win32_click_through(self) -> None:
        if sys.platform != "win32":
            return
        try:
            hwnd = int(self.winId())
            GWL_EXSTYLE = -20
            WS_EX_LAYERED = 0x00080000
            WS_EX_TRANSPARENT = 0x00000020
            WS_EX_NOACTIVATE = 0x08000000
            user32 = ctypes.windll.user32
            ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(
                hwnd,
                GWL_EXSTYLE,
                ex_style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE,
            )
        except Exception:
            pass

    def paintEvent(self, event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        pen = QPen(self._color, self._border_width)
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        half = self._border_width / 2.0
        rect = self.rect().adjusted(int(half), int(half), -int(half), -int(half))
        painter.drawRect(rect)
        painter.end()
