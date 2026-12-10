"""Check furniture against the physical global walls, including short returns."""
import math

from shapely.geometry import LineString

from .geometry import footprint
from .supports import elevation, top


def wall_solids(structure):
    """Wall prisms with actual thickness and vertically clipped door/window holes."""
    for wall in structure.get("wallSegments", []):
        dx, dz = wall["x2"]-wall["x1"], wall["z2"]-wall["z1"]
        length = math.hypot(dx, dz)
        if length < 1e-6:
            continue
        height = wall.get("height", structure["height"])
        holes = [hole for hole in structure.get("openings", []) if hole["wallId"] == wall["id"]]
        levels = sorted({0., height, *[max(0., min(height, y)) for hole in holes
                                     for y in (hole["sillHeight"], hole["sillHeight"]+hole["height"])]})
        for low, high in zip(levels, levels[1:]):
            middle = (low+high)/2
            gaps = sorted((max(0., h["offset"]), min(length, h["offset"]+h["width"])) for h in holes
                          if h["sillHeight"] < middle < h["sillHeight"]+h["height"])
            cursor = 0.
            intervals = []
            for start, end in gaps:
                if start > cursor:
                    intervals.append((cursor, start))
                cursor = max(cursor, end)
            if cursor < length:
                intervals.append((cursor, length))
            for start, end in intervals:
                if end-start < 1e-6:
                    continue
                line = LineString([(wall["x1"]+dx*t/length, wall["z1"]+dz*t/length) for t in (start, end)])
                yield wall["id"], low, high, line.buffer(wall["thickness"]/2, cap_style=2)


def structural_wall_issues(scene):
    solids = list(wall_solids(scene["house"]["structure"]))
    issues = []
    for room in scene["house"]["rooms"]:
        for item in room["items"]:
            shape = footprint({**item, "x": item["x"]+room["originX"], "z": item["z"]+room["originZ"]})
            hits = {wall_id for wall_id, low, high, solid in solids
                    if min(top(item), high)-max(elevation(item), low) > 1e-6
                    and shape.intersection(solid).area > 1e-6}
            if hits:
                issues.append({"type": "structural_wall_collision", "severity": "error", "roomId": room["id"],
                               "itemIds": [item["id"]], "wallIds": sorted(hits),
                               "message": f"{item['label']}与全屋实际墙体重叠，请留出墙厚和转角间隙。"})
    return issues
