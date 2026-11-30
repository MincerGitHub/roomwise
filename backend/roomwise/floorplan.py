from __future__ import annotations

from functools import lru_cache
import os
from pathlib import Path
import cv2
import numpy as np
from shapely.geometry import Point, Polygon, box

from .floorplan_dimensions import dimension_evidence, estimate_calibration
from .floorplan_preprocess import drawing_bounds

MODEL_PATH = Path(__file__).resolve().parents[2] / "artifacts/models/floorplannet_lite.onnx"
ROOM_NAMES = {"厨房": "厨房", "客厅": "客餐厅", "餐厅": "客餐厅", "客餐厅": "客餐厅", "主卧": "主卧", "次卧": "卧室", "卧室": "卧室", "卫生间": "卫生间", "洗手间": "卫生间", "厕所": "卫生间", "淋浴区": "卫生间", "门厅": "玄关", "玄关": "玄关", "阳台": "阳台", "阻台": "阳台"}

@lru_cache(maxsize=1)
def load_ocr():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR()

@lru_cache(maxsize=1)
def load_plan_model():
    from .plan_net.inference.predictor import OnnxPredictor, PredictorConfig
    if not MODEL_PATH.exists():
        raise RuntimeError("未找到 FloorPlanNet 模型权重")
    return OnnxPredictor(str(MODEL_PATH), 5, PredictorConfig(max_side=1536, overlap=.25, tta=True), providers=["CPUExecutionProvider"])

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
        name = next((value for key, value in ROOM_NAMES.items() if key in text), None)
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
    return {"bathroom": "卫生间", "restroom": "卫生间"}.get(label, "房间")


def _advanced_rooms(crop: np.ndarray, base_rooms) -> list[dict] | None:
    checkpoint = Path(__file__).resolve().parents[2] / "models/raster2graph-512/checkpoint.pth"
    if not checkpoint.is_file() and os.getenv("FLOORPLAN_RASTER2GRAPH_AUTO_DOWNLOAD", "1") != "1":
        return None
    from .raster2graph import predict_rooms
    try:
        advanced = predict_rooms(crop)
    except Exception as exc:
        logger.warning("Raster2Graph inference unavailable; using FloorPlanNet geometry: %s", exc)
        return None
    if len(advanced) < 4:
        return None
    from shapely.geometry import Polygon
    base = [Polygon(room.polygon) for room in base_rooms]
    candidates = []
    for room in advanced:
        polygon = Polygon(room["polygon"])
        if not polygon.is_valid:
            polygon = polygon.buffer(0)
        candidates.append(polygon)
    pairs = sorted(
        ((polygon.intersection(other).area / polygon.union(other).area, i, j)
         for i, polygon in enumerate(candidates) for j, other in enumerate(base)
         if polygon.geom_type == "Polygon" and not other.is_empty),
        reverse=True,
    )
    matched, used_advanced, used_base = {}, set(), set()
    for iou, i, j in pairs:
        if iou < .45 or i in used_advanced or j in used_base:
            continue
        matched[j] = (i, iou)
        used_advanced.add(i)
        used_base.add(j)
    scores = [score for _, score in matched.values()]
    if len(matched) < max(3, len(advanced) - 2) or float(np.mean(scores)) < .55:
        return None
    result = []
    for j, room in enumerate(base_rooms):
        if j in matched:
            i, _ = matched[j]
            polygon, label = candidates[i], advanced[i]["label"]
            result.append({"polygon": [list(point) for point in polygon.exterior.coords[:-1]],
                           "label": label})
        else:
            result.append({"polygon": room.polygon, "label": ""})
    return result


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
    geometry = vectorize(
        load_plan_model().predict(crop),
        cfg=VectorizeConfig(min_room_area=800, min_opening_area=20),
        image_size=(crop.shape[1], crop.shape[0]),
    )
    if not geometry.rooms:
        raise ValueError("未识别到房间，请使用清晰完整的户型图")
    sx = calibration.get("x", {}).get("metersPerPixel")
    sz = calibration.get("y", {}).get("metersPerPixel")
    scale = np.array([sx or sz or .01, sz or sx or .01])
    pixel_origin = np.array([x0, y0], dtype=float)
    crop_bounds = box(0, 0, crop.shape[1], crop.shape[0])
    rooms = []
    advanced = _advanced_rooms(crop, geometry.rooms)
    source_rooms = advanced if advanced is not None else [
        {"polygon": room.polygon, "label": ""} for room in geometry.rooms
    ]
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
    for opening in geometry.openings:
        if opening.wall_id is None or opening.wall_id >= len(walls):
            continue
        wall = walls[opening.wall_id]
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
    extent = np.max([np.asarray(p) for room in rooms for p in room["polygon"]], axis=0)
    wall_thickness = float(np.median([w["thickness"] for w in walls if w["thickness"] > .03])) if walls else None
    measured_width = float(measured[0]) if np.isfinite(measured[0]) else None
    measured_depth = float(measured[1]) if np.isfinite(measured[1]) else None

    spaces = rooms
    if advanced is None:
        from shapely.geometry import LineString
        from shapely.ops import polygonize, unary_union
        graph = unary_union([LineString([(w["x1"], w["z1"]), (w["x2"], w["z2"])]) for w in walls])
        faces = [face for face in polygonize(graph) if face.area >= .5]
        if len(faces) >= max(3, len(rooms) - 2):
            labels = []
            for box_points, text, confidence in results:
                label = next((value for key, value in ROOM_NAMES.items() if key in str(text).strip()), None)
                if label and float(confidence) >= .42:
                    point = np.asarray(box_points, dtype=float).mean(axis=0)
                    labels.append((transform(point * scale), label, float(confidence)))
            spaces = []
            for index, face in enumerate(sorted(faces, key=lambda item: (item.bounds[1], item.bounds[0]))):
                label_points = [(float(face.distance(Point(point))), -confidence, name)
                                for point, name, confidence in labels if face.covers(Point(point))]
                if label_points:
                    name = min(label_points)[2]
                else:
                    center = np.asarray(face.representative_point().coords[0])
                    nearest = [(float(np.linalg.norm(point - center)), -confidence, name)
                               for point, name, confidence in labels]
                    name = min(nearest)[2] if nearest and min(nearest)[0] < 1.2 else "房间"
                spaces.append({"id": f"room-{index}", "name": name,
                               "polygon": [list(point) for point in face.exterior.coords[:-1]]})
    return {"width": float(measured_width or extent[0]), "depth": float(measured_depth or extent[1]), "height": 2.7, "polygon": None, "door": None, "windows": [], "wallSegments": walls, "openings": openings, "spaces": spaces, "measurements": {"width": measured_width, "depth": measured_depth, "height": None, "wallThickness": wall_thickness, "dimensionEvidence": evidence}, "referenceImageBounds": reference_image_bounds, "source": "raster2graph-512+floorplannet" if advanced is not None else "floorplannet-lite"}

def make_house(room_data: dict) -> dict:
    from shapely.geometry import LineString, Polygon, MultiLineString

    rooms = []
    for space in room_data["spaces"]:
        polygon = np.asarray(space["polygon"], dtype=float)
        minimum, maximum = polygon.min(axis=0), polygon.max(axis=0)
        bounds = room_data.get("referenceImageBounds")
        local_reference_bounds = ({**bounds, "x": bounds["x"]-minimum[0], "y": bounds["y"]-minimum[1]} if bounds else None)
        local_polygon = polygon - minimum
        boundary = Polygon(polygon).boundary
        local_edges, opening_map = [], {}
        for edge in room_data["wallSegments"]:
            source = LineString([(edge["x1"], edge["z1"]), (edge["x2"], edge["z2"])])
            tolerance = max(.08, edge["thickness"] * 1.5)
            if source.distance(boundary) > tolerance:
                continue
            clipped = source.intersection(boundary.buffer(tolerance))
            pieces = list(clipped.geoms) if isinstance(clipped, MultiLineString) else [clipped]
            source_start = np.array([edge["x1"], edge["z1"]])
            direction = np.array([edge["x2"] - edge["x1"], edge["z2"] - edge["z1"]])
            length = float(np.linalg.norm(direction))
            if not length:
                continue
            for piece in pieces:
                if not isinstance(piece, LineString) or piece.length < .08:
                    continue
                points = list(piece.coords)
                points.sort(key=lambda p: float((np.asarray(p) - source_start) @ direction / length))
                a, b = np.asarray(points[0]), np.asarray(points[-1])
                if np.linalg.norm(b-a) < .08:
                    continue
                local_edge = {**edge, "id": f"{edge['id']}-{space['id']}-{len(local_edges)}",
                              "x1": float(a[0]-minimum[0]), "z1": float(a[1]-minimum[1]),
                              "x2": float(b[0]-minimum[0]), "z2": float(b[1]-minimum[1])}
                local_edges.append(local_edge)
                offsets = [float((p-source_start) @ direction / length) for p in (a,b)]
                opening_map.setdefault(edge["id"], []).append((min(offsets), max(offsets), local_edge))
        local_openings = []
        for opening in room_data["openings"]:
            end = opening["offset"] + opening["width"]
            match = next(((start, wall) for start, stop, wall in opening_map.get(opening["wallId"], [])
                          if opening["offset"] >= start-.02 and end <= stop+.02), None)
            if match:
                start, wall = match
                local_openings.append({**opening, "wallId": wall["id"], "offset": max(0, opening["offset"]-start)})
        room = {"width": float(maximum[0]-minimum[0]), "depth": float(maximum[1]-minimum[1]),
                "height": room_data["height"], "polygon": local_polygon.tolist(), "door": None, "windows": [],
                "wallSegments": local_edges, "openings": local_openings, "spaces": [],
                "referenceImageBounds": local_reference_bounds}
        rooms.append({"id": space["id"], "name": space["name"], "originX": float(minimum[0]),
                      "originZ": float(minimum[1]), "room": room, "items": [], "preferences": [], "roomGoals": []})
    return {"structure": room_data, "rooms": rooms}


def reconcile_spaces(room_data: dict) -> dict:
    from shapely.geometry import LineString, Polygon
    from shapely.ops import polygonize, unary_union

    lines = [LineString([(w["x1"], w["z1"]), (w["x2"], w["z2"])]) for w in room_data["wallSegments"]]
    faces = [face for face in polygonize(unary_union(lines)) if face.area > .25]
    if not faces:
        raise ValueError("墙线未形成闭合房间，请连接墙体端点")
    spaces = room_data.get("spaces", [])
    old = [Polygon(s["polygon"]) for s in spaces]
    pairs = sorted(((face.intersection(poly).area, i, j) for i, face in enumerate(faces) for j, poly in enumerate(old)), reverse=True)
    match, used_i, used_j = {}, set(), set()
    for area, i, j in pairs:
        if area > .1 and i not in used_i and j not in used_j:
            match[i] = spaces[j]; used_i.add(i); used_j.add(j)
    if spaces and len(used_j) != len(spaces):
        raise ValueError("墙体修改会合并或删除已有房间，请保留各房间的闭合轮廓")
    result = []
    for i, face in enumerate(faces):
        old_space = match.get(i, {"id": f"room-{i}", "name": "房间"})
        result.append({**old_space, "polygon": [list(p) for p in face.exterior.coords[:-1]]})
    return {**room_data, "spaces": result}


def _distance_to_segment(point, start, end):
    vector = end - start
    length2 = float(vector @ vector)
    if not length2:
        return float(np.linalg.norm(point - start))
    t = np.clip(float((point - start) @ vector) / length2, 0, 1)
    return float(np.linalg.norm(point - (start + vector * t)))
