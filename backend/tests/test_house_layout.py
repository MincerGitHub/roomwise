from copy import deepcopy
import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from roomwise import house_layout
from roomwise.house_layout import assert_house_invariants, generate_scoped_layouts
from roomwise.house_validation import check_house_circulation, sync_active_room, validate_house, validate_layout
from roomwise.main import app
from roomwise.schemas import Scene


def house_scene():
    return json.loads((Path(__file__).parent / "fixtures/whole-house-two-rooms.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("scope", ["room", "house"])
def test_real_generation_preserves_inventory_and_scope_and_passes_independent_checks(monkeypatch, scope):
    monkeypatch.setattr("roomwise.generator.learning_status", lambda: {"available": False})
    scene = house_scene()
    before = deepcopy(scene)
    response = generate_scoped_layouts(scene, "rules", 2, 77, scope)
    assert response["candidates"], response["diagnostics"]
    for candidate in response["candidates"]:
        assert candidate["scope"] == scope
        assert_house_invariants(before, candidate["scene"], scope)
        checked = validate_house(candidate["scene"])
        assert checked["valid"], checked
        Scene.model_validate(candidate["scene"])
    assert scene == before


def test_all_doors_and_rooms_are_connected_and_missing_internal_door_is_rejected():
    scene = house_scene()
    good = check_house_circulation(scene)
    assert good["satisfied"] and good["doorCount"] == 2
    scene["house"]["structure"]["openings"] = [o for o in scene["house"]["structure"]["openings"] if o["id"] == "entry"]
    bad = check_house_circulation(scene)
    assert not bad["satisfied"]
    assert any(c["id"] == "room:bedroom" and not c["satisfied"] for c in bad["checks"])



def test_exterior_door_slightly_inside_room_outline_is_selected_as_entry():
    scene = house_scene()
    wall = next(wall for wall in scene["house"]["structure"]["wallSegments"] if wall["id"] == "west-part-0")
    wall["x1"] = wall["x2"] = .2
    result = check_house_circulation(scene)
    assert result["entryOpeningId"] == "entry"
    assert result["satisfied"], result["checks"]


def test_missing_entry_suppresses_dependent_reachability_failures():
    scene = house_scene()
    scene["house"]["structure"]["openings"] = []
    for room in scene["house"]["rooms"]:
        room["room"]["openings"] = []
        room["room"]["door"] = None
    result = check_house_circulation(scene)
    assert result["entryOpeningId"] is None
    check_ids = [check["id"] for check in result["checks"]]
    assert "entry" in check_ids
    assert not any(key.startswith(("door-reachable:", "room:", "item:")) for key in check_ids)
    assert "暂不判断" in result["note"]


def test_locked_furniture_blocking_a_door_causes_atomic_whole_house_failure(monkeypatch):
    monkeypatch.setattr("roomwise.generator.learning_status", lambda: {"available": False})
    scene = house_scene()
    active = next(r for r in scene["house"]["rooms"] if r["id"] == scene["activeRoomId"])
    active["items"][0].update(locked=True, x=.25, z=1.9, width=.45, depth=.8)
    scene["items"] = deepcopy(active["items"])
    original = deepcopy(scene)
    response = generate_scoped_layouts(scene, "rules", 1, 42, "house")
    assert not response["candidates"]
    assert response["diagnostics"].get("failedRoomId") == active["id"]
    assert scene == original


def test_high_scored_room_candidate_that_splits_its_two_doors_is_rejected(monkeypatch):
    scene = house_scene()
    room = scene["house"]["rooms"][0]
    room["items"][0].update(category="sofa", width=3.95, depth=.4, height=1., x=2., z=3.6)
    scene["items"] = deepcopy(room["items"])

    def proposal(local, *args):
        proposed = deepcopy(local)
        proposed["items"][0].update(z=2.)
        return {"candidates": [{"id": "splits-room", "scene": proposed, "score": 100., "mode": "rules"}],
                "diagnostics": {"message": "one proposal"}}

    # Start from a sofa that leaves a door-to-door route on the right. Moving
    # the barrier between opposite doors disconnects them without a collision.
    walls = scene["house"]["structure"]["wallSegments"]
    entry = next(o for o in scene["house"]["structure"]["openings"] if o["id"] == "entry")
    entry["wallId"] = next(w["id"] for w in walls if w["x1"] == 0 and w["x2"] == 4 and w["z1"] == 0)
    entry["offset"] = .45
    scene["house"]["structure"]["openings"][1]["offset"] = 2.5
    from roomwise.floorplan import make_house
    updated = make_house(scene["house"]["structure"])
    previous = {r["id"]: r["items"] for r in scene["house"]["rooms"]}
    for r in updated["rooms"]:
        r["items"] = previous[r["id"]]
    scene["house"]["rooms"] = updated["rooms"]
    scene["room"] = next(r["room"] for r in updated["rooms"] if r["id"] == scene["activeRoomId"])
    before = check_house_circulation(scene)
    assert before["satisfied"], before
    monkeypatch.setattr(house_layout, "generate_layouts", proposal)
    # Explicit source doors now reject this disconnected candidate during the
    # room check, before the additional whole-house circulation comparison.
    from roomwise.house_validation import validate_room
    local = {"id": scene["id"], "name": room["name"], "version": 0,
             "room": scene["room"], "items": deepcopy(scene["items"]), "preferences": []}
    blocked = proposal(local)["candidates"][0]["scene"]
    checked = validate_room(blocked)
    assert checked["metrics"]["accessibility"]["evaluated"]
    assert checked["metrics"]["reachable"] is False
    response = generate_scoped_layouts(scene, "rules", 1, 42, "room")
    assert not response["candidates"]
    assert response["diagnostics"]["scope"] == "room"


def test_existing_issue_in_another_room_does_not_force_it_to_move(monkeypatch):
    monkeypatch.setattr("roomwise.generator.learning_status", lambda: {"available": False})
    scene = house_scene()
    other = next(r for r in scene["house"]["rooms"] if r["id"] != scene["activeRoomId"])
    other["items"][0].update(x=4.5, locked=True)
    original = deepcopy(other)
    response = generate_scoped_layouts(scene, "rules", 1, 42, "room")
    assert response["candidates"], response["diagnostics"]
    candidate = response["candidates"][0]
    assert next(r for r in candidate["scene"]["house"]["rooms"] if r["id"] == other["id"]) == original
    assert not candidate["houseValidation"]["valid"]
    assert "原有问题" in response["diagnostics"]["message"]


def test_schema_syncs_editor_room_and_rejects_duplicate_house_furniture():
    scene = house_scene()
    scene["items"][0]["x"] = 2.5
    normalized = Scene.model_validate(scene).model_dump()
    active = next(r for r in normalized["house"]["rooms"] if r["id"] == normalized["activeRoomId"])
    assert active["items"][0]["x"] == 2.5
    normalized["house"]["rooms"][1]["items"][0]["id"] = active["items"][0]["id"]
    with pytest.raises(ValueError, match="全屋家具 ID"):
        Scene.model_validate(normalized)


def test_room_edit_validation_detects_out_of_scope_changes():
    scene = house_scene()
    proposed = deepcopy(scene)
    proposed["house"]["rooms"][1]["items"][0]["x"] += .5
    result = validate_layout(proposed, "room", scene)
    assert not result["valid"]
    assert any(issue["type"] == "scope_violation" for issue in result["issues"])


def test_house_needs_an_exterior_entry_and_no_partial_layout_escapes():
    scene = house_scene()
    scene["house"]["entryOpeningId"] = "between"
    before = deepcopy(scene)
    result = generate_scoped_layouts(scene, "rules", 1, 42, "house")
    assert not result["candidates"]
    assert "校对全屋结构" in result["diagnostics"]["message"]
    assert before == scene


def test_generation_room_limit_is_bounded_without_calling_solver(monkeypatch):
    scene = house_scene()
    monkeypatch.setattr(house_layout, "MAX_HOUSE_ROOMS", 1)
    monkeypatch.setattr(house_layout, "generate_layouts", lambda *args: pytest.fail("Room limit must be checked first"))
    assert not generate_scoped_layouts(scene, scope="house")["candidates"]


def test_api_whole_house_and_room_scope_survive_save_load(monkeypatch, tmp_path):
    from roomwise.storage import SceneStore
    monkeypatch.setattr("roomwise.generator.learning_status", lambda: {"available": False})
    monkeypatch.setattr("roomwise.main.store", SceneStore(tmp_path / "house.sqlite3"))
    client = TestClient(app)
    scene = house_scene()
    generated = client.post("/api/generate", json={"scene": scene, "scope": "house", "mode": "rules", "count": 1})
    assert generated.status_code == 200
    candidate = generated.json()["candidates"][0]
    checked = client.post("/api/validate", json={"scene": candidate["scene"], "scope": "house"}).json()
    assert checked["valid"] and checked["houseValidation"]["valid"]
    saved = client.post("/api/scenes/save", json={"scene": candidate["scene"]}).json()
    reopened = client.get("/api/scenes/"+saved["id"]).json()
    assert reopened["house"] == candidate["scene"]["house"]
    assert reopened["activeRoomId"] == candidate["scene"]["activeRoomId"]
    local = client.post("/api/generate", json={"scene": reopened, "scope": "room", "mode": "rules", "count": 1}).json()
    assert local["candidates"]
    assert_house_invariants(sync_active_room(reopened), local["candidates"][0]["scene"], "room")
