"""Roomwise floor-plan topology and editable-house conversion."""
from __future__ import annotations

import math

import numpy as np
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import polygonize, unary_union


def _room_hint(label: str) -> str:
    value = str(label or "").strip()
    text = value.lower()
    if any(word in text for word in ("客厅", "餐厅", "客餐厅", "living", "dining")):
        return "客餐厅"
    if any(word in text for word in ("厨房", "kitchen")):
        return "厨房"
    if any(word in text for word in ("卧室", "主卧", "次卧", "bedroom")):
        return "卧室"
    if any(word in text for word in ("卫生间", "厕所", "洗手间", "bathroom", "restroom", "toilet")):
        return "卫生间"
    if any(word in text for word in ("玄关", "门厅", "过道", "hall", "corridor", "entry")):
        return "玄关"
    if any(word in text for word in ("阳台", "balcony")):
        return "阳台"
    if any(word in text for word in ("衣帽间", "储藏", "closet", "storage", "utility", "service")):
        return "储物间"
    return value or "房间"


def _room_role_score(name: str) -> float:
    text = str(name or '').lower()
    if any(token in text for token in ('客餐厅', '客厅', '餐厅', 'living')):
        return 1.0
    if any(token in text for token in ('主卧', '卧室', 'bedroom')):
        return .76
    if any(token in text for token in ('厨房', 'kitchen')):
        return .58
    if any(token in text for token in ('玄关', '门厅', 'corridor', 'hall')):
        return .46
    if any(token in text for token in ('卫生间', '洗手间', '厕所', 'bath', 'restroom')):
        return .25
    if any(token in text for token in ('阳台', 'balcony', 'outside')):
        return .12
    return .36


def _select_primary_room(spaces: list[dict], adjacency: list[dict]) -> tuple[str | None, list[dict]]:
    if not spaces:
        return None, []
    polygons = {space['id']: Polygon(space['polygon']) for space in spaces}
    areas = {room_id: max(.01, poly.area) for room_id, poly in polygons.items()}
    max_area = max(areas.values())
    min_x = min(poly.bounds[0] for poly in polygons.values())
    min_z = min(poly.bounds[1] for poly in polygons.values())
    max_x = max(poly.bounds[2] for poly in polygons.values())
    max_z = max(poly.bounds[3] for poly in polygons.values())
    centre = np.array([(min_x + max_x) / 2, (min_z + max_z) / 2])
    diagonal = max(.1, math.hypot(max_x - min_x, max_z - min_z))
    degree = {room_id: 0 for room_id in polygons}
    for edge in adjacency:
        degree[edge['roomA']] = degree.get(edge['roomA'], 0) + 1
        degree[edge['roomB']] = degree.get(edge['roomB'], 0) + 1
    max_degree = max(1, max(degree.values(), default=1))
    scores = []
    for space in spaces:
        poly = polygons[space['id']]
        representative = np.array(poly.representative_point().coords[0])
        area_score = math.sqrt(areas[space['id']] / max_area)
        centrality = max(0.0, 1.0 - float(np.linalg.norm(representative - centre)) / diagonal)
        connectivity = degree.get(space['id'], 0) / max_degree
        semantic = _room_role_score(space.get('name', ''))
        score = .42 * semantic + .28 * area_score + .18 * centrality + .12 * connectivity
        scores.append({'roomId': space['id'], 'score': round(score, 6),
                       'semantic': round(semantic, 6), 'area': round(area_score, 6),
                       'centrality': round(centrality, 6), 'connectivity': round(connectivity, 6)})
    scores.sort(key=lambda item: (item['score'], item['area'], item['roomId']), reverse=True)
    return scores[0]['roomId'], scores


def _room_polygon(poly: Polygon, tolerance: float) -> Polygon:
    if not poly.is_valid:
        poly = poly.buffer(0)
    if poly.geom_type == "MultiPolygon":
        poly = max(poly.geoms, key=lambda item: item.area)
    simplified = poly.simplify(tolerance, preserve_topology=True)
    return simplified if simplified.geom_type == "Polygon" and simplified.area >= poly.area * .9 else poly


def _wall_room_intervals(line: LineString, poly: Polygon, tolerance: float) -> list[tuple[float, float]]:
    start = np.asarray(line.coords[0], dtype=float)
    end = np.asarray(line.coords[-1], dtype=float)
    direction = end - start
    length = float(np.linalg.norm(direction))
    if length < .05:
        return []
    axis = direction / length
    intervals = []
    coords = list(poly.exterior.coords)
    for first, second in zip(coords, coords[1:]):
        edge = LineString([first, second])
        if edge.distance(line) > tolerance:
            continue
        vector = np.asarray(second, dtype=float) - np.asarray(first, dtype=float)
        if abs(float(vector[0] * axis[1] - vector[1] * axis[0])) > .12 * max(np.linalg.norm(vector), 1e-6):
            continue
        values = [float(np.dot(np.asarray(point, dtype=float) - start, axis)) for point in (first, second)]
        lo, hi = max(0.0, min(values)), min(length, max(values))
        if hi > lo:
            intervals.append((lo, hi))
    if not intervals:
        return []
    intervals.sort()
    merged = []
    lo, hi = intervals[0]
    for next_lo, next_hi in intervals[1:]:
        if next_lo <= hi + tolerance:
            hi = max(hi, next_hi)
        else:
            merged.append((lo, hi))
            lo, hi = next_lo, next_hi
    merged.append((lo, hi))
    return merged


def _wall_room_score(line: LineString, poly: Polygon, tolerance: float) -> float:
    if line.length < .05:
        return 0.0
    return float(sum(hi - lo for lo, hi in _wall_room_intervals(line, poly, tolerance)) / line.length)


def _disjoint_room_polygons(spaces: list[dict], polygons: list[Polygon]) -> tuple[list[dict], list[Polygon]]:
    """Assign each floor pixel to at most one room, prioritizing smaller rooms."""
    accepted = []
    resolved: dict[int, Polygon] = {}
    for index in sorted(range(len(polygons)), key=lambda i: polygons[i].area):
        polygon = polygons[index]
        remainder = polygon.difference(unary_union(accepted)) if accepted else polygon
        if remainder.is_empty:
            continue
        if remainder.geom_type == "MultiPolygon":
            remainder = max(remainder.geoms, key=lambda part: part.area)
        if remainder.geom_type != "Polygon":
            continue
        resolved[index] = remainder
        accepted.append(remainder)
    retained = [i for i in range(len(polygons)) if i in resolved]
    return [spaces[i] for i in retained], [resolved[i] for i in retained]

def build_room_topology(room_data: dict, preserve_polygons: bool = False) -> dict:
    """Fuse room regions with the detected structural wall graph.

    Room masks describe occupancy/ownership. The structural mask is the only
    source allowed to create walls. This prevents a partial room contour from
    inventing a wall across an open foyer and prevents balcony contour noise
    from becoming a zig-zag wall.
    """
    spaces = [dict(space) for space in room_data.get("spaces", [])]
    existing_walls = [dict(wall) for wall in room_data.get("wallSegments", [])]
    if not spaces:
        return {**room_data, "topology": {"version": 1, "roomBoundaries": [], "adjacency": [], "primaryRoomId": None, "selectionScores": []}}
    thicknesses = [float(wall.get("thickness", .12)) for wall in existing_walls if float(wall.get("thickness", .12)) > .03]
    wall_thickness = float(np.median(thicknesses)) if thicknesses else .12
    simplify_tolerance = max(.06, min(.16, wall_thickness * 1.35))
    ownership_tolerance = max(.10, min(.24, wall_thickness * 2.2))
    polygons = [Polygon(space["polygon"]) for space in spaces]
    if preserve_polygons:
        for index, polygon in enumerate(polygons):
            if not polygon.is_valid or polygon.area <= .25:
                raise ValueError(f"房间 {spaces[index]['name']} 的轮廓无效")
            for other in polygons[:index]:
                if polygon.intersection(other).area > min(polygon.area, other.area) * .01:
                    raise ValueError("校对后的房间轮廓重叠，请调整顶点")
    else:
        polygons = [_room_polygon(poly, simplify_tolerance) for poly in polygons]
        spaces, polygons = _disjoint_room_polygons(spaces, polygons)
    for space, poly in zip(spaces, polygons):
        space["polygon"] = [list(point) for point in poly.exterior.coords[:-1]]
    walls = []
    for old in existing_walls:
        line = LineString([(old["x1"], old["z1"]), (old["x2"], old["z2"])])
        if line.length < .05:
            continue
        scores = [_wall_room_score(line, poly, ownership_tolerance) for poly in polygons]
        owners = [spaces[index]["id"] for index, score in enumerate(scores) if score >= .18]
        if not owners and max(scores, default=0) > .06:
            owners = [spaces[int(np.argmax(scores))]["id"]]
        walls.append({**old, "roomIds": owners})
    wall_map = {wall["id"]: wall for wall in walls}

    def boundary_is_closed(wall_ids, room_poly):
        lines = [LineString([(wall_map[wall_id]["x1"], wall_map[wall_id]["z1"]),
                              (wall_map[wall_id]["x2"], wall_map[wall_id]["z2"])])
                 for wall_id in wall_ids if wall_id in wall_map]
        if len(lines) < 3:
            return False
        return any(face.area > .25 and face.intersection(room_poly).area >= room_poly.area*.85
                   and face.area <= room_poly.area*1.5 for face in polygonize(unary_union(lines)))

    boundaries = []
    for space in spaces:
        wall_ids = [wall["id"] for wall in walls if space["id"] in wall.get("roomIds", [])]
        boundaries.append({"roomId": space["id"], "wallIds": wall_ids,
                           "closed": boundary_is_closed(wall_ids, polygons[len(boundaries)])})
    remapped_openings = []
    for opening in room_data.get("openings", []):
        old_wall = next((wall for wall in existing_walls if wall["id"] == opening.get("wallId")), None)
        center = None
        if old_wall:
            start = np.array([old_wall["x1"], old_wall["z1"]]); end = np.array([old_wall["x2"], old_wall["z2"]])
            vector = end - start; length = float(np.linalg.norm(vector))
            if length:
                center = start + vector * ((float(opening.get("offset", 0)) + float(opening.get("width", 0)) / 2) / length)
        if center is None:
            center = np.array([0., 0.])
        nearest = wall_map.get(opening.get("wallId"))
        if nearest is None and walls:
            nearest = min(walls, key=lambda wall: LineString([(wall["x1"], wall["z1"]), (wall["x2"], wall["z2"])]).distance(Point(center)))
        if nearest:
            line = LineString([(nearest["x1"], nearest["z1"]), (nearest["x2"], nearest["z2"])])
            offset = max(0., min(line.length-opening["width"], line.project(Point(center))-opening["width"]/2))
            remapped_openings.append({**opening, "wallId": nearest["id"], "offset": offset})
    adjacency = []
    for first_index, first in enumerate(spaces):
        first_ids = set(boundaries[first_index]["wallIds"])
        first_poly = polygons[first_index]
        for second_index in range(first_index + 1, len(spaces)):
            second = spaces[second_index]
            second_ids = set(boundaries[second_index]["wallIds"])
            shared = sorted(first_ids & second_ids)
            shared_length = sum(math.hypot(wall_map[wall_id]["x2"] - wall_map[wall_id]["x1"], wall_map[wall_id]["z2"] - wall_map[wall_id]["z1"]) for wall_id in shared)
            gap = float(first_poly.boundary.distance(polygons[second_index].boundary))
            if shared or gap <= max(.3, ownership_tolerance * 4):
                adjacency.append({"roomA": first["id"], "roomB": second["id"], "wallIds": shared,
                                  "gap": round(0.0 if shared else gap, 4), "sharedLength": round(shared_length, 4)})
    primary, scores = _select_primary_room(spaces, adjacency)
    topology = {"version": 1, "roomBoundaries": boundaries, "adjacency": adjacency,
                "primaryRoomId": primary, "selectionScores": scores}
    return {**room_data, "spaces": spaces, "wallSegments": walls, "openings": remapped_openings, "topology": topology}

def _topology_faces(room_data: dict) -> dict:
    topology = room_data.get('topology') or {}
    wall_map = {wall['id']: wall for wall in room_data.get('wallSegments', [])}
    spaces = {space['id']: space for space in room_data.get('spaces', [])}
    updated = []
    for boundary in topology.get('roomBoundaries', []):
        room_id = boundary.get('roomId', 'unknown')
        space = spaces.get(room_id)
        if space is None:
            continue
        lines = [LineString([(wall_map[wall_id]['x1'], wall_map[wall_id]['z1']),
                              (wall_map[wall_id]['x2'], wall_map[wall_id]['z2'])])
                 for wall_id in boundary.get('wallIds', []) if wall_id in wall_map]
        # A room mask can describe an open circulation area. Preserve its
        # polygon when structural walls do not form a closed face.
        if not boundary.get('closed'):
            updated.append(space)
            continue
        if len(lines) < 3:
            raise ValueError(f"房间 {room_id} 的墙环不完整")
        faces = [face for face in polygonize(unary_union(lines)) if face.area > .25]
        if not faces:
            raise ValueError(f"房间 {room_id} 的墙体未闭合，请保持整圈边界")
        old_poly = Polygon(space['polygon'])
        face = max(faces, key=lambda item: item.intersection(old_poly).area)
        if face.intersection(old_poly).area < old_poly.area*.45:
            raise ValueError(f"房间 {room_id} 的墙环对应其他房间，不能覆盖原房间；请重新识别或校对轮廓")
        updated.append({**space, 'polygon': [list(point) for point in face.exterior.coords[:-1]]})
    return {**room_data, 'spaces': updated}

def make_house(room_data: dict) -> dict:
    from shapely.geometry import LineString, Polygon

    rooms = []
    topology = room_data.get("topology") or {}
    boundary_by_room = {entry.get("roomId"): entry for entry in topology.get("roomBoundaries", [])}
    wall_by_id = {edge["id"]: edge for edge in room_data.get("wallSegments", [])}
    for space in room_data["spaces"]:
        polygon = np.asarray(space["polygon"], dtype=float)
        minimum, maximum = polygon.min(axis=0), polygon.max(axis=0)
        bounds = room_data.get("referenceImageBounds")
        local_reference_bounds = ({**bounds, "x": bounds["x"]-minimum[0], "y": bounds["y"]-minimum[1]} if bounds else None)
        local_polygon = polygon - minimum
        local_edges, opening_map = [], {}
        boundary_line = Polygon(polygon).boundary
        thicknesses = [float(edge.get("thickness", .12)) for edge in wall_by_id.values()]
        ownership_tolerance = max(.10, min(.24, float(np.median(thicknesses)) * 2.2)) if thicknesses else .12
        boundary_entry = boundary_by_room.get(space["id"])
        if boundary_entry:
            selected_ids = boundary_entry.get("wallIds", [])
        else:
            boundary = Polygon(polygon).boundary
            selected_ids = [wall_id for wall_id, edge in wall_by_id.items()
                            if LineString([(edge["x1"], edge["z1"]), (edge["x2"], edge["z2"])]).distance(boundary)
                            <= max(.08, float(edge.get("thickness", .12)) * 1.5)]
        for wall_id in selected_ids:
            edge = wall_by_id.get(wall_id)
            if not edge:
                continue
            source_line = LineString([(edge["x1"], edge["z1"]), (edge["x2"], edge["z2"])])
            intervals = _wall_room_intervals(source_line, Polygon(polygon), ownership_tolerance)
            if not intervals and not boundary_entry:
                intervals = [(0.0, source_line.length)]
            for lo, hi in intervals:
                for opening in room_data["openings"]:
                    if opening["wallId"] != edge["id"]:
                        continue
                    begin, end = opening["offset"], opening["offset"]+opening["width"]
                    margin = edge.get("thickness", .12)/2+.06
                    if end < lo or begin > hi:
                        continue
                    if begin < lo and lo-begin <= margin:
                        lo = begin
                    if end > hi and end-hi <= margin:
                        hi = end
                if hi - lo < .08:
                    continue
                first, second = source_line.interpolate(lo), source_line.interpolate(hi)
                local_edge = {**edge, "id": f"{edge['id']}-{space['id']}-{len(local_edges)}",
                              "x1": float(first.x-minimum[0]), "z1": float(first.y-minimum[1]),
                              "x2": float(second.x-minimum[0]), "z2": float(second.y-minimum[1]),
                              "roomIds": list(edge.get("roomIds", [space["id"]]))}
                local_edges.append(local_edge)
                opening_map.setdefault(edge["id"], []).append((lo, hi, local_edge))
        local_openings = []
        for opening in room_data["openings"]:
            end = opening["offset"] + opening["width"]
            match = next(((start, wall) for start, stop, wall in opening_map.get(opening["wallId"], [])
                          if opening["offset"] >= start-.02 and end <= stop+.02), None)
            if match:
                start, wall = match
                local_openings.append({**opening, "wallId": wall["id"], "offset": max(0, opening["offset"]-start)})
        legacy_door, legacy_windows = None, []
        for opening in local_openings:
            edge = next(wall for wall in local_edges if wall["id"] == opening["wallId"])
            dx, dz = edge["x2"]-edge["x1"], edge["z2"]-edge["z1"]
            length = math.hypot(dx, dz)
            if not length:
                continue
            x, z = edge["x1"]+dx*opening["offset"]/length, edge["z1"]+dz*opening["offset"]/length
            tolerance = edge.get("thickness", .12)/2+.06
            if abs(dx) > abs(dz):
                wall = "south" if abs(z) < tolerance else "north" if abs(z-(maximum[1]-minimum[1])) < tolerance else None
                offset, span = min(x, x+dx*opening["width"]/length), maximum[0]-minimum[0]
            else:
                wall = "west" if abs(x) < tolerance else "east" if abs(x-(maximum[0]-minimum[0])) < tolerance else None
                offset, span = min(z, z+dz*opening["width"]/length), maximum[1]-minimum[1]
            if wall is None or opening["width"] > span:
                continue
            projected = {"wall": wall, "offset": float(max(0., min(offset, span-opening["width"]))), "width": opening["width"]}
            if opening["kind"] == "door" and legacy_door is None:
                legacy_door = {**projected, "clearance": .9}
            elif opening["kind"] == "window":
                legacy_windows.append({**projected, "id": opening["id"], "sillHeight": opening["sillHeight"], "height": opening["height"]})
        room = {"width": float(maximum[0]-minimum[0]), "depth": float(maximum[1]-minimum[1]),
                "height": room_data["height"], "polygon": local_polygon.tolist(), "door": legacy_door, "windows": legacy_windows,
                "wallSegments": local_edges, "openings": local_openings, "spaces": [],
                "topology": {"version": 1, "roomBoundaries": [{"roomId": space["id"], "wallIds": [edge["id"] for edge in local_edges], "closed": bool(boundary_entry and boundary_entry.get("closed"))}], "adjacency": [], "primaryRoomId": space["id"], "selectionScores": []},
                "referenceImageBounds": local_reference_bounds}
        rooms.append({"id": space["id"], "name": space["name"], "originX": float(minimum[0]),
                      "originZ": float(minimum[1]), "room": room, "items": [], "preferences": [], "roomGoals": []})
    structure = {key: value for key, value in room_data.items() if key != "processing"}
    return {"structure": structure, "rooms": rooms}


def reconcile_spaces(room_data: dict) -> dict:
    """Apply wall edits through the same room-boundary topology used at generation."""
    compiled = room_data if room_data.get("topology") else build_room_topology(room_data)
    updated = _topology_faces(compiled)
    for index, space in enumerate(updated["spaces"]):
        polygon = Polygon(space["polygon"])
        for other in updated["spaces"][:index]:
            previous = Polygon(other["polygon"])
            if polygon.intersection(previous).area > min(polygon.area, previous.area)*.01:
                raise ValueError("校对后房间轮廓重叠，已拒绝覆盖；请重新识别或检查共享墙线")
    return build_room_topology(updated)

def _distance_to_segment(point, start, end):
    vector = end - start
    length2 = float(vector @ vector)
    if not length2:
        return float(np.linalg.norm(point - start))
    t = np.clip(float((point - start) @ vector) / length2, 0, 1)
    return float(np.linalg.norm(point - (start + vector * t)))
