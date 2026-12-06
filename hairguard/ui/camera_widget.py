"""Live unmirrored camera preview widget with real-time detection overlay."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Slot
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from ..app_state import AppState
from ..overlay_renderer import (
    aspect_fit_rect,
    build_hair_mask_pixmap,
    compute_hair_hit_tips,
    draw_detection_overlay,
)
from ..pose_analyzer import FrameGeometry, HairMask
from ..state_machine import GuardState


class CameraWidget(QWidget):
    """Displays live unmirrored webcam frames and overlays the segmented hair
    mask + hand skeleton when monitoring is enabled.
    """

    def __init__(self, app_state: AppState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._app_state = app_state
        self._frame: QImage | None = None
        self._geometry: FrameGeometry | None = None
        self._guard_state: GuardState = app_state.current_state
        self._missing_models: list[str] = []

        # Cached overlay artifacts rebuilt at analysis cadence (~6 FPS) rather than 30 FPS paintEvent.
        self._cached_mask_pixmap: QPixmap | None = None
        self._cached_hair_mask: HairMask | None = None
        self._cached_is_pulling: bool = False
        self._cached_hit_tips: frozenset[tuple[float, float]] = frozenset()

        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setMinimumSize(320, 240)

        # Overlay banner for camera errors or missing model files.
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._status_banner = QLabel(self)
        self._status_banner.setWordWrap(True)
        self._status_banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._status_banner.setStyleSheet(
            """
            QLabel {
                background-color: rgba(24, 24, 28, 220);
                color: #F5F5F7;
                border: 1px solid rgba(255, 255, 255, 40);
                border-radius: 10px;
                padding: 14px 18px;
                font-size: 13px;
            }
            """
        )
        self._status_banner.hide()
        layout.addWidget(self._status_banner)

        app_state.camera.frame_ready.connect(self._on_frame_ready)
        app_state.camera.geometry_updated.connect(self._on_geometry_updated)
        app_state.camera.models_missing.connect(self._on_models_missing)
        app_state.guard_state_changed.connect(self._on_guard_state_changed)
        app_state.camera_error_changed.connect(self._on_camera_error)

    def _sync_mask_cache(self, geometry_changed: bool) -> None:
        if self._geometry is None:
            self._cached_mask_pixmap = None
            self._cached_hair_mask = None
            self._cached_hit_tips = frozenset()
            return

        if geometry_changed:
            self._cached_hit_tips = compute_hair_hit_tips(self._geometry)

        hair_mask = self._geometry.hair_mask
        is_pulling = self._guard_state == GuardState.PULLING
        if hair_mask is None:
            self._cached_mask_pixmap = None
            self._cached_hair_mask = None
            return

        if hair_mask is not self._cached_hair_mask or is_pulling != self._cached_is_pulling:
            self._cached_mask_pixmap = build_hair_mask_pixmap(hair_mask, is_pulling=is_pulling)
            self._cached_hair_mask = hair_mask
            self._cached_is_pulling = is_pulling

    @Slot(QImage)
    def _on_frame_ready(self, image: QImage) -> None:
        self._frame = image
        if self._status_banner.isVisible():
            self._refresh_banner()
        self.update()

    @Slot(object)
    def _on_geometry_updated(self, geometry: FrameGeometry | None) -> None:
        self._geometry = geometry
        self._sync_mask_cache(geometry_changed=True)
        self.update()

    @Slot(object)
    def _on_guard_state_changed(self, state: GuardState) -> None:
        self._guard_state = state
        self._sync_mask_cache(geometry_changed=False)
        self.update()

    @Slot(bool, str)
    def _on_camera_error(self, denied: bool, message: str) -> None:
        if denied:
            self._frame = None
        self._refresh_banner()
        self.update()

    @Slot(list)
    def _on_models_missing(self, missing: list[str]) -> None:
        self._missing_models = list(missing)
        self._refresh_banner()

    def _refresh_banner(self) -> None:
        if self._app_state.camera_denied:
            self._status_banner.setText(
                self._app_state.camera_error_message
                or "无法打开摄像头，请在 Windows 设置 > 隐私和安全性 > 摄像头 中开启权限。"
            )
            self._status_banner.show()
        elif self._missing_models:
            names = "、".join(self._missing_models)
            self._status_banner.setText(
                f"缺少检测模型文件（{names}）。\n请先运行 python scripts/download_models.py 下载模型后重启。"
            )
            self._status_banner.show()
        else:
            self._status_banner.hide()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#000000"))

        if self._frame is not None and not self._frame.isNull():
            bounds = QRectF(self.rect())
            fitted = aspect_fit_rect(
                float(self._frame.width()),
                float(self._frame.height()),
                bounds,
            )
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.drawImage(fitted, self._frame)

            if self._app_state.is_monitoring and self._geometry is not None:
                draw_detection_overlay(
                    painter,
                    geometry=self._geometry,
                    state=self._guard_state,
                    fitted=fitted,
                    cached_mask_pixmap=self._cached_mask_pixmap,
                    hit_tips=self._cached_hit_tips,
                )

        painter.end()
