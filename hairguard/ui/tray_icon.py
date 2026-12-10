"""Windows system tray icon and context menu mirroring macOS MenuBarContentView."""

from __future__ import annotations

from typing import Callable

from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from ..app_state import AppState
from ..i18n import tr
from ..settings import AlertMode, Sensitivity
from ..state_machine import GuardState
from .icons import make_tray_icon


class HairGuardTrayIcon(QSystemTrayIcon):
    def __init__(
        self,
        app_state: AppState,
        on_open_window: Callable[[], None],
        on_quit: Callable[[], None],
    ) -> None:
        super().__init__()
        self._app_state = app_state
        self._on_open_window = on_open_window
        self._on_quit = on_quit

        self._icons = {
            "paused": make_tray_icon("paused"),
            "monitoring": make_tray_icon("monitoring"),
            "pulling": make_tray_icon("pulling"),
        }

        self._menu = QMenu()
        self._toggle_action = QAction(tr("monitoring.start"), self._menu)
        self._toggle_action.triggered.connect(app_state.toggle_monitoring)
        self._menu.addAction(self._toggle_action)

        self._camera_warning_action = QAction(
            tr("tray.cameraDenied"),
            self._menu,
        )
        self._camera_warning_action.setEnabled(False)
        self._camera_warning_action.setVisible(False)
        self._menu.addAction(self._camera_warning_action)

        self._menu.addSeparator()

        sens_menu = QMenu(tr("settings.sensitivity.label"), self._menu)
        self._sens_group = QActionGroup(sens_menu)
        self._sens_group.setExclusive(True)
        self._sens_actions: dict[Sensitivity, QAction] = {}
        for level in Sensitivity:
            act = QAction(level.display_name, sens_menu)
            act.setCheckable(True)
            act.setChecked(app_state.sensitivity == level)
            act.triggered.connect(lambda _=False, lv=level: app_state.set_sensitivity(lv))
            self._sens_group.addAction(act)
            sens_menu.addAction(act)
            self._sens_actions[level] = act
        self._menu.addMenu(sens_menu)

        mode_menu = QMenu(tr("settings.alertMode.label"), self._menu)
        self._mode_group = QActionGroup(mode_menu)
        self._mode_group.setExclusive(True)
        self._mode_actions: dict[AlertMode, QAction] = {}
        for mode in AlertMode:
            act = QAction(mode.display_name, mode_menu)
            act.setCheckable(True)
            act.setChecked(app_state.alert_mode == mode)
            act.triggered.connect(lambda _=False, m=mode: app_state.set_alert_mode(m))
            self._mode_group.addAction(act)
            mode_menu.addAction(act)
            self._mode_actions[mode] = act
        self._menu.addMenu(mode_menu)

        self._auto_save_action = QAction(tr("settings.autoSave.title"), self._menu)
        self._auto_save_action.setCheckable(True)
        self._auto_save_action.setChecked(app_state.auto_save_screenshots)
        self._auto_save_action.triggered.connect(app_state.set_auto_save_screenshots)
        self._menu.addAction(self._auto_save_action)

        open_action = QAction(tr("tray.openWindow"), self._menu)
        open_action.triggered.connect(on_open_window)
        self._menu.addAction(open_action)

        self._menu.addSeparator()

        quit_action = QAction(tr("tray.quit"), self._menu)
        quit_action.triggered.connect(on_quit)
        self._menu.addAction(quit_action)

        self.setContextMenu(self._menu)
        self.activated.connect(self._on_activated)

        app_state.monitoring_changed.connect(lambda _: self._refresh_state())
        app_state.guard_state_changed.connect(lambda _: self._refresh_state())
        app_state.sensitivity_changed.connect(self._sync_sensitivity)
        app_state.alert_mode_changed.connect(self._sync_alert_mode)
        app_state.auto_save_changed.connect(self._sync_auto_save)
        app_state.camera_error_changed.connect(self._sync_camera_warning)

        self._refresh_state()

    def show_notification(self, title: str, body: str) -> None:
        if self.supportsMessages():
            self.showMessage(title, body, QSystemTrayIcon.MessageIcon.Warning, 3000)

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._on_open_window()

    def _refresh_state(self) -> None:
        if not self._app_state.is_monitoring:
            self.setIcon(self._icons["paused"])
            self.setToolTip(tr("tray.tooltip.paused"))
            self._toggle_action.setText(tr("monitoring.start"))
        elif self._app_state.current_state == GuardState.PULLING:
            self.setIcon(self._icons["pulling"])
            self.setToolTip(tr("tray.tooltip.pulling"))
            self._toggle_action.setText(tr("monitoring.pause"))
        else:
            self.setIcon(self._icons["monitoring"])
            self.setToolTip(tr("tray.tooltip.monitoring"))
            self._toggle_action.setText(tr("monitoring.pause"))

    def _sync_sensitivity(self, level: Sensitivity) -> None:
        act = self._sens_actions.get(level)
        if act is not None and not act.isChecked():
            act.setChecked(True)

    def _sync_alert_mode(self, mode: AlertMode) -> None:
        act = self._mode_actions.get(mode)
        if act is not None and not act.isChecked():
            act.setChecked(True)

    def _sync_auto_save(self, enabled: bool) -> None:
        if self._auto_save_action.isChecked() != enabled:
            self._auto_save_action.setChecked(enabled)

    def _sync_camera_warning(self, denied: bool, _message: str) -> None:
        self._camera_warning_action.setVisible(denied)
