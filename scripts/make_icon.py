"""Convert resources/AppIcon.svg into resources/AppIcon.ico for Windows builds."""

from __future__ import annotations

import os
from pathlib import Path
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QGuiApplication, QIcon


def main() -> int:
    repo_root = Path(__file__).resolve().parent.parent
    svg = repo_root / "resources" / "AppIcon.svg"
    ico = repo_root / "resources" / "AppIcon.ico"
    if not svg.is_file():
        print(f"[skip] {svg} not found")
        return 0

    _app = QGuiApplication(sys.argv)
    pixmap = QIcon(str(svg)).pixmap(256, 256)
    if pixmap.isNull():
        print(f"[warn] Failed to render {svg}")
        return 0
    if pixmap.save(str(ico), "ICO"):
        print(f"[done] Generated {ico}")
    else:
        print(f"[warn] Failed to save {ico}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
