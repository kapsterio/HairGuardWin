"""Day-grouped pull screenshot browser with batch selection and marquee drag."""

from __future__ import annotations

from collections import OrderedDict
from datetime import date, datetime, timedelta
import os
from pathlib import Path
import subprocess
import sys

from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QAction, QColor, QImageReader, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..app_state import AppState
from ..i18n import format_date, tr
from ..screenshot_service import PullScreenshot, PullScreenshotService


class _ThumbnailCache:
    """Bounded LRU cache of downsampled QPixmaps decoded via QImageReader."""

    def __init__(self, max_entries: int = 200) -> None:
        self._max_entries = max_entries
        self._cache: OrderedDict[Path, QPixmap] = OrderedDict()

    def get(self, path: Path, target_size: QSize = QSize(320, 200)) -> QPixmap:
        if path in self._cache:
            self._cache.move_to_end(path)
            return self._cache[path]

        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        orig = reader.size()
        if orig.isValid() and (orig.width() > target_size.width() or orig.height() > target_size.height()):
            scaled = orig.scaled(target_size, Qt.AspectRatioMode.KeepAspectRatio)
            reader.setScaledSize(scaled)
        img = reader.read()
        pm = QPixmap.fromImage(img) if not img.isNull() else QPixmap()

        self._cache[path] = pm
        if len(self._cache) > self._max_entries:
            self._cache.popitem(last=False)
        return pm


def _open_in_default_viewer(path: Path) -> None:
    try:
        if sys.platform == "win32":
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except OSError:
        pass


def _format_day_header(day: date, today: date) -> str:
    if day == today:
        return tr("screenshots.today")
    if day == today - timedelta(days=1):
        return tr("screenshots.yesterday")
    return format_date(day, include_year=(day.year != today.year))


class _ThumbnailCard(QFrame):
    clicked = Signal(object)  # PullScreenshot
    delete_requested = Signal(object)  # PullScreenshot

    def __init__(
        self,
        item: PullScreenshot,
        pixmap: QPixmap,
        is_selecting: bool,
        is_selected: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.item = item
        self._is_selecting = is_selecting
        self._is_selected = is_selected
        self._hovered = False

        self.setFixedSize(156, 132)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        self._img_label = QLabel(self)
        self._img_label.setFixedSize(144, 96)
        self._img_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._img_label.setStyleSheet("background-color: #111113; border-radius: 6px;")
        if not pixmap.isNull():
            scaled = pixmap.scaled(
                self._img_label.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self._img_label.setPixmap(scaled)
        else:
            self._img_label.setText(tr("screenshots.loadFailed"))
            self._img_label.setStyleSheet(
                "background-color: #111113; color: #8E8E93; border-radius: 6px; font-size: 11px;"
            )
        layout.addWidget(self._img_label)

        time_label = QLabel(item.date.strftime("%H:%M:%S"), self)
        time_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        time_label.setStyleSheet("color: #AEAEB2; font-size: 11px;")
        layout.addWidget(time_label)

        # Hover delete button (top-right corner)
        self._delete_btn = QPushButton("×", self)
        self._delete_btn.setFixedSize(20, 20)
        self._delete_btn.move(self.width() - 26, 8)
        self._delete_btn.setToolTip(tr("screenshots.deleteTooltip"))
        self._delete_btn.setStyleSheet(
            """
            QPushButton {
                background-color: rgba(20, 20, 24, 200);
                color: #FFFFFF;
                border: 1px solid rgba(255, 255, 255, 50);
                border-radius: 10px;
                font-size: 13px;
                font-weight: bold;
                padding: 0;
            }
            QPushButton:hover { background-color: #FF453A; border-color: #FF453A; }
            """
        )
        self._delete_btn.clicked.connect(lambda: self.delete_requested.emit(self.item))
        self._delete_btn.hide()

        # Selection badge (top-left corner)
        self._check_badge = QLabel("✓", self)
        self._check_badge.setFixedSize(20, 20)
        self._check_badge.move(8, 8)
        self._check_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.set_selection_state(is_selecting, is_selected)

    def set_selection_state(self, is_selecting: bool, is_selected: bool) -> None:
        self._is_selecting = is_selecting
        self._is_selected = is_selected
        self._update_style()

    def _update_style(self) -> None:
        border = "2px solid #0A84FF" if self._is_selected else "1px solid #34343A"
        bg = "#2A3342" if self._is_selected else "#26262A"
        self.setStyleSheet(
            f"""
            _ThumbnailCard {{
                background-color: {bg};
                border: {border};
                border-radius: 8px;
            }}
            """
        )
        if self._is_selecting:
            self._delete_btn.hide()
            self._check_badge.show()
            if self._is_selected:
                self._check_badge.setText("✓")
                self._check_badge.setStyleSheet(
                    "background-color: #0A84FF; color: #FFFFFF; border-radius: 10px; font-weight: bold; font-size: 12px;"
                )
            else:
                self._check_badge.setText("")
                self._check_badge.setStyleSheet(
                    "background-color: rgba(20, 20, 24, 160); border: 1.5px solid rgba(255, 255, 255, 160); border-radius: 10px;"
                )
        else:
            self._check_badge.hide()
            self._delete_btn.setVisible(self._hovered)

    def enterEvent(self, event) -> None:  # type: ignore[override]
        self._hovered = True
        self._update_style()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # type: ignore[override]
        self._hovered = False
        self._update_style()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit(self.item)
            return
        super().mouseReleaseEvent(event)

    def _show_context_menu(self, pos: QPoint) -> None:
        menu = QMenu(self)
        open_act = QAction(tr("screenshots.openViewer"), self)
        open_act.triggered.connect(lambda: _open_in_default_viewer(self.item.path))
        del_act = QAction(tr("screenshots.delete"), self)
        del_act.triggered.connect(lambda: self.delete_requested.emit(self.item))
        menu.addAction(open_act)
        menu.addSeparator()
        menu.addAction(del_act)
        menu.exec(self.mapToGlobal(pos))


class _MarqueeCanvas(QWidget):
    """Scroll content widget that supports mouse-drag marquee selection."""

    marquee_updated = Signal(QRect, object, bool)  # rect, modifiers, finished

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._dragging = False
        self._origin = QPoint()
        self._current = QPoint()
        self._modifiers = Qt.KeyboardModifier.NoModifier

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self._origin = event.position().toPoint()
            self._current = self._origin
            self._modifiers = event.modifiers()
            self._dragging = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        if event.buttons() & Qt.MouseButton.LeftButton:
            pt = event.position().toPoint()
            if not self._dragging and (pt - self._origin).manhattanLength() >= 6:
                self._dragging = True
            if self._dragging:
                self._current = pt
                rect = QRect(self._origin, self._current).normalized()
                self.marquee_updated.emit(rect, self._modifiers, False)
                self.update()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if self._dragging and event.button() == Qt.MouseButton.LeftButton:
            rect = QRect(self._origin, event.position().toPoint()).normalized()
            self._dragging = False
            self.marquee_updated.emit(rect, self._modifiers, True)
            self.update()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:  # type: ignore[override]
        super().paintEvent(event)
        if self._dragging:
            painter = QPainter(self)
            rect = QRect(self._origin, self._current).normalized()
            painter.fillRect(rect, QColor(10, 132, 255, 45))
            painter.setPen(QPen(QColor(10, 132, 255, 215), 1.0))
            painter.drawRect(rect)
            painter.end()


class ScreenshotsWidget(QWidget):
    """Browses saved pull screenshots grouped by day (newest first)."""

    def __init__(self, app_state: AppState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._app_state = app_state
        self._store = PullScreenshotService.shared()
        self._cache = _ThumbnailCache()

        self._is_selecting = False
        self._selected_paths: set[Path] = set()
        self._cards: dict[Path, _ThumbnailCard] = {}
        self._drag_initial_selection: set[Path] = set()
        self._drag_active = False

        self.setStyleSheet("background-color: #1C1C1E;")

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Action bar
        self._action_bar = QFrame(self)
        self._action_bar.setStyleSheet(
            "QFrame { background-color: #1C1C1E; border-bottom: 1px solid #2E2E32; }"
        )
        bar_layout = QHBoxLayout(self._action_bar)
        bar_layout.setContentsMargins(20, 10, 20, 10)
        bar_layout.setSpacing(8)

        self._count_label = QLabel("")
        self._count_label.setStyleSheet("color: #AEAEB2; font-size: 12px;")
        bar_layout.addWidget(self._count_label)
        bar_layout.addStretch()

        self._select_all_btn = self._make_bar_button(tr("screenshots.selectAll"))
        self._select_all_btn.clicked.connect(self._toggle_select_all)
        bar_layout.addWidget(self._select_all_btn)

        self._delete_selected_btn = self._make_bar_button(tr("screenshots.deleteSelected"), danger=True)
        self._delete_selected_btn.clicked.connect(self._delete_selected)
        bar_layout.addWidget(self._delete_selected_btn)

        self._select_mode_btn = self._make_bar_button(tr("screenshots.select"))
        self._select_mode_btn.clicked.connect(self._toggle_select_mode)
        bar_layout.addWidget(self._select_mode_btn)

        root.addWidget(self._action_bar)

        # Empty state
        self._empty_widget = QWidget(self)
        empty_layout = QVBoxLayout(self._empty_widget)
        empty_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.setSpacing(8)
        empty_title = QLabel(tr("screenshots.empty.title"))
        empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_title.setStyleSheet("color: #F5F5F7; font-size: 16px; font-weight: 600;")
        self._empty_desc = QLabel("")
        self._empty_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_desc.setStyleSheet("color: #8E8E93; font-size: 12px;")
        empty_layout.addWidget(empty_title)
        empty_layout.addWidget(self._empty_desc)
        root.addWidget(self._empty_widget, 1)

        # Scrollable grid
        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setStyleSheet("QScrollArea { background-color: #1C1C1E; }")
        self._canvas = _MarqueeCanvas()
        self._canvas.setStyleSheet("background-color: #1C1C1E;")
        self._canvas.marquee_updated.connect(self._on_marquee_updated)
        self._canvas_layout = QVBoxLayout(self._canvas)
        self._canvas_layout.setContentsMargins(20, 16, 20, 20)
        self._canvas_layout.setSpacing(18)
        self._scroll.setWidget(self._canvas)
        root.addWidget(self._scroll, 1)

        self._store.screenshots_changed.connect(self.refresh)
        self._app_state.auto_save_changed.connect(lambda _: self._update_empty_text())
        self.refresh()

    @staticmethod
    def _make_bar_button(text: str, danger: bool = False) -> QPushButton:
        btn = QPushButton(text)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        if danger:
            btn.setStyleSheet(
                """
                QPushButton {
                    background-color: #FF453A;
                    color: #FFFFFF;
                    border: none;
                    border-radius: 6px;
                    padding: 5px 12px;
                    font-size: 12px;
                }
                QPushButton:disabled { background-color: #3A3A3E; color: #787880; }
                QPushButton:hover:!disabled { background-color: #FF5B52; }
                """
            )
        else:
            btn.setStyleSheet(
                """
                QPushButton {
                    background-color: #2C2C30;
                    color: #F5F5F7;
                    border: 1px solid #3E3E44;
                    border-radius: 6px;
                    padding: 5px 12px;
                    font-size: 12px;
                }
                QPushButton:hover { background-color: #38383E; }
                """
            )
        return btn

    def _update_empty_text(self) -> None:
        if self._app_state.auto_save_screenshots:
            self._empty_desc.setText(tr("screenshots.empty.autoSaveOn"))
        else:
            self._empty_desc.setText(tr("screenshots.empty.autoSaveOff"))

    def refresh(self) -> None:
        items = self._store.screenshots
        existing_paths = {s.path for s in items}
        self._selected_paths &= existing_paths
        if not items:
            self._is_selecting = False
            self._selected_paths.clear()

        self._update_empty_text()
        has_items = bool(items)
        self._action_bar.setVisible(has_items)
        self._scroll.setVisible(has_items)
        self._empty_widget.setVisible(not has_items)

        # Clear existing grid widgets
        while self._canvas_layout.count():
            child = self._canvas_layout.takeAt(0)
            w = child.widget()
            if w is not None:
                w.deleteLater()
        self._cards.clear()

        if not has_items:
            return

        # Group by day, newest day & newest item first
        groups: dict[date, list[PullScreenshot]] = {}
        for item in items:
            day = item.date.astimezone().date()
            groups.setdefault(day, []).append(item)

        today = datetime.now().astimezone().date()
        cols = max(2, (max(480, self.width()) - 40) // 170)

        for day in sorted(groups.keys(), reverse=True):
            day_items = sorted(groups[day], key=lambda s: s.date, reverse=True)
            section = QWidget(self._canvas)
            sec_layout = QVBoxLayout(section)
            sec_layout.setContentsMargins(0, 0, 0, 0)
            sec_layout.setSpacing(10)

            header = QLabel(
                tr("screenshots.dayHeader", day=_format_day_header(day, today), count=len(day_items))
            )
            header.setStyleSheet("color: #F5F5F7; font-size: 13px; font-weight: 600;")
            sec_layout.addWidget(header)

            grid_host = QWidget(section)
            grid = QGridLayout(grid_host)
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setHorizontalSpacing(14)
            grid.setVerticalSpacing(14)
            grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)

            for idx, item in enumerate(day_items):
                pm = self._cache.get(item.path)
                card = _ThumbnailCard(
                    item=item,
                    pixmap=pm,
                    is_selecting=self._is_selecting,
                    is_selected=(item.path in self._selected_paths),
                    parent=grid_host,
                )
                card.clicked.connect(self._on_card_clicked)
                card.delete_requested.connect(self._on_single_delete)
                grid.addWidget(card, idx // cols, idx % cols)
                self._cards[item.path] = card

            sec_layout.addWidget(grid_host)
            self._canvas_layout.addWidget(section)

        self._canvas_layout.addStretch()
        self._sync_action_bar()

    def _sync_action_bar(self) -> None:
        total = len(self._store.screenshots)
        selected = len(self._selected_paths)

        if self._is_selecting:
            self._count_label.setText(tr("screenshots.selectedCount", selected=selected, total=total))
            self._select_mode_btn.setText(tr("screenshots.done"))
            self._select_all_btn.show()
            self._select_all_btn.setText(
                tr("screenshots.deselectAll")
                if selected == total and total > 0
                else tr("screenshots.selectAll")
            )
            self._delete_selected_btn.show()
            self._delete_selected_btn.setEnabled(selected > 0)
        else:
            self._count_label.setText(tr("screenshots.totalCount", total=total))
            self._select_mode_btn.setText(tr("screenshots.select"))
            self._select_all_btn.hide()
            self._delete_selected_btn.hide()

        for path, card in self._cards.items():
            card.set_selection_state(self._is_selecting, path in self._selected_paths)

    def _toggle_select_mode(self) -> None:
        self._is_selecting = not self._is_selecting
        if not self._is_selecting:
            self._selected_paths.clear()
        self._sync_action_bar()

    def _toggle_select_all(self) -> None:
        all_paths = {s.path for s in self._store.screenshots}
        if self._selected_paths == all_paths:
            self._selected_paths.clear()
        else:
            self._selected_paths = set(all_paths)
        self._sync_action_bar()

    def _on_card_clicked(self, item: PullScreenshot) -> None:
        if self._is_selecting:
            if item.path in self._selected_paths:
                self._selected_paths.remove(item.path)
            else:
                self._selected_paths.add(item.path)
            self._sync_action_bar()
        else:
            _open_in_default_viewer(item.path)

    def _on_single_delete(self, item: PullScreenshot) -> None:
        self._confirm_and_delete([item], tr("screenshots.confirmDeleteSingle"))

    def _delete_selected(self) -> None:
        targets = [s for s in self._store.screenshots if s.path in self._selected_paths]
        if not targets:
            return
        self._confirm_and_delete(targets, tr("screenshots.confirmDeleteMultiple", count=len(targets)))

    def _confirm_and_delete(self, items: list[PullScreenshot], message: str) -> None:
        reply = QMessageBox.question(
            self,
            tr("screenshots.confirmDeleteTitle"),
            message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._store.delete(items)
            for item in items:
                self._selected_paths.discard(item.path)
            if not self._selected_paths:
                self._is_selecting = False
            self._sync_action_bar()

    def _on_marquee_updated(self, rect: QRect, modifiers, finished: bool) -> None:
        if not self._drag_active:
            self._drag_active = True
            self._drag_initial_selection = set(self._selected_paths)
            self._is_selecting = True

        hit_paths: set[Path] = set()
        for path, card in self._cards.items():
            top_left = card.mapTo(self._canvas, QPoint(0, 0))
            card_rect = QRect(top_left, card.size())
            if rect.intersects(card_rect):
                hit_paths.add(path)

        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            self._selected_paths = self._drag_initial_selection | hit_paths
        elif modifiers & Qt.KeyboardModifier.ControlModifier:
            self._selected_paths = self._drag_initial_selection ^ hit_paths
        else:
            self._selected_paths = hit_paths

        self._sync_action_bar()
        if finished:
            self._drag_active = False
            if not self._selected_paths:
                self._is_selecting = False
                self._sync_action_bar()
