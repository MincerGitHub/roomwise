"""Room-scoped checks and an independent, approximate whole-house walk graph."""
from copy import deepcopy
import math

from shapely.affinity import translate
from shapely.geometry import LineString, Point
from shapely.ops import unary_union

from .bedside_constraints import evaluate_bedside_groups
from .functional_constraints import evaluate_functional_spaces
from .geometry import ACCESS_CATEGORIES, footprint, room_polygon, validate_scene
from .window_constraints import evaluate_layout_requirements
from .supports import WALL_APPLIANCES

WALK_RADIUS = .15


def sync_active_room(scene):
    result = deepcopy(scene)
    if result.get("house"):
        for room in result["house"]["rooms"]:
            if room["id"] == result["activeRoomId"]:
                for key in ("room", "items", "preferences"):
                    room[key] = deepcopy(result[key])
                if result.get("roomGoals"):
                    room["roomGoals"] = deepcopy(result["roomGoals"])
                else:
                    room.pop("roomGoals", None)
    return result


def room_scene(scene, room):
    return {"id": scene["id"], "name": room["name"], "version": scene.get("version", 0),
            **{key: deepcopy(room.get(key, [])) for key in ("room", "items", "preferences", "roomGoals")}}


def validate_room(scene):
    return {**validate_scene(scene), "requirements": evaluate_layout_requirements(scene),
            "functionalRelations": evaluate_bedside_groups(scene),
            "functionalSpaces": evaluate_functional_spaces(scene)}


def room_passes(check):
    return check["valid"] and all(check[key]["satisfied"] for key in (
        "requirements", "functionalRelations", "functionalSpaces"))


def _parts(shape):
    if shape.is_empty:
        return []
    if shape.geom_type == "Polygon":
        return [shape]
    return [part for part in getattr(shape, "geoms", []) if part.geom_type == "Polygon"]


def _opening_segments(room, dx=0., dz=0.):
    walls = {wall["id"]: wall for wall in room.get("wallSegments", [])}
    found = False
    for opening in room.get("openings", []):
        if opening["kind"] != "door" or opening["wallId"] not in walls:
            continue
        found = True
        wall = walls[opening["wallId"]]
        vx, vz = wall["x2"]-wall["x1"], wall["z2"]-wall["z1"]
        length = math.hypot(vx, vz)
        if length <= 1e-6:
            continue
        x, z = wall["x1"]+vx*opening["offset"]/length+dx, wall["z1"]+vz*opening["offset"]/length+dz
        yield {"id": opening["id"], "height": opening["height"], "sillHeight": opening["sillHeight"],
               "thickness": wall.get("thickness", .12),
               "line": LineString([(x, z), (x+vx*opening["width"]/length, z+vz*opening["width"]/length)])}
    door = room.get("door")
    if found or not door:
        return
    lo, hi = door["offset"], door["offset"]+door["width"]
    a, b = {"south": ((lo, 0), (hi, 0)), "north": ((lo, room["depth"]), (hi, room["depth"])),
            "west": ((0, lo), (0, hi)), "east": ((room["width"], lo), (room["width"], hi))}[door["wall"]]
    yield {"id": "entry-door", "height": 2.1, "sillHeight": 0.,
           "line": LineString([(a[0]+dx, a[1]+dz), (b[0]+dx, b[1]+dz)])}


def check_house_circulation(scene):
    house = scene["house"]
    rooms = house["rooms"]
    shells = {room["id"]: translate(room_polygon(room["room"]), room["originX"], room["originZ"]) for room in rooms}
    checks, components, items_by_room = [], {}, {}

    def check(key, satisfied, message, room_ids=(), item_ids=()):
        checks.append({"id": key, "satisfied": bool(satisfied), "message": message,
                       "roomIds": list(room_ids), "itemIds": list(item_ids)})

    structure_data = house["structure"]
    structure = room_polygon(structure_data)
    # The parsed plan may have no single outer polygon. In that case derive
    # its perimeter from the union of the room shells instead of the bounding box.
    exterior_boundary = structure.boundary if structure_data.get("polygon") else unary_union(list(shells.values())).boundary
    for index, room in enumerate(rooms):
        rid, shell = room["id"], shells[room["id"]]
        check("boundary:"+rid, structure.buffer(.01).covers(shell), f"{room['name']}轮廓应位于全屋范围内。", [rid])
        for other in rooms[:index]:
            check("overlap:"+other["id"]+":"+rid, shell.intersection(shells[other["id"]]).area < .001,
                  f"{other['name']}与{room['name']}的房间内部不能重叠。", [other["id"], rid])
        global_items = [{**item, "x": item["x"]+room["originX"], "z": item["z"]+room["originZ"]} for item in room["items"]]
        items_by_room[rid] = global_items
        solids = [footprint(item).buffer(WALK_RADIUS, join_style=2) for item in global_items
                  if item["category"] != "rug" and not item.get("supportId")
                  and (item["category"] not in WALL_APPLIANCES or item.get("y", 0) < 1.8)]
        free = shell.buffer(-WALK_RADIUS).difference(unary_union(solids))
        components[rid] = _parts(free)

    portals = []
    raw = list(_opening_segments(house["structure"]))
    # The structure's openings are authoritative. Legacy/manual houses may
    # supply only room-local doors; geometrically identical copies are merged.
    if not raw:
        raw = [{**opening, "id": room["id"]+":"+opening["id"]} for room in rooms
               for opening in _opening_segments(room["room"], room["originX"], room["originZ"])]
    for portal in raw:
        if any(portal["line"].hausdorff_distance(other["line"]) < .03 for other in portals):
            continue
        portal["rooms"] = [rid for rid, shell in shells.items()
                           if portal["line"].difference(shell.boundary.buffer(max(.04, portal.get("thickness", 0)/2+.06))).length < .08]
        # Raster geometry can place an exterior door slightly inside the room
        # contour. Associate an otherwise-unmatched perimeter door with its nearest room.
        portal["exterior_tolerance"] = max(.12, min(.45, portal["line"].length*.7))
        portal["near_exterior"] = portal["line"].distance(exterior_boundary) <= portal["exterior_tolerance"]
        if not portal["rooms"] and portal["near_exterior"]:
            nearest = min(shells, key=lambda rid: shells[rid].boundary.distance(portal["line"]))
            if shells[nearest].boundary.distance(portal["line"]) <= portal["exterior_tolerance"]:
                portal["rooms"] = [nearest]
        portals.append(portal)

    labels = {room["id"]: room["name"] for room in rooms}
    for index, portal in enumerate(portals):
        portal["label"] = "门 "+str(index+1)+"（"+"、".join(labels[rid] for rid in portal["rooms"])+"）"

    exterior = [portal for portal in portals if len(portal["rooms"]) == 1 and portal["near_exterior"]]
    requested_entry = house.get("entryOpeningId")
    entry = (next((portal for portal in exterior if portal["id"] == requested_entry), None)
             if requested_entry else next(iter(exterior), None))
    check("entry", entry is not None, "需要一扇连接室外的入户门，才能检查全屋通路。")
    graph = {}
    root = ("outside", -1)

    def edge(a, b):
        graph.setdefault(a, set()).add(b)
        graph.setdefault(b, set()).add(a)

    links = {}
    for portal in portals:
        line, members = portal["line"], portal["rooms"]
        usable = (line.length > WALK_RADIUS*2+.02 and portal["height"] >= 1.8
                  and portal["sillHeight"] <= .05 and 1 <= len(members) <= 2)
        nodes = set()
        if usable:
            a, b = list(line.coords)
            nx, nz = -(b[1]-a[1])/line.length, (b[0]-a[0])/line.length
            for along in (.25, .5, .75):
                q = line.interpolate(along, normalized=True)
                sample_nodes = []
                for rid in members:
                    probe = max(.08, portal.get("thickness", 0)/2+.10)
                    inward = 1 if shells[rid].covers(Point(q.x+nx*probe, q.y+nz*probe)) else -1
                    depth = max(.24, portal.get("thickness", 0)/2+WALK_RADIUS+.08)
                    # Door endpoints from raster extraction may sit slightly inside a room.
                    # If the preferred side is blocked by the walk-radius erosion, try the other side.
                    match = None
                    for direction in (inward, -inward):
                        point = Point(q.x+nx*depth*direction, q.y+nz*depth*direction)
                        match = next(((rid, i) for i, part in enumerate(components[rid]) if part.covers(point)), None)
                        if match is not None:
                            break
                    if match is not None:
                        sample_nodes.append(match)
                if len(sample_nodes) == len(members):
                    nodes.update(sample_nodes)
                    if len(sample_nodes) == 2:
                        edge(*sample_nodes)
                    elif portal is entry:
                        edge(root, sample_nodes[0])
        links[portal["id"]] = nodes
        check("door:"+portal["id"], usable and bool(nodes), portal["label"]+"两侧应留出可连接的步行空间。", members)
    reached, pending = {root}, [root]
    while pending:
        for node in graph.get(pending.pop(), ()):
            if node not in reached:
                reached.add(node)
                pending.append(node)
    if entry is not None:
        for portal in portals:
            check("door-reachable:"+portal["id"], bool(links[portal["id"]] & reached),
                  "从入户门应能走到"+portal["label"]+"。", portal["rooms"])
        for room in rooms:
            rid = room["id"]
            reachable = [part for index, part in enumerate(components[rid]) if (rid, index) in reached]
            check("room:"+rid, bool(reachable), f"从入户门应能进入{room['name']}。", [rid])
            for item in items_by_room[rid]:
                if item["category"] in ACCESS_CATEGORIES:
                    shape = footprint(item)
                    target = shape.buffer(.55).difference(shape.buffer(.12))
                    check("item:"+item["id"], any(part.intersection(target).area > .002 for part in reachable),
                          f"从入户门应能走到{room['name']}的{item['label']}附近。", [rid], [item["id"]])
    return {"satisfied": all(row["satisfied"] for row in checks), "checks": checks,
            "entryOpeningId": entry["id"] if entry else None, "doorCount": len(portals),
            "roomCount": len(rooms), "walkingDiameterMeters": WALK_RADIUS*2,
            "note": ("按房间轮廓、全部门洞和家具占地检查近似步行连通性；已选择入户门。" if entry else
                     "未识别到入户门，暂不判断各门和房间是否可从室外到达；请校对户型图或指定入户门。")}


def validate_house(scene):
    scene = sync_active_room(scene)
    from .structural_walls import structural_wall_issues
    wall_issues = structural_wall_issues(scene)
    room_checks, issues = [], []
    for room in scene["house"]["rooms"]:
        result = validate_room(room_scene(scene, room))
        local_wall_issues = [issue for issue in wall_issues if issue["roomId"] == room["id"]]
        if local_wall_issues:
            result["valid"] = False
            result["issues"].extend(local_wall_issues)
        room_checks.append({"roomId": room["id"], "roomName": room["name"], "satisfied": room_passes(result), **result})
        issues.extend({**issue, "roomId": room["id"], "message": room["name"]+"："+issue["message"]} for issue in result["issues"])
    circulation = check_house_circulation(scene)
    issues.extend({"type": "house_circulation", "severity": "error", "message": row["message"],
                   "roomIds": row["roomIds"], "itemIds": row["itemIds"]} for row in circulation["checks"] if not row["satisfied"])
    grouped = {}
    for key in ("requirements", "functionalRelations", "functionalSpaces"):
        checks = [{**check, "roomId": result["roomId"], "message": result["roomName"]+"："+check["message"]}
                  for result in room_checks for check in result[key]["checks"]]
        grouped[key] = {"satisfied": all(result[key]["satisfied"] for result in room_checks), "checks": checks}
        if key == "functionalSpaces":
            grouped[key].update(passed=sum(bool(c["satisfied"]) for c in checks), total=len(checks),
                                unsatisfied=[c for c in checks if c.get("blocking") and not c["satisfied"]], warnings=[],
                                note="逐房间核对功能空间，保持房间内的家具搭配。")
    valid = bool(room_checks) and all(result["satisfied"] for result in room_checks) and circulation["satisfied"]
    return {"valid": valid, "issues": issues, **grouped, "rooms": room_checks, "circulation": circulation,
            "metrics": {"checkedRooms": len(room_checks), "passedRooms": sum(result["satisfied"] for result in room_checks),
                        "checkedItems": sum(len(room["items"]) for room in scene["house"]["rooms"]),
                        "connected": circulation["satisfied"]}}


def validate_layout(scene, scope="room", baseline=None):
    if not scene.get("house"):
        return validate_room(scene)
    house = validate_house(scene)
    if scope == "house":
        if baseline and baseline.get("house"):
            from .house_layout import assert_house_invariants
            try:
                assert_house_invariants(sync_active_room(baseline), sync_active_room(scene), "house")
            except ValueError as error:
                house["valid"] = False
                house["issues"].append({"type": "house_invariant", "severity": "error", "itemIds": [], "message": str(error)})
        return {**house, "houseValidation": house}
    local = validate_room(scene)
    active_walls = [issue for issue in house["issues"] if issue["type"] == "structural_wall_collision"
                    and issue.get("roomId") == scene["activeRoomId"]]
    if active_walls:
        local["valid"] = False
        local["issues"].extend(active_walls)
    if baseline and baseline.get("house"):
        before = check_house_circulation(sync_active_room(baseline))
        failures = {row["id"] for row in before["checks"] if not row["satisfied"]}
        added = [row for row in house["circulation"]["checks"] if not row["satisfied"] and row["id"] not in failures]
        if added:
            local["valid"] = False
            local["issues"].extend({"type": "room_change_blocks_house", "severity": "error",
                                    "message": row["message"], "itemIds": row["itemIds"]} for row in added)
        untouched = {room["id"]: room for room in sync_active_room(baseline)["house"]["rooms"]
                     if room["id"] != baseline["activeRoomId"]}
        if any(untouched.get(room["id"]) != room for room in sync_active_room(scene)["house"]["rooms"]
               if room["id"] != baseline["activeRoomId"]):
            local["valid"] = False
            local["issues"].append({"type": "scope_violation", "severity": "error", "itemIds": [],
                                    "message": "当前房间的调整不能修改其他房间。"})
    return {**local, "houseValidation": house}
