from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest

from hairguard.event_logger import EventLogger


class TestEventLogger(unittest.TestCase):
    def test_optimistic_append_and_jsonl_reload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "events.jsonl"
            logger = EventLogger(file_path=log_path)

            notifications = 0

            def on_change() -> None:
                nonlocal notifications
                notifications += 1

            logger.add_listener(on_change)
            ts = datetime(2026, 12, 5, 10, 30, 0, tzinfo=timezone.utc)
            logger.log("pull", 2.75, timestamp=ts)

            # Optimistic in-memory update happens immediately
            self.assertEqual(len(logger.events), 1)
            self.assertEqual(logger.events[0].type, "pull")
            self.assertAlmostEqual(logger.events[0].duration_sec, 2.75)
            self.assertEqual(notifications, 1)

            logger.flush()

            # Reloading from disk recovers the exact event
            reloaded = EventLogger(file_path=log_path)
            self.assertEqual(len(reloaded.events), 1)
            self.assertEqual(reloaded.events[0].type, "pull")
            self.assertAlmostEqual(reloaded.events[0].duration_sec, 2.75)


if __name__ == "__main__":
    unittest.main()
