"""JSONL event log store with optimistic in-memory updates and async disk writes."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
from queue import Queue
import threading
from typing import Callable

from .paths import events_file_path


@dataclass(frozen=True)
class GuardEvent:
    timestamp: datetime
    type: str  # "pull"
    duration_sec: float

    def to_json_line(self) -> str:
        # Match macOS ISO-8601 UTC format for log compatibility.
        ts = self.timestamp.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        return json.dumps(
            {
                "timestamp": ts,
                "type": self.type,
                "durationSec": round(self.duration_sec, 3),
            },
            separators=(",", ":"),
        )

    @classmethod
    def from_json_line(cls, line: str) -> GuardEvent | None:
        text = line.strip()
        if not text:
            return None
        try:
            raw = json.loads(text)
            ts_str = str(raw["timestamp"])
            if ts_str.endswith("Z"):
                ts_str = ts_str[:-1] + "+00:00"
            ts = datetime.fromisoformat(ts_str).astimezone()
            event_type = str(raw["type"])
            duration = float(raw["durationSec"])
            return cls(timestamp=ts, type=event_type, duration_sec=duration)
        except (KeyError, TypeError, ValueError):
            return None


class EventLogger:
    """Stores pull episodes in `%LOCALAPPDATA%\\HairGuard\\events.jsonl`.

    Updates the in-memory list immediately and persists lines asynchronously
    on a dedicated daemon I/O thread so the UI never blocks on disk writes.
    """

    _shared: EventLogger | None = None

    def __init__(self, file_path: Path | None = None) -> None:
        self.file_path: Path = file_path or events_file_path()
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._events: list[GuardEvent] = self._load_existing()
        self._listeners: list[Callable[[], None]] = []
        self._io_queue: Queue[str | None] = Queue()
        self._io_thread = threading.Thread(
            target=self._io_worker, name="hairguard.eventlogger.io", daemon=True
        )
        self._io_thread.start()

    @classmethod
    def shared(cls) -> EventLogger:
        if cls._shared is None:
            cls._shared = cls()
        return cls._shared

    @property
    def events(self) -> list[GuardEvent]:
        with self._lock:
            return list(self._events)

    def add_listener(self, callback: Callable[[], None]) -> None:
        with self._lock:
            if callback not in self._listeners:
                self._listeners.append(callback)

    def remove_listener(self, callback: Callable[[], None]) -> None:
        with self._lock:
            if callback in self._listeners:
                self._listeners.remove(callback)

    def log(
        self,
        event_type: str,
        duration: float,
        timestamp: datetime | None = None,
    ) -> GuardEvent:
        event = GuardEvent(
            timestamp=timestamp or datetime.now().astimezone(),
            type=event_type,
            duration_sec=duration,
        )
        with self._lock:
            self._events.append(event)
            listeners = list(self._listeners)

        self._io_queue.put(event.to_json_line() + "\n")
        for listener in listeners:
            listener()
        return event

    def flush(self) -> None:
        """Wait for all pending disk writes to complete (useful in tests and shutdown)."""
        self._io_queue.join()

    def _load_existing(self) -> list[GuardEvent]:
        if not self.file_path.is_file():
            return []
        loaded: list[GuardEvent] = []
        try:
            with self.file_path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    event = GuardEvent.from_json_line(line)
                    if event is not None:
                        loaded.append(event)
        except OSError:
            return []
        return loaded

    def _io_worker(self) -> None:
        while True:
            item = self._io_queue.get()
            try:
                if item is None:
                    return
                with self.file_path.open("a", encoding="utf-8") as fh:
                    fh.write(item)
            except OSError:
                pass
            finally:
                self._io_queue.task_done()
