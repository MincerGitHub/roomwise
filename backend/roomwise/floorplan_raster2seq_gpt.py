from __future__ import annotations

import base64
import json
import math
import time
from functools import lru_cache
from io import BytesIO
from pathlib import Path

import httpx
import numpy as np
from PIL import Image, ImageDraw, ImageOps
from shapely.geometry import LineString, Point, Polygon, box

from .furniture_vision import VisionError, response_text, vision_config
from .floorplan_dimensions import dimension_evidence, estimate_calibration
from .raster2graph import predict_rooms


GEOMETRY_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["rooms", "walls", "openings"],
    "properties": {
        "rooms": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["label", "polygon"],
            "properties": {
                "label": {"type": "string"},
                "polygon": {"type": "array", "minItems": 3,
                            "items": {"type": "array", "minItems": 2, "maxItems": 2,
                                      "items": {"type": "number"}}},
            },
        }},
        "walls": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["start", "end"],
            "properties": {
                "start": {"type": "array", "minItems": 2, "maxItems": 2,
                          "items": {"type": "number"}},
                "end": {"type": "array", "minItems": 2, "maxItems": 2,
                        "items": {"type": "number"}},
            },
        }},
        "openings": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["kind", "start", "end", "is_entry"],
            "properties": {
                "kind": {"type": "string", "enum": ["door", "window"]},
                "start": {"type": "array", "minItems": 2, "maxItems": 2,
                          "items": {"type": "number"}},
                "end": {"type": "array", "minItems": 2, "maxItems": 2,
                        "items": {"type": "number"}},
                "is_entry": {"type": "boolean"},
            },
        }},
    },
}

PROMPT = """You are a specialized architectural geometry refiner. Raster2Graph-512 supplied room-contour candidates, but its output is only a draft. The original floor-plan raster is the primary source of truth.

Coordinate system: use the supplied cropped image pixel frame, origin (0,0) at the crop upper-left, x rightward, y downward. Return only the required JSON.

Tasks:
1. Keep one polygon for every distinct enclosed usable space, including living areas, bedrooms, kitchens, bathrooms, halls, balconies, closets and utility rooms. Remove duplicated, nested and furniture-shaped candidates. Adjacent rooms must share the same boundary coordinates.
2. Trace structural wall center-lines from visible raster strokes. Use straight horizontal or vertical segments. Draw each wall run continuously through its door and window gaps; split at corners and junctions. Openings separately mark the spans to cut from the wall model. Do not draw walls through blank margins, dimensions, text, furniture or plumbing.
3. Identify every actual door and window as the segment spanning its wall gap. A door-swing arc is a symbol and is not the opening span. Parallel window rails describe one window. Every opening must lie on a visible wall gap and use endpoints on that wall line. Scan every wall run for missed openings and remove duplicate detections.
4. For each door, set is_entry=true only when the raster shows it connects the dwelling to the exterior across the outer perimeter. Inspect all exterior wall runs for the main entrance. Mark room-to-room doors and windows as is_entry=false. If no exterior entrance is visible, set is_entry=false for every opening.
5. Preserve short real openings when the raster supports them. Do not apply a fixed minimum pixel length. Do not infer an opening only from a room polygon boundary.
6. Use readable room labels only as hints; geometry has priority. Return coordinates in the crop-local pixel frame and return JSON only.

The proposal JSON and proposal overlay are hypotheses. When they conflict with the raster, the raster wins.
"""


def _drawing_bounds(image: np.ndarray) -> tuple[int, int, int, int]:
    gray = image.mean(axis=2)
    height, width = gray.shape
    ys, xs = np.where(gray < 70)
    if not len(xs) or xs.max() - xs.min() + 1 < width * .12 or ys.max() - ys.min() + 1 < height * .12:
        return 0, 0, width, height
    margin = max(6, int(min(height, width) * .01))
    return max(0, int(xs.min()) - margin), max(0, int(ys.min()) - margin), min(width, int(xs.max() + 1) + margin), min(height, int(ys.max() + 1) + margin)


def _png_bytes(image: Image.Image) -> bytes:
    out = BytesIO()
    image.convert("RGB").save(out, format="PNG")
    return out.getvalue()


def _proposal_overlay(image: Image.Image, proposal: dict) -> Image.Image:
    overlay = image.convert("RGBA")
    draw = ImageDraw.Draw(overlay, "RGBA")
    for index, room in enumerate(proposal.get("rooms", [])):
        points = [tuple(map(float, point[:2])) for point in room.get("polygon", [])]
        if len(points) >= 3:
            draw.polygon(points, fill=(24, 180, 130, 75), outline=(24, 130, 100, 230))
            center = (sum(point[0] for point in points) / len(points), sum(point[1] for point in points) / len(points))
            draw.text(center, f"R{index}", fill=(0, 70, 55, 255), stroke_width=1, stroke_fill=(255, 255, 255, 230))
    for wall in proposal.get("walls", []):
        if wall.get("start") and wall.get("end"):
            draw.line([tuple(wall["start"][:2]), tuple(wall["end"][:2])], fill=(210, 40, 60, 230), width=max(2, image.width // 500))
    for opening in proposal.get("openings", []):
        if opening.get("start") and opening.get("end"):
            color = (248, 151, 40, 255) if opening.get("kind") == "door" else (35, 137, 255, 255)
            draw.line([tuple(opening["start"][:2]), tuple(opening["end"][:2])], fill=color, width=max(3, image.width // 300))
    return overlay


def _adjacency_hint(proposal: dict) -> dict:
    rooms = [Polygon(item.get("polygon", [])) for item in proposal.get("rooms", [])]
    pairs = []
    for first in range(len(rooms)):
        for second in range(first + 1, len(rooms)):
            if rooms[first].is_empty or rooms[second].is_empty:
                continue
            shared = rooms[first].boundary.intersection(rooms[second].boundary).length
            if shared >= 8:
                pairs.append([first, second, round(float(shared), 1)])
    return {"method": "proposal boundary hint only", "pairs": pairs}


def _call_gpt(image: Image.Image, proposal: dict, bounds: tuple[int, int, int, int], config: dict) -> dict:
    encoded = base64.b64encode(_png_bytes(image)).decode("ascii")
    overlay = base64.b64encode(_png_bytes(_proposal_overlay(image, proposal))).decode("ascii")
    width, height = image.size
    instructions = PROMPT + f"\nCrop bounds in the original image: {list(bounds)}. Crop size: {width} x {height}."
    content = [
        {"type": "input_text", "text": "Refine this Raster2Graph-512 proposal against the original floor-plan raster. Return only schema-conforming JSON."},
        {"type": "input_image", "image_url": "data:image/png;base64," + encoded, "detail": "high"},
        {"type": "input_text", "text": "Proposal overlay: colored candidate geometry over the original crop. Candidate labels R0..Rn match proposal room order."},
        {"type": "input_image", "image_url": "data:image/png;base64," + overlay, "detail": "high"},
        {"type": "input_text", "text": "PROPOSAL-ONLY ADJACENCY HINT: " + json.dumps(_adjacency_hint(proposal), ensure_ascii=False) + "\nPROPOSAL JSON: " + json.dumps(proposal, ensure_ascii=False)},
    ]
    payload = {
        "model": config["model"],
        "instructions": instructions,
        "input": [{"role": "user", "content": content}],
        "reasoning": {"effort": config["reasoningEffort"]},
        "text": {"format": {"type": "json_schema", "name": "floorplan_geometry", "strict": True, "schema": GEOMETRY_SCHEMA}},
        "store": False,
        "max_output_tokens": 16000,
    }
    try:
        with httpx.Client(timeout=httpx.Timeout(600, connect=30), follow_redirects=False, trust_env=False) as client:
            response = client.post(config["baseUrl"] + "/responses", headers={"Authorization": "Bearer " + config["apiKey"]}, json=payload)
        if response.status_code == 429:
            raise VisionError("rate_limited", "识别服务限流，请稍后重试")
        if response.status_code >= 400 or response.is_redirect:
            raise VisionError("provider_error", "识别请求失败，请检查视觉服务配置")
        return json.loads(response_text(response.json()))
    except httpx.TimeoutException:
        raise VisionError("timeout", "户型图识别超时") from None
    except httpx.HTTPError:
        raise VisionError("network", "无法连接视觉服务") from None
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        raise VisionError("invalid_result", "视觉模型返回的户型图结果无效") from None


def _map_point(point, x0: float, y0: float) -> list[float]:
    return [float(point[0]) + x0, float(point[1]) + y0]


def _valid_polygon(points) -> Polygon | None:
    if len(points) < 3:
        return None
    poly = Polygon(points)
    if not poly.is_valid:
        poly = poly.buffer(0)
    if poly.geom_type == "MultiPolygon":
        poly = max(poly.geoms, key=lambda part: part.area)
    if poly.is_empty or poly.geom_type != "Polygon" or poly.area <= 0:
        return None
    return poly


def _normalize(raw: dict, image: np.ndarray, crop_origin: tuple[int, int], processing: dict, evidence: list[dict], calibration: dict) -> dict:
    x0, y0 = crop_origin
    height, width = image.shape[:2]
    from .floorplan import _room_hint
    rooms = []
    for item in raw.get("rooms", []):
        points = [_map_point(point, x0, y0) for point in item.get("polygon", [])]
        poly = _valid_polygon(points)
        if poly is None:
            continue
        rooms.append({"id": f"room-{len(rooms)}", "name": _room_hint(item.get("label", "")),
                      "polygon": [list(point) for point in poly.exterior.coords[:-1]]})
    pixel_walls = []
    for item in raw.get("walls", []):
        start, end = item.get("start"), item.get("end")
        if not start or not end:
            continue
        a, b = _map_point(start, x0, y0), _map_point(end, x0, y0)
        if math.dist(a, b) >= 1:
            pixel_walls.append({"id": f"wall-{len(pixel_walls)}", "start": a, "end": b})
    points = [point for room in rooms for point in room["polygon"]]
    points.extend(wall[key] for wall in pixel_walls for key in ("start", "end"))
    if not points:
        raise ValueError("GPT 未返回有效房间或墙体")
    min_x, min_y = np.min(points, axis=0)
    max_x, max_y = np.max(points, axis=0)
    raw_extent = np.array([max_x - min_x, max_y - min_y], dtype=float)
    pixels_per_meter = [calibration.get("x", {}).get("metersPerPixel"), calibration.get("y", {}).get("metersPerPixel")]
    pixels_per_meter = np.array([pixels_per_meter[0] or pixels_per_meter[1] or .01,
                                 pixels_per_meter[1] or pixels_per_meter[0] or .01], dtype=float)
    measured = np.array([
        max((sample["value"] for sample in calibration.get(axis, {}).get("evidence", [])
             if raw_extent[index] > 0 and abs(sample["value"] / raw_extent[index] - 1) < .12), default=np.nan)
        for index, axis in enumerate(("x", "y"))
    ])
    correction = np.where(np.isfinite(measured) & (raw_extent > 0), measured / raw_extent, 1.)
    scale = pixels_per_meter * correction
    def convert(point):
        return np.round((np.asarray(point, dtype=float) - [min_x, min_y]) * scale, 4).tolist()
    for room in rooms:
        room["polygon"] = [convert(point) for point in room["polygon"]]
    walls = []
    for wall in pixel_walls:
        a, b = convert(wall["start"]), convert(wall["end"])
        walls.append({"id": wall["id"], "x1": a[0], "z1": a[1], "x2": b[0], "z2": b[1], "thickness": .12, "height": 2.7})
    openings = []
    for item in raw.get("openings", []):
        start, end = item.get("start"), item.get("end")
        if not start or not end:
            continue
        a, b = _map_point(start, x0, y0), _map_point(end, x0, y0)
        if math.dist(a, b) < .5 or not walls:
            continue
        midpoint = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]
        candidates = [(LineString([wall["start"], wall["end"]]).distance(Point(midpoint)), wall)
                      for wall in pixel_walls]
        if not candidates:
            continue
        _, wall = min(candidates, key=lambda row: row[0])
        vector = np.asarray(wall["end"]) - np.asarray(wall["start"])
        length_sq = float(np.dot(vector, vector))
        if not length_sq:
            continue
        t0 = float(np.dot(np.asarray(a) - wall["start"], vector) / length_sq)
        t1 = float(np.dot(np.asarray(b) - wall["start"], vector) / length_sq)
        lo, hi = sorted((max(0., min(1., t0)), max(0., min(1., t1))))
        wall_length = float(np.linalg.norm(vector * scale))
        projected_width = (hi - lo) * wall_length
        if projected_width <= 0:
            continue
        target_wall = walls[int(wall["id"].split("-")[-1])]
        opening_id = f"opening-{len(openings)}"
        openings.append({"id": opening_id, "kind": item["kind"], "wallId": target_wall["id"],
                         "offset": round(lo * wall_length, 4), "width": round(projected_width, 4),
                         "sillHeight": .9 if item["kind"] == "window" else 0,
                         "height": 1.2 if item["kind"] == "window" else 2.1})
        if item["kind"] == "door" and item.get("is_entry") and not processing.get("entryOpeningId"):
            processing["entryOpeningId"] = opening_id
    measured_width = float(measured[0]) if np.isfinite(measured[0]) else None
    measured_depth = float(measured[1]) if np.isfinite(measured[1]) else None
    extent = raw_extent * scale
    processing["scaleStatus"] = "measured" if measured_width or measured_depth else "estimated"
    processing["dimensionEvidenceCount"] = len(evidence)
    room_data = {
        "width": round(measured_width or float(extent[0]), 4),
        "depth": round(measured_depth or float(extent[1]), 4),
        "height": 2.7, "polygon": None, "door": None, "windows": [], "spaces": rooms,
        "wallSegments": walls, "openings": openings,
        "measurements": {"width": measured_width, "depth": measured_depth, "height": None,
                        "wallThickness": .12, "dimensionEvidence": evidence},
        "referenceImageBounds": {"x": float(-min_x * scale[0]), "y": float(-min_y * scale[1]),
                                  "width": float(width * scale[0]), "height": float(height * scale[1])},
        "source": "raster2seq-raster2graph512+gpt", "processing": processing,
    }
    from .floorplan import build_room_topology
    return build_room_topology(room_data)


@lru_cache(maxsize=1)
def _ocr_engine():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR()


def _dimension_data(image: np.ndarray):
    try:
        ocr = _ocr_engine()(image.astype(np.uint8))[0] or []
        evidence = dimension_evidence(image, ocr)
        return evidence, estimate_calibration(evidence)
    except (ImportError, OSError, RuntimeError, ValueError):
        return [], {}


def _crop_proposals(proposals: list[dict], bounds: tuple[int, int, int, int]) -> list[dict]:
    x0, y0, x1, y1 = bounds
    crop_box = box(x0, y0, x1, y1)
    rooms = []
    for item in proposals:
        poly = _valid_polygon(item.get("polygon", []))
        if poly is None:
            continue
        clipped = poly.intersection(crop_box)
        if not clipped.is_valid:
            clipped = clipped.buffer(0)
        if clipped.geom_type == "MultiPolygon":
            clipped = max(clipped.geoms, key=lambda part: part.area)
        if clipped.is_empty or clipped.geom_type != "Polygon" or clipped.area <= 0:
            continue
        rooms.append({"label": item.get("label", ""),
                      "polygon": [[float(x - x0), float(y - y0)] for x, y in clipped.exterior.coords[:-1]]})
    return rooms


def floorplan_raster2seq_gpt(path: Path) -> dict:
    config = vision_config()
    if not config["enabled"]:
        raise VisionError("disabled", "视觉服务未启用或配置不完整")
    try:
        with Image.open(path) as source:
            full = ImageOps.exif_transpose(source).convert("RGB")
            image = np.asarray(full)
        evidence, calibration = _dimension_data(image)
        bounds = _drawing_bounds(image)
        x0, y0, x1, y1 = bounds
        crop = full.crop((x0, y0, x1, y1))
        raster_proposals = predict_rooms(image)
        proposals = _crop_proposals(raster_proposals, bounds)
        proposal = {"rooms": [{"candidate_id": f"R{index}", "label": item.get("label", ""), "polygon": item["polygon"]}
                               for index, item in enumerate(proposals)],
                    "walls": [], "openings": [], "image_size": [crop.width, crop.height]}
        started = time.monotonic()
        result = _call_gpt(crop, proposal, bounds, config)
        processing = {"model": "raster2seq-raster2graph512", "refinementModel": config["model"],
                      "refinementProvider": "openai", "cropBounds": list(bounds),
                      "cropSize": [crop.width, crop.height], "proposalRoomCount": len(proposals),
                      "openingModel": config["model"], "geometryRefinement": "gpt_raster_authoritative",
                      "elapsedSeconds": round(time.monotonic() - started, 3)}
        return _normalize(result, image, (x0, y0), processing, evidence, calibration)
    except VisionError:
        raise
    except OSError as exc:
        raise ValueError("无法读取户型图") from exc
