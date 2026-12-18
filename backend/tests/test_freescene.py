from copy import deepcopy
import sys
from types import SimpleNamespace

import pytest

from roomwise.catalog import demo_scene
from roomwise.freescene import _map_layout
from roomwise.generator import generate_layouts
from roomwise.geometry import assert_invariants


def test_layout_adapter_preserves_identity_dimensions_and_locked_pose():
    scene = demo_scene()
    scene["items"][0]["locked"] = True
    locked = deepcopy(scene["items"][0])
    objects = []
    for index, item in enumerate(scene["items"]):
        objects.append({"category": item["category"], "x": float(index), "z": float(index) * .2,
                        "rotation": 30.0})

    proposal = _map_layout(scene, {"objects": objects})

    assert_invariants(scene, proposal)
    assert proposal["items"][0]["x"] == locked["x"]
    assert proposal["items"][0]["rotation"] == locked["rotation"]
    assert [(item["id"], item["width"], item["depth"], item["height"])
            for item in proposal["items"]] == [
                (item["id"], item["width"], item["depth"], item["height"])
                for item in scene["items"]
            ]


def test_layout_adapter_rejects_category_count_mismatch():
    scene = demo_scene()
    objects = [{"category": item["category"], "x": 0, "z": 0, "rotation": 0}
               for item in scene["items"][:-1]]
    with pytest.raises(ValueError, match="类别或数量不匹配"):
        _map_layout(scene, {"objects": objects})


def test_freescene_mode_uses_generator_and_marks_provenance(monkeypatch):
    scene = demo_scene()
    scene["items"] = [item for item in scene["items"] if item["id"] == "desk-1"]
    scene["preferences"] = []
    proposal = deepcopy(scene)
    proposal["items"][0]["x"] += .1
    fake = SimpleNamespace(model_status=lambda: {"available": True},
                           propose_scene=lambda value, seed: proposal)
    monkeypatch.setitem(sys.modules, "roomwise.freescene", fake)
    monkeypatch.setattr("roomwise.generator.learning_status", lambda: {"available": False})

    result = generate_layouts(scene, mode="freescene", count=1, seed=17)

    assert len(result["candidates"]) == 1
    assert result["candidates"][0]["provenance"]["freeScene"] is True
    assert result["candidates"][0]["provenance"]["geometricRepair"] is False


def test_freescene_mode_does_not_fallback_when_unavailable(monkeypatch):
    scene = demo_scene()
    monkeypatch.setattr("roomwise.generator.learning_status", lambda: {"available": False})
    result = generate_layouts(scene, mode="freescene", count=1)
    assert result["candidates"] == []
    assert "FreeScene 尚未配置完整" in result["diagnostics"]["message"]
