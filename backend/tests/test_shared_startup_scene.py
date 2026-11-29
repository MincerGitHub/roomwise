"""The same tracked demo opens on machines with separate empty runtimes."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil

import pytest

from roomwise import startup_scene as startup
from roomwise.geometry import validate_scene


def shared(monkeypatch, runtime):
    monkeypatch.setenv("ROOMWISE_STARTUP_PRESET", "shared")
    monkeypatch.setenv("ROOMWISE_RUNTIME_DIR", str(runtime))
    return startup.startup_scene()


def test_empty_installations_and_legacy_local_preset_open_identical_shared_room(tmp_path, monkeypatch):
    first, second = tmp_path / "machine-a", tmp_path / "machine-b"
    second.mkdir()
    legacy = second / "default-scene.json"
    legacy.write_text('{"name":"old local room"}', encoding="utf-8")
    scene_a = shared(monkeypatch, first)
    scene_b = shared(monkeypatch, second)
    assert scene_a == scene_b
    assert len(scene_a["items"]) == 6
    assert {item["category"] for item in scene_a["items"]} == {
        "double_bed", "cabinet", "table", "chair", "floor_lamp", "air_conditioner"}
    assert scene_a["room"]["width"] == 5.2 and scene_a["room"]["depth"] == 4.2
    assert validate_scene(scene_b)["valid"]
    assert legacy.read_text(encoding="utf-8") == '{"name":"old local room"}'
    for item in scene_a["items"]:
        relative = item["assetUrl"].removeprefix("/")
        assert (first / relative).read_bytes() == (second / relative).read_bytes()
        assert (first / relative).read_bytes()[:4] == b"glTF"
        assert item.get("photoUrl") is None
        assert not item["furnitureSnapshot"]["photoUrls"]


def test_shared_install_does_not_rewrite_existing_assets_config_or_database(tmp_path, monkeypatch):
    scene = shared(monkeypatch, tmp_path)
    sentinels = [tmp_path / "roomwise.sqlite3", tmp_path / "language.local.json", tmp_path / "uploads/my-photo.jpg"]
    for path in sentinels:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"user-owned-content")
    models = [tmp_path / item["assetUrl"].removeprefix("/") for item in scene["items"]]
    before = {str(path): (path.read_bytes(), path.stat().st_mtime_ns) for path in [*sentinels, *models]}
    assert startup.startup_scene() == scene
    assert before == {str(path): (path.read_bytes(), path.stat().st_mtime_ns) for path in [*sentinels, *models]}


def test_conflicting_destination_is_not_overwritten(tmp_path, monkeypatch):
    manifest = json.loads((startup.SHARED_PRESET / "manifest.json").read_text(encoding="utf-8"))
    destination = tmp_path / "uploads/assets" / manifest["assets"][0]["file"]
    destination.parent.mkdir(parents=True)
    destination.write_bytes(b"another-user-model")
    monkeypatch.setenv("ROOMWISE_STARTUP_PRESET", "shared")
    monkeypatch.setenv("ROOMWISE_RUNTIME_DIR", str(tmp_path))
    with pytest.raises(ValueError, match="another file"):
        startup.startup_scene()
    assert destination.read_bytes() == b"another-user-model"
    assert len(list(destination.parent.iterdir())) == 1


def test_shared_manifest_requires_all_models_and_canonical_names(tmp_path, monkeypatch):
    copied = tmp_path / "bundle"
    shutil.copytree(startup.SHARED_PRESET, copied)
    monkeypatch.setattr(startup, "SHARED_PRESET", copied)
    manifest = json.loads((copied / "manifest.json").read_text(encoding="utf-8"))
    invalid = deepcopy(manifest)
    invalid["assets"][0]["file"] = "../../private.glb"
    (copied / "manifest.json").write_text(json.dumps(invalid), encoding="utf-8")
    with pytest.raises(ValueError, match="path"):
        shared(monkeypatch, tmp_path / "runtime")
    (copied / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (copied / "models" / manifest["assets"][0]["file"]).write_bytes(b"changed model")
    with pytest.raises(ValueError, match="missing or changed"):
        shared(monkeypatch, tmp_path / "runtime")
    assert not (tmp_path / "runtime/uploads").exists()


def test_basic_mode_remains_available_for_explicit_offline_examples(tmp_path, monkeypatch):
    monkeypatch.setenv("ROOMWISE_STARTUP_PRESET", "basic")
    monkeypatch.setenv("ROOMWISE_RUNTIME_DIR", str(tmp_path))
    assert startup.startup_scene() is None
    assert not (tmp_path / "uploads").exists()
