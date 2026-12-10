"""Click-through full-screen colored border flash overlay for Windows."""

from __future__ import annotations

import ctypes
from enum import Enum
import math
import random
import sys

from PySide6.QtCore import QPointF, QPropertyAnimation, QRectF, QTimer, Qt
from PySide6.QtGui import QBrush, QColor, QGuiApplication, QPainter, QPen, QRadialGradient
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


class _RadiationScreenWindow(QWidget):
    """Per-screen click-through canvas rendering full-screen green radiation snow."""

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
        self._intensity = 0.0
        self._rng = random.Random()

    def set_intensity(self, value: float) -> None:
        self._intensity = max(0.0, min(1.0, value))

    def apply_win32_click_through(self) -> None:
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
        t = self._intensity
        if t <= 0.001:
            return
        width = self.width()
        height = self.height()
        if width <= 0 or height <= 0:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)

        # 1. Subtle radioactive green wash + edge vignette
        center = QPointF(width * 0.5, height * 0.5)
        radius = math.hypot(width, height) * 0.55
        grad = QRadialGradient(center, radius)
        grad.setColorAt(0.25, QColor(26, 217, 56, int(255 * 0.015 * t * t)))
        grad.setColorAt(1.0, QColor(15, 184, 41, int(255 * (0.05 + 0.24 * (t ** 1.15)))))
        painter.fillRect(self.rect(), QBrush(grad))

        # 2. Full-screen flickering green radiation snow particles
        area_scale = max(0.5, min(2.2, (width * height) / (1440.0 * 900.0)))
        total_count = int((120.0 + 1950.0 * (t ** 1.25)) * area_scale)
        hot_thresh = 0.06 + 0.18 * t
        bright_thresh = hot_thresh + 0.36 + 0.12 * t
        streak_chance = 0.02 + 0.07 * t

        dim_color = QColor(31, 199, 56, int(255 * (0.28 + 0.36 * t)))
        bright_color = QColor(71, 255, 87, int(255 * (0.45 + 0.45 * t)))
        hot_color = QColor(199, 255, 189, int(255 * (0.60 + 0.38 * t)))

        dim_rects: list[QRectF] = []
        bright_rects: list[QRectF] = []
        hot_rects: list[QRectF] = []
        rand = self._rng.random

        for _ in range(total_count):
            x = rand() * width
            y = rand() * height
            kind = rand()
            size_roll = rand()
            if size_roll < streak_chance:
                w = 4.0 + 5.0 * rand() * (0.5 + 0.5 * t)
                h = 1.5 + 1.5 * rand()
            elif size_roll < 0.72:
                s = 1.5 + 1.5 * rand()
                w = s
                h = s
            else:
                s = 2.5 + 2.5 * rand() * (0.6 + 0.4 * t)
                w = s
                h = s

            rect = QRectF(x, y, w, h)
            if kind < hot_thresh:
                hot_rects.append(rect)
            elif kind < bright_thresh:
                bright_rects.append(rect)
            else:
                dim_rects.append(rect)

        painter.setPen(Qt.PenStyle.NoPen)
        if dim_rects:
            painter.setBrush(dim_color)
            for r in dim_rects:
                painter.drawRect(r)
        if bright_rects:
            painter.setBrush(bright_color)
            for r in bright_rects:
                painter.drawRect(r)
        if hot_rects:
            painter.setBrush(hot_color)
            for r in hot_rects:
                painter.drawRect(r)
        painter.end()


class RadiationSnowOverlay:
    """Manages full-screen escalating green radiation snow across all screens."""

    _shared: RadiationSnowOverlay | None = None

    def __init__(self) -> None:
        self._windows: list[_RadiationScreenWindow] = []
        self._is_active = False
        self._intensity = 0.0
        self._timer = QTimer()
        self._timer.setInterval(42)  # ~24 FPS while active
        self._timer.timeout.connect(self._on_tick)

    @classmethod
    def shared(cls) -> RadiationSnowOverlay:
        if cls._shared is None:
            cls._shared = cls()
        return cls._shared

    def update_radiation(self, intensity: float) -> None:
        clamped = max(0.0, min(1.0, intensity))
        self._intensity = clamped
        screens = QGuiApplication.screens()
        if not screens:
            return

        if not self._is_active or len(self._windows) != len(screens):
            self._rebuild_windows(screens)
            self._is_active = True
            for win in self._windows:
                win.set_intensity(clamped)
                win.show()
                win.raise_()
                win.apply_win32_click_through()
            if not self._timer.isActive():
                self._timer.start()
        else:
            for win in self._windows:
                win.set_intensity(clamped)

    def stop_radiation(self) -> None:
        if not self._is_active:
            return
        self._is_active = False
        self._intensity = 0.0
        self._timer.stop()
        for win in self._windows:
            win.set_intensity(0.0)
            win.hide()
            win.deleteLater()
        self._windows.clear()

    def _rebuild_windows(self, screens) -> None:
        for win in self._windows:
            win.hide()
            win.deleteLater()
        self._windows.clear()
        for screen in screens:
            win = _RadiationScreenWindow()
            win.setGeometry(screen.geometry())
            self._windows.append(win)

    def _on_tick(self) -> None:
        for win in self._windows:
            win.update()
