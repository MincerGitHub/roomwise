from __future__ import annotations

from functools import lru_cache
import logging
import math
import os
from pathlib import Path
import cv2
import numpy as np
from shapely.geometry import LineString, MultiPoint, Point, Polygon, box
from shapely.ops import polygonize, snap, unary_union

from .floorplan_dimensions import dimension_evidence, estimate_calibration
from .floorplan_preprocess import drawing_bounds

MODEL_PATH = Path(__file__).resolve().parents[2] / "artifacts/models/floorplannet_lite.onnx"
YOLO_MODEL_PATH = Path(__file__).resolve().parents[2] / "artifacts/models/raqeeb-cctv-v1.0.0.pt"
logger = logging.getLogger(__name__)
ROOM_ABBREVIATIONS = {"OH": "客餐厅", "KPH": "卫生间", "ET": "玄关", "K": "厨房", "H": "房间", "MH": "卧室"}
ROOM_NAMES = {"厨房": "厨房", "客厅": "客餐厅", "餐厅": "客餐厅", "客餐厅": "客餐厅", "主卧": "主卧", "次卧": "卧室", "卧室": "卧室", "卫生间": "卫生间", "洗手间": "卫生间", "厕所": "卫生间", "淋浴区": "卫生间", "门厅": "玄关", "玄关": "玄关", "阳台": "阳台", "阻台": "阳台"}

@lru_cache(maxsize=1)
def load_ocr():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR()

@lru_cache(maxsize=1)
def load_yolo_model():
    if not YOLO_MODEL_PATH.exists():
        return None
    try:
        from ultralytics import YOLO
        return YOLO(str(YOLO_MODEL_PATH))
    except (ImportError, OSError, RuntimeError):
        return None

@lru_cache(maxsize=1)
def load_plan_model():
    from .plan_net.inference.predictor import OnnxPredictor, PredictorConfig
    if not MODEL_PATH.exists():
        raise RuntimeError("未找到 FloorPlanNet 模型权重")
    # The checkpoint learned complete 512px plans. Independent tiles discard
    # the house silhouette and can mistake exterior white space for a room.
    return OnnxPredictor(str(MODEL_PATH), 5, PredictorConfig(max_side=512, overlap=.25, tta=True), providers=["CPUExecutionProvider"])

def _ocr(image):
    try:
        return load_ocr()(image.astype(np.uint8))[0] or []
    except (ImportError, RuntimeError, ValueError):
        return []

def _room_name(results, polygon, origin):
    shape = Polygon(np.asarray(polygon) + origin)
    center = np.asarray(shape.representative_point().coords[0])
    inside, nearby = [], []
    for box, text, confidence in results:
        text = str(text).strip()
        name = next((value for key, value in ROOM_NAMES.items() if key in text), ROOM_ABBREVIATIONS.get(text.upper()))
        if not name or float(confidence) < .42:
            continue
        point = np.asarray(box, dtype=float).mean(axis=0)
        candidate = (float(np.linalg.norm(point - center)), -float(confidence), name)
        (inside if shape.covers(Point(point)) else nearby).append(candidate)
    if inside:
        return min(inside)[2]
    if nearby and min(nearby)[0] <= 70:
        return min(nearby)[2]
    return "房间"



def _room_hint(label: str) -> str:
    return {"bathroom": "卫生间", "restroom": "卫生间", "washing_room": "卫生间", "bedroom": "卧室",
            "living_room": "客餐厅", "kitchen": "厨房", "corridor": "玄关", "balcony": "阳台"}.get(label, "房间")


def _advanced_rooms(crop: np.ndarray, base_rooms) -> list[dict] | None:
    """Fuse Raster2Graph room candidates without requiring a fixed room count."""
    checkpoint = Path(__file__).resolve().parents[2] / "models/raster2graph-512/checkpoint.pth"
    if not checkpoint.is_file() and os.getenv("FLOORPLAN_RASTER2GRAPH_AUTO_DOWNLOAD", "1") != "1":
        return None
    from .raster2graph import predict_rooms
    try:
        advanced = predict_rooms(crop)
    except Exception as exc:
        logger.warning("Raster2Graph inference unavailable; using FloorPlanNet geometry: %s", exc)
        return None
    if not advanced:
        return None
    base = [Polygon(room.polygon).buffer(0) for room in base_rooms]
    result = []
    for room in advanced:
        polygon = Polygon(room["polygon"])
        if not polygon.is_valid:
            polygon = polygon.buffer(0)
        if polygon.is_empty or polygon.geom_type != "Polygon":
            continue
        scores = [polygon.intersection(other).area / max(1e-6, polygon.union(other).area) for other in base]
        if max(scores, default=0.0) < .25:
            continue
        result.append({"polygon": [list(point) for point in polygon.exterior.coords[:-1]],
                       "label": room.get("label", "")})
    return result or None


def _inside_building_mask(geometry, shape):
    """Create a raster interior mask from the structural wall graph."""
    height, width = shape[:2]
    wall_mask = np.zeros((height, width), dtype=np.uint8)
    thickness = float(geometry.meta.get("wall_thickness_px", 8.0))
    stroke = max(3, int(round(thickness * 1.8)))
    for wall in geometry.walls:
        cv2.line(wall_mask, tuple(map(int, wall.p1)), tuple(map(int, wall.p2)), 255, stroke)
    wall_mask = cv2.morphologyEx(wall_mask, cv2.MORPH_CLOSE, np.ones((max(3, stroke // 2),) * 2, np.uint8))
    # A wall can cover a crop corner. Pad the drawing so the flood always
    # starts in exterior space and reaches every exposed edge.
    free = cv2.copyMakeBorder(cv2.bitwise_not(wall_mask), 1, 1, 1, 1,
                              cv2.BORDER_CONSTANT, value=255)
    flooded = free.copy()
    cv2.floodFill(flooded, None, (0, 0), 128)
    return (free[1:-1, 1:-1] > 0) & (flooded[1:-1, 1:-1] != 128)


def _room_candidates_inside(source_rooms, geometry, shape):
    inside = _inside_building_mask(geometry, shape)
    result = []
    for source in source_rooms:
        polygon = Polygon(source["polygon"])
        if polygon.is_empty or polygon.geom_type != "Polygon":
            continue
        mask = np.zeros(inside.shape, np.uint8)
        points = np.asarray(polygon.exterior.coords[:-1], dtype=np.int32)
        cv2.fillPoly(mask, [points], 1)
        area = int(mask.sum())
        if area and float((mask.astype(bool) & inside).sum()) / area >= .35:
            result.append(source)
    return result


def _yolo_geometry(image: np.ndarray, origin=(0, 0)) -> tuple[list[dict], list[dict]]:
    model = load_yolo_model()
    if model is None:
        return [], []
    try:
        result = model.predict(cv2.cvtColor(image, cv2.COLOR_RGB2BGR), imgsz=1024,
                               conf=.25, device="cpu", verbose=False)[0]
    except Exception as exc:
        logger.warning("YOLO floorplan inference unavailable: %s", exc)
        return [], []
    names = getattr(model, "names", {})
    openings, rooms = [], []
    masks = result.masks.xy if result.masks is not None else []
    x0, y0 = origin
    for i, (box_coords, cls, conf) in enumerate(zip(result.boxes.xyxy.cpu().numpy(), result.boxes.cls.cpu().numpy(), result.boxes.conf.cpu().numpy())):
        kind = str(names.get(int(cls), ""))
        confidence = float(conf)
        if kind in {"door", "window"}:
            x1, y1, x2, y2 = map(float, box_coords)
            openings.append({"kind": kind, "box": [x1 - x0, y1 - y0, x2 - x0, y2 - y0], "confidence": confidence})
        elif kind == "space_region" and confidence >= .45 and i < len(masks):
            points = np.asarray(masks[i], dtype=np.float32) - np.array([x0, y0], dtype=np.float32)
            contour = cv2.approxPolyDP(points, max(2.0, min(image.shape[:2]) * .006), True).reshape(-1, 2)
            if len(contour) >= 3:
                polygon = Polygon(contour)
                if not polygon.is_valid:
                    polygon = polygon.buffer(0)
                if polygon.geom_type == "MultiPolygon":
                    polygon = max(polygon.geoms, key=lambda part: part.area)
                if not polygon.is_empty and polygon.geom_type == "Polygon":
                    rooms.append({"polygon": [list(point) for point in polygon.exterior.coords[:-1]],
                                  "label": "", "confidence": confidence})
    return openings, rooms


def _fuse_room_candidates(base_rooms, advanced_rooms, yolo_rooms):
    """Use FloorPlanNet regions as the room partition; other models corroborate it."""
    base = [{"polygon": room.polygon, "label": "", "source": "floorplannet"} for room in base_rooms]
    candidates = list(base)
    # Raster2Graph and YOLO can restore a missing room only when their region
    # falls outside existing FloorPlanNet rooms. Subregions inside a room often
    # mark furniture/door symbols as separate spaces, so they must not split it.
    supplements = ([{**room, "source": "raster2graph"} for room in (advanced_rooms or [])] +
                   [{**room, "source": "yolo"} for room in (yolo_rooms or [])])
    for room in supplements:
        polygon = Polygon(room["polygon"])
        if not polygon.is_valid:
            polygon = polygon.buffer(0)
        if polygon.is_empty or polygon.geom_type != "Polygon":
            continue
        covered = 0.0
        for existing in candidates:
            other = Polygon(existing["polygon"])
            if not other.is_valid:
                other = other.buffer(0)
            if other.is_empty:
                continue
            covered = max(covered, polygon.intersection(other).area / max(1.0, polygon.area))
        if covered < .22:
            candidates.append({**room, "polygon": [list(point) for point in polygon.exterior.coords[:-1]]})
    kept = []
    for room in candidates:
        polygon = Polygon(room["polygon"])
        if not polygon.is_valid:
            polygon = polygon.buffer(0)
        if polygon.is_empty or polygon.geom_type != "Polygon":
            continue
        duplicate = False
        for existing in kept:
            other = Polygon(existing["polygon"])
            if not other.is_valid:
                other = other.buffer(0)
            intersection = polygon.intersection(other).area
            if intersection / max(1.0, min(polygon.area, other.area)) >= .72:
                duplicate = True
                break
        if not duplicate:
            kept.append({**room, "polygon": [list(point) for point in polygon.exterior.coords[:-1]]})
    return kept


def _apply_yolo_openings(geometry, detections) -> None:
    """Project YOLO opening spans onto nearby parallel wall segments."""
    if not detections or not geometry.walls:
        return
    from .plan_net.vectorize.geometry import Opening
    openings = []
    thickness = float(geometry.meta.get("wall_thickness_px", 8.0))
    for index, detection in enumerate(detections):
        x1, y1, x2, y2 = detection["box"]
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        horizontal = (x2 - x1) >= (y2 - y1)
        span0, span1 = (x1, x2) if horizontal else (y1, y2)
        half_width = max(1.0, (span1 - span0) / 2)
        candidates = []
        for wall in geometry.walls:
            wall_horizontal = abs(wall.p2[0] - wall.p1[0]) >= abs(wall.p2[1] - wall.p1[1])
            if wall_horizontal != horizontal:
                continue
            if horizontal:
                axis, cross = wall.p1[1], cy
                low, high = sorted((wall.p1[0], wall.p2[0]))
                center_axis = cx
            else:
                axis, cross = wall.p1[0], cx
                low, high = sorted((wall.p1[1], wall.p2[1]))
                center_axis = cy
            perpendicular = abs(axis - cross)
            interval_gap = max(low - center_axis, center_axis - high, 0.0)
            # A detected opening often lies exactly in a gap, so extrapolate its
            # supporting wall line by the opening half-width before matching.
            if perpendicular <= max(16.0, thickness * 4) and interval_gap <= half_width + thickness * 4:
                candidates.append((perpendicular + interval_gap * .2, wall, axis))
        if not candidates:
            continue
        _, wall, axis = min(candidates, key=lambda item: item[0])
        if horizontal:
            width, depth, angle = x2 - x1, y2 - y1, 0.0
            low, high = sorted((wall.p1[0], wall.p2[0]))
            wall.p1, wall.p2 = (min(low, x1), axis), (max(high, x2), axis)
        else:
            width, depth, angle = y2 - y1, x2 - x1, 90.0
            low, high = sorted((wall.p1[1], wall.p2[1]))
            wall.p1, wall.p2 = (axis, min(low, y1)), (axis, max(high, y2))
        polygon = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
        openings.append(Opening(index, detection["kind"], polygon, (cx, cy), width, depth,
                                angle, wall.id))
    if openings:
        geometry.openings = openings


def _cluster_axis(values: list[float], tolerance: float) -> dict[float, float]:
    ordered = sorted(float(value) for value in values)
    groups: list[list[float]] = []
    for value in ordered:
        if not groups or value - groups[-1][-1] > tolerance:
            groups.append([value])
        else:
            groups[-1].append(value)
    result = {}
    for group in groups:
        representative = float(np.median(group))
        for value in group:
            result[value] = representative
    return result


def _canonical_edge_key(start, end):
    a = (round(float(start[0]), 4), round(float(start[1]), 4))
    b = (round(float(end[0]), 4), round(float(end[1]), 4))
    return (a, b) if a <= b else (b, a)


def _line_overlap_ratio(first: LineString, second: LineString, tolerance: float) -> float:
    if first.distance(second) > tolerance:
        return 0.0
    a0, a1 = np.asarray(first.coords[0], dtype=float), np.asarray(first.coords[-1], dtype=float)
    b0, b1 = np.asarray(second.coords[0], dtype=float), np.asarray(second.coords[-1], dtype=float)
    av, bv = a1 - a0, b1 - b0
    al, bl = float(np.linalg.norm(av)), float(np.linalg.norm(bv))
    if not al or not bl or abs(float(av[0] * bv[1] - av[1] * bv[0])) > 1e-3 * al * bl:
        return float(first.intersection(second).length / max(1e-6, min(first.length, second.length)))
    direction = av / al
    first_span = sorted([0.0, al])
    second_span = sorted([float(np.dot(b0 - a0, direction)), float(np.dot(b1 - a0, direction))])
    overlap = max(0.0, min(first_span[1], second_span[1]) - max(first_span[0], second_span[0]))
    return float(overlap / max(1e-6, min(al, bl)))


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
    from .plan_net.vectorize.vectorizer import orthogonalize

    if not poly.is_valid:
        poly = poly.buffer(0)
    if poly.geom_type != "Polygon":
        poly = max(poly.geoms, key=lambda item: item.area)
    simplified = poly.simplify(tolerance, preserve_topology=True)
    source = simplified if simplified.geom_type == "Polygon" and simplified.area >= poly.area * .86 else poly
    points = orthogonalize(np.asarray(source.exterior.coords[:-1]), 12)
    result = Polygon(points)
    if not result.is_valid or result.area < poly.area * .25:
        result = poly.envelope
    return result



def _align_window_room_boundaries(rooms, walls, openings):
    """Remove mask steps at windows using the adjacent wall as evidence."""
    wall_by_id = {wall["id"]: wall for wall in walls}
    thicknesses = [wall["thickness"] for wall in walls if wall["thickness"] > .03]
    tolerance = max(.06, min(.16, float(np.median(thicknesses)) * 1.35)) if thicknesses else .16
    for room in rooms:
        poly = _room_polygon(Polygon(room["polygon"]), tolerance)
        for opening in openings:
            if opening["kind"] != "window" or opening["wallId"] not in wall_by_id:
                continue
            wall = wall_by_id[opening["wallId"]]
            start = np.array([wall["x1"], wall["z1"]], dtype=float)
            end = np.array([wall["x2"], wall["z2"]], dtype=float)
            direction = end - start
            length = float(np.linalg.norm(direction))
            if not length:
                continue
            along = 0 if abs(direction[0]) >= abs(direction[1]) else 1
            across = 1 - along
            sign = 1 if direction[along] >= 0 else -1
            span = sorted((start[along] + sign * opening["offset"],
                           start[along] + sign * (opening["offset"] + opening["width"])))
            points = np.asarray(poly.exterior.coords[:-1], dtype=float).copy()
            center_side = poly.centroid.coords[0][across] - start[across]
            side = 1 if center_side >= 0 else -1
            edges = []
            for i, first in enumerate(points):
                j = (i + 1) % len(points)
                second = points[j]
                if abs(first[across] - second[across]) > 1e-5:
                    continue
                if abs(first[across] - start[across]) > wall["thickness"] * 1.1:
                    continue
                lo, hi = sorted((first[along], second[along]))
                if min(hi, span[1]) - max(lo, span[0]) > .01:
                    edges.append((i, j, first[across]))
            if len(edges) < 2:
                continue
            target = max(edges, key=lambda edge: side * (edge[2] - start[across]))[2]
            for i, j, _ in edges:
                points[i, across] = target
                points[j, across] = target
            aligned = Polygon(points).simplify(.001, preserve_topology=True)
            if aligned.is_valid and aligned.geom_type == "Polygon" and aligned.area >= poly.area * .95:
                poly = aligned
        room["polygon"] = [list(point) for point in poly.exterior.coords[:-1]]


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


def _merge_collinear_walls(walls: list[dict]) -> dict[str, str]:
    """Join nearby collinear wall fragments while preserving opening gaps."""
    if not walls:
        return {}
    alignment = .06
    max_gap = .45
    grouped = {True: [], False: []}
    for wall in walls:
        horizontal = abs(wall["x2"] - wall["x1"]) >= abs(wall["z2"] - wall["z1"])
        if horizontal:
            a, b = sorted((wall["x1"], wall["x2"]))
            axis = (wall["z1"] + wall["z2"]) / 2
        else:
            a, b = sorted((wall["z1"], wall["z2"]))
            axis = (wall["x1"] + wall["x2"]) / 2
        grouped[horizontal].append((axis, a, b, wall))
    remap = {}
    for horizontal, entries in grouped.items():
        entries.sort(key=lambda item: (item[0], item[1]))
        lines = []
        for axis, a, b, wall in entries:
            group = next((g for g in reversed(lines)
                          if abs(g[0] - axis) <= alignment and a <= g[2] + max_gap and b >= g[1] - max_gap), None)
            if group is None:
                lines.append([axis, a, b, [wall]])
            else:
                group[0] = float(np.mean([group[0], axis]))
                group[1] = min(group[1], a)
                group[2] = max(group[2], b)
                group[3].append(wall)
        for axis, a, b, parts in lines:
            keeper = parts[0]
            keeper["x1"], keeper["z1"], keeper["x2"], keeper["z2"] = (
                (a, axis, b, axis) if horizontal else (axis, a, axis, b))
            keeper["thickness"] = max(float(part["thickness"]) for part in parts)
            owner_ids = list(dict.fromkeys(owner for part in parts for owner in part.get("roomIds", [])))
            keeper["roomIds"] = owner_ids
            for part in parts:
                remap[part["id"]] = keeper["id"]
                if part is not keeper:
                    walls.remove(part)
    return remap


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

def floorplan(path: Path) -> dict:
    from .plan_net.vectorize.vectorizer import vectorize, VectorizeConfig
    from PIL import Image, ImageOps
    try:
        with Image.open(path) as source:
            image = np.asarray(ImageOps.exif_transpose(source).convert("RGB"))
    except OSError as exc:
        raise ValueError("无法读取户型图") from exc
    results = _ocr(image)
    evidence = dimension_evidence(image, results)
    calibration = estimate_calibration(evidence)
    x0, y0, x1, y1 = drawing_bounds(image)
    crop = image[y0:y1, x0:x1]
    predictor = load_plan_model()
    mask = predictor.predict(crop)
    yolo_detections, yolo_rooms = _yolo_geometry(image, (x0, y0))
    processing = {
        "model": "floorplannet-lite",
        "classes": ["background", "wall", "room", "door", "window"],
        "cropBounds": [int(x0), int(y0), int(x1), int(y1)],
        "cropSize": [int(crop.shape[1]), int(crop.shape[0])],
        "tileSize": int(predictor.cfg.tile),
        "maxSide": int(predictor.cfg.max_side),
        "overlap": float(predictor.cfg.overlap),
        "tta": bool(predictor.cfg.tta),
        "coverage": "full-crop",
        "predictor": getattr(predictor, "last_stats", {}),
        "openingModel": "raqeeb-cctv-yolo11s-seg" if yolo_detections else "floorplannet-lite",
    }
    geometry = vectorize(
        mask,
        cfg=VectorizeConfig(min_room_area=800, min_opening_area=20),
        image_size=(crop.shape[1], crop.shape[0]),
    )
    from .floorplan_strokes import stroke_geometry
    refined = stroke_geometry(crop, mask, full_image=image, crop_origin=(x0, y0))
    if refined is not None:
        geometry = refined
    processing["geometryRefinement"] = geometry.meta.get("geometryRefinement", "model_mask")
    processing["scaleStatus"] = "measured" if calibration else "estimated"
    _apply_yolo_openings(geometry, yolo_detections)
    if not geometry.rooms:
        raise ValueError("未识别到房间，请使用清晰完整的户型图")
    sx = calibration.get("x", {}).get("metersPerPixel")
    sz = calibration.get("y", {}).get("metersPerPixel")
    scale = np.array([sx or sz or .01, sz or sx or .01])
    pixel_origin = np.array([x0, y0], dtype=float)
    crop_bounds = box(0, 0, crop.shape[1], crop.shape[0])
    rooms = []
    advanced = _advanced_rooms(crop, geometry.rooms)
    if refined is not None:
        # Clean source-supported contours remain authoritative. Use model
        # regions for semantic hints without replacing them with quantized
        # fragments or adding a region in the drawing's exterior cutout.
        source_rooms = []
        for room in geometry.rooms:
            polygon = Polygon(room.polygon)
            hints = [(polygon.intersection(Polygon(hint["polygon"])).area /
                      max(1e-6, polygon.union(Polygon(hint["polygon"])).area), hint)
                     for hint in advanced or []]
            best = max(hints, key=lambda row: row[0], default=(0., {}))
            source_rooms.append({"polygon": room.polygon,
                                 "label": best[1].get("label", "") if best[0] >= .50 else ""})
    else:
        source_rooms = _fuse_room_candidates(geometry.rooms, advanced, yolo_rooms)
        source_rooms = _room_candidates_inside(source_rooms, geometry, crop.shape)
    advanced_geometry = refined is None and any(room.get("source") == "raster2graph" for room in source_rooms)
    for source in source_rooms:
        clipped = Polygon(source["polygon"]).intersection(crop_bounds)
        if clipped.is_empty or clipped.geom_type != "Polygon":
            continue
        polygon = (np.asarray(clipped.exterior.coords[:-1]) + pixel_origin) * scale
        poly = Polygon(polygon)
        if not poly.is_valid or poly.area < .5:
            continue
        name = _room_name(results, clipped.exterior.coords[:-1], pixel_origin)
        if name == "房间":
            name = _room_hint(source.get("label", ""))
        rooms.append({"id": f"room-{len(rooms)}", "name": name, "polygon": polygon.tolist()})
    if not rooms:
        raise ValueError("房间轮廓无效，请重新上传户型图")
    walls = []
    for wall in geometry.walls:
        a = (np.asarray(wall.p1) + pixel_origin) * scale
        b = (np.asarray(wall.p2) + pixel_origin) * scale
        walls.append({"id": f"wall-{len(walls)}", "x1": float(a[0]), "z1": float(a[1]), "x2": float(b[0]), "z2": float(b[1]), "thickness": max(.06, round(float(wall.thickness * scale.mean()), 2)), "height": 2.7})
    all_points = [np.asarray(point) for room in rooms for point in room["polygon"]]
    all_points.extend(np.array([wall[key] for key in ("x1", "z1")]) for wall in walls)
    all_points.extend(np.array([wall[key] for key in ("x2", "z2")]) for wall in walls)
    low, high = np.min(all_points, axis=0), np.max(all_points, axis=0)
    raw_extent = high - low
    measured = np.array([
        max((e["value"] for e in calibration.get(axis, {}).get("evidence", [])
             if abs(e["value"] / raw_extent[index] - 1) < .12), default=np.nan)
        for index, axis in enumerate(("x", "y"))
    ])
    correction = np.where(np.isfinite(measured) & (raw_extent > 0), measured / raw_extent, 1.0)
    reference_image_bounds = {"x": float(-low[0] * correction[0]), "y": float(-low[1] * correction[1]),
                             "width": float(image.shape[1] * scale[0] * correction[0]),
                             "height": float(image.shape[0] * scale[1] * correction[1])}
    def transform(point):
        return (np.asarray(point) - low) * correction
    for room in rooms:
        room["polygon"] = transform(room["polygon"]).tolist()
    for wall in walls:
        a = transform([wall["x1"], wall["z1"]]); b = transform([wall["x2"], wall["z2"]])
        wall.update(x1=float(a[0]), z1=float(a[1]), x2=float(b[0]), z2=float(b[1]),
                    thickness=round(wall["thickness"] * float(np.mean(correction)), 2))
    openings = []
    wall_id_map = _merge_collinear_walls(walls)
    for opening in geometry.openings:
        if opening.wall_id is None or opening.wall_id >= len(walls):
            continue
        original_wall_id = f"wall-{opening.wall_id}"
        resolved_wall_id = wall_id_map.get(original_wall_id, original_wall_id)
        wall = next((item for item in walls if item["id"] == resolved_wall_id), None)
        if wall is None:
            continue
        start = np.array([wall["x1"], wall["z1"]])
        end = np.array([wall["x2"], wall["z2"]])
        vector = end - start
        length = float(np.linalg.norm(vector))
        if not length:
            continue
        axis = 0 if abs(vector[0]) >= abs(vector[1]) else 1
        width = float(opening.width * scale[axis] * correction[axis])
        if width < .55 or width > length + 1e-6:
            continue
        polygon = transform((np.asarray(opening.polygon) + pixel_origin) * scale)
        center = polygon.mean(axis=0)
        offset = float(np.clip(np.dot(center - start, vector) / length - width / 2,
                               0, max(0, length - width)))
        openings.append({"id": f"opening-{len(openings)}", "kind": opening.kind,
                         "wallId": wall["id"], "offset": offset, "width": width,
                         "sillHeight": .9 if opening.kind == "window" else 0,
                         "height": 1.2 if opening.kind == "window" else 2.1})
    if refined is None:
        _align_window_room_boundaries(rooms, walls, openings)
    extent = np.maximum(raw_extent*correction, np.max([np.asarray(p) for room in rooms for p in room["polygon"]], axis=0))
    wall_thickness = float(np.median([w["thickness"] for w in walls if w["thickness"] > .03])) if walls else None
    measured_width = float(measured[0]) if np.isfinite(measured[0]) else None
    measured_depth = float(measured[1]) if np.isfinite(measured[1]) else None

    spaces = rooms
    room_data = {"width": float(measured_width or extent[0]), "depth": float(measured_depth or extent[1]), "height": 2.7, "polygon": None, "door": None, "windows": [], "wallSegments": walls, "openings": openings, "spaces": spaces, "measurements": {"width": measured_width, "depth": measured_depth, "height": None, "wallThickness": wall_thickness, "dimensionEvidence": evidence}, "referenceImageBounds": reference_image_bounds, "source": "raster2graph-512+floorplannet" if advanced_geometry else "floorplannet-lite+source-strokes" if refined is not None else "floorplannet-lite", "processing": processing}
    return build_room_topology(room_data)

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
