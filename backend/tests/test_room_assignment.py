from copy import deepcopy
import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from roomwise.house_layout import assert_house_invariants, generate_scoped_layouts
from roomwise.house_validation import sync_active_room, validate_house, validate_layout
from roomwise.main import app
from roomwise.room_assignment import allocate_scene, assignment_plans, furniture_groups, move_furniture_room
from roomwise.schemas import Scene


def scene_fixture():
    return json.loads((Path(__file__).parent / "fixtures/whole-house-two-rooms.json").read_text(encoding="utf-8"))


def wrong_room_scene():
    scene = scene_fixture()
    for room in scene["house"]["rooms"]:
        item = room["items"][0]
        if room["id"] == "living":
            item.update(category="double_bed", width=1.5, depth=2., height=.8, label="床")
        else:
            item.update(category="sofa", width=1.8, depth=.8, height=.8, label="沙发")
    scene["items"] = deepcopy(scene["house"]["rooms"][0]["items"])
    return Scene.model_validate(scene).model_dump()


def owners(scene):
    return {item["id"]: room["id"] for room in scene["house"]["rooms"] for item in room["items"]}


@pytest.fixture(autouse=True)
def no_layout_network(monkeypatch):
    monkeypatch.setattr("roomwise.generator.learning_status", lambda: {"available": False})


def test_default_house_generation_reassigns_bed_and_sofa_and_passes_independent_validation():
    scene = wrong_room_scene()
    original = deepcopy(scene)
    response = generate_scoped_layouts(scene, "rules", 1, 42, "house")
    assert response["candidates"], response["diagnostics"]
    for candidate in response["candidates"]:
        assert owners(candidate["scene"]) == {"lamp-0": "bedroom", "lamp-1": "living"}
        assert len(candidate["roomTransfers"]) == 2
        assert_house_invariants(scene, candidate["scene"], "house")
        assert validate_house(candidate["scene"])["valid"]
        assert validate_layout(candidate["scene"], "house", scene)["valid"]
    assert scene == original


@pytest.mark.parametrize("lock", ["roomLocked", "locked"])
def test_room_lock_or_position_lock_keeps_room_but_room_lock_allows_new_position(lock):
    scene = wrong_room_scene()
    scene["items"][0][lock] = True
    source = sync_active_room(scene)
    response = generate_scoped_layouts(source, "rules", 1, 42, "house")
    assert response["candidates"], response["diagnostics"]
    for candidate in response["candidates"]:
        assert owners(candidate["scene"])["lamp-0"] == "living"
        item = next(i for r in candidate["scene"]["house"]["rooms"] for i in r["items"] if i["id"] == "lamp-0")
        assert item[lock]
        if lock == "locked":
            assert item == scene["items"][0]
    # Room lock itself does not prevent room-local placement edits.
    if lock == "roomLocked":
        proposed = deepcopy(source)
        proposed["items"][0]["x"] += .2
        proposed = sync_active_room(proposed)
        assert_house_invariants(source, proposed, "house")


def test_room_generation_never_reassigns_even_when_other_rooms_are_more_suitable():
    scene = wrong_room_scene()
    response = generate_scoped_layouts(scene, "rules", 1, 42, "room")
    assert response["candidates"]
    assert owners(response["candidates"][0]["scene"]) == owners(scene)
    assert_house_invariants(scene, response["candidates"][0]["scene"], "room")


def table_group_scene():
    scene = scene_fixture()
    table = scene["items"][0]
    table.update(category="desk", width=1., depth=.5, height=.75)
    chair = {**table, "id": "desk-chair", "category": "chair", "label": "办公椅", "width": .45,
             "depth": .45, "height": .85, "z": table["z"]+.7, "rotation": 180.}
    scene["items"].append(chair)
    return sync_active_room(scene)


def test_table_chair_and_explicit_relative_preferences_move_as_one_group():
    scene = table_group_scene()
    scene["preferences"] = [{"kind": "face_item", "itemId": "desk-chair", "targetId": "lamp-0", "required": True}]
    scene = sync_active_room(scene)
    groups = furniture_groups(scene)
    group = next(g for g in groups if "lamp-0" in g["itemIds"])
    assert group["itemIds"] == {"lamp-0", "desk-chair"}
    moved, transfers = move_furniture_room(scene, "lamp-0", "bedroom")
    assert {row["itemId"] for row in transfers} == group["itemIds"]
    assert all(owners(moved)[key] == "bedroom" for key in group["itemIds"])
    assert next(r for r in moved["house"]["rooms"] if r["id"] == "bedroom")["preferences"] == scene["preferences"]
    Scene.model_validate(moved)


@pytest.mark.parametrize("kind", ["near_window", "face_window", "center_item"])
def test_room_specific_window_or_center_requirement_pins_its_furniture(kind):
    scene = scene_fixture()
    if kind == "center_item":
        scene["roomGoals"] = [{"kind": kind, "itemId": "lamp-0", "clearance": 1.}]
    else:
        scene["room"]["windows"] = [{"id": "window-a", "wall": "north", "offset": 1., "width": 1., "sillHeight": 1.}]
        scene["preferences"] = [{"kind": kind, "itemId": "lamp-0", "targetId": "window-a", "required": True}]
    scene = sync_active_room(scene)
    groups, plans = assignment_plans(scene)
    group = next(g for g in groups if "lamp-0" in g["itemIds"])
    assert group["pinnedReasons"]
    assert all(plan["mapping"][group["id"]] == "living" for plan in plans)
    with pytest.raises(ValueError, match="要求"):
        move_furniture_room(scene, "lamp-0", "bedroom")


def test_manual_room_change_can_explicitly_change_own_room_lock_but_not_other_group_locks():
    scene = scene_fixture()
    scene["items"][0]["roomLocked"] = True
    moved, _ = move_furniture_room(scene, "lamp-0", "bedroom")
    assert moved["activeRoomId"] == "bedroom"
    assert next(i for i in moved["items"] if i["id"] == "lamp-0")["roomLocked"]
    group = table_group_scene()
    group["preferences"] = [{"kind": "face_item", "itemId": "desk-chair", "targetId": "lamp-0", "required": True}]
    next(i for i in group["items"] if i["id"] == "desk-chair")["roomLocked"] = True
    with pytest.raises(ValueError, match="锁定"):
        move_furniture_room(group, "lamp-0", "bedroom")


def test_manual_selection_can_reassign_one_chair_without_moving_its_inferred_desk():
    scene = table_group_scene()
    moved, transfers = move_furniture_room(scene, "desk-chair", "bedroom")
    assert [row["itemId"] for row in transfers] == ["desk-chair"]
    assert owners(moved)["desk-chair"] == "bedroom"
    assert owners(moved)["lamp-0"] == "living"
    Scene.model_validate(moved)


def test_independent_validation_rejects_a_candidate_that_changes_locked_room_or_splits_group():
    scene = wrong_room_scene()
    scene["items"][0]["roomLocked"] = True
    scene = sync_active_room(scene)
    groups = furniture_groups(scene)
    proposed, _ = allocate_scene(scene, groups, {g["id"]: "bedroom" for g in groups})
    with pytest.raises(ValueError, match="锁定"):
        assert_house_invariants(scene, proposed, "house")
    assert not validate_layout(proposed, "house", scene)["valid"]
    grouped = table_group_scene()
    broken = deepcopy(grouped)
    chair = broken["house"]["rooms"][0]["items"].pop()
    broken["house"]["rooms"][1]["items"].append(chair)
    broken["items"] = deepcopy(broken["house"]["rooms"][0]["items"])
    with pytest.raises(ValueError, match="拆散"):
        assert_house_invariants(grouped, broken, "house")


def test_manual_room_change_api_and_lock_save_load_roundtrip(monkeypatch, tmp_path):
    from roomwise.storage import SceneStore
    monkeypatch.setattr("roomwise.main.store", SceneStore(tmp_path / "assignment.sqlite3"))
    client = TestClient(app)
    scene = scene_fixture()
    scene["items"][0]["roomLocked"] = True
    response = client.post("/api/house/furniture-room", json={"scene": scene, "itemId": "lamp-0", "targetRoomId": "bedroom"})
    assert response.status_code == 200, response.text
    moved = response.json()["scene"]
    assert owners(moved)["lamp-0"] == "bedroom"
    saved = client.post("/api/scenes/save", json={"scene": moved}).json()
    reopened = client.get("/api/scenes/"+saved["id"]).json()
    assert reopened["house"] == moved["house"]
    assert next(i for i in reopened["items"] if i["id"] == "lamp-0")["roomLocked"]
    moved["items"][0]["locked"] = True
    rejected = client.post("/api/house/furniture-room", json={"scene": moved, "itemId": moved["items"][0]["id"], "targetRoomId": "living"})
    assert rejected.status_code == 400
    invalid = client.post("/api/house/furniture-room", json={"scene": scene, "itemId": "missing", "targetRoomId": "bedroom"})
    assert invalid.status_code == 400


def test_room_lock_default_is_false_and_does_not_change_old_scene_dumps():
    scene = scene_fixture()
    restored = Scene.model_validate(scene)
    assert not restored.items[0].roomLocked
    assert "roomLocked" not in restored.model_dump()["items"][0]


def test_oversized_for_source_room_can_move_to_larger_room_instead_of_being_dropped():
    from roomwise.floorplan import make_house, reconcile_spaces
    scene = scene_fixture()
    structure = deepcopy(scene["house"]["structure"])
    # Move the shared wall from x=4 to x=2, retaining the full house boundary.
    for wall in structure["wallSegments"]:
        for key in ("x1", "x2"):
            if abs(wall[key]-4.) < 1e-6:
                wall[key] = 2.
    for space in structure["spaces"]:
        for point in space["polygon"]:
            if point[0] == 4.:
                point[0] = 2.
    house = make_house(reconcile_spaces(structure))
    house["entryOpeningId"] = "entry"
    for room in house["rooms"]:
        room["items"] = []
    active = next(room for room in house["rooms"] if room["id"] == "living")
    bed = {**scene["items"][0], "id": "big-bed", "label": "大床", "category": "double_bed", "width": 3., "depth": 2.1, "x": 1., "z": 2.}
    active["items"] = [bed]
    scene.update(house=house, room=active["room"], items=[deepcopy(bed)], preferences=[])
    original = deepcopy(scene)
    result = generate_scoped_layouts(scene, "rules", 1, 42, "house")
    assert result["candidates"], result["diagnostics"]
    assert owners(result["candidates"][0]["scene"])["big-bed"] == "bedroom"
    assert validate_house(result["candidates"][0]["scene"])["valid"]
    assert scene == original
    scene["items"][0]["roomLocked"] = True
    failed = generate_scoped_layouts(scene, "rules", 1, 42, "house")
    assert not failed["candidates"]


def test_supported_object_follows_host_and_preserves_height_and_support_id():
    scene = table_group_scene()
    desk = scene["items"][0]
    box = {**desk, "id": "desktop-box", "label": "桌面盒子", "category": "storage_box", "width": .2,
           "depth": .2, "height": .2, "y": desk["height"], "supportId": desk["id"]}
    scene["items"].append(box)
    moved, _ = move_furniture_room(scene, desk["id"], "bedroom")
    child = next(i for i in moved["items"] if i["id"] == box["id"])
    assert child["y"] == box["y"] and child["supportId"] == desk["id"]
    assert owners(moved)[box["id"]] == owners(moved)[desk["id"]] == "bedroom"
