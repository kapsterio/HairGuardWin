"""Application entry point, single-instance guard, and Qt lifecycle wiring."""

from __future__ import annotations

import logging
from pathlib import Path
import sys

if not __package__:
    # Support direct script execution (`python hairguard/app.py` or legacy PyInstaller entry).
    _repo_root = str(Path(__file__).resolve().parent.parent)
    if _repo_root not in sys.path:
        sys.path.insert(0, _repo_root)

from PySide6.QtGui import QColor, QPalette
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from hairguard.alert_manager import AlertManager
from hairguard.app_state import AppState
from hairguard.event_logger import EventLogger
from hairguard.ui.icons import load_app_icon
from hairguard.ui.main_window import MainWindow
from hairguard.ui.tray_icon import HairGuardTrayIcon

INSTANCE_SERVER_NAME = "HairGuardWinSingleInstance"


def _apply_dark_palette(app: QApplication) -> None:
    app.setStyle("Fusion")
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#1C1C1E"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#F5F5F7"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#26262A"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#2C2C30"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor("#2C2C30"))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor("#F5F5F7"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#F5F5F7"))
    palette.setColor(QPalette.ColorRole.Button, QColor("#2C2C30"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#F5F5F7"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#0A84FF"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
    app.setPalette(palette)


def _notify_existing_instance() -> bool:
    """If another HairGuard instance is already running, ask it to show its window."""
    socket = QLocalSocket()
    socket.connectToServer(INSTANCE_SERVER_NAME)
    if socket.waitForConnected(250):
        socket.write(b"show")
        socket.flush()
        socket.waitForBytesWritten(250)
        socket.disconnectFromServer()
        return True
    return False


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    app = QApplication(sys.argv)
    app.setApplicationName("HairGuard")
    app.setOrganizationName("HairGuard")
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(load_app_icon())
    _apply_dark_palette(app)

    if _notify_existing_instance():
        return 0

    app_state = AppState()
    window = MainWindow(app_state)

    def quit_app() -> None:
        window.prepare_for_quit()
        tray.hide()
        app_state.shutdown()
        EventLogger.shared().flush()
        window.close()
        app.quit()

    tray = HairGuardTrayIcon(
        app_state=app_state,
        on_open_window=window.show_and_activate,
        on_quit=quit_app,
    )
    AlertManager.shared().set_notifier(tray.show_notification)
    tray.show()

    # Single-instance listener so re-launching brings up the main window.
    QLocalServer.removeServer(INSTANCE_SERVER_NAME)
    server = QLocalServer(app)
    if server.listen(INSTANCE_SERVER_NAME):
        def _handle_incoming() -> None:
            conn = server.nextPendingConnection()
            if conn is not None:
                conn.readAll()
                conn.disconnectFromServer()
            window.show_and_activate()

        server.newConnection.connect(_handle_incoming)

    # Register Windows session lock/unlock notification on the main window HWND.
    app_state.screen_lock_observer.start(int(window.winId()))

    # Show window on first launch unless started with --minimized (e.g. Windows Startup).
    if "--minimized" not in sys.argv[1:]:
        window.show_and_activate()

    exit_code = app.exec()
    server.close()
    app_state.shutdown()
    EventLogger.shared().flush()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
