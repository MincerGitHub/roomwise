from copy import deepcopy
import json
from pathlib import Path

import pytest

from roomwise.bedside_constraints import bedside_assignments, evaluate_bedside_preference
from roomwise.functional_constraints import evaluate_functional_spaces
from roomwise.geometry import footprint, validate_scene
from roomwise.house_layout import assert_house_invariants, generate_scoped_layouts
from roomwise.layout_templates import _groups, _group_positions
from roomwise.schemas import Scene


def fixture():
    return Scene.model_validate(json.loads((Path(__file__).parent / "fixtures/bedroom-bedside-lamp.json").read_text(encoding="utf-8"))).model_dump()


def test_five_piece_bedroom_search_places_lamp_and_table_together_and_keeps_all_use_spaces(monkeypatch):
    monkeypatch.setattr("roomwise.generator.learning_status", lambda: {"available": False})
    scene = fixture()
    before = deepcopy(scene)
    result = generate_scoped_layouts(scene, "hybrid", 3, 42, "room")
    assert result["candidates"], result["diagnostics"]
    for candidate in result["candidates"]:
        proposed = candidate["scene"]
        assert_house_invariants(scene, proposed, "room")
        assert candidate["validation"]["valid"] and candidate["houseValidation"]["valid"]
        assert candidate["requirements"]["satisfied"] and candidate["functionalRelations"]["satisfied"]
        assert evaluate_functional_spaces(proposed)["satisfied"]
        items = {item["id"]: item for item in proposed["items"]}
        for item_id in ("lamp-1", "nightstand-1"):
            check = evaluate_bedside_preference(items[item_id], items["bed-1"], {"itemId": item_id, "targetId": "bed-1"})
            assert check["satisfied"]
            assert check["metrics"]["maxHeadOffsetErrorMeters"] == .30
        assert footprint(items["lamp-1"]).intersection(footprint(items["nightstand-1"])).area < 1e-6
        assert candidate["validation"]["metrics"]["doorConflicts"] == 0
        assert candidate["validation"]["metrics"]["cabinetDoorConflicts"] == 0
    assert scene == before


@pytest.mark.parametrize("side", ["left", "right"])
def test_joint_group_preserves_explicit_side_and_fixed_bed_and_table(side):
    scene = fixture()
    items = {item["id"]: item for item in scene["items"]}
    bed = {**items["bed-1"], "x": 3., "z": 3., "locked": True}
    stand = {**items["nightstand-1"], "x": 1.6455, "z": 2.545, "locked": True}
    lamp = items["lamp-1"]
    scene["items"] = [bed, stand, lamp]
    scene["preferences"][0]["side"] = side
    assignments = bedside_assignments(scene)
    groups = list(_group_positions(bed, [stand, lamp], "bed", {"width": 6., "depth": 6., "height": 2.7, "windows": [], "door": None}, assignments))
    assert groups
    for placed in groups:
        assert placed[0] == bed and placed[1] == stand
        assert evaluate_bedside_preference(placed[2], bed, scene["preferences"][0])["satisfied"]


def test_unrequested_lamp_does_not_silently_join_the_bed_group():
    scene = fixture()
    scene["preferences"] = []
    groups = _groups(scene["items"], bedside_assignments(scene))
    assert all(item["id"] != "lamp-1" for anchor, attached, _ in groups for item in attached)
