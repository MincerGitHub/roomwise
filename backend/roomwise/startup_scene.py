"""Shared opening scene and optional local presets, independent of saved plans."""
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from threading import Lock

from .schemas import Scene
from .storage import runtime_directory

SHARED_PRESET = Path(__file__).resolve().parents[2] / "demo" / "startup-bedroom"
_install_lock = Lock()


@lru_cache(maxsize=32)
def _sha256(path_string, modified, size):
    hasher = hashlib.sha256()
    with Path(path_string).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _matches(path, record):
    if not path.is_file():
        return False
    stat = path.stat()
    return stat.st_size == record["bytes"] and _sha256(str(path), stat.st_mtime_ns, stat.st_size) == record["sha256"]


def _install_assets(runtime, preset, records):
    """Install declared, verified demo GLBs without overwriting user files."""
    by_url = {}
    for record in records:
        name = record["file"]
        if not re.fullmatch(r"[a-f0-9]{32}\.glb", name) or not re.fullmatch(r"[a-f0-9]{64}", record["sha256"]):
            raise ValueError("invalid demo asset path")
        if type(record["bytes"]) is not int or not 20 <= record["bytes"] <= 50 * 1024 * 1024:
            raise ValueError("invalid demo asset size")
        if not _matches(preset / "models" / name, record):
            raise ValueError("shared demo model is missing or changed")
        url = "/uploads/assets/" + name
        if url in by_url:
            raise ValueError("duplicate demo asset")
        by_url[url] = record
    with _install_lock:
        # Check every existing destination before adding anything. A user's
        # different file at the same path is never overwritten.
        for record in records:
            target = runtime / "uploads" / "assets" / record["file"]
            if target.exists() and not _matches(target, record):
                raise ValueError("demo destination already contains another file")
        for record in records:
            source = preset / "models" / record["file"]
            target = runtime / "uploads" / "assets" / record["file"]
            if target.exists():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                with target.open("xb") as output, source.open("rb") as original:
                    shutil.copyfileobj(original, output)
            except FileExistsError:
                if not _matches(target, record):
                    raise ValueError("demo destination changed while installing") from None
    return set(by_url)


def _shared_scene(runtime):
    """Install only the six declared demo GLBs; never import a user database."""
    manifest = json.loads((SHARED_PRESET / "manifest.json").read_text(encoding="utf-8"))
    scene = Scene.model_validate(json.loads((SHARED_PRESET / "scene.json").read_text(encoding="utf-8"))).model_dump()
    records = manifest["assets"]
    if manifest.get("version") != 1 or len(records) != len(scene["items"]):
        raise ValueError("invalid shared preset manifest")
    if any(not re.fullmatch(r"[a-f0-9]{32}\.glb", record["file"]) for record in records):
        raise ValueError("invalid demo asset path")
    if {item.get("assetUrl") for item in scene["items"]} != {"/uploads/assets/"+record["file"] for record in records}:
        raise ValueError("scene and asset manifest differ")
    _install_assets(runtime, SHARED_PRESET, records)
    scene.update(id="generated-bedroom-demo", version=0)
    return scene

def startup_scene():
    runtime = runtime_directory()
    mode = os.getenv("ROOMWISE_STARTUP_PRESET", "shared").strip().lower()
    if mode == "basic":
        return None
    if mode == "shared":
        # The shared preset wins over machine-specific legacy defaults, so
        # teammates with different runtime folders still open the same room.
        return _shared_scene(runtime)
    if mode != "local":
        raise ValueError("ROOMWISE_STARTUP_PRESET must be shared, local or basic")
    path = runtime / "default-scene.json"
    try:
        if not path.is_file() or path.stat().st_size > 1024 * 1024:
            return None
        scene = Scene.model_validate(json.loads(path.read_text(encoding="utf-8"))).model_dump()
        # Local opening presets must resolve to actual imported GLBs. A copied
        # preset on another installation should use the normal offline example.
        for item in scene["items"]:
            url = item.get("assetUrl") or ""
            if not re.fullmatch(r"/uploads/assets/[a-f0-9]{32}\.glb", url):
                return None
            if not (runtime / url.removeprefix("/")).is_file():
                return None
        scene.update(id="generated-bedroom-demo", version=0)
        return scene
    except (OSError, ValueError):
        return None
