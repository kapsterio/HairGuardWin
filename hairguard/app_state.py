"""Central observable application state coordinating settings, camera, and lock events."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from .alert_manager import AlertManager
from .camera_controller import CameraController
from .screen_lock_observer import ScreenLockObserver
from .settings import AlertMode, DetectionSettings, Sensitivity, UserSettings
from .state_machine import GuardState


class AppState(QObject):
    monitoring_changed = Signal(bool)
    guard_state_changed = Signal(object)  # GuardState
    sensitivity_changed = Signal(object)  # Sensitivity
    alert_mode_changed = Signal(object)  # AlertMode
    auto_save_changed = Signal(bool)
    camera_error_changed = Signal(bool, str)

    def __init__(self) -> None:
        super().__init__()
        self._user_settings = UserSettings.load()
        self._is_monitoring = False
        self._current_state = GuardState.IDLE
        self._camera_denied = False
        self._camera_error_message = ""
        self._monitoring_paused_by_lock = False
        AlertManager.shared().set_mode(self._user_settings.alert_mode)

        self.camera = CameraController(
            settings=DetectionSettings.preset(self._user_settings.sensitivity),
            auto_save_screenshots=self._user_settings.auto_save_screenshots,
        )
        self.camera.guard_state_changed.connect(self._on_guard_state_changed)
        self.camera.camera_error_changed.connect(self._on_camera_error_changed)

        self.screen_lock_observer = ScreenLockObserver()
        self.screen_lock_observer.on_lock = self._handle_screen_lock
        self.screen_lock_observer.on_unlock = self._handle_screen_unlock

    @property
    def is_monitoring(self) -> bool:
        return self._is_monitoring

    @property
    def current_state(self) -> GuardState:
        return self._current_state

    @property
    def camera_denied(self) -> bool:
        return self._camera_denied

    @property
    def camera_error_message(self) -> str:
        return self._camera_error_message

    @property
    def sensitivity(self) -> Sensitivity:
        return self._user_settings.sensitivity

    def set_sensitivity(self, level: Sensitivity) -> None:
        if level == self._user_settings.sensitivity:
            return
        self._user_settings.sensitivity = level
        self._user_settings.save()
        self.camera.update_settings(DetectionSettings.preset(level))
        self.sensitivity_changed.emit(level)

    @property
    def alert_mode(self) -> AlertMode:
        return self._user_settings.alert_mode

    def set_alert_mode(self, mode: AlertMode) -> None:
        if mode == self._user_settings.alert_mode:
            return
        self._user_settings.alert_mode = mode
        self._user_settings.save()
        AlertManager.shared().set_mode(mode)
        self.alert_mode_changed.emit(mode)

    @property
    def auto_save_screenshots(self) -> bool:
        return self._user_settings.auto_save_screenshots

    def set_auto_save_screenshots(self, enabled: bool) -> None:
        if enabled == self._user_settings.auto_save_screenshots:
            return
        self._user_settings.auto_save_screenshots = enabled
        self._user_settings.save()
        self.camera.set_auto_save_screenshots(enabled)
        self.auto_save_changed.emit(enabled)

    def toggle_monitoring(self) -> None:
        self.set_monitoring(not self._is_monitoring)

    def set_monitoring(self, enabled: bool) -> None:
        if enabled == self._is_monitoring:
            return
        self._is_monitoring = enabled
        if not enabled:
            self._current_state = GuardState.IDLE
            AlertManager.shared().stop_pull_effects()
            self.guard_state_changed.emit(GuardState.IDLE)
        self.camera.set_monitoring(enabled)
        self.monitoring_changed.emit(enabled)

    def _on_guard_state_changed(self, state: GuardState) -> None:
        if state != self._current_state:
            self._current_state = state
            if state == GuardState.IDLE:
                AlertManager.shared().stop_pull_effects()
            self.guard_state_changed.emit(state)

    def _on_camera_error_changed(self, denied: bool, message: str) -> None:
        self._camera_denied = denied
        self._camera_error_message = message
        self.camera_error_changed.emit(denied, message)

    def _handle_screen_lock(self) -> None:
        if not self._is_monitoring:
            return
        self._monitoring_paused_by_lock = True
        self.set_monitoring(False)

    def _handle_screen_unlock(self) -> None:
        if not self._monitoring_paused_by_lock:
            return
        self._monitoring_paused_by_lock = False
        self.set_monitoring(True)

    def shutdown(self) -> None:
        AlertManager.shared().stop_pull_effects()
        self.screen_lock_observer.stop()
        self.camera.shutdown()
