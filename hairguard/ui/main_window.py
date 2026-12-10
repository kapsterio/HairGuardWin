"""Photo Booth–style dark main window with 3 tabs, center monitoring button, and settings popover."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QSize, Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QRadioButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..app_state import AppState
from ..i18n import tr
from ..settings import AlertMode, Sensitivity
from ..state_machine import GuardState
from .camera_widget import CameraWidget
from .icons import load_app_icon, make_tab_icon
from .screenshots_widget import ScreenshotsWidget
from .stats_widget import StatsWidget


class _SettingsPopover(QFrame):
    """Popup panel anchored above the bottom-right settings button."""

    def __init__(self, app_state: AppState, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self._app_state = app_state
        self.setFixedWidth(292)
        self.setObjectName("SettingsPopover")
        self.setStyleSheet(
            """
            QFrame#SettingsPopover {
                background-color: #2A2A2E;
                border: 1px solid #44444C;
                border-radius: 10px;
            }
            QLabel { color: #F5F5F7; }
            QRadioButton { color: #E5E5EA; font-size: 12px; spacing: 6px; }
            QCheckBox { color: #E5E5EA; font-size: 12px; spacing: 8px; }
            """
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        sens_title = QLabel(tr("settings.sensitivity.header"))
        sens_title.setStyleSheet("font-size: 13px; font-weight: 600; color: #F5F5F7;")
        layout.addWidget(sens_title)

        self._radio_buttons: dict[Sensitivity, QRadioButton] = {}
        self._btn_group = QButtonGroup(self)
        for level in Sensitivity:
            rb = QRadioButton(level.display_name)
            rb.setChecked(app_state.sensitivity == level)
            rb.toggled.connect(lambda checked, lv=level: self._on_radio_toggled(checked, lv))
            self._btn_group.addButton(rb)
            self._radio_buttons[level] = rb
            layout.addWidget(rb)

        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.HLine)
        divider.setStyleSheet("background-color: #3E3E46; max-height: 1px;")
        layout.addWidget(divider)

        mode_title = QLabel(tr("settings.alertMode.header"))
        mode_title.setStyleSheet("font-size: 13px; font-weight: 600; color: #F5F5F7;")
        layout.addWidget(mode_title)

        self._mode_radio_buttons: dict[AlertMode, QRadioButton] = {}
        self._mode_btn_group = QButtonGroup(self)
        for mode in AlertMode:
            rb = QRadioButton(mode.display_name)
            rb.setChecked(app_state.alert_mode == mode)
            rb.toggled.connect(lambda checked, m=mode: self._on_mode_radio_toggled(checked, m))
            self._mode_btn_group.addButton(rb)
            self._mode_radio_buttons[mode] = rb
            layout.addWidget(rb)

        mode_divider = QFrame()
        mode_divider.setFrameShape(QFrame.Shape.HLine)
        mode_divider.setStyleSheet("background-color: #3E3E46; max-height: 1px;")
        layout.addWidget(mode_divider)

        self._auto_save_cb = QCheckBox(tr("settings.autoSave.title"))
        self._auto_save_cb.setChecked(app_state.auto_save_screenshots)
        self._auto_save_cb.toggled.connect(app_state.set_auto_save_screenshots)
        layout.addWidget(self._auto_save_cb)

        hint = QLabel(tr("settings.autoSave.subtitle"))
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #9A9AA2; font-size: 11px;")
        layout.addWidget(hint)

        privacy_divider = QFrame()
        privacy_divider.setFrameShape(QFrame.Shape.HLine)
        privacy_divider.setStyleSheet("background-color: #3E3E46; max-height: 1px;")
        layout.addWidget(privacy_divider)

        privacy_label = QLabel(f"🔒  {tr('settings.privacyNotice')}")
        privacy_label.setWordWrap(True)
        privacy_label.setStyleSheet("color: #9A9AA2; font-size: 11px;")
        layout.addWidget(privacy_label)

        app_state.sensitivity_changed.connect(self._sync_sensitivity)
        app_state.alert_mode_changed.connect(self._sync_alert_mode)
        app_state.auto_save_changed.connect(self._sync_auto_save)

    def _on_radio_toggled(self, checked: bool, level: Sensitivity) -> None:
        if checked:
            self._app_state.set_sensitivity(level)

    def _on_mode_radio_toggled(self, checked: bool, mode: AlertMode) -> None:
        if checked:
            self._app_state.set_alert_mode(mode)

    def _sync_sensitivity(self, level: Sensitivity) -> None:
        btn = self._radio_buttons.get(level)
        if btn is not None and not btn.isChecked():
            btn.blockSignals(True)
            btn.setChecked(True)
            btn.blockSignals(False)

    def _sync_alert_mode(self, mode: AlertMode) -> None:
        btn = self._mode_radio_buttons.get(mode)
        if btn is not None and not btn.isChecked():
            btn.blockSignals(True)
            btn.setChecked(True)
            btn.blockSignals(False)

    def _sync_auto_save(self, enabled: bool) -> None:
        if self._auto_save_cb.isChecked() != enabled:
            self._auto_save_cb.blockSignals(True)
            self._auto_save_cb.setChecked(enabled)
            self._auto_save_cb.blockSignals(False)


class MainWindow(QMainWindow):
    """Photo Booth–inspired dark main window matching macOS HairGuard."""

    TAB_CAMERA = 0
    TAB_STATS = 1
    TAB_SCREENSHOTS = 2

    def __init__(self, app_state: AppState) -> None:
        super().__init__()
        self._app_state = app_state
        self._quitting = False
        self._selected_tab = self.TAB_CAMERA

        self.setWindowTitle("HairGuard")
        self.setWindowIcon(load_app_icon())
        self.setMinimumSize(480, 360)
        self.resize(720, 465)

        central = QWidget(self)
        central.setStyleSheet("background-color: #1C1C1E;")
        self.setCentralWidget(central)

        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Main content stack
        self._stack = QStackedWidget(central)
        self._camera_widget = CameraWidget(app_state, self._stack)
        self._stats_widget = StatsWidget(self._stack)
        self._screenshots_widget = ScreenshotsWidget(app_state, self._stack)

        self._stack.addWidget(self._camera_widget)
        self._stack.addWidget(self._stats_widget)
        self._stack.addWidget(self._screenshots_widget)
        root.addWidget(self._stack, 1)

        # Bottom control bar (60px)
        bottom_bar = QFrame(central)
        bottom_bar.setFixedHeight(60)
        bottom_bar.setObjectName("BottomBar")
        bottom_bar.setStyleSheet(
            """
            QFrame#BottomBar {
                background-color: #222226;
                border-top: 1px solid rgba(255, 255, 255, 28);
            }
            """
        )
        bar_layout = QHBoxLayout(bottom_bar)
        bar_layout.setContentsMargins(16, 0, 16, 0)

        # Left: segmented 3-icon switcher
        self._tab_buttons: list[QPushButton] = []
        switcher = self._build_mode_switcher()
        bar_layout.addWidget(switcher, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        bar_layout.addStretch(1)

        # Center: circular monitoring toggle button
        self._monitor_btn = QPushButton(bottom_bar)
        self._monitor_btn.setFixedSize(44, 44)
        self._monitor_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._monitor_btn.setIconSize(QSize(20, 20))
        self._monitor_btn.clicked.connect(app_state.toggle_monitoring)
        bar_layout.addWidget(self._monitor_btn, 0, Qt.AlignmentFlag.AlignCenter)

        bar_layout.addStretch(1)

        # Right: settings button (with invisible balance spacer so monitor button stays centered)
        right_box = QWidget(bottom_bar)
        right_box.setFixedWidth(switcher.sizeHint().width())
        right_layout = QHBoxLayout(right_box)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.addStretch(1)

        self._settings_btn = QPushButton(right_box)
        self._settings_btn.setFixedSize(36, 28)
        self._settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._settings_btn.setToolTip(tr("settings.title"))
        self._settings_btn.setIcon(make_tab_icon("gear", "#E5E5EA", 18))
        self._settings_btn.setIconSize(QSize(18, 18))
        self._settings_btn.setStyleSheet(
            """
            QPushButton {
                background-color: rgba(255, 255, 255, 24);
                border: 1px solid rgba(255, 255, 255, 40);
                border-radius: 7px;
            }
            QPushButton:hover { background-color: rgba(255, 255, 255, 42); }
            """
        )
        self._settings_btn.clicked.connect(self._toggle_settings_popover)
        right_layout.addWidget(self._settings_btn)
        bar_layout.addWidget(right_box, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        root.addWidget(bottom_bar)

        self._settings_popover = _SettingsPopover(app_state, self)

        app_state.monitoring_changed.connect(lambda _: self._update_monitor_button())
        app_state.guard_state_changed.connect(lambda _: self._update_monitor_button())

        self._select_tab(self.TAB_CAMERA)
        self._update_monitor_button()

    def _build_mode_switcher(self) -> QFrame:
        frame = QFrame()
        frame.setObjectName("ModeSwitcher")
        frame.setStyleSheet(
            """
            QFrame#ModeSwitcher {
                background-color: rgba(255, 255, 255, 16);
                border: 1px solid rgba(255, 255, 255, 40);
                border-radius: 7px;
            }
            """
        )
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(2)

        tabs = [
            (self.TAB_CAMERA, "camera", tr("tab.camera")),
            (self.TAB_STATS, "stats", tr("tab.stats")),
            (self.TAB_SCREENSHOTS, "screenshots", tr("tab.screenshots")),
        ]
        for idx, (tab_id, icon_kind, tooltip) in enumerate(tabs):
            if idx > 0:
                sep = QFrame()
                sep.setFixedSize(1, 14)
                sep.setStyleSheet("background-color: rgba(255, 255, 255, 36);")
                layout.addWidget(sep)

            btn = QPushButton()
            btn.setFixedSize(34, 26)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(tooltip)
            btn.setIconSize(QSize(16, 16))
            btn.setProperty("icon_kind", icon_kind)
            btn.clicked.connect(lambda _=False, tid=tab_id: self._select_tab(tid))
            layout.addWidget(btn)
            self._tab_buttons.append(btn)

        return frame

    def _select_tab(self, tab_id: int) -> None:
        self._selected_tab = tab_id
        self._stack.setCurrentIndex(tab_id)

        for idx, btn in enumerate(self._tab_buttons):
            active = idx == tab_id
            icon_kind = str(btn.property("icon_kind"))
            btn.setIcon(make_tab_icon(icon_kind, "#FFFFFF" if active else "#A8A8B0", 16))
            bg = "rgba(255, 255, 255, 46)" if active else "transparent"
            btn.setStyleSheet(
                f"QPushButton {{ background-color: {bg}; border: none; border-radius: 5px; }}"
            )

        if tab_id == self.TAB_STATS:
            self._stats_widget.refresh()
        elif tab_id == self.TAB_SCREENSHOTS:
            self._screenshots_widget.refresh()

        self._sync_preview_active()

    def _update_monitor_button(self) -> None:
        monitoring = self._app_state.is_monitoring
        state = self._app_state.current_state

        if not monitoring:
            bg = "#FF4740"
            border = "none"
            icon_kind = "play"
            tooltip = tr("monitoring.start")
        elif state == GuardState.PULLING:
            bg = "#FF3833"
            border = "1.5px solid rgba(255, 255, 255, 90)"
            icon_kind = "pause"
            tooltip = tr("monitoring.pause")
        else:
            bg = "#30BD5C"
            border = "1.5px solid rgba(255, 255, 255, 90)"
            icon_kind = "pause"
            tooltip = tr("monitoring.pause")

        self._monitor_btn.setToolTip(tooltip)
        self._monitor_btn.setIcon(make_tab_icon(icon_kind, "#FFFFFF", 20))
        self._monitor_btn.setStyleSheet(
            f"""
            QPushButton {{
                background-color: {bg};
                border: {border};
                border-radius: 22px;
            }}
            QPushButton:hover {{ opacity: 0.92; }}
            """
        )

    def _toggle_settings_popover(self) -> None:
        if self._settings_popover.isVisible():
            self._settings_popover.hide()
            return
        self._settings_popover.adjustSize()
        btn_top_right = self._settings_btn.mapToGlobal(QPoint(self._settings_btn.width(), 0))
        pop_x = btn_top_right.x() - self._settings_popover.width()
        pop_y = btn_top_right.y() - self._settings_popover.height() - 8
        self._settings_popover.move(pop_x, pop_y)
        self._settings_popover.show()

    def _sync_preview_active(self) -> None:
        visible = self.isVisible() and not self.isMinimized()
        self._app_state.camera.set_preview_active(visible and self._selected_tab == self.TAB_CAMERA)

    def show_and_activate(self) -> None:
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()
        self._sync_preview_active()

    def prepare_for_quit(self) -> None:
        self._quitting = True

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        self._sync_preview_active()

    def changeEvent(self, event) -> None:  # type: ignore[override]
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self._sync_preview_active()

    def closeEvent(self, event: QCloseEvent) -> None:  # type: ignore[override]
        if self._quitting:
            self._app_state.camera.set_preview_active(False)
            super().closeEvent(event)
            return

        # Closing the window hides it to the Windows system tray rather than quitting,
        # matching macOS menu-bar app behavior.
        event.ignore()
        self.hide()
        self._app_state.camera.set_preview_active(False)
