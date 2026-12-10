from copy import deepcopy
import json

from fastapi.testclient import TestClient

from roomwise.house_example import house_example_scene, PRESET
from roomwise.house_layout import assert_house_invariants, generate_scoped_layouts
from roomwise.house_validation import validate_house, validate_layout
from roomwise.main import app
from roomwise.startup_scene import startup_scene
from roomwise.geometry import validate_scene


def test_house_default_installs_on_empty_machines_without_changing_bedroom_or_user_data(tmp_path, monkeypatch):
    monkeypatch.setenv("ROOMWISE_STARTUP_PRESET", "shared")
    scenes = []
    for name in ("machine-a", "machine-b"):
        runtime = tmp_path / name
        runtime.mkdir()
        sentinels = [runtime / "roomwise.sqlite3", runtime / "default-scene.json"]
        for path in sentinels:
            path.write_bytes(b"user-owned-content")
        monkeypatch.setenv("ROOMWISE_RUNTIME_DIR", str(runtime))
        bedroom = startup_scene()
        scene = house_example_scene()
        scenes.append(scene)
        assert startup_scene() == bedroom and not bedroom.get("house")
        assert len(scene["house"]["rooms"]) == 3
        items = [i for room in scene["house"]["rooms"] for i in room["items"]]
        assert len(items) == 20
        assert sum(bool(i.get("assetUrl")) for i in items) == 12
        fixed = [i for i in items if i["locked"]]
        assert {i["category"] for i in fixed} == {"kitchen_counter", "kitchen_sink", "stove", "bathroom_sink", "toilet", "shower", "refrigerator", "washing_machine", "water_heater", "wall_tv", "range_hood", "wall_cabinet"}
        assert all(i["roomLocked"] and not i["keep"] for i in fixed)
        assert sum(not i["locked"] for i in items) == 7
        supplied = {i["category"]: room["id"] for room in scene["house"]["rooms"] for i in room["items"]
                    if i["category"] in {"refrigerator", "washing_machine", "water_heater", "toilet", "wall_tv", "range_hood"}}
        assert supplied == {"refrigerator": "room-0", "wall_tv": "room-0", "range_hood": "room-0", "washing_machine": "room-2", "water_heater": "room-2", "toilet": "room-2"}
        hood = next(i for i in items if i["category"] == "range_hood")
        stove = next(i for i in items if i["category"] == "stove")
        assert hood["locked"] and hood["assetUrl"]
        assert hood["x"] == stove["x"] and hood["rotation"] == stove["rotation"]
        assert hood["y"] > stove["height"]
        kitchen = [i for i in items if i["category"] in {"refrigerator", "kitchen_sink", "stove", "kitchen_counter"}]
        assert [i["category"] for i in sorted(kitchen,key=lambda i:-i["x"])] == ["refrigerator", "kitchen_sink", "stove", "kitchen_counter"]
        upper = [i for i in items if i["category"] == "wall_cabinet"]
        assert len(upper) == 2 and all(i["y"] == hood["y"] and i["locked"] for i in upper)
        assert min(i["x"] for i in upper) < hood["x"] < max(i["x"] for i in upper)
        for item in items:
            if item.get("assetUrl"):
                assert (runtime / item["assetUrl"].removeprefix("/")).read_bytes()[:4] == b"glTF"
        reference = runtime / scene["house"]["structure"]["referenceImageUrl"].removeprefix("/")
        assert reference.read_bytes().startswith(b"\x89PNG")
        assert validate_house(scene)["valid"]
        assert all(p.read_bytes() == b"user-owned-content" for p in sentinels)
        paths = [p for p in runtime.rglob("*") if p.is_file()]
        before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in paths}
        assert house_example_scene() == scene
        assert before == {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in paths}
    assert scenes[0] == scenes[1]


def test_default_house_generation_preserves_fixed_facilities_and_room_generation_keeps_other_rooms(tmp_path, monkeypatch):
    monkeypatch.setenv("ROOMWISE_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr("roomwise.generator.learning_status", lambda: {"available": False})
    scene = house_example_scene()
    original = deepcopy(scene)
    response = generate_scoped_layouts(scene, "hybrid", 3, 42, "house")
    assert len(response["candidates"]) == 3, response["diagnostics"]
    locked = {i["id"]: (r["id"], i) for r in scene["house"]["rooms"] for i in r["items"] if i["locked"]}
    for candidate in response["candidates"]:
        proposed = candidate["scene"]
        assert_house_invariants(scene, proposed, "house")
        assert candidate["houseValidation"]["valid"]
        after = {i["id"]: (r["id"], i) for r in proposed["house"]["rooms"] for i in r["items"]}
        assert all(after[key] == value for key, value in locked.items())
    # The bedroom remains independently editable after opening the whole home.
    room = scene["house"]["rooms"][1]
    scene.update(activeRoomId=room["id"], room=deepcopy(room["room"]), items=deepcopy(room["items"]), preferences=deepcopy(room["preferences"]))
    response = generate_scoped_layouts(scene, "rules", 1, 42, "room")
    assert response["candidates"], response["diagnostics"]
    for candidate in response["candidates"]:
        assert_house_invariants(scene, candidate["scene"], "room")
    assert original["house"] == scene["house"]


def test_fridge_cannot_cross_short_return_wall_even_inside_the_room_polygon(tmp_path, monkeypatch):
    monkeypatch.setenv("ROOMWISE_RUNTIME_DIR", str(tmp_path))
    scene = house_example_scene()
    assert validate_house(scene)["valid"]
    fridge = next(item for item in scene["items"] if item["id"] == "fridge-1")
    fridge["x"] = 3.135  # Previously accepted, but overlaps physical wall-6 by 5 cm.
    assert validate_scene(scene)["valid"]
    result = validate_house(scene)
    assert not result["valid"]
    issue = next(issue for issue in result["issues"] if issue["type"] == "structural_wall_collision")
    assert issue["itemIds"] == ["fridge-1"] and issue["wallIds"] == ["wall-6"]
    assert not validate_layout(scene, "room")["valid"]


def test_example_api_uses_the_shared_house_preset(tmp_path, monkeypatch):
    monkeypatch.setenv("ROOMWISE_RUNTIME_DIR", str(tmp_path))
    response = TestClient(app).get("/api/house-example")
    assert response.status_code == 200
    expected = json.loads((PRESET / "scene.json").read_text(encoding="utf-8"))
    assert response.json()["scene"]["house"]["structure"]["spaces"] == expected["house"]["structure"]["spaces"]
    assert not (tmp_path / "roomwise.sqlite3").exists()
