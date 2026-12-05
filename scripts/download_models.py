"""Download official MediaPipe models required by HairGuard for Windows.

Usage:
    python scripts/download_models.py
"""

from __future__ import annotations

from pathlib import Path
import sys
import urllib.request

MODELS = {
    "hand_landmarker.task": (
        "https://storage.googleapis.com/mediapipe-models/"
        "hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task"
    ),
    "selfie_multiclass_256x256.tflite": (
        "https://storage.googleapis.com/mediapipe-models/"
        "image_segmenter/selfie_multiclass_256x256/float32/latest/selfie_multiclass_256x256.tflite"
    ),
}


def download_all(target_dir: Path) -> None:
    target_dir.mkdir(parents=True, exist_ok=True)
    for filename, url in MODELS.items():
        dest = target_dir / filename
        if dest.is_file() and dest.stat().st_size > 0:
            print(f"[skip] {dest} already exists ({dest.stat().st_size:,} bytes)")
            continue
        print(f"[download] {filename} <- {url}")
        tmp = dest.with_suffix(dest.suffix + ".part")
        urllib.request.urlretrieve(url, tmp)
        tmp.replace(dest)
        print(f"[done] {dest} ({dest.stat().st_size:,} bytes)")


def main() -> int:
    repo_root = Path(__file__).resolve().parent.parent
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else (repo_root / "models")
    download_all(target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
