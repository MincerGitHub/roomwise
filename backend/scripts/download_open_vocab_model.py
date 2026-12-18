"""Download YOLOE open-vocabulary furniture segmentation weights."""
from pathlib import Path
import httpx

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / "artifacts" / "detectors" / "yoloe-11s-seg-pf.pt"
URL = "https://github.com/ultralytics/assets/releases/download/v8.3.0/yoloe-11s-seg-pf.pt"

def main():
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    if TARGET.is_file() and TARGET.stat().st_size > 1_000_000:
        print("Model already installed:", TARGET)
        return
    temp = TARGET.with_suffix(".download")
    try:
        with httpx.Client(timeout=120, follow_redirects=True) as client:
            with client.stream("GET", URL) as response:
                response.raise_for_status()
                with temp.open("wb") as out:
                    for chunk in response.iter_bytes():
                        out.write(chunk)
        if temp.stat().st_size < 1_000_000:
            raise ValueError("Downloaded YOLOE weights are incomplete")
        temp.replace(TARGET)
        print("Installed:", TARGET)
    finally:
        temp.unlink(missing_ok=True)

if __name__ == "__main__":
    main()
