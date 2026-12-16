from __future__ import annotations

import json

import httpx

from .furniture_vision import VisionError, response_text, vision_config

OPS = [
    "move_space_vertex", "move_room_vertex", "add_space_vertex", "delete_space_vertex", "add_space", "delete_space",
    "add_room_vertex", "delete_room_vertex", "move_wall_endpoint", "translate_wall", "add_wall", "delete_wall",
    "set_wall_property", "set_wall_thickness", "add_opening", "move_opening", "delete_opening", "set_opening_property",
    "rename_space", "set_space_type", "set_room_dimension", "set_room_height", "set_all_wall_thickness",
    "set_all_wall_height", "delete_selected", "undo", "redo", "fit_view",
]


def _nullable(kind: str, **kwargs):
    return {"anyOf": [{"type": kind, **kwargs}, {"type": "null"}]}


OPERATION_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "message": {"type": "string"},
        "operations": {"type": "array", "maxItems": 20, "items": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "op": {"type": "string", "enum": OPS},
                "spaceId": _nullable("string"), "wallId": _nullable("string"), "openingId": _nullable("string"),
                "vertexIndex": _nullable("integer", minimum=0),
                "indices": {"anyOf": [{"type": "array", "items": {"type": "integer", "minimum": 0}, "maxItems": 20}, {"type": "null"}]},
                "endpoint": _nullable("integer", enum=[1, 2]),
                "kind": {"anyOf": [{"type": "string", "enum": ["door", "window"]}, {"type": "null"}]},
                "points": {"anyOf": [{"type": "array", "items": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}, "minItems": 3, "maxItems": 200}, {"type": "null"}]},
                "property": {"anyOf": [{"type": "string", "enum": ["name", "type", "offset", "width", "sillHeight", "height", "thickness", "depth"]}, {"type": "null"}]},
                "x": _nullable("number"), "z": _nullable("number"), "x2": _nullable("number"), "z2": _nullable("number"),
                "dx": _nullable("number"), "dz": _nullable("number"), "offset": _nullable("number"), "width": _nullable("number"),
                "sillHeight": _nullable("number"), "height": _nullable("number"),
                "value": {"anyOf": [{"type": "number"}, {"type": "string"}, {"type": "null"}]},
            },
            "required": ["op", "spaceId", "wallId", "openingId", "vertexIndex", "indices", "endpoint", "kind", "property", "points", "x", "z", "x2", "z2", "dx", "dz", "offset", "width", "sillHeight", "height", "value"],
        }},
    },
    "required": ["message", "operations"],
}


def _context(room: dict, selected_id: str | None, selected_room_id: str | None, selected_vertex: dict | None = None):
    return {
        "width": room.get("width"), "depth": room.get("depth"), "height": room.get("height"),
        "selectedId": selected_id, "selectedRoomId": selected_room_id, "selectedVertex": selected_vertex, "polygon": room.get("polygon"),
        "spaces": [{"id": s.get("id"), "name": s.get("name"), "type": s.get("type"), "polygon": s.get("polygon")} for s in room.get("spaces", [])],
        "walls": [{"id": w.get("id"), "x1": w.get("x1"), "z1": w.get("z1"), "x2": w.get("x2"), "z2": w.get("z2"), "thickness": w.get("thickness"), "height": w.get("height")} for w in room.get("wallSegments", [])],
        "openings": [{"id": o.get("id"), "kind": o.get("kind"), "wallId": o.get("wallId"), "offset": o.get("offset"), "width": o.get("width"), "sillHeight": o.get("sillHeight"), "height": o.get("height")} for o in room.get("openings", [])],
    }


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _valid_point(value, width, depth):
    return _number(value.get("x")) and _number(value.get("z")) and 0 <= value["x"] <= width and 0 <= value["z"] <= depth


def _user_message(code):
    messages = {
        "unsupported operation": "\u6709\u4e00\u9879\u64cd\u4f5c\u7c7b\u578b\u65e0\u6548",
        "space id not found": "\u627e\u4e0d\u5230\u6307\u5b9a\u623f\u95f4",
        "wall id not found": "\u627e\u4e0d\u5230\u6307\u5b9a\u5899\u4f53",
        "opening id not found": "\u627e\u4e0d\u5230\u6307\u5b9a\u95e8\u7a97",
        "invalid new space polygon": "\u65b0\u589e\u623f\u95f4\u8f6e\u5ed3\u65e0\u6548",
        "invalid polygon point": "\u8f6e\u5ed3\u70b9\u53c2\u6570\u65e0\u6548",
        "invalid vertex index": "\u8f6e\u5ed3\u9876\u70b9\u7d22\u5f15\u65e0\u6548",
        "invalid insertion index": "\u65b0\u9876\u70b9\u63d2\u5165\u4f4d\u7f6e\u65e0\u6548",
        "polygon must keep at least 3 vertices": "\u8f6e\u5ed3\u81f3\u5c11\u9700\u4fdd\u7559 3 \u4e2a\u9876\u70b9",
        "invalid wall endpoint": "\u5899\u4f53\u7aef\u70b9\u53c2\u6570\u65e0\u6548",
        "wall must remain orthogonal": "\u5899\u4f53\u5fc5\u987b\u4fdd\u6301\u6a2a\u5411\u6216\u7ad6\u5411",
        "invalid wall translation": "\u5899\u4f53\u5e73\u79fb\u53c2\u6570\u65e0\u6548",
        "translation must be normal to wall": "\u5899\u4f53\u5e73\u79fb\u5fc5\u987b\u6cbf\u6cd5\u5411",
        "translated wall is outside room": "\u5899\u4f53\u5e73\u79fb\u540e\u8d85\u51fa\u6237\u578b\u8303\u56f4",
        "invalid new wall endpoints": "\u65b0\u5899\u7aef\u70b9\u53c2\u6570\u65e0\u6548",
        "invalid wall property": "\u5899\u4f53\u5c5e\u6027\u53c2\u6570\u65e0\u6548",
        "wall height out of range": "\u5899\u9ad8\u5fc5\u987b\u5728 1.5\uff5e10 m",
        "wall thickness out of range": "\u5899\u539a\u5fc5\u987b\u5728 0.04\uff5e1 m",
        "room height out of range": "\u5c42\u9ad8\u5fc5\u987b\u5728 1.5\uff5e10 m",
        "name/type is empty or too long": "\u623f\u95f4\u540d\u79f0\u6216\u7c7b\u578b\u65e0\u6548",
        "invalid room dimension": "\u6237\u578b\u5c3a\u5bf8\u53c2\u6570\u65e0\u6548",
        "invalid opening kind": "\u95e8\u7a97\u7c7b\u578b\u65e0\u6548",
        "opening value must be non-negative": "\u95e8\u7a97\u53c2\u6570\u5fc5\u987b\u4e3a\u6709\u6548\u6b63\u6570",
    }
    return messages.get(code, code)


def _validate_plan(room: dict, plan: dict, selected_id: str | None = None, selected_room_id: str | None = None):
    if not isinstance(plan, dict) or not isinstance(plan.get("operations"), list):
        raise ValueError("Invalid GPT floorplan edit plan")
    walls = {w.get("id"): w for w in room.get("wallSegments", []) if isinstance(w, dict) and w.get("id")}
    spaces = {s.get("id"): s for s in room.get("spaces", []) if isinstance(s, dict) and s.get("id")}
    openings = {o.get("id"): o for o in room.get("openings", []) if isinstance(o, dict) and o.get("id")}
    width, depth = float(room.get("width", 0)), float(room.get("depth", 0))
    valid, rejected = [], []
    for raw in plan["operations"][:20]:
        if not isinstance(raw, dict) or raw.get("op") not in OPS:
            rejected.append("unsupported operation"); continue
        operation = dict(raw)
        op = operation["op"]; sid = operation.get("spaceId"); wid = operation.get("wallId"); oid = operation.get("openingId")
        if not sid and selected_room_id in spaces and op in {"move_space_vertex", "add_space_vertex", "delete_space_vertex", "delete_space", "rename_space", "set_space_type"}:
            sid = selected_room_id; operation["spaceId"] = sid
        if not sid and selected_id in spaces and op in {"move_space_vertex", "add_space_vertex", "delete_space_vertex", "delete_space", "rename_space", "set_space_type"}:
            sid = selected_id; operation["spaceId"] = sid
        if not wid and selected_id in walls and op in {"move_wall_endpoint", "translate_wall", "set_wall_property", "set_wall_thickness", "delete_wall", "add_opening"}:
            wid = selected_id; operation["wallId"] = wid
        if not oid and selected_id in openings and op in {"delete_opening", "move_opening", "set_opening_property"}:
            oid = selected_id; operation["openingId"] = oid
        if not wid and oid in openings:
            wid = openings[oid].get("wallId"); operation["wallId"] = wid
        needs_space = op in {"move_space_vertex", "add_space_vertex", "delete_space_vertex", "delete_space", "rename_space", "set_space_type"}
        needs_wall = op in {"move_wall_endpoint", "translate_wall", "set_wall_property", "set_wall_thickness", "delete_wall", "add_opening", "set_opening_property", "move_opening"}
        needs_opening = op in {"delete_opening", "move_opening", "set_opening_property"}
        if needs_space and sid not in spaces: rejected.append("space id not found"); continue
        if needs_wall and wid not in walls: rejected.append("wall id not found"); continue
        if needs_opening and oid not in openings: rejected.append("opening id not found"); continue
        if op == "add_space":
            points = operation.get("points")
            if not isinstance(points, list) or len(points) < 3 or len(points) > 200 or any(not isinstance(p, list) or len(p) != 2 or not all(_number(v) for v in p) or not (0 <= p[0] <= width and 0 <= p[1] <= depth) for p in points):
                rejected.append("invalid new space polygon"); continue
        if op in {"move_space_vertex", "move_room_vertex", "add_space_vertex", "add_room_vertex"}:
            if not (_number(operation.get("x")) and _number(operation.get("z"))): rejected.append("invalid polygon point"); continue
            if not (0 <= operation["x"] <= width and 0 <= operation["z"] <= depth): rejected.append("\u8f6e\u5ed3\u70b9\u8d85\u51fa\u6237\u578b\u8303\u56f4"); continue
            points = spaces[sid].get("polygon", []) if op in {"move_space_vertex", "add_space_vertex"} else room.get("polygon") or []
            index = operation.get("vertexIndex")
            if op.startswith("move_") and (not isinstance(index, int) or index >= len(points)): rejected.append("invalid vertex index"); continue
            if op.startswith("add_") and index is not None and (not isinstance(index, int) or index > len(points)): rejected.append("invalid insertion index"); continue
        elif op in {"delete_space_vertex", "delete_room_vertex"}:
            points = spaces[sid].get("polygon", []) if op == "delete_space_vertex" else room.get("polygon") or []
            indices = operation.get("indices") if isinstance(operation.get("indices"), list) else [operation.get("vertexIndex")]
            if not indices or any(not isinstance(i, int) or i < 0 or i >= len(points) for i in indices) or len(set(indices)) != len(indices) or len(points) - len(indices) < 3:
                rejected.append("polygon must keep at least 3 vertices"); continue
        elif op == "move_wall_endpoint":
            wall = walls[wid]
            if operation.get("endpoint") not in (1, 2) or not _valid_point(operation, width, depth): rejected.append("invalid wall endpoint"); continue
            horizontal = abs(wall["x2"] - wall["x1"]) >= abs(wall["z2"] - wall["z1"])
            if abs((operation["z"] if horizontal else operation["x"]) - (wall["z1"] if horizontal else wall["x1"])) > .02: rejected.append("wall must remain orthogonal"); continue
        elif op == "translate_wall":
            if not _number(operation.get("dx")) or not _number(operation.get("dz")): rejected.append("invalid wall translation"); continue
            wall = walls[wid]; horizontal = abs(wall["x2"] - wall["x1"]) >= abs(wall["z2"] - wall["z1"])
            if (horizontal and abs(operation["dx"]) > .02) or (not horizontal and abs(operation["dz"]) > .02): rejected.append("translation must be normal to wall"); continue
            coords = (wall["x1"] + operation["dx"], wall["z1"] + operation["dz"], wall["x2"] + operation["dx"], wall["z2"] + operation["dz"])
            if not all(0 <= value <= bound for value, bound in zip(coords, (width, depth, width, depth))): rejected.append("translated wall is outside room"); continue
        elif op == "add_wall":
            if not _valid_point(operation, width, depth) or not _number(operation.get("x2")) or not _number(operation.get("z2")) or not (0 <= operation["x2"] <= width and 0 <= operation["z2"] <= depth): rejected.append("invalid new wall endpoints"); continue
            if abs(operation["x2"] - operation["x"]) > .02 and abs(operation["z2"] - operation["z"]) > .02: rejected.append("wall must remain orthogonal"); continue
        elif op in {"set_wall_property", "set_wall_thickness", "set_all_wall_thickness"}:
            if not _number(operation.get("value")): rejected.append("invalid wall property"); continue
            if op == "set_wall_property" and operation.get("property") == "height":
                if not 1.5 <= operation["value"] <= 10: rejected.append("wall height out of range"); continue
            elif not .04 <= operation["value"] <= 1: rejected.append("wall thickness out of range"); continue
        elif op in {"set_all_wall_height", "set_room_height"}:
            if not _number(operation.get("value")) or not 1.5 <= operation["value"] <= 10: rejected.append("room height out of range"); continue
        elif op in {"rename_space", "set_space_type"}:
            if not isinstance(operation.get("value"), str) or not operation["value"].strip() or len(operation["value"]) > 40: rejected.append("name/type is empty or too long"); continue
        elif op == "set_room_dimension":
            if operation.get("property") not in {"width", "depth"} or not _number(operation.get("value")) or not .5 < operation["value"] <= 100: rejected.append("invalid room dimension"); continue
        elif op == "delete_selected":
            pass
        elif op in {"add_opening", "set_opening_property", "move_opening"}:
            if op == "add_opening" and operation.get("kind") not in {"door", "window"}: rejected.append("invalid opening kind"); continue
            value = operation.get("value") if op != "add_opening" else operation.get("width")
            if value is not None and (not _number(value) or value < 0 or (operation.get("property") not in {"offset", "sillHeight"} and value == 0)): rejected.append("opening value must be non-negative"); continue
        valid.append(operation)
    message = str(plan.get("message") or "")
    if rejected: message += ("；" if message else "") + "已忽略：" + "、".join(_user_message(code) for code in dict.fromkeys(rejected))
    return {"message": message or ("Floorplan edit operations generated" if valid else "No executable floorplan edit operations"), "operations": valid}


def plan_floorplan_edit(room: dict, text: str, selected_id: str | None = None, selected_room_id: str | None = None, selected_vertex: dict | None = None, *, transport=None):
    config = vision_config()
    if not config["enabled"]: raise VisionError("disabled", "GPT is not enabled or .env.vision is incomplete")
    instructions = (
        "You are a CAD floorplan editing assistant. Convert natural language into the JSON operations only; never rewrite the whole room and never output code. "
        "Coordinates are meters: x points right and z points down. selectedId and selectedRoomId identify the current selection. "
        "You have the same floorplan data permissions as the manual editor: create/delete rooms; move/add/delete room polygon vertices; move/translate/create/delete walls; "
        "edit wall thickness/height; create/move/delete doors and windows; edit opening offset/width/sillHeight/height; edit space name/type; edit room width/depth/height; "
        "batch-edit all wall thicknesses or heights; delete the selected entity; undo, redo, and fit_view. "
        "For multiple vertex deletions, emit separate delete_*_vertex operations with original indices in descending execution order. "
        "For top/bottom/left/right vertices, calculate indexes from polygon coordinates. Do not refuse because selectedVertex is absent. Keep at least 3 polygon vertices. "
        "Use x/z and optional vertexIndex for inserted vertices, x/z to x2/z2 for a wall, and wallId/kind/offset/width/sillHeight/height for an opening. "
        "Use endpoint/x/z for a wall endpoint and dx/dz for wall translation. Horizontal wall normal translation is dz; vertical wall normal translation is dx. "
        "For current wall/door/window/room, use selectedId or selectedRoomId. If selectedVertex is present, it identifies the current polygon vertex; delete_selected invokes the same Delete action as the editor. Convert distances such as 20 cm to 0.2. "
        "Undo and redo must each be the only operation in a response. If the target is ambiguous, return an empty operations array and explain which entity the user must select."
    )
    context_text = "Current floorplan: " + json.dumps(_context(room, selected_id, selected_room_id, selected_vertex), ensure_ascii=False) + "\nUser request: " + text
    payload = {"model": config["model"], "instructions": instructions, "input": [{"role": "user", "content": [{"type": "input_text", "text": context_text}]}], "reasoning": {"effort": config["reasoningEffort"]}, "text": {"format": {"type": "json_schema", "name": "floorplan_edit_plan", "strict": True, "schema": OPERATION_SCHEMA}}, "store": False, "max_output_tokens": 4096}
    try:
        with httpx.Client(timeout=httpx.Timeout(90, connect=15), follow_redirects=False, trust_env=False, transport=transport) as client:
            response = client.post(config["baseUrl"] + "/responses", headers={"Authorization": "Bearer " + config["apiKey"]}, json=payload)
        if response.status_code == 429: raise VisionError("rate_limited", "GPT request was rate limited")
        if response.status_code >= 400 or response.is_redirect: raise VisionError("provider_error", "GPT request failed; check .env.vision and quota")
        return _validate_plan(room, json.loads(response_text(response.json())), selected_id, selected_room_id)
    except httpx.TimeoutException as exc: raise VisionError("timeout", "GPT request timed out") from exc
    except httpx.HTTPError as exc: raise VisionError("provider_error", "GPT service connection failed") from exc
