import json

import httpx
from fastapi.testclient import TestClient

from roomwise.floorplan_assistant import plan_floorplan_edit
from roomwise.main import app


def sample_room():
    return {
        "width": 6.0, "depth": 5.0, "height": 2.8,
        "polygon": [[0, 0], [6, 0], [6, 5], [0, 5]],
        "windows": [], "openings": [],
        "wallSegments": [
            {"id": "wall-east", "x1": 6, "z1": 0, "x2": 6, "z2": 5, "thickness": .12, "height": 2.8},
        ],
        "spaces": [
            {"id": "living", "name": "客厅", "type": "living_room", "polygon": [[0, 0], [6, 0], [6, 5], [0, 5]]},
        ],
    }


def completed_response(payload):
    return {
        "status": "completed", "error": None,
        "output": [{"type": "message", "role": "assistant", "status": "completed", "content": [
            {"type": "output_text", "text": json.dumps(payload, ensure_ascii=False)}
        ]}],
    }


def test_planner_uses_vision_env_and_returns_constrained_operations(monkeypatch):
    monkeypatch.setenv("ROOMWISE_VISION_PROVIDER", "openai")
    monkeypatch.setenv("ROOMWISE_VISION_BASE_URL", "https://api.tokenlab.pro")
    monkeypatch.setenv("ROOMWISE_VISION_API_KEY", "test-key")
    monkeypatch.setenv("ROOMWISE_VISION_MODEL", "gpt-6-sol")
    monkeypatch.setenv("ROOMWISE_VISION_REASONING_EFFORT", "high")
    captured = {}

    def handler(request):
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json=completed_response({
            "message": "已解析：当前墙向右移动 0.2 m",
            "operations": [{"op": "translate_wall", "spaceId": None, "wallId": "wall-east", "vertexIndex": None,
                            "endpoint": None, "x": None, "z": None, "dx": -.2, "dz": 0, "value": None}],
        }))

    result = plan_floorplan_edit(sample_room(), "把当前墙向右移动20厘米", "wall-east", "living",
                                 transport=httpx.MockTransport(handler))
    assert result["operations"][0] == {
        "op": "translate_wall", "spaceId": None, "wallId": "wall-east", "vertexIndex": None,
        "endpoint": None, "x": None, "z": None, "dx": -.2, "dz": 0, "value": None,
    }
    assert captured["url"] == "https://api.tokenlab.pro/responses"
    body = captured["body"]
    assert body["model"] == "gpt-6-sol"
    assert body["reasoning"] == {"effort": "high"}
    assert body["text"]["format"]["name"] == "floorplan_edit_plan"
    assert body["text"]["format"]["strict"] is True
    user_text = body["input"][0]["content"][0]["text"]
    assert '"selectedId": "wall-east"' in user_text
    assert '"selectedRoomId": "living"' in user_text



def test_planner_rejects_out_of_bounds_model_operations(monkeypatch):
    monkeypatch.setenv("ROOMWISE_VISION_PROVIDER", "openai")
    monkeypatch.setenv("ROOMWISE_VISION_BASE_URL", "https://api.tokenlab.pro")
    monkeypatch.setenv("ROOMWISE_VISION_API_KEY", "test-key")
    monkeypatch.setenv("ROOMWISE_VISION_MODEL", "gpt-6-sol")
    monkeypatch.setenv("ROOMWISE_VISION_REASONING_EFFORT", "high")

    def handler(request):
        return httpx.Response(200, json=completed_response({
            "message": "模型尝试移动轮廓",
            "operations": [{"op": "move_room_vertex", "spaceId": None, "wallId": None, "vertexIndex": 0,
                            "endpoint": None, "x": 99, "z": 99, "dx": None, "dz": None, "value": None}],
        }))

    result = plan_floorplan_edit(sample_room(), "把轮廓点移到很远的位置", transport=httpx.MockTransport(handler))
    assert result["operations"] == []
    assert "超出户型范围" in result["message"]

def test_assistant_route_returns_planner_result(monkeypatch):
    expected = {"message": "已修改房间名称", "operations": [{
        "op": "rename_space", "spaceId": "living", "wallId": None, "vertexIndex": None,
        "endpoint": None, "x": None, "z": None, "dx": None, "dz": None, "value": "起居室",
    }]}
    monkeypatch.setattr("roomwise.floorplan_assistant.plan_floorplan_edit", lambda room, text, selected_id=None, selected_room_id=None, selected_vertex=None: expected)
    response = TestClient(app).post("/floorplan/assistant", json={
        "room": sample_room(), "text": "把这个房间改名为起居室", "selectedId": None, "selectedRoomId": "living",
    })
    assert response.status_code == 200
    assert response.json() == expected



def test_validator_accepts_multiple_vertex_deletes_and_opening_edit():
    from roomwise.floorplan_assistant import _validate_plan
    room = sample_room()
    room["spaces"][0]["polygon"] = [[0, 0], [6, 0], [6, 5], [3, 5], [0, 5]]
    room["openings"] = [{"id": "door-1", "kind": "door", "wallId": "wall-east", "offset": 1, "width": .9, "sillHeight": 0, "height": 2.1}]
    plan = {"message": "删除两个顶点并调整门宽", "operations": [
        {"op": "delete_space_vertex", "spaceId": "living", "indices": [0, 1]},
        {"op": "set_opening_property", "openingId": "door-1", "property": "width", "value": 1.1},
    ]}
    result = _validate_plan(room, plan)
    assert [item["op"] for item in result["operations"]] == ["delete_space_vertex", "set_opening_property"]


def test_validator_uses_current_selection_for_space_edit():
    from roomwise.floorplan_assistant import _validate_plan
    room = sample_room()
    plan = {"message": "移动选中房间的顶点", "operations": [{"op": "move_space_vertex", "vertexIndex": 0, "x": .2, "z": .3}]}
    result = _validate_plan(room, plan, selected_room_id="living")
    assert result["operations"][0]["spaceId"] == "living"


def test_assistant_context_includes_selected_vertex():
    from roomwise.floorplan_assistant import _context
    context = _context(sample_room(), None, "living", {"target": "space", "spaceId": "living", "index": 2})
    assert context["selectedVertex"] == {"target": "space", "spaceId": "living", "index": 2}
