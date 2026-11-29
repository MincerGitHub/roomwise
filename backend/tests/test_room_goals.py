"""Room-wide intentions must produce checked layouts, never partial edits."""
from copy import deepcopy
import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from roomwise import command_service, intent_planner
from roomwise.commands import apply_command
from roomwise.generator import generate_layouts
from roomwise.geometry import assert_invariants, footprint, validate_scene
from roomwise.main import app
from roomwise.room_goals import evaluate_room_goals, goal_zone, room_center
from roomwise.schemas import Scene


PHRASES = [
    ("我想要房间中间留出空间大一点", "open_center"),
    ("你自己决定，总之把中间空间留大一点", "open_center"),
    ("我希望正对门的空间不要有任何家具", "clear_door"),
    ("把床移到房间中间", "center_item"),
    ("把床移到房间中间，如果被某个家具挡住了，把那个家具移开", "center_item"),
]


def shared_scene():
    return json.loads((Path(__file__).resolve().parents[2] / "demo/startup-bedroom/scene.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("text,kind", PHRASES)
def test_screenshot_phrases_create_goals_locally_without_moving_any_furniture(monkeypatch, text, kind):
    monkeypatch.setattr(command_service, "language_status", lambda: pytest.fail("Complete room goals are local"))
    monkeypatch.setattr(command_service, "plan_command", lambda *args: pytest.fail("No language call needed"))
    scene = shared_scene()
    original = deepcopy(scene)
    reply = command_service.interpret_command(scene, text)
    assert reply["action"] == "generate", reply
    assert reply["scene"]["roomGoals"][-1]["kind"] == kind
    assert reply["scene"]["items"] == original["items"]
    assert reply["scene"]["room"] == original["room"]
    assert scene == original
    Scene.model_validate(reply["scene"])


@pytest.mark.parametrize("kind", ["open_center", "center_item", "clear_door"])
def test_shared_furniture_can_be_rearranged_to_pass_goal_geometry_and_functional_checks(monkeypatch, kind):
    monkeypatch.setattr("roomwise.generator.learning_status", lambda: {"available": False})
    scene = shared_scene()
    if kind == "clear_door":
        # The cabinet is actually in the door's projection and initially locked.
        next(item for item in scene["items"] if item["id"] == "cabinet-1")["locked"] = False
    scene["roomGoals"] = [{"kind": kind, "clearance": 1., **({"itemId": "bed-1"} if kind == "center_item" else {})}]
    original = deepcopy(scene)
    result = generate_layouts(scene, mode="hybrid", count=1, seed=43)
    assert result["candidates"], result["diagnostics"]
    for candidate in result["candidates"]:
        proposed = candidate["scene"]
        assert_invariants(original, proposed)
        assert validate_scene(proposed)["valid"]
        assert candidate["requirements"]["satisfied"]
        assert candidate["functionalRelations"]["satisfied"]
        assert candidate["functionalSpaces"]["satisfied"]
        assert all(check["satisfied"] for check in evaluate_room_goals(proposed))
        assert candidate["provenance"]["layoutNetwork"] is False
        if kind == "center_item":
            bed = next(item for item in proposed["items"] if item["id"] == "bed-1")
            assert ((bed["x"]-room_center(scene["room"])[0])**2 + (bed["z"]-room_center(scene["room"])[1])**2)**.5 <= .150001
            chair = next(item for item in proposed["items"] if item["id"] == "chair-1")
            assert (chair["x"], chair["z"]) != (1.5, 2.435)
    assert scene == original


def test_locked_cabinet_in_door_projection_is_named_and_never_automatically_unlocked(monkeypatch):
    monkeypatch.setattr("roomwise.generator.learning_status", lambda: {"available": False})
    scene = shared_scene()
    scene["roomGoals"] = [{"kind": "clear_door", "clearance": 1.}]
    original = deepcopy(scene)
    result = generate_layouts(scene, mode="hybrid", count=1)
    assert not result["candidates"]
    assert "花格柜" in result["diagnostics"]["message"]
    assert "已锁定" in result["diagnostics"]["message"]
    assert scene == original


@pytest.mark.parametrize("wall", ["north", "south", "east", "west"])
def test_door_no_placement_strip_is_oriented_from_the_actual_door(wall):
    room = {"width": 6., "depth": 4., "height": 2.7, "windows": [], "door": {"wall": wall, "offset": .5, "width": .9}}
    zone = goal_zone(room, {"kind": "clear_door"})
    assert zone.bounds == ((.5, 0., 1.4, 4.) if wall in {"north", "south"} else (0., .5, 6., 1.4))


def test_followup_increases_clear_area_and_replaces_the_existing_goal():
    first = command_service.interpret_command(shared_scene(), PHRASES[0][0])["scene"]
    second = command_service.interpret_command(first, PHRASES[1][0])["scene"]
    assert len(second["roomGoals"]) == 1
    assert second["roomGoals"][0]["clearance"] > first["roomGoals"][0]["clearance"]


@pytest.mark.parametrize("text", ["不要把床移到房间中间", "把床移到房间中间并变成红色", "把中间空间留大一点，床变成红色"])
def test_negated_or_partly_unsupported_instructions_do_not_execute_a_fragment(text):
    scene = shared_scene()
    original = deepcopy(scene)
    reply = command_service.interpret_command(scene, text)
    assert reply["action"] in {"clarify", "unsupported"}, reply
    assert "scene" not in reply
    assert scene == original


def test_conflicting_center_goals_are_explained_without_losing_the_prior_goal():
    scene = command_service.interpret_command(shared_scene(), PHRASES[0][0])["scene"]
    reply = command_service.interpret_command(scene, PHRASES[3][0])
    assert reply["action"] == "clarify" and "冲突" in reply["message"]
    assert "scene" not in reply


@pytest.mark.parametrize("operations", [
    [{"name": "clear_center"}], [{"name": "clear_door"}],
    [{"name": "center_item", "itemIds": ["bed-1"]}],
    [{"name": "lock", "itemIds": ["cabinet-1"]}, {"name": "center_item", "itemIds": ["bed-1"]}],
])
def test_allowlisted_model_plans_compile_to_the_same_goal_executor(operations):
    scene = shared_scene()
    canonical = intent_planner.compile_plan({"action": "apply", "operations": operations}, scene)
    reply = apply_command(scene, canonical)
    assert reply["action"] == "generate", reply
    assert reply["scene"]["roomGoals"]
    assert reply["scene"]["items"] == scene["items"]


def test_goal_api_roundtrip_keeps_target_and_independent_validation():
    scene = shared_scene()
    client = TestClient(app)
    reply = client.post("/api/command", json={"scene": scene, "text": PHRASES[3][0]}).json()
    assert reply["action"] == "generate"
    restored = json.loads(Scene.model_validate(reply["scene"]).model_dump_json())
    check = client.post("/api/validate", json={"scene": restored})
    assert check.status_code == 200
    center_check = next(c for c in check.json()["requirements"]["checks"] if c["kind"] == "center_item")
    assert not center_check["satisfied"]  # Goal recognition itself never claims it was fulfilled.
    assert center_check["itemId"] == "bed-1"
    broken = deepcopy(restored)
    broken["items"] = [item for item in broken["items"] if item["id"] != "bed-1"]
    assert client.post("/api/validate", json={"scene": broken}).status_code == 422


def test_goals_are_invariants_and_cannot_disappear_during_candidate_generation():
    scene = shared_scene()
    scene["roomGoals"] = [{"kind": "open_center", "clearance": 1.}]
    proposed = deepcopy(scene)
    del proposed["roomGoals"]
    with pytest.raises((ValueError, AssertionError)):
        assert_invariants(scene, proposed)
