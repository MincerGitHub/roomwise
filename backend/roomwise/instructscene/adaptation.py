"""Bridge native model objects, fixed context and rigid support attachments.

Unsupported network classes retain their real categories in CP-SAT. No proxy
category renaming or furniture resizing is used to expand the task interface.
"""
from copy import deepcopy
import json
import math
from pathlib import Path

from ..supports import WALL_APPLIANCES, support_errors

DATA = Path(__file__).resolve().parent
STATS = json.loads((DATA / "bedroom_stats.json").read_text(encoding="utf-8"))
PROXIES = json.loads((DATA / "appearance_proxies.json").read_text(encoding="utf-8"))["proxies"]
MAX_ITEMS = 24
MAX_MODEL_ITEMS = 12


def partition(scene):
    """Report which exact IDs can be encoded by the unchanged checkpoint."""
    model, attached, fixed, solver = [], [], [], []
    fixed_ids = {i["supportId"] for i in scene["items"] if i.get("supportId") and i.get("locked")}
    fixed_ids.update(i["id"] for i in scene["items"] if i["category"] in WALL_APPLIANCES)
    fixed_ids.update(p["targetId"] for p in scene.get("preferences", []) if p.get("required")
                     and p["kind"] in {"relative_position", "face_item"})
    fixed_ids.update(i["supportId"] for i in scene["items"] if i.get("supportId") and i["id"] in fixed_ids)
    for item in scene["items"]:
        key = item["id"]
        if item.get("supportId"):
            attached.append(key)
            continue
        if key in fixed_ids or item.get("locked"):
            fixed.append(key)
        native = item["category"] in PROXIES and item["category"] not in {"ceiling_lamp", "pendant_lamp"}
        native &= abs(item.get("y", 0)) < 1e-6 and item["category"] not in WALL_APPLIANCES
        sizes = [item["width"]/2, item["height"]/2, item["depth"]/2]
        native &= all(STATS["bounds_sizes"][j]-1e-5 <= v <= STATS["bounds_sizes"][j+3]+1e-5
                      for j, v in enumerate(sizes))
        native &= STATS["bounds_translations"][1] <= item["height"]/2 <= STATS["bounds_translations"][4]
        if item.get("locked") or key in fixed_ids:
            # Fixed coordinates are conditioned exactly, so they must fit the
            # trained bounds. Unlocked x/z are noise, not known conditions.
            coords = [item["x"]-scene["room"]["width"]/2, item["z"]-scene["room"]["depth"]/2]
            native &= all(STATS["bounds_translations"][j]-1e-5 <= v <= STATS["bounds_translations"][j+3]+1e-5
                          for j, v in zip((0, 2), coords))
        if native and len(model) < MAX_MODEL_ITEMS:
            model.append(key)
        else:
            solver.append(key)
    return {"modelItemIds": model, "solverOnlyItemIds": solver, "attachedItemIds": attached,
            "fixedItemIds": sorted(set(fixed)), "fixedIds": sorted(fixed_ids)}


def complete_scene(task, roots):
    """Reconstruct all original IDs, carrying children in parent coordinates."""
    original = task["scene"]
    result = deepcopy(original)
    before = {i["id"]: i for i in original["items"]}
    chosen = {i["id"]: i for i in roots}
    for item in result["items"]:
        if item.get("supportId"):
            parent = before[item["supportId"]]
            after = chosen.get(parent["id"], parent)
            angle, turn = math.radians(parent["rotation"]), math.radians(after["rotation"])
            dx, dz = item["x"]-parent["x"], item["z"]-parent["z"]
            lx, lz = math.cos(angle)*dx-math.sin(angle)*dz, math.sin(angle)*dx+math.cos(angle)*dz
            if any(parent[k] != after[k] for k in ("x", "z", "rotation")):
                item.update(x=after["x"]+math.cos(turn)*lx+math.sin(turn)*lz,
                            z=after["z"]-math.sin(turn)*lx+math.cos(turn)*lz,
                            rotation=(item["rotation"]+after["rotation"]-parent["rotation"]) % 360)
        elif item["id"] in chosen:
            item.update({key: chosen[item["id"]][key] for key in ("x", "z", "rotation")})
    return result


def attachment_errors(scene):
    return support_errors(scene)
