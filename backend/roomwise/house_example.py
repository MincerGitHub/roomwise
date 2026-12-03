"""Portable whole-house example with fixed fixtures and generated furniture."""
import json
from pathlib import Path
import re
import shutil

from .schemas import Scene
from .startup_scene import _install_assets, _install_lock, _matches, _shared_scene
from .storage import runtime_directory

PRESET = Path(__file__).resolve().parents[2] / "demo" / "floorplan-house"


def house_example_scene():
    scene = Scene.model_validate(json.loads((PRESET / "scene.json").read_text(encoding="utf-8"))).model_dump()
    manifest = json.loads((PRESET / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("version") != 1 or scene["id"] != manifest.get("preset"):
        raise ValueError("invalid house preset manifest")
    runtime = runtime_directory()
    from .startup_scene import SHARED_PRESET
    shared_manifest = json.loads((SHARED_PRESET / "manifest.json").read_text(encoding="utf-8"))
    expected = {"/uploads/assets/"+record["file"] for record in [*shared_manifest["assets"], *manifest["assets"]]}
    actual = {item["assetUrl"] for room in scene["house"]["rooms"] for item in room["items"] if item.get("assetUrl")}
    if actual != expected:
        raise ValueError("house scene and asset manifests differ")
    reference = manifest["referenceImage"]
    name = reference["file"]
    if not re.fullmatch(r"[a-f0-9]{32}\.png", name) or not re.fullmatch(r"[a-f0-9]{64}", reference["sha256"]):
        raise ValueError("invalid house reference image")
    source = PRESET / name
    if not _matches(source, reference):
        raise ValueError("house reference image is missing or changed")
    url = "/uploads/floorplans/"+name
    if scene["house"]["structure"].get("referenceImageUrl") != url:
        raise ValueError("house reference image does not match scene")
    _shared_scene(runtime)
    _install_assets(runtime, PRESET, manifest["assets"])
    with _install_lock:
        target = runtime / url.removeprefix("/")
        if target.exists() and not _matches(target, reference):
            raise ValueError("house reference destination already contains another file")
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                with target.open("xb") as output, source.open("rb") as original:
                    shutil.copyfileobj(original, output)
            except FileExistsError:
                if not _matches(target, reference):
                    raise ValueError("house reference destination changed while installing") from None
    return scene
