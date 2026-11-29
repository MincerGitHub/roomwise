"""Explicit room-wide goals; thresholds are adjustable product defaults."""
import math

from shapely.geometry import box

from .geometry import footprint, room_polygon


def room_center(room):
    shell = room_polygon(room)
    center = shell.centroid
    if not shell.covers(center):
        center = shell.representative_point()
    return center.x, center.y


def goal_zone(room, goal):
    shell = room_polygon(room)
    if goal["kind"] == "open_center":
        x, z = room_center(room)
        radius = goal.get("clearance", 1.) / 2
        return box(x - radius, z - radius, x + radius, z + radius)
    door = room.get("door")
    if not door:
        return None
    lo, hi = door["offset"], door["offset"] + door["width"]
    if door["wall"] in {"north", "south"}:
        strip = box(lo, 0, hi, room["depth"])
    else:
        strip = box(0, lo, room["width"], hi)
    return strip.intersection(shell)


def blocks_floor(item):
    return item["category"] != "rug" and item.get("y", 0) < 1.8


def evaluate_room_goals(scene, *, partial=False):
    checks = []
    by_id = {item["id"]: item for item in scene["items"]}
    for index, goal in enumerate(scene.get("roomGoals", [])):
        base = {"kind": goal["kind"], "itemId": goal.get("itemId") or "room",
                "required": True, "blocking": True, "goalIndex": index, "metrics": {}}
        if goal["kind"] == "center_item":
            item = by_id.get(goal["itemId"])
            if not item and partial:
                continue
            x, z = room_center(scene["room"])
            distance = math.hypot(item["x"] - x, item["z"] - z) if item else math.inf
            checks.append({**base, "satisfied": distance <= .15 + 1e-6,
                           "message": f"{item['label'] if item else goal['itemId']}中心需位于房间中心 0.15 米以内。",
                           "metrics": {"distanceMeters": round(distance, 3) if item else None,
                                       "maxDistanceMeters": .15, "centerX": x, "centerZ": z}})
            continue
        zone = goal_zone(scene["room"], goal)
        inside = zone is not None and not zone.is_empty and room_polygon(scene["room"]).buffer(1e-6).covers(zone)
        blockers = [item["id"] for item in scene["items"] if zone is not None and blocks_floor(item)
                    and footprint(item).intersection(zone).area > 1e-5]
        message = (f"房间中间保留 {goal.get('clearance', 1.):.2f} × {goal.get('clearance', 1.):.2f} 米空地。"
                   if goal["kind"] == "open_center" else "门正对的地面通道保持空闲，宽度与门一致并贯穿房间。")
        checks.append({**base, "satisfied": inside and not blockers, "message": message,
                       "blockers": blockers, "insideRoom": inside,
                       "metrics": {"clearanceMeters": (scene["room"].get("door") or {}).get("width", 0.) if goal["kind"] == "clear_door" else goal.get("clearance", 1.),
                                   "blockedAreaM2": round(sum(footprint(by_id[key]).intersection(zone).area for key in blockers), 4)}})
    return checks


def room_goals_pass(scene, *, partial=False):
    return all(check["satisfied"] for check in evaluate_room_goals(scene, partial=partial))


def existing_center_clearance(scene):
    """Largest clear centered square, bounded by the room's smaller span."""
    low, high = 0., min(scene["room"]["width"], scene["room"]["depth"])
    for _ in range(16):
        middle = (low + high) / 2
        test = {**scene, "roomGoals": [{"kind": "open_center", "clearance": middle}]}
        if room_goals_pass(test):
            low = middle
        else:
            high = middle
    return low
