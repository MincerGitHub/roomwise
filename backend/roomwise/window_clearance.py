"""Keep storage furniture clear of window openings at their actual height."""
from functools import lru_cache
import math

from shapely.geometry import LineString, Polygon, box

from .supports import elevation, top
from .wall_appliance_constraints import window_heights

WINDOW_FRONT_CLEARANCE = .60
STORAGE_CATEGORIES = {"wardrobe", "cabinet", "bookshelf", "shelf", "children_cabinet", "tv_stand", "nightstand"}
EPS = 1e-6


@lru_cache(maxsize=256)
def _zones(width, depth, height, polygon, windows, walls, openings):
    shell = Polygon(polygon) if polygon else box(0, 0, width, depth)
    wall_by_id = {w[0]: w for w in walls}
    result, seen = [], set()

    def add(identifier, start, end, bottom, upper, thickness=0.):
        # Imported windows use wall centerlines outside the usable room. Extend
        # across half the wall before reserving the indoor window-front strip.
        margin = thickness / 2 + .03 if thickness else 0.
        zone = LineString([start, end]).buffer(WINDOW_FRONT_CLEARANCE + margin, cap_style=2).intersection(shell)
        if not zone.is_empty:
            result.append((identifier, zone, bottom, upper))
            seen.add(identifier)

    for identifier, kind, wall_id, offset, span, sill, opening_height in openings:
        if kind != "window" or wall_id not in wall_by_id:
            continue
        _, x1, z1, x2, z2, thickness = wall_by_id[wall_id]
        length = math.hypot(x2-x1, z2-z1)
        if length <= EPS:
            continue
        ux, uz = (x2-x1)/length, (z2-z1)/length
        add(identifier, (x1+ux*offset, z1+uz*offset), (x1+ux*(offset+span), z1+uz*(offset+span)),
            sill, sill+opening_height, thickness)
    for identifier, wall, offset, span, sill, window_height in windows:
        if identifier in seen:
            continue
        start, end = {
            "south": ((offset, 0), (offset+span, 0)),
            "north": ((offset, depth), (offset+span, depth)),
            "west": ((0, offset), (0, offset+span)),
            "east": ((width, offset), (width, offset+span)),
        }[wall]
        bottom, upper = window_heights({"sillHeight": sill, "height": window_height}, {"height": height})
        add(identifier, start, end, bottom, upper)
    return tuple(result)


def storage_window_conflicts(item, room):
    if item.get("category") not in STORAGE_CATEGORIES:
        return []
    from .geometry import footprint
    zones = _zones(room["width"], room["depth"], room["height"],
                   tuple(map(tuple, room.get("polygon") or [])),
                   tuple((w["id"], w["wall"], w["offset"], w["width"], w["sillHeight"], w.get("height")) for w in room.get("windows", [])),
                   tuple((w["id"], w["x1"], w["z1"], w["x2"], w["z2"], w["thickness"]) for w in room.get("wallSegments", [])),
                   tuple((o["id"], o["kind"], o["wallId"], o["offset"], o["width"], o["sillHeight"], o["height"]) for o in room.get("openings", [])))
    shape = None
    conflicts = []
    for identifier, zone, bottom, upper in zones:
        overlap_height = min(top(item), upper)-max(elevation(item), bottom)
        if overlap_height <= EPS:
            continue
        if shape is None:
            shape = footprint(item)
        if shape.intersection(zone).area > EPS:
            conflicts.append({"windowId": identifier, "windowBottomMeters": bottom, "windowTopMeters": upper,
                              "heightOverlapMeters": overlap_height, "frontClearanceMeters": WINDOW_FRONT_CLEARANCE})
    return conflicts


def storage_window_issues(item, room):
    return [{"type": "window_blocked", "severity": "error", "itemIds": [item["id"]], "windowId": conflict["windowId"],
             "message": f"{item['label']}高出窗台并遮挡窗户，请将柜体移出窗前区域。", "metrics": conflict}
            for conflict in storage_window_conflicts(item, room)]
