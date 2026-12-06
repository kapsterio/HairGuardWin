"""Shared Qt QPainter overlay renderer for live preview and saved pull screenshots."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPixmap

from .pose_analyzer import FrameGeometry, HairMask
from .state_machine import GuardState


def aspect_fit_rect(image_width: float, image_height: float, bounds: QRectF) -> QRectF:
    """Compute the largest centered rect inside `bounds` matching image aspect ratio."""
    if image_width <= 0 or image_height <= 0 or bounds.width() <= 0 or bounds.height() <= 0:
        return bounds
    image_aspect = image_width / image_height
    bounds_aspect = bounds.width() / bounds.height()
    if image_aspect > bounds_aspect:
        height = bounds.width() / image_aspect
        return QRectF(
            bounds.left(),
            bounds.top() + (bounds.height() - height) / 2.0,
            bounds.width(),
            height,
        )
    width = bounds.height() * image_aspect
    return QRectF(
        bounds.left() + (bounds.width() - width) / 2.0,
        bounds.top(),
        width,
        bounds.height(),
    )


def _map_point(point: tuple[float, float], fitted: QRectF) -> QPointF:
    return QPointF(
        fitted.left() + point[0] * fitted.width(),
        fitted.top() + point[1] * fitted.height(),
    )


def build_hair_mask_pixmap(hair_mask: HairMask, is_pulling: bool) -> QPixmap:
    """Convert a HairMask into a QPixmap suitable for repeated 30 FPS painting."""
    rgba = hair_mask.make_overlay_rgba(is_pulling=is_pulling)
    h, w, _ = rgba.shape
    mask_image = QImage(
        rgba.data,
        w,
        h,
        w * 4,
        QImage.Format.Format_RGBA8888,
    )
    return QPixmap.fromImage(mask_image)


def compute_hair_hit_tips(geometry: FrameGeometry) -> frozenset[tuple[float, float]]:
    """Precompute which fingertip coordinates currently intersect the hair mask."""
    if geometry.hair_mask is None or not geometry.hands:
        return frozenset()
    hits: set[tuple[float, float]] = set()
    for hand in geometry.hands:
        for tip in hand.fingertips:
            if geometry.hair_mask.is_in_hair_zone(tip):
                hits.add(tip)
    return frozenset(hits)


def _tip_color(
    point: tuple[float, float],
    hair_mask: HairMask | None,
    hit_tips: frozenset[tuple[float, float]] | None = None,
) -> QColor:
    if hit_tips is not None:
        in_hair = point in hit_tips
    else:
        in_hair = hair_mask is not None and hair_mask.is_in_hair_zone(point)
    if in_hair:
        return QColor(255, 59, 48, 230)  # Red when touching hair
    return QColor(52, 199, 89, 230)  # Green otherwise


def draw_detection_overlay(
    painter: QPainter,
    geometry: FrameGeometry,
    state: GuardState,
    fitted: QRectF,
    cached_mask_pixmap: QPixmap | None = None,
    hit_tips: frozenset[tuple[float, float]] | None = None,
) -> None:
    """Draw hair segmentation mask + hand skeleton, fingertips, and wrist into `fitted`."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    if cached_mask_pixmap is not None and not cached_mask_pixmap.isNull():
        painter.drawPixmap(fitted, cached_mask_pixmap, QRectF(cached_mask_pixmap.rect()))
    elif geometry.hair_mask is not None:
        rgba = geometry.hair_mask.make_overlay_rgba(is_pulling=(state == GuardState.PULLING))
        h, w, _ = rgba.shape
        mask_image = QImage(
            rgba.data,
            w,
            h,
            w * 4,
            QImage.Format.Format_RGBA8888,
        )
        painter.drawImage(fitted, mask_image)

    skeleton_pen = QPen(QColor(52, 199, 89, 217), 2.0)
    skeleton_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    skeleton_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)

    joint_color = QColor(52, 199, 89, 230)
    wrist_color = QColor(10, 132, 255, 230)

    for hand in geometry.hands:
        wrist_pt = _map_point(hand.wrist, fitted)
        for chain in hand.finger_chains:
            if not chain:
                continue
            pts = [wrist_pt] + [_map_point(p, fitted) for p in chain]
            path = QPainterPath(pts[0])
            for pt in pts[1:]:
                path.lineTo(pt)
            painter.setPen(skeleton_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)

            painter.setPen(Qt.PenStyle.NoPen)
            for idx, joint in enumerate(chain):
                is_tip = idx == len(chain) - 1
                color = _tip_color(joint, geometry.hair_mask, hit_tips) if is_tip else joint_color
                radius = 6.0 if is_tip else 3.0
                painter.setBrush(color)
                painter.drawEllipse(_map_point(joint, fitted), radius, radius)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(wrist_color)
        painter.drawEllipse(wrist_pt, 6.0, 6.0)

    painter.restore()
