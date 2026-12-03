from copy import deepcopy
import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from roomwise.generator import generate_layouts
from roomwise.geometry import placement_errors, validate_scene
from roomwise.house_example import house_example_scene
from roomwise.house_validation import validate_house
from roomwise.main import app
from roomwise.window_clearance import storage_window_conflicts


def cabinet(**patch):
    return {"id": "storage", "label": "Tall cabinet", "category": "cabinet", "width": 1.2, "depth": .4,
            "height": 1.8, "x": 2.5, "z": 4.7, "rotation": 180, "locked": False, "keep": False,
            "source": "brought", **patch}


def room(wall="north"):
    return {"width": 5., "depth": 5., "height": 2.7, "door": None,
            "windows": [{"id": "window", "wall": wall, "offset": 1.5, "width": 2., "sillHeight": 1., "height": 1.2}]}


@pytest.mark.parametrize("wall,x,z,rotation", [("north", 2.5, 4.7, 180), ("south", 2.5, .3, 0),
                                                ("west", .3, 2.5, 90), ("east", 4.7, 2.5, 270)])
@pytest.mark.parametrize("category", ["wardrobe", "cabinet", "bookshelf", "shelf", "children_cabinet", "tv_stand", "nightstand"])
def test_storage_cannot_obstruct_any_wall_window_but_a_low_cabinet_can(wall, x, z, rotation, category):
    item = cabinet(category=category, x=x, z=z, rotation=rotation)
    space = room(wall)
    assert storage_window_conflicts(item, space)
    assert placement_errors(item, space, [])
    check = validate_scene({"room": space, "items": [item]})
    assert not check["valid"]
    assert check["issues"][0]["type"] == "window_blocked"
    assert not storage_window_conflicts({**item, "height": 1.}, space)
    assert not placement_errors({**item, "height": 1.}, space, [])
    assert not storage_window_conflicts({**item, "y": 2.21, "height": .3}, space)


def test_window_region_uses_actual_rotated_footprint_lateral_span_and_indoor_distance():
    space = room()
    assert storage_window_conflicts(cabinet(rotation=45, x=3.5, z=4.4), space)
    assert not storage_window_conflicts(cabinet(x=.65), space)
    assert not storage_window_conflicts(cabinet(z=4.19), space)
    # An ordinary desktop can still serve a near-window work area.
    assert not storage_window_conflicts(cabinet(category="desk", height=.75), space)


def test_thick_and_slanted_imported_wall_openings_are_checked_without_legacy_windows():
    space = {"width": 5., "depth": 5., "height": 2.7, "door": None, "windows": [],
             "polygon": [[0, 1], [1, 0], [5, 0], [5, 5], [0, 5]],
             "wallSegments": [{"id": "diagonal", "x1": 0, "z1": 1, "x2": 1, "z2": 0, "thickness": .3, "height": 2.7}],
             "openings": [{"id": "diagonal-window", "kind": "window", "wallId": "diagonal", "offset": .2,
                           "width": 1., "sillHeight": .9, "height": 1.2}]}
    item = cabinet(width=.4, depth=.3, x=.7, z=.7, rotation=45)
    conflicts = storage_window_conflicts(item, space)
    assert conflicts and conflicts[0]["windowId"] == "diagonal-window"
    assert not storage_window_conflicts({**item, "x": 3, "z": 3}, space)
    # The default house has a 43 cm exterior wall whose centerline lies outside
    # the usable room. A narrow cabinet at the window edge must still be caught.
    scene = json.loads((Path(__file__).parents[2] / "demo/floorplan-house/scene.json").read_text(encoding="utf-8"))
    local = scene["house"]["rooms"][0]["room"]
    local["windows"] = []
    assert storage_window_conflicts(cabinet(x=2, z=.3, rotation=0), local)


def test_manual_and_house_validation_report_storage_window_obstruction_and_locks_do_not_waive_it(tmp_path, monkeypatch):
    monkeypatch.setenv("ROOMWISE_RUNTIME_DIR", str(tmp_path))
    scene = house_example_scene()
    item = next(i for i in scene["items"] if i["id"] == "cabinet-1")
    item.update(x=2.6, z=.2055, rotation=0, locked=True)
    before = deepcopy(scene)
    checked = TestClient(app).post("/api/validate", json={"scene": scene, "scope": "house"})
    assert checked.status_code == 200 and not checked.json()["valid"]
    issue = next(i for i in checked.json()["issues"] if i["type"] == "window_blocked")
    assert issue["itemIds"] == [item["id"]] and issue["roomId"] == "room-0"
    response = generate_layouts(scene, "rules", 1, 42)
    assert not response["candidates"]
    assert scene == before
    assert not validate_house(scene)["valid"]
