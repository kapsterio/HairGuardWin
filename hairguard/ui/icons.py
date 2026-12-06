"""Crisp programmatic vector icons and app icon loader for HairGuard UI & tray."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from ..paths import resource_path


def load_app_icon() -> QIcon:
    for name in ("AppIcon.ico", "AppIcon.svg"):
        icon_path = resource_path(name)
        if icon_path.is_file():
            icon = QIcon(str(icon_path))
            if not icon.isNull() and not icon.pixmap(32, 32).isNull():
                return icon
    return make_tray_icon("monitoring")


def _new_pixmap(size: int) -> tuple[QPixmap, QPainter]:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    return pm, painter


def make_tray_icon(mode: str, size: int = 32) -> QIcon:
    """Create tray icon for mode: 'paused', 'monitoring', or 'pulling'."""
    pm, p = _new_pixmap(size)
    s = float(size)
    cx, cy = s / 2.0, s / 2.0

    if mode == "pulling":
        # Red alert octagon with exclamation mark
        path = QPainterPath()
        m = s * 0.10
        c = s * 0.28
        pts = [
            QPointF(m + c, m),
            QPointF(s - m - c, m),
            QPointF(s - m, m + c),
            QPointF(s - m, s - m - c),
            QPointF(s - m - c, s - m),
            QPointF(m + c, s - m),
            QPointF(m, s - m - c),
            QPointF(m, m + c),
        ]
        path.moveTo(pts[0])
        for pt in pts[1:]:
            path.lineTo(pt)
        path.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#FF3B30"))
        p.drawPath(path)

        p.setPen(QPen(QColor("#FFFFFF"), s * 0.11, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(cx, s * 0.27), QPointF(cx, s * 0.57))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QPointF(cx, s * 0.72), s * 0.065, s * 0.065)
    else:
        # Eye outline (orange when monitoring, muted gray with slash when paused)
        color = QColor("#FF8200") if mode == "monitoring" else QColor("#9AA0A6")
        eye_path = QPainterPath()
        eye_path.moveTo(s * 0.10, cy)
        eye_path.quadTo(cx, s * 0.14, s * 0.90, cy)
        eye_path.quadTo(cx, s * 0.86, s * 0.10, cy)
        eye_path.closeSubpath()

        p.setPen(QPen(color, s * 0.09, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(eye_path)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawEllipse(QPointF(cx, cy), s * 0.14, s * 0.14)

        if mode == "paused":
            p.setPen(QPen(QColor("#D0D4DA"), s * 0.10, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(s * 0.18, s * 0.82), QPointF(s * 0.82, s * 0.18))

    p.end()
    return QIcon(pm)


def make_tab_icon(kind: str, color: str = "#FFFFFF", size: int = 20) -> QIcon:
    """Create crisp bottom-bar icon: 'camera', 'stats', 'screenshots', 'gear', 'play', 'pause'."""
    pm, p = _new_pixmap(size)
    s = float(size)
    col = QColor(color)

    if kind == "camera":
        pen = QPen(col, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(s * 0.12, s * 0.28, s * 0.52, s * 0.44), 2.5, 2.5)
        tri = QPainterPath()
        tri.moveTo(s * 0.66, s * 0.42)
        tri.lineTo(s * 0.88, s * 0.30)
        tri.lineTo(s * 0.88, s * 0.70)
        tri.lineTo(s * 0.66, s * 0.58)
        tri.closeSubpath()
        p.drawPath(tri)

    elif kind == "stats":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        bars = [
            (0.16, 0.52, 0.16, 0.32),
            (0.42, 0.24, 0.16, 0.60),
            (0.68, 0.38, 0.16, 0.46),
        ]
        for x, y, w, h in bars:
            p.drawRoundedRect(QRectF(s * x, s * y, s * w, s * h), 1.5, 1.5)

    elif kind == "screenshots":
        pen = QPen(col, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(s * 0.14, s * 0.22, s * 0.72, s * 0.56), 2.5, 2.5)
        p.drawEllipse(QPointF(s * 0.34, s * 0.40), s * 0.06, s * 0.06)
        mountain = QPainterPath()
        mountain.moveTo(s * 0.18, s * 0.74)
        mountain.lineTo(s * 0.42, s * 0.52)
        mountain.lineTo(s * 0.56, s * 0.64)
        mountain.lineTo(s * 0.70, s * 0.48)
        mountain.lineTo(s * 0.84, s * 0.74)
        p.drawPath(mountain)

    elif kind == "gear":
        pen = QPen(col, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        cx, cy = s / 2.0, s / 2.0
        p.drawEllipse(QPointF(cx, cy), s * 0.18, s * 0.18)
        p.drawEllipse(QPointF(cx, cy), s * 0.32, s * 0.32)
        for angle in range(0, 360, 45):
            p.save()
            p.translate(cx, cy)
            p.rotate(angle)
            p.drawLine(QPointF(0, -s * 0.32), QPointF(0, -s * 0.42))
            p.restore()

    elif kind == "play":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        tri = QPainterPath()
        tri.moveTo(s * 0.30, s * 0.20)
        tri.lineTo(s * 0.80, s * 0.50)
        tri.lineTo(s * 0.30, s * 0.80)
        tri.closeSubpath()
        p.drawPath(tri)

    elif kind == "pause":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawRoundedRect(QRectF(s * 0.26, s * 0.22, s * 0.17, s * 0.56), 2.0, 2.0)
        p.drawRoundedRect(QRectF(s * 0.57, s * 0.22, s * 0.17, s * 0.56), 2.0, 2.0)

    p.end()
    return QIcon(pm)
