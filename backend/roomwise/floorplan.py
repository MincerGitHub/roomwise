from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import numpy as np
import re

MODEL_PATH = Path(__file__).resolve().parents[2] / "artifacts/models/cubicasa_model.pkl"
ROOM_NAMES = {3: "厨房", 4: "客餐厅", 5: "卧室", 6: "卫生间", 7: "走廊", 9: "储藏室", 10: "车库", 11: "房间"}


@lru_cache(maxsize=1)
def load_ocr():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR()


def read_dimensions(image: np.ndarray) -> dict:
    """Read overall dimensions in millimetres from the drawing margins."""
    height, width = image.shape[:2]
    try:
        results, _ = load_ocr()(image.astype(np.uint8))
    except (ImportError, RuntimeError, ValueError):
        return {}
    candidates = {"width": [], "depth": []}
    for box, text, confidence in results or []:
        text = text.strip()
        if not re.fullmatch(r"\d{3,5}", text) or float(confidence) < .65:
            continue
        value = int(text) / 1000
        if not 1 <= value <= 100:
            continue
        points = np.asarray(box)
        x, y = points.mean(axis=0)
        bw, bh = np.ptp(points[:, 0]), np.ptp(points[:, 1])
        if bw > bh and (y < height * .15 or y > height * .85):
            candidates["width"].append(value)
        elif bh > bw and (x < width * .15 or x > width * .85):
            candidates["depth"].append(value)
    return {key: max(values) for key, values in candidates.items() if values}


def estimate_wall_thickness(image: np.ndarray, contours: list[np.ndarray], minimum: np.ndarray,
                            factors: np.ndarray) -> float | None:
    import cv2

    gray = cv2.cvtColor(image.astype(np.uint8), cv2.COLOR_RGB2GRAY)
    height, width = gray.shape
    resize_scale = 512 / max(height, width)
    resized_width = round(width * resize_scale)
    resized_height = round(height * resize_scale)
    ratio = np.array([width / resized_width, height / resized_height])
    estimates = []
    for contour in contours:
        points = (contour - minimum) * factors
        for start, end in zip(points, np.roll(points, -1, axis=0)):
            if np.linalg.norm(end - start) < .75:
                continue
            pixel_start = (start / factors + minimum) * ratio
            pixel_end = (end / factors + minimum) * ratio
            vector = pixel_end - pixel_start
            length = float(np.linalg.norm(vector))
            normal = np.array([-vector[1], vector[0]]) / length
            widths = []
            for fraction in (.2, .35, .5, .65, .8):
                center = pixel_start + vector * fraction
                values = []
                for distance in np.arange(-40, 40.5, .5):
                    x, y = np.rint(center + normal * distance).astype(int)
                    if 0 <= x < width and 0 <= y < height:
                        values.append(gray[y, x] < 150)
                runs, run = [], 0
                for dark in values + [False]:
                    if dark:
                        run += 1
                    elif run >= 6:
                        runs.append(run)
                        run = 0
                    else:
                        run = 0
                if runs:
                    widths.append(max(runs) * .5 * float(np.linalg.norm(normal * factors / ratio)))
            if len(widths) >= 3:
                estimate = float(np.median(widths))
                if .04 <= estimate <= .4:
                    estimates.append(estimate)
    return round(float(np.median(estimates)), 2) if len(estimates) >= 8 else None


@lru_cache(maxsize=1)
def load_model():
    import torch
    from .cubicasa.model import hg_furukawa_original

    if not MODEL_PATH.exists():
        raise RuntimeError("未找到 CubiCasa5K 模型权重")
    model = hg_furukawa_original(44)
    checkpoint = torch.load(MODEL_PATH, map_location="cpu", weights_only=True)
    model.load_state_dict(checkpoint["model_state"])
    model.eval()
    return model


def cubicasa_floorplan(path: Path) -> dict:
    import cv2
    import torch
    import torch.nn.functional as F
    from PIL import Image, ImageOps
    from .cubicasa.postprocessing import get_polygons, split_prediction

    with Image.open(path) as image:
        image = ImageOps.exif_transpose(image).convert("RGB")
        pixels = np.asarray(image, dtype=np.float32)
    height, width = pixels.shape[:2]
    scale = 512 / max(height, width)
    h, w = max(1, round(height * scale)), max(1, round(width * scale))
    canvas = np.zeros((512, 512, 3), dtype=np.float32)
    canvas[:h, :w] = cv2.resize(pixels, (w, h))
    tensor = torch.from_numpy((canvas / 127.5 - 1).transpose(2, 0, 1)).unsqueeze(0)
    with torch.inference_mode():
        prediction = F.interpolate(load_model()(tensor), size=(512, 512), mode="bilinear", align_corners=False)
    heatmaps, rooms, icons = split_prediction(prediction, (512, 512), [21, 12, 11])
    polygons, types, room_polygons, room_types = get_polygons((heatmaps, rooms, icons), .4, [1, 2])

    opening_boxes = []
    for polygon, kind in zip(polygons, types):
        points = np.asarray(polygon, dtype=float)
        low, high = points.min(axis=0), points.max(axis=0)
        if kind.get("type") == "icon" and kind.get("class") in (1, 2):
            opening_boxes.append((low, high, kind["class"]))
    room_contours = [np.asarray(room.exterior.coords[:-1], dtype=float) for room in room_polygons
                     if hasattr(room, "exterior") and room.area > 200]
    if not room_contours:
        raise ValueError("未识别到闭合房间，请使用清晰、完整的户型图")

    minimum = np.min([contour.min(axis=0) for contour in room_contours], axis=0)
    maximum = np.max([contour.max(axis=0) for contour in room_contours], axis=0)
    extent = maximum - minimum
    factor = 10 / max(extent)
    dimensions = read_dimensions(pixels)
    factors = np.array([dimensions.get("width", extent[0] * factor) / extent[0],
                        dimensions.get("depth", extent[1] * factor) / extent[1]])
    height_m = 2.7
    # Align nearby horizontal and vertical boundaries before making room polygons.
    scaled_contours = [(contour - minimum) * factors for contour in room_contours]
    estimated_thickness = estimate_wall_thickness(pixels, room_contours, minimum, factors) if dimensions else None
    thickness = estimated_thickness or .12
    for axis in range(2):
        values = sorted({round(float(point[axis]), 2) for contour in scaled_contours for point in contour})
        clusters = []
        for value in values:
            if clusters and value - clusters[-1][-1] <= .15:
                clusters[-1].append(value)
            else:
                clusters.append([value])
        mapping = {value: round(float(np.mean(cluster)), 2) for cluster in clusters for value in cluster}
        for contour in scaled_contours:
            for point in contour:
                point[axis] = mapping[round(float(point[axis]), 2)]
    from shapely.geometry import LineString, Polygon
    from shapely.ops import unary_union
    valid_contours = []
    source_types = [room_type for polygon, room_type in zip(room_polygons, room_types)
                    if hasattr(polygon, "exterior") and polygon.area > 200]
    valid_types = []
    for contour, room_type in zip(scaled_contours, source_types):
        polygon = Polygon(contour)
        if polygon.is_valid and polygon.area > .25:
            valid_contours.append(np.asarray(polygon.exterior.coords[:-1]))
            valid_types.append(room_type)
    if not valid_contours:
        raise ValueError("房间轮廓无效，请重新上传户型图")
    boundary = unary_union([LineString(np.vstack([contour, contour[0]])) for contour in valid_contours])
    walls = []
    segments = list(boundary.geoms) if hasattr(boundary, "geoms") else [boundary]
    for segment in segments:
        for a, b in zip(np.asarray(segment.coords[:-1]), np.asarray(segment.coords[1:])):
            if np.linalg.norm(b - a) < .01:
                continue
            index = len(walls)
            walls.append({"id": f"wall-{index}", "x1": float(a[0]), "z1": float(a[1]),
                          "x2": float(b[0]), "z2": float(b[1]), "thickness": thickness, "height": height_m})
    if not walls:
        raise ValueError("未能从房间轮廓生成闭合墙体")

    openings = []
    for index, (low, high, category) in enumerate(opening_boxes):
        low, high = (low - minimum) * factors, (high - minimum) * factors
        center = (low + high) / 2
        horizontal = high[0] - low[0] >= high[1] - low[1]
        length = float(max(high - low))
        candidates = []
        for wall in walls:
            start = np.array([wall["x1"], wall["z1"]])
            vector = np.array([wall["x2"] - wall["x1"], wall["z2"] - wall["z1"]])
            wall_length = float(np.linalg.norm(vector))
            if (abs(vector[0]) >= abs(vector[1])) != horizontal:
                continue
            projection = float(np.dot(center - start, vector) / wall_length)
            closest = start + vector * np.clip(projection / wall_length, 0, 1)
            distance = float(np.linalg.norm(center - closest))
            if distance <= max(.45, wall["thickness"] * 3):
                candidates.append((distance, wall, wall_length, projection))
        if not candidates:
            continue
        _, wall, wall_length, projection = min(candidates, key=lambda candidate: candidate[0])
        opening_width = min(length, wall_length)
        openings.append({"id": f"opening-{index}", "kind": "window" if category == 1 else "door",
                         "wallId": wall["id"], "offset": max(0, min(wall_length - opening_width, projection - opening_width / 2)),
                         "width": opening_width, "sillHeight": .9 if category == 1 else 0,
                         "height": 1.2 if category == 1 else 2.1})

    spaces = []
    for points, room_type in zip(valid_contours, valid_types):
        spaces.append({"id": f"room-{len(spaces)}", "name": ROOM_NAMES.get(room_type["class"], "房间"),
                       "polygon": points.tolist()})
    return {"width": float(extent[0] * factors[0]), "depth": float(extent[1] * factors[1]), "height": height_m,
            "polygon": None, "door": None, "windows": [], "wallSegments": walls,
            "openings": openings, "spaces": spaces,
            "measurements": {"width": dimensions.get("width"), "depth": dimensions.get("depth"), "height": None, "wallThickness": estimated_thickness}}


def reconcile_spaces(room_data: dict) -> dict:
    """Rebuild room polygons from the edited wall graph, retaining matched room IDs."""
    from shapely.geometry import LineString, Polygon
    from shapely.ops import polygonize, unary_union

    walls = room_data["wallSegments"]
    lines = [LineString([(w["x1"], w["z1"]), (w["x2"], w["z2"])]) for w in walls]
    graph = unary_union(lines)
    faces = [face for face in polygonize(graph) if face.area > .25]
    if not faces or graph.difference(unary_union([f.boundary for f in faces]).buffer(.001)).length > .01:
        raise ValueError("墙线未形成闭合房间，请连接墙体端点")

    old_spaces = room_data["spaces"]
    old_polygons = [Polygon(space["polygon"]) for space in old_spaces]
    assignments = sorted(((face.intersection(old).area, i, j)
                          for i, face in enumerate(faces) for j, old in enumerate(old_polygons)), reverse=True)
    matched, used = {}, set()
    for area, i, j in assignments:
        if area > .1 and i not in matched and j not in used:
            matched[i] = old_spaces[j]
            used.add(j)
    if len(used) != len(old_spaces):
        raise ValueError("墙体修改会合并或删除已有房间，请保留各房间的闭合轮廓")
    spaces = []
    for i, face in enumerate(faces):
        old = matched.get(i)
        if old is None:
            import uuid
            old = {"id": f"room-{uuid.uuid4().hex[:12]}", "name": "房间"}
        spaces.append({**old, "polygon": [list(point) for point in face.exterior.coords[:-1]]})

    # Split walls at intersections so each room owns complete boundary segments.
    pieces = list(graph.geoms) if hasattr(graph, "geoms") else [graph]
    split_walls, wall_parts = [], {}
    for line in pieces:
        for a, b in zip(list(line.coords)[:-1], list(line.coords)[1:]):
            part = LineString([a, b])
            source = next((w for w, original in zip(walls, lines) if part.difference(original.buffer(.001)).length < .001), None)
            if source is None:
                continue
            index = len(wall_parts.get(source["id"], []))
            start = np.array([source["x1"], source["z1"]])
            direction = np.array([source["x2"] - source["x1"], source["z2"] - source["z1"]])
            length = float(np.linalg.norm(direction))
            offsets = [float((np.array(point) - start) @ direction / length) for point in (a, b)]
            if offsets[0] > offsets[1]:
                a, b = b, a
                offsets.reverse()
            wall = {**source, "id": f"{source['id']}-part-{index}", "x1": a[0], "z1": a[1], "x2": b[0], "z2": b[1]}
            split_walls.append(wall)
            wall_parts.setdefault(source["id"], []).append((offsets[0], offsets[1], wall["id"]))
    openings = []
    for opening in room_data["openings"]:
        end = opening["offset"] + opening["width"]
        part = next(((start, wall_id) for start, stop, wall_id in wall_parts.get(opening["wallId"], [])
                     if opening["offset"] >= start - .001 and end <= stop + .001), None)
        if part is None:
            raise ValueError("门窗跨越墙体交点或墙体已删除，请调整门窗位置")
        openings.append({**opening, "wallId": part[1], "offset": max(0, opening["offset"] - part[0])})
    return {**room_data, "spaces": spaces, "wallSegments": split_walls, "openings": openings}


def make_house(room_data: dict) -> dict:
    from shapely.geometry import LineString, Polygon
    rooms = []
    for space in room_data["spaces"]:
        polygon = np.asarray(space["polygon"], dtype=float)
        minimum, maximum = polygon.min(axis=0), polygon.max(axis=0)
        local_polygon = polygon - minimum
        local_edges = []
        wall_map = {}
        boundary = Polygon(polygon).boundary
        for edge in room_data["wallSegments"]:
            line = LineString([(edge["x1"], edge["z1"]), (edge["x2"], edge["z2"])])
            if line.difference(boundary.buffer(.02)).length > .02:
                continue
            local_edge = {**edge, "x1": edge["x1"] - minimum[0], "x2": edge["x2"] - minimum[0],
                          "z1": edge["z1"] - minimum[1], "z2": edge["z2"] - minimum[1]}
            local_edges.append(local_edge)
            wall_map[edge["id"]] = local_edge
        local_openings = []
        for original in room_data["openings"]:
            edge = wall_map.get(original["wallId"])
            if edge is None:
                continue
            opening = dict(original)
            local_openings.append(opening)
        for opening in local_openings:
            edge = next(wall for wall in local_edges if wall["id"] == opening["wallId"])
            opening["offset"] = min(opening["offset"], np.hypot(edge["x2"] - edge["x1"], edge["z2"] - edge["z1"]) - opening["width"])
        door, windows = None, []
        for opening in local_openings:
            edge = next(wall for wall in local_edges if wall["id"] == opening["wallId"])
            dx, dz = edge["x2"] - edge["x1"], edge["z2"] - edge["z1"]
            length = np.hypot(dx, dz)
            x = edge["x1"] + dx * opening["offset"] / length
            z = edge["z1"] + dz * opening["offset"] / length
            if abs(dx) > abs(dz):
                if abs(z) < .08: wall = "south"
                elif abs(z - (maximum[1] - minimum[1])) < .08: wall = "north"
                else: continue
                offset = min(x, x + dx * opening["width"] / length)
            else:
                if abs(x) < .08: wall = "west"
                elif abs(x - (maximum[0] - minimum[0])) < .08: wall = "east"
                else: continue
                offset = min(z, z + dz * opening["width"] / length)
            if opening["kind"] == "door" and door is None:
                door = {"wall": wall, "offset": max(0, float(offset)), "width": opening["width"], "clearance": .9}
            elif opening["kind"] == "window":
                windows.append({"id": opening["id"], "wall": wall, "offset": max(0, float(offset)),
                                "width": opening["width"], "sillHeight": opening["sillHeight"], "height": opening["height"]})
        room = {"width": float(maximum[0] - minimum[0]), "depth": float(maximum[1] - minimum[1]),
                "height": room_data["height"], "polygon": local_polygon.tolist(), "door": door, "windows": windows,
                "wallSegments": local_edges, "openings": local_openings, "spaces": []}
        rooms.append({"id": space["id"], "name": space["name"], "originX": float(minimum[0]),
                      "originZ": float(minimum[1]), "room": room, "items": [], "preferences": []})
    return {"structure": room_data, "rooms": rooms}


def _distance_to_segment(point, start, end):
    vector = end - start
    length2 = float(vector @ vector)
    if not length2:
        return float(np.linalg.norm(point - start))
    t = np.clip(float((point - start) @ vector) / length2, 0, 1)
    return float(np.linalg.norm(point - (start + vector * t)))
