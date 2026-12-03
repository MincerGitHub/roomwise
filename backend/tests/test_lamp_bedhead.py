from copy import deepcopy

from fastapi.testclient import TestClient
import pytest

from roomwise import command_service as service
from roomwise.bedside_constraints import bedside_assignments, bedside_placements, evaluate_bedside_preference
from roomwise.catalog import demo_scene
from roomwise.commands import _references
from roomwise.geometry import assert_invariants, footprint
from roomwise.house_example import house_example_scene
from roomwise.house_layout import assert_house_invariants, generate_scoped_layouts
from roomwise.intent_planner import compile_plan
from roomwise.main import app
from roomwise.schemas import Scene


def lamp_scene():
    scene = demo_scene()
    scene["items"] = [scene["items"][0], {"id": "lamp", "label": "Hunyuan·白罩落地灯", "category": "floor_lamp",
                        "width": .641, "depth": .445, "height": 1.5, "x": .7, "z": .7,
                        "rotation": 90, "locked": False, "keep": False, "source": "brought"}]
    scene["preferences"] = []
    return scene


@pytest.mark.parametrize("text,side", [("白罩落地灯放在床头", "either"), ("落地灯靠着床头", "either"),
                                      ("Hunyuan·白罩落地灯放床头的右侧", "right"), ("白罩落地灯放在床头左边", "left")])
def test_lamp_head_request_resolves_names_and_creates_a_checked_relation_without_api(monkeypatch, text, side):
    monkeypatch.setattr(service, "language_status", lambda: pytest.fail("Complete bedside wording is local"))
    monkeypatch.setattr(service, "plan_command", lambda *args: pytest.fail("No language call for explicit bedside wording"))
    scene = lamp_scene()
    before = deepcopy(scene)
    response = TestClient(app).post("/api/command", json={"scene": scene, "text": text, "selectedId": "bed-1"})
    assert response.status_code == 200
    reply = response.json()
    assert reply["action"] == "generate", reply
    pref = reply["scene"]["preferences"][-1]
    assert pref == {"kind": "bedside", "itemId": "lamp", "targetId": "bed-1", "side": side, "required": True}
    assert reply["scene"]["items"] == Scene.model_validate(scene).model_dump()["items"] and scene == before
    Scene.model_validate(reply["scene"])


def test_descriptive_lamp_name_disambiguates_but_generic_name_and_multiple_beds_do_not_guess():
    scene = lamp_scene()
    other = {**scene["items"][-1], "id": "lamp-2", "label": "Hunyuan·黑罩落地灯"}
    scene["items"].append(other)
    reply = service.interpret_command(scene, "白罩落地灯放在床头", "lamp-2")
    assert reply["action"] == "generate" and reply["scene"]["preferences"][-1]["itemId"] == "lamp"
    assert service.interpret_command(scene, "落地灯放在床头")["action"] == "clarify"
    assert service.interpret_command(scene, "选中的落地灯放在床头", "lamp-2")["scene"]["preferences"][-1]["itemId"] == "lamp-2"
    scene["items"].append({**scene["items"][0], "id": "bed-2", "label": "客床"})
    assert service.interpret_command(scene, "白罩落地灯放在床头", "bed-1")["action"] == "clarify"
    reply = service.interpret_command(scene, "白罩落地灯放在客床床头右侧")
    assert reply["scene"]["preferences"][-1]["targetId"] == "bed-2"


@pytest.mark.parametrize("text", ["白罩落地灯不要放在床头", "白罩落地灯换成红色再放在床头", "白罩落地灯放在床头，床换成蓝色"])
def test_unsupported_modifiers_do_not_partially_apply_lamp_head_requests(monkeypatch, text):
    monkeypatch.setattr(service, "language_status", lambda: {"enabled": False})
    scene = lamp_scene()
    before = deepcopy(scene)
    reply = service.interpret_command(scene, text, "lamp")
    assert reply["action"] in {"clarify", "unsupported"} and "scene" not in reply
    assert scene == before


def test_locks_and_absent_explicit_relation_are_respected_and_structured_plans_agree():
    scene = lamp_scene()
    assert not bedside_assignments(scene)  # Lamps only follow a bed when requested.
    scene["items"][-1]["locked"] = True
    assert service.interpret_command(scene, "白罩落地灯放在床头")["action"] == "clarify"
    scene["items"][-1]["locked"] = False
    scene["items"][0]["locked"] = True
    assert service.interpret_command(scene, "白罩落地灯放在床头")["action"] == "generate"
    plan = {"action": "apply", "operations": [{"name": "bedside", "itemIds": ["lamp"], "targetId": "bed-1", "side": "either"}]}
    canonical = compile_plan(plan, scene)
    assert service.interpret_command(scene, canonical)["action"] == "generate"
    assert _references("白罩落地灯", scene["items"])[0]["id"] == "lamp"


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("side", ["left", "right"])
def test_bedhead_lamp_follows_bed_rotation_and_stays_off_mattress(rotation, side):
    bed, lamp = lamp_scene()["items"]
    bed.update(x=3, z=3, rotation=rotation)
    poses = list(bedside_placements(lamp, bed, side))
    assert poses
    for pose in poses:
        assert evaluate_bedside_preference(pose, bed, {"itemId": lamp["id"], "targetId": bed["id"], "side": side})["satisfied"]
        assert footprint(pose).intersection(footprint(bed)).area < 1e-6


def test_real_house_bedhead_request_generates_without_moving_other_rooms_or_resizing_lamp(tmp_path, monkeypatch):
    monkeypatch.setenv("ROOMWISE_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr("roomwise.generator.learning_status", lambda: {"available": False})
    scene = house_example_scene()
    room = scene["house"]["rooms"][1]
    scene.update(activeRoomId=room["id"], room=room["room"], items=room["items"], preferences=room["preferences"])
    reply = service.interpret_command(scene, "白罩落地灯放在床头", "lamp-1")
    response = generate_scoped_layouts(reply["scene"], "hybrid", 3, 42, "room")
    assert response["candidates"], response["diagnostics"]
    for candidate in response["candidates"]:
        assert_house_invariants(reply["scene"], candidate["scene"], "room")
        assert_invariants(scene, {**candidate["scene"], "preferences": []})
        assert candidate["validation"]["valid"] and candidate["houseValidation"]["valid"]
        assert candidate["requirements"]["satisfied"] and candidate["functionalRelations"]["satisfied"]
        assert any(c["kind"] == "bedside" and c["itemId"] == "lamp-1" and c["satisfied"] for c in candidate["requirements"]["checks"])
