from copy import deepcopy

import pytest

from roomwise.catalog import CATALOG
from roomwise.geometry import assert_invariants
from roomwise.house_example import house_example_scene
from roomwise.house_layout import assert_house_invariants, generate_scoped_layouts
from roomwise.relative_constraints import evaluate_relative_position, relative_position_placements
from roomwise.supports import wall_mount_errors
from roomwise.wall_appliance_constraints import window_conflicts
from roomwise.window_clearance import storage_window_conflicts


def television():
    return {**deepcopy(next(i for i in CATALOG if i["category"] == "wall_tv")),
            "id": "tv-1", "x": 2., "z": 4.579, "y": 1.3, "depth": .042, "height": .687,
            "rotation": 180., "locked": False, "keep": False, "source": "brought"}


@pytest.mark.parametrize("rotation", [0., 90., 180., 270.])
def test_tv_in_front_of_sofa_uses_actual_walls_and_does_not_require_adjacent_furniture_distance(rotation):
    from roomwise.relative_constraints import target_axes
    sofa = {"id": "sofa", "label": "Sofa", "category": "sofa", "width": 1.9, "depth": .8,
            "height": .85, "x": 3., "z": 3., "rotation": rotation}
    pref = {"kind": "relative_position", "itemId": "tv-1", "targetId": "sofa", "direction": "front", "required": True}
    room = {"width": 6., "depth": 6., "height": 2.7, "door": None, "windows": []}
    tv = television()
    forward, _ = target_axes(sofa)
    # A wall opposite this central sofa is more than 1.5 m from its front edge.
    poses = list(relative_position_placements(tv, sofa, pref, room))
    assert poses
    assert all(not wall_mount_errors(pose, room) for pose in poses)
    for pose in poses:
        assert (pose["x"]-sofa["x"])*forward[0]+(pose["z"]-sofa["z"])*forward[1] > 0
        check = evaluate_relative_position(pose, sofa, pref)
        assert check["satisfied"] and check["metrics"]["maxGapMeters"] is None
    far = {**tv, "x": sofa["x"]+forward[0]*2.5, "z": sofa["z"]+forward[1]*2.5,
           "rotation": (rotation+180)%360}
    assert evaluate_relative_position(far, sofa, pref)["satisfied"]
    # Ordinary relative furniture requests retain their existing gap limit.
    assert not evaluate_relative_position({**far, "category": "cabinet"}, sofa, pref)["satisfied"]


def test_tv_front_request_in_default_house_moves_blocking_cabinet_and_preserves_fixed_kitchen(tmp_path, monkeypatch):
    monkeypatch.setenv("ROOMWISE_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr("roomwise.generator.learning_status", lambda: {"available": False})
    scene = house_example_scene()
    tv = television()
    room = scene["house"]["rooms"][0]
    room["items"].append(tv)
    room["preferences"] = [{"kind": "relative_position", "itemId": tv["id"], "targetId": "sofa-1",
                            "direction": "front", "required": True}]
    scene.update(items=deepcopy(room["items"]), preferences=deepcopy(room["preferences"]))
    original = deepcopy(scene)
    before = {item["id"]: item for item in scene["items"]}
    response = generate_scoped_layouts(scene, "hybrid", 3, 42, "room")
    assert response["candidates"], response["diagnostics"]
    for candidate in response["candidates"]:
        proposed = candidate["scene"]
        after = {item["id"]: item for item in proposed["items"]}
        assert_house_invariants(scene, proposed, "room")
        assert_invariants(scene, proposed)
        assert candidate["validation"]["valid"]
        assert candidate["requirements"]["satisfied"] and candidate["houseValidation"]["valid"]
        assert candidate["validation"]["wallAppliances"]["satisfied"]
        assert not wall_mount_errors(after[tv["id"]], proposed["room"])
        assert not window_conflicts(after[tv["id"]], proposed["room"])
        assert after["sofa-1"] == before["sofa-1"]
        assert after["cabinet-1"] != before["cabinet-1"]
        assert not storage_window_conflicts(after["cabinet-1"], proposed["room"])
        for item in before.values():
            if item["locked"]:
                assert after[item["id"]] == item
    assert scene == original
