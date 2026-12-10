"""Bounded furniture-to-room assignment, independent of placement search."""
from copy import deepcopy

from .bedside_constraints import bedside_assignments
from .functional_constraints import functional_pairs
from .geometry import room_polygon
from .house_validation import room_scene, sync_active_room
from .supports import WALL_APPLIANCES

RELATION_KINDS = {"bedside", "vanity_seating", "relative_position", "face_item"}
MAX_ASSIGNMENT_PLANS = 4


def furniture_groups(scene, *, include_automatic=True, pinned_item_ids=()):
    """Keep existing functional groups and explicit object relations together."""
    result = []
    for room in scene["house"]["rooms"]:
        local = room_scene(scene, room)
        items = {item["id"]: item for item in room["items"]}
        parent = {key: key for key in items}

        def root(key):
            while parent[key] != key:
                parent[key] = parent[parent[key]]
                key = parent[key]
            return key

        def join(a, b):
            if a in items and b in items:
                parent[root(a)] = root(b)

        for item in items.values():
            join(item["id"], item.get("supportId"))
        for preference in room["preferences"]:
            if preference["kind"] in RELATION_KINDS:
                join(preference["itemId"], preference.get("targetId"))
        if include_automatic:
            for _, a, b in functional_pairs(local):
                join(a, b)
            for key, preference in bedside_assignments(local).items():
                join(key, preference["targetId"])
        grouped = {}
        for item in room["items"]:
            grouped.setdefault(root(item["id"]), []).append(item)
        for members in grouped.values():
            ids = {item["id"] for item in members}
            pins = []
            for item in members:
                if item.get("locked"):
                    pins.append(f"{item['label']}已锁定位置与朝向")
                elif item.get("roomLocked"):
                    pins.append(f"{item['label']}已锁定所属房间")
                if item["id"] in pinned_item_ids:
                    pins.append(f"{item['label']}保留安装房间")
            for preference in room["preferences"]:
                if preference["itemId"] not in ids:
                    continue
                if preference["kind"] in {"near_window", "face_window"}:
                    pins.append("存在当前房间的窗户要求")
                if preference["kind"] == "near_wall" and preference.get("wall") not in {None, "nearest"}:
                    pins.append("存在当前房间的指定墙面要求")
            if any(goal.get("itemId") in ids for goal in room.get("roomGoals", [])):
                pins.append("存在当前房间的家具居中要求")
            result.append({"id": members[0]["id"], "roomId": room["id"], "items": members,
                           "itemIds": ids, "pinnedReasons": list(dict.fromkeys(pins))})
    return result


def room_use(room):
    name = room["name"].lower()
    for kind, words in [("bedroom", ("卧", "bedroom", "儿童房")), ("living", ("客厅", "客餐", "living")),
                        ("study", ("书房", "study", "office")), ("dining", ("餐厅", "dining")),
                        ("kitchen", ("厨房", "kitchen")), ("bathroom", ("卫生", "浴", "bath", "toilet")),
                        ("corridor", ("走廊", "过道", "hallway", "corridor"))]:
        if any(word in name for word in words):
            return kind
    return "other"


def group_fits(group, room):
    r = room["room"]
    return all(item["height"]+item.get("y", 0) <= r["height"]+1e-6 and
               ((item["width"]+.02 <= r["width"] and item["depth"]+.02 <= r["depth"]) or
                (item["depth"]+.02 <= r["width"] and item["width"]+.02 <= r["depth"]))
               for item in group["items"])


def _area(group):
    return sum(item["width"]*item["depth"] for item in group["items"]
               if item["category"] != "rug" and item["category"] not in WALL_APPLIANCES and not item.get("supportId"))


def _use_cost(group, room):
    use, categories = room_use(room), {item["category"] for item in group["items"]}
    if use in {"kitchen", "bathroom"}:
        return 18.
    if use == "corridor":
        return 12. if categories-{"cabinet", "shelf", "storage_box", "floor_lamp"} else 3.
    targets = []
    if categories & {"double_bed", "single_bed", "kids_bed", "nightstand", "wardrobe", "dressing_table"}:
        targets.append({"bedroom"})
    if categories & {"sofa", "coffee_table", "tv_stand", "wall_tv"}:
        targets.append({"living"})
    if "desk" in categories:
        targets.append({"study", "bedroom"})
    if "table" in categories:
        targets.append({"dining", "living"})
    return sum(0. if use in preferred else 1.5 if use == "other" else 4. for preferred in targets)


def assignment_plans(scene, *, max_room_items=32, pinned_item_ids=()):
    groups, rooms = furniture_groups(scene, pinned_item_ids=pinned_item_ids), scene["house"]["rooms"]
    identities = {group["id"]: group["roomId"] for group in groups}
    areas = {room["id"]: room_polygon(room["room"]).area for room in rooms}
    groups.sort(key=lambda group: (not bool(group["pinnedReasons"]), -_area(group)))
    beam = [(0., {}, {key: 0. for key in areas}, {key: 0 for key in areas})]
    for group in groups:
        possible = [room for room in rooms if not group["pinnedReasons"] or room["id"] == group["roomId"]]
        expanded = []
        for cost, assigned, occupied, counts in beam:
            for room in possible:
                rid, area = room["id"], _area(group)
                if not group_fits(group, room) or counts[rid]+len(group["items"]) > max_room_items:
                    continue
                before, after = occupied[rid]/areas[rid], (occupied[rid]+area)/areas[rid]
                pressure = 10.*(after**2-before**2) + max(0., after-.65)*20.
                if any(g["kind"] == "open_center" for g in room.get("roomGoals", [])):
                    pressure *= 1.6
                movement = .7+len(group["items"])*.08 if rid != group["roomId"] else 0.
                expanded.append((cost+pressure+_use_cost(group, room)+movement,
                                 {**assigned, group["id"]: rid}, {**occupied, rid: occupied[rid]+area},
                                 {**counts, rid: counts[rid]+len(group["items"])}))
        expanded.sort(key=lambda row: row[0])
        beam = expanded[:12]
        if not beam:
            break
    choices = []
    for cost, mapping, _, _ in beam:
        if len(mapping) == len(groups):
            choices.append({"mapping": mapping, "cost": round(cost, 3)})
    # Always retain the current allocation as a fallback, even when a group
    # failed coarse dimension screening. The room solver explains that failure.
    if not any(plan["mapping"] == identities for plan in choices):
        choices.append({"mapping": identities, "cost": 999.})
    selected = choices[:MAX_ASSIGNMENT_PLANS]
    if choices and identities not in [plan["mapping"] for plan in selected]:
        selected[-1] = next(plan for plan in choices if plan["mapping"] == identities)
    return groups, selected


def allocate_scene(scene, groups, mapping):
    """Move complete groups and their furniture relations; retain room goals."""
    result = deepcopy(scene)
    rooms = {room["id"]: room for room in result["house"]["rooms"]}
    destinations = {item["id"]: mapping[group["id"]] for group in groups for item in group["items"]}
    old_rooms = {room["id"]: room for room in scene["house"]["rooms"]}
    for room in rooms.values():
        room["items"], room["preferences"] = [], []
    transfers = []
    for group in groups:
        rid, old = mapping[group["id"]], group["roomId"]
        destination = rooms[rid]
        dx = dz = 0.
        if rid != old:
            minx = min(item["x"]-item["width"]/2 for item in group["items"])
            maxx = max(item["x"]+item["width"]/2 for item in group["items"])
            minz = min(item["z"]-item["depth"]/2 for item in group["items"])
            maxz = max(item["z"]+item["depth"]/2 for item in group["items"])
            dx, dz = destination["room"]["width"]/2-(minx+maxx)/2, destination["room"]["depth"]/2-(minz+maxz)/2
        for item in group["items"]:
            moved = deepcopy(item)
            if rid != old:
                moved["x"], moved["z"] = item["x"]+dx, item["z"]+dz
                transfers.append({"itemId": item["id"], "label": item["label"], "fromRoomId": old,
                                  "toRoomId": rid, "fromRoomName": old_rooms[old]["name"], "toRoomName": destination["name"]})
            destination["items"].append(moved)
    for room in scene["house"]["rooms"]:
        for preference in room["preferences"]:
            rooms[destinations[preference["itemId"]]]["preferences"].append(deepcopy(preference))
    for room in rooms.values():
        # Stable order prevents group traversal from creating unrelated changes.
        order = {item["id"]: index for index, item in enumerate(old_rooms[room["id"]]["items"])}
        room["items"].sort(key=lambda item: (item["id"] not in order, order.get(item["id"], 0), item["id"]))
    active = rooms[result["activeRoomId"]]
    for key in ("room", "items", "preferences", "roomGoals"):
        if key in active:
            result[key] = deepcopy(active[key])
        elif key == "roomGoals":
            result.pop(key, None)
    return result, transfers


def move_furniture_room(scene, item_id, target_room_id):
    source = sync_active_room(scene)
    if not source.get("house"):
        raise ValueError("请先设置全屋房间。")
    rooms = {room["id"]: room for room in source["house"]["rooms"]}
    if target_room_id not in rooms:
        raise ValueError("目标房间不存在。")
    # A manual selection may deliberately change an automatically inferred
    # pairing. Only actual support and explicit furniture relations require
    # companions to follow; automatic whole-house assignment keeps its groups.
    groups = furniture_groups(source, include_automatic=False)
    selected = next((group for group in groups if item_id in group["itemIds"]), None)
    if selected is None:
        raise ValueError("家具不存在，请重新选择。")
    if selected["roomId"] == target_room_id:
        return source, []
    blocked = [item["label"] for item in selected["items"] if item.get("locked") or
               (item.get("roomLocked") and item["id"] != item_id)]
    if blocked:
        raise ValueError("这组家具中的"+"、".join(blocked)+"已锁定，请先解除对应锁定。")
    fixed_reasons = [reason for reason in selected["pinnedReasons"] if "要求" in reason]
    if fixed_reasons:
        raise ValueError("；".join(fixed_reasons)+"，请先移除或修改这些要求，再切换所属房间。")
    if not group_fits(selected, rooms[target_room_id]):
        raise ValueError("目标房间的尺寸或层高无法容纳这组家具，请选择其他房间。")
    mapping = {group["id"]: target_room_id if group is selected else group["roomId"] for group in groups}
    result, transfers = allocate_scene(source, groups, mapping)
    target = next(room for room in result["house"]["rooms"] if room["id"] == target_room_id)
    result["activeRoomId"] = target_room_id
    for key in ("room", "items", "preferences", "roomGoals"):
        result[key] = deepcopy(target.get(key, []))
    return result, transfers
