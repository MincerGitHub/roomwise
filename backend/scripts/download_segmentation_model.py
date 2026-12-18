"""Download the official Ultralytics segmentation weights into the project."""
from pathlib import Path
import httpx


def main():
    target = Path(__file__).resolve().parents[2] / "artifacts/detectors/yolo11s-seg.pt"
    if target.is_file():
        print("Model already installed:", target)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".download")
    try:
        with httpx.Client(timeout=60, follow_redirects=True, trust_env=False) as client:
            with client.stream("GET", "https://github.com/ultralytics/assets/releases/download/v8.3.0/yolo11s-seg.pt") as response:
                response.raise_for_status()
                with temporary.open("wb") as handle:
                    for chunk in response.iter_bytes():
                        handle.write(chunk)
        if temporary.stat().st_size < 1_000_000:
            raise ValueError("Downloaded model is incomplete")
        temporary.replace(target)
        print("Installed:", target)
    finally:
        temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
