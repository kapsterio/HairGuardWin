"""Click-through full-screen colored border flash overlay for Windows."""

from __future__ import annotations

import ctypes
from enum import Enum
import math
import random
import sys

from PySide6.QtCore import QPoint, QPointF, QPropertyAnimation, QRectF, QTimer, Qt
from PySide6.QtGui import QBrush, QColor, QGuiApplication, QPainter, QPen, QPixmap, QRadialGradient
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


class _RadiationTextureBank:
    """Shared pre-rendered vignette and tileable grain QPixmaps for Geiger mode.

    Generated once on first use and reused across all screens so per-frame
    painting performs only 2–3 C++ pixmap blits instead of thousands of Python
    `QPainter.drawRect` calls.
    """

    TILE_SIZE = 384
    VIGNETTE_SIZE = 256
    FRAME_COUNT = 6
    _shared: _RadiationTextureBank | None = None

    def __init__(self) -> None:
        rng = random.Random(0x524144494154494F)
        self.vignette = self._make_vignette(self.VIGNETTE_SIZE)
        self.base_tiles = [
            self._make_grain_tile(self.TILE_SIZE, 165, 0.12, 0.42, 0.04, rng)
            for _ in range(self.FRAME_COUNT)
        ]
        self.dense_tiles = [
            self._make_grain_tile(self.TILE_SIZE, 410, 0.24, 0.46, 0.09, rng)
            for _ in range(self.FRAME_COUNT)
        ]

    @classmethod
    def shared(cls) -> _RadiationTextureBank:
        if cls._shared is None:
            cls._shared = cls()
        return cls._shared

    @staticmethod
    def _make_vignette(size: int) -> QPixmap:
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pm)
        center = QPointF(size * 0.5, size * 0.5)
        radius = math.hypot(size, size) * 0.55
        grad = QRadialGradient(center, radius)
        grad.setColorAt(0.25, QColor(26, 217, 56, 13))
        grad.setColorAt(1.0, QColor(15, 184, 41, 76))
        painter.fillRect(0, 0, size, size, QBrush(grad))
        painter.end()
        return pm

    @staticmethod
    def _make_grain_tile(
        size: int,
        particle_count: int,
        hot_chance: float,
        bright_chance: float,
        streak_chance: float,
        rng: random.Random,
    ) -> QPixmap:
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setPen(Qt.PenStyle.NoPen)

        dim_color = QColor(31, 199, 56, 158)
        bright_color = QColor(71, 255, 87, 224)
        hot_color = QColor(199, 255, 189, 245)
        bright_thresh = hot_chance + bright_chance
        rand = rng.random

        for _ in range(particle_count):
            x = rand() * size
            y = rand() * size
            kind = rand()
            size_roll = rand()
            if size_roll < streak_chance:
                w = 4.0 + 5.0 * rand()
                h = 1.5 + 1.5 * rand()
            elif size_roll < 0.72:
                s = 1.5 + 1.5 * rand()
                w = s
                h = s
            else:
                s = 2.5 + 2.5 * rand()
                w = s
                h = s

            if kind < hot_chance:
                painter.setBrush(hot_color)
            elif kind < bright_thresh:
                painter.setBrush(bright_color)
            else:
                painter.setBrush(dim_color)
            painter.drawRect(QRectF(x, y, w, h))

        painter.end()
        return pm


class _RadiationScreenWindow(QWidget):
    """Per-screen click-through canvas compositing pre-rendered green radiation snow."""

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
        self._base_idx = 0
        self._dense_idx = 0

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

        bank = _RadiationTextureBank.shared()
        tile_size = bank.TILE_SIZE
        rect = self.rect()

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)

        # 1. Pre-rendered radial green wash + edge vignette (1 scaled pixmap blit)
        painter.setOpacity(0.22 + 0.78 * (t ** 1.15))
        painter.drawPixmap(rect, bank.vignette)

        # 2. Base tiled radiation grain (1 C++ drawTiledPixmap call)
        self._base_idx = (self._base_idx + 1 + self._rng.randrange(2)) % bank.FRAME_COUNT
        painter.setOpacity(0.45 + 0.55 * t)
        painter.drawTiledPixmap(
            rect,
            bank.base_tiles[self._base_idx],
            QPoint(self._rng.randrange(tile_size), self._rng.randrange(tile_size)),
        )

        # 3. Dense tiled radiation grain fading in as pull duration climbs
        dense_t = max(0.0, (t - 0.12) / 0.88)
        if dense_t > 0.01:
            self._dense_idx = (self._dense_idx + 1 + self._rng.randrange(2)) % bank.FRAME_COUNT
            painter.setOpacity(dense_t ** 1.25)
            painter.drawTiledPixmap(
                rect,
                bank.dense_tiles[self._dense_idx],
                QPoint(self._rng.randrange(tile_size), self._rng.randrange(tile_size)),
            )

        painter.end()


class RadiationSnowOverlay:
    """Manages full-screen escalating green radiation snow across all screens."""

    _shared: RadiationSnowOverlay | None = None

    def __init__(self) -> None:
        self._windows: list[_RadiationScreenWindow] = []
        self._is_active = False
        self._intensity = 0.0
        self._timer = QTimer()
        self._timer.setInterval(50)  # 20 FPS while active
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
