"""Annotated pull screenshot capture, storage, and 14-day auto-pruning."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from queue import Queue
import threading
from typing import Callable

import numpy as np
from PySide6.QtCore import QObject, QRectF, QTimer, Signal
from PySide6.QtGui import QImage, QPainter

from .overlay_renderer import draw_detection_overlay
from .paths import screenshots_dir
from .pose_analyzer import FrameGeometry
from .state_machine import GuardState


@dataclass(frozen=True)
class PullScreenshot:
    path: Path
    date: datetime


class PullScreenshotService(QObject):
    """Saves one annotated PNG screenshot per pull episode under
    `%LOCALAPPDATA%\\HairGuard\\Screenshots\\` and automatically prunes files
    older than 14 days.

    Mirrors `EventLogger`: optimistic in-memory updates on the UI thread with
    async file writes/deletes on a dedicated daemon I/O thread.
    """

    screenshots_changed = Signal()

    RETENTION_DAYS = 14
    PRUNE_INTERVAL_MS = 6 * 60 * 60 * 1000  # 6 hours

    _shared: PullScreenshotService | None = None

    def __init__(self, directory: Path | None = None) -> None:
        super().__init__()
        self.directory: Path = directory or screenshots_dir()
        self.directory.mkdir(parents=True, exist_ok=True)
        self._screenshots: list[PullScreenshot] = self._load_existing()

        self._io_queue: Queue[Callable[[], None] | None] = Queue()
        self._io_thread = threading.Thread(
            target=self._io_worker, name="hairguard.screenshot.io", daemon=True
        )
        self._io_thread.start()

        self.prune_expired()

        self._prune_timer = QTimer(self)
        self._prune_timer.setInterval(self.PRUNE_INTERVAL_MS)
        self._prune_timer.timeout.connect(self.prune_expired)
        self._prune_timer.start()

    @classmethod
    def shared(cls) -> PullScreenshotService:
        if cls._shared is None:
            cls._shared = cls()
        return cls._shared

    @property
    def screenshots(self) -> list[PullScreenshot]:
        return list(self._screenshots)

    def _load_existing(self) -> list[PullScreenshot]:
        items: list[PullScreenshot] = []
        try:
            for path in self.directory.iterdir():
                if path.is_file() and path.suffix.lower() == ".png":
                    mtime = datetime.fromtimestamp(path.stat().st_mtime).astimezone()
                    items.append(PullScreenshot(path=path, date=mtime))
        except OSError:
            return []
        items.sort(key=lambda item: item.date)
        return items

    def capture(self, rgb_frame: np.ndarray, geometry: FrameGeometry, state: GuardState) -> None:
        """Composite `rgb_frame` with detection overlay and write PNG asynchronously."""
        h, w, _ = rgb_frame.shape
        contiguous = np.ascontiguousarray(rgb_frame)
        base_image = QImage(
            contiguous.data,
            w,
            h,
            w * 3,
            QImage.Format.Format_RGB888,
        ).copy()  # detach from numpy buffer before painting/saving

        composed = base_image.convertToFormat(QImage.Format.Format_ARGB32)
        painter = QPainter(composed)
        try:
            draw_detection_overlay(
                painter,
                geometry=geometry,
                state=state,
                fitted=QRectF(0, 0, float(w), float(h)),
            )
        finally:
            painter.end()

        now = datetime.now().astimezone()
        stamp = now.strftime("%Y-%m-%d_%H-%M-%S-") + f"{now.microsecond // 1000:03d}"
        out_path = self.directory / f"pull_{stamp}.png"

        self._screenshots.append(PullScreenshot(path=out_path, date=now))
        self.screenshots_changed.emit()

        def _write() -> None:
            try:
                composed.save(str(out_path), "PNG")
            except Exception:
                pass

        self._io_queue.put(_write)

    def delete(self, items: list[PullScreenshot]) -> None:
        paths = {item.path for item in items}
        if not paths:
            return
        self._screenshots = [s for s in self._screenshots if s.path not in paths]
        self.screenshots_changed.emit()

        def _remove() -> None:
            for path in paths:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass

        self._io_queue.put(_remove)

    def prune_expired(self) -> None:
        cutoff = datetime.now().astimezone() - timedelta(days=self.RETENTION_DAYS)
        expired = [s for s in self._screenshots if s.date < cutoff]
        if expired:
            self.delete(expired)

    def _io_worker(self) -> None:
        while True:
            task = self._io_queue.get()
            try:
                if task is None:
                    return
                task()
            finally:
                self._io_queue.task_done()
