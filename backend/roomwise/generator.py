from __future__ import annotations

from copy import deepcopy
from contextlib import contextmanager
from contextvars import ContextVar
from .layout_templates import functional_template
from hashlib import sha1
import importlib
import json
import math
import random
import time
import uuid

import numpy as np
from shapely.geometry import LineString, Point

from .bedside_constraints import bedside_assignments, bedside_placements, bed_placements_for_locked_stands, evaluate_bedside_groups, evaluate_bedside_preference

from .geometry import (
    assert_invariants,
    evaluate_vanity_preference,
    evaluate_vanity_seating,
    footprint,
    layout_quality,
    opening_center,
    search_placement_errors as placement_errors,
    preference_penalty,
    room_polygon,
    validate_scene,
)
from .window_constraints import (
    EXPLICIT_SPATIAL_KINDS,
    evaluate_layout_requirements,
    evaluate_spatial_preference,
    evaluate_wall_preference,
    evaluate_window_preference,
    matching_wall_segments,
    matching_windows,
)
from .relative_constraints import evaluate_relative_position, relative_position_placements
from .relative_constraints import target_axes
from .facing_constraints import facing_item_placements, evaluate_facing_preference
from .supports import support_errors, WALL_APPLIANCES
from .wall_placements import appliance_placements
from .functional_constraints import evaluate_functional_spaces, front_rotation, functional_pairs, repair_functional_spaces


MAX_GENERATION_ITEMS = 32
SEARCH_SECONDS = 8.0
SEARCH_PLACEMENT_CHECKS = 12000
_SEARCH_DEADLINE = ContextVar('roomwise_search_deadline',default=None)


@contextmanager
def search_time_limit(deadline):
    """A request-local deadline shared by nested room/support searches."""
    outer=_SEARCH_DEADLINE.get()
    token=_SEARCH_DEADLINE.set(min(deadline,outer) if outer is not None else deadline)
    try:
        yield
    finally:
        _SEARCH_DEADLINE.reset(token)


class SearchBudget:
    def __init__(self):
        self.deadline = time.monotonic() + SEARCH_SECONDS
        shared=_SEARCH_DEADLINE.get()
        if shared is not None:self.deadline=min(self.deadline,shared)
        self.remaining = SEARCH_PLACEMENT_CHECKS
        self.exhausted = False

    def take(self):
        self.remaining -= 1
        if self.remaining < 0 or time.monotonic() > self.deadline:
            self.exhausted = True
            return False
        return True


def learning_status():
    try:
        module = importlib.import_module("roomwise.learning")
        status = module.model_status()
        if not isinstance(status, dict):
            return {"available": False, "loaded": False, "reason": "模型状态格式无效"}
        return status
    except Exception as exc:
        return {"available": False, "loaded": False, "reason": f"模型不可用：{type(exc).__name__}"}


def _available(status):
    return bool(status.get("available", status.get("loaded", status.get("modelLoaded", False))))


def _sanitize_model_output(original, proposed):
    """Only transforms are an ML output; source metadata remains authoritative."""
    if not isinstance(proposed, dict) or not isinstance(proposed.get("items"), list):
        raise ValueError("模型未返回有效场景")
    items = {i["id"]: i for i in proposed["items"]}
    if len(items) != len(original["items"]) or set(items) != {i["id"] for i in original["items"]}:
        raise ValueError("模型返回的家具列表不完整")
    result = deepcopy(original)
    relative_targets = {preference.get("targetId") for preference in original.get("preferences", [])
                        if preference.get("kind") == "relative_position"}
    for item in result["items"]:
        if item.get("locked") or item["id"] in relative_targets:
            continue
        for key in ("x", "z", "rotation"):
            value = float(items[item["id"]][key])
            if not math.isfinite(value):
                raise ValueError("模型输出包含非有限坐标")
            item[key] = value % 360 if key == "rotation" else value
    assert_invariants(original, result)
    return result


def _location_cost(item, scene, original, placed, anchor_strength=0):
    cost = 0.
    room = scene["room"]
    diag = math.hypot(room["width"], room["depth"])
    if anchor_strength:
        anchor = next(i for i in original["items"] if i["id"] == item["id"])
        cost += anchor_strength * math.hypot(item["x"] - anchor["x"], item["z"] - anchor["z"]) / diag
    prefs = [p for p in scene.get("preferences", []) if p["itemId"] == item["id"]]
    for pref in prefs:
        if pref["kind"] == "min_move":
            old = next(i for i in original["items"] if i["id"] == item["id"])
            cost += math.hypot(item["x"] - old["x"], item["z"] - old["z"]) * 3 / diag
        elif pref["kind"] == "near_window":
            windows = [w for w in room.get("windows", []) if not pref.get("targetId") or w["id"] == pref["targetId"]]
            if windows:
                cost += min(math.dist((item["x"], item["z"]), opening_center(room, w)) for w in windows) * 3 / diag
        elif pref["kind"] == "face_window":
            check = evaluate_window_preference(item, room, pref)
            cost += check["metrics"].get("angularErrorDegrees", 180) / 60
        elif pref["kind"] == "near_wall":
            check = evaluate_wall_preference(item, room, pref)
            cost += check["metrics"].get("distanceMeters", diag) * 3
            cost += check["metrics"].get("backAlignmentErrorDegrees", 180) / 60
        elif pref["kind"] == "relative_position":
            target = next((candidate for candidate in placed if candidate["id"] == pref.get("targetId")), None)
            if target:
                check = evaluate_relative_position(item, target, pref)
                cost += max(0., check["metrics"].get("gapMeters", diag)) * 1.8
                if not check["satisfied"]:
                    cost += .5
        elif pref["kind"] == "face_item":
            target = next((candidate for candidate in placed if candidate["id"] == pref.get("targetId")), None)
            if target:
                check = evaluate_facing_preference(item, target, pref)
                cost += check["metrics"].get("angularErrorDegrees", 180) / 60
    poly = footprint(item)
    if item["category"] in {"wardrobe", "double_bed", "single_bed", "kids_bed", "bookshelf", "cabinet", "desk", "sofa", "tv_stand"}:
        # A soft near-wall heuristic; no assumption that it is always desirable.
        cost += poly.distance(room_polygon(room).boundary) * .6
    if item["category"] == "dressing_table":
        # Vanities normally need a wall behind the mirror. Score the actual
        # back edge as well as the footprint gap so a centre placement does
        # not win when this search falls back to placing items individually.
        check = evaluate_wall_preference(item, room, {"kind": "near_wall", "itemId": item["id"]})
        metrics = check.get("metrics", {})
        cost += max(0., metrics.get("distanceMeters", diag) - .24) * 1.5
        cost += max(0., metrics.get("backDistanceMeters", diag) - .18) * .8
        cost += metrics.get("backAlignmentErrorDegrees", 180.) / 180. * .6
    if item["category"] in {"chair", "dressing_chair", "stool", "nightstand"}:
        partner_categories = {
            "chair": {"desk", "table"},
            "dressing_chair": {"dressing_table"},
            "stool": {"desk", "table", "dressing_table", "coffee_table"},
            "nightstand": {"double_bed", "single_bed", "kids_bed"},
        }[item["category"]]
        partners = [p for p in placed if p["category"] in partner_categories]
        # The generic catalog stool is also used as a vanity seat. Give an
        # existing vanity first claim so an older desk does not pull it away.
        if item["category"] == "stool":
            vanity_partners = [p for p in partners if p["category"] == "dressing_table"]
            if vanity_partners:
                partners = vanity_partners
        if partners:
            target_gap = .08 if item["category"] == "nightstand" else .14
            grouping_strength = 1.5 if item["category"] == "nightstand" else 1.4
            partner = min(partners, key=lambda p: poly.distance(footprint(p)))
            distance = poly.distance(footprint(partner))
            cost += max(0.0, distance - target_gap) * grouping_strength
            if item["category"] == "stool" and partner["category"] == "dressing_table":
                dx, dz = item["x"] - partner["x"], item["z"] - partner["z"]
                angle = math.radians(float(partner.get("rotation", 0)))
                local_x = math.cos(angle) * dx - math.sin(angle) * dz
                local_z = math.sin(angle) * dx + math.cos(angle) * dz
                cost += max(0., abs(local_x) - .10) * 2.
                cost += max(0., partner["depth"] / 2 - local_z) * 2.
                length = math.hypot(dx, dz)
                if length > 1e-8:
                    facing = math.radians(float(item.get("rotation", 0)))
                    dot = (math.sin(facing) * -dx + math.cos(facing) * -dz) / length
                    cost += (1. - max(-1., min(1., dot))) * .7
    return cost


def _candidate_quality_cost(candidate, result, placed, local_cost):
    """Run the more expensive whole-layout score only on promising placements."""
    partial = deepcopy(result)
    partial["items"] = [*placed, candidate]
    functional = evaluate_functional_spaces(partial, result)
    return local_cost + 1.15 * layout_quality(partial)["penalty"] + functional["penalty"] + 2 * len(functional["unsatisfied"])


def _wall_placements(item, room, preference, rng):
    """Align furniture backs with actual boundary segments, including slopes."""
    if item.get("locked"):
        yield deepcopy(item)
        return
    if item["category"] in WALL_APPLIANCES:
        yield from appliance_placements(item,room,preference)
        return
    walls = matching_wall_segments(room, preference)
    # Nearest viable wall first; the final cost also penalises unnecessary moves.
    walls.sort(key=lambda wall: footprint(item).distance(wall["segment"]))
    for wall in walls:
        start, tangent, inward = wall["start"], wall["tangent"], wall["inward"]
        left, right = item["width"] / 2 + .03, wall["length"] - item["width"] / 2 - .03
        if left > right:
            continue
        original_projection = (item["x"] - start[0]) * tangent[0] + (item["z"] - start[1]) * tangent[1]
        projection = min(right, max(left, original_projection))
        projections = list(dict.fromkeys([projection, (left + right) / 2,
                                         *map(float, np.linspace(left, right, min(15, max(3, int((right - left) / .3) + 2))))]))
        rotation = math.degrees(math.atan2(inward[0], inward[1])) % 360
        for gap in (.03, .09, .14):
            for along in projections:
                distance = item["depth"] / 2 + gap
                yield {**item, "x": start[0] + tangent[0] * along + inward[0] * distance,
                       "z": start[1] + tangent[1] * along + inward[1] * distance, "rotation": rotation}


def _placements(item, room, rng, preferences=()):
    if item["category"] in WALL_APPLIANCES:
        yield from appliance_placements(item,room)
        return
    # Include the original transform, wall-adjacent grid placements and samples.
    yield deepcopy(item)
    for preference in preferences:
        if preference["kind"] == "near_wall" and preference["itemId"] == item["id"]:
            yield from _wall_placements(item, room, preference, rng)
    rotations = list(dict.fromkeys([item.get("rotation", 0) % 360, 0., 90., 180., 270.]))
    rng.shuffle(rotations)
    for angle in rotations:
        trial = {**item, "x": 0, "z": 0, "rotation": angle}
        minx, minz, maxx, maxz = footprint(trial).bounds
        left, right = -minx + .03, room["width"] - maxx - .03
        south, north = -minz + .03, room["depth"] - maxz - .03
        if left > right or south > north:
            continue
        xs = np.linspace(left, right, min(24, max(2, int((right - left) / .25) + 2)))
        zs = np.linspace(south, north, min(24, max(2, int((north - south) / .25) + 2)))
        edge_points = [(float(x), south) for x in xs] + [(float(x), north) for x in xs] + [(left, float(z)) for z in zs] + [(right, float(z)) for z in zs]
        rng.shuffle(edge_points)
        for x, z in edge_points[:60]:
            yield {**item, "x": x, "z": z, "rotation": angle}
        for _ in range(28):
            yield {**item, "x": rng.uniform(left, right), "z": rng.uniform(south, north), "rotation": angle}


def _required_item_passes(item, room, preferences):
    return all(evaluate_spatial_preference(item, room, preference)["satisfied"]
               for preference in preferences
               if preference.get("required") and preference["itemId"] == item["id"]
               and preference["kind"] in ("near_window", "face_window", "near_wall"))


def _dependent_placements(item, scene, original, placed, rng):
    """A nightstand follows its assigned bed's final transform, never a grid."""
    relative = [preference for preference in scene.get("preferences", [])
                if preference.get("kind") == "relative_position" and preference.get("itemId") == item["id"]]
    if relative:
        preference = relative[-1]
        target = next((candidate for candidate in placed if candidate["id"] == preference.get("targetId")), None)
        if target is not None:
            yield from relative_position_placements(item, target, preference, scene["room"])
        if not preference.get("required"):
            yield from _placements(item, scene["room"], rng, scene.get("preferences", []))
        return
    facing = [preference for preference in scene.get("preferences", [])
              if preference.get("kind") == "face_item" and preference.get("itemId") == item["id"]]
    if facing:
        target = next((candidate for candidate in placed if candidate["id"] == facing[-1].get("targetId")), None)
        if target is not None:
            yield from facing_item_placements(item, target, facing[-1])
        return
    assignments = bedside_assignments(scene, original)
    assignment = assignments.get(item["id"])
    if assignment:
        bed = next((candidate for candidate in placed if candidate["id"] == assignment["targetId"]), None)
        if bed is None:
            return
        side = assignment.get("side") or "either"
        sides = [side] if assignment.get("required") or side == "either" else [side, "left" if side == "right" else "right"]
        for selected_side in sides:
            for candidate in bedside_placements(item, bed, selected_side):
                functional = assignment if assignment.get("required") else {**assignment, "side": "either"}
                if evaluate_bedside_preference(candidate, bed, functional)["satisfied"]:
                    yield candidate
        return
    fixed_stands = [stand for stand in original["items"] if stand.get("locked") and assignments.get(stand["id"], {}).get("targetId") == item["id"]]
    yield from bed_placements_for_locked_stands(item, fixed_stands)
    yield from _placements(item, scene["room"], rng, scene.get("preferences", []))


def _window_placements(item, room, preference, rng):
    """Place a table front toward the room, with its back at an actual window."""
    if item.get("locked"):
        yield deepcopy(item)
        return
    windows = matching_windows(room, preference)
    rng.shuffle(windows)
    for window in windows:
        rotation = {"north": 180., "south": 0., "east": 270., "west": 90.}[window["wall"]]
        # Include the present projected centre to minimise unnecessary moves.
        horizontal = window["wall"] in ("north", "south")
        present = item["x"] if horizontal else item["z"]
        center = window["offset"] + window["width"] / 2
        projections = [center, present, *np.linspace(window["offset"] - item["width"] / 2 + .18,
                                                    window["offset"] + window["width"] + item["width"] / 2 - .18, 9)]
        # Windows of arbitrary height do not promise that furniture clears the sill;
        # this is a floor-plan request, not a mesh reconstruction or opening test.
        for gap in (.04, .16, .34, .54):
            for projection in projections:
                coords = {"north": (projection, room["depth"] - item["depth"] / 2 - gap),
                          "south": (projection, item["depth"] / 2 + gap),
                          "east": (room["width"] - item["depth"] / 2 - gap, projection),
                          "west": (item["depth"] / 2 + gap, projection)}[window["wall"]]
                yield {**item, "x": float(coords[0]), "z": float(coords[1]), "rotation": rotation}


def _chair_pair_placements(chair, table, room, preference):
    if chair.get("locked"):
        yield deepcopy(chair)
        return
    windows = matching_windows(room, preference)
    if not windows:
        return
    # Choose the room side of the window and face back across the table at it.
    window = min(windows, key=lambda w: math.dist(opening_center(room, w), (table["x"], table["z"])))
    out_angle = {"north": 180., "south": 0., "east": 270., "west": 90.}[window["wall"]]
    outward = math.sin(math.radians(out_angle)), math.cos(math.radians(out_angle))
    tangent = outward[1], -outward[0]
    # Use rotated table depth along the window normal, including locked tables.
    bounds = footprint(table).bounds
    normal_depth = bounds[3] - bounds[1] if window["wall"] in ("north", "south") else bounds[2] - bounds[0]
    for gap in (.08, .16, .28):
        distance = normal_depth / 2 + chair["depth"] / 2 + gap
        for offset in (0., -.12, .12):
            x = table["x"] + outward[0] * distance + tangent[0] * offset
            z = table["z"] + outward[1] * distance + tangent[1] * offset
            # Desk and chair form a usable group: chair faces the table, not a
            # diagonal direction unrelated to its work surface. The separate
            # face-window check rejects groups too far sideways from the window.
            rotation = (out_angle + 180) % 360
            yield {**chair, "x": x, "z": z, "rotation": rotation}


def _place_remaining(result, original, placed, movable, rng, anchor_strength, budget):
    jitter = {i["id"]: rng.uniform(.85, 1.15) for i in movable}
    facing_targets = {preference["targetId"] for preference in result.get("preferences", [])
                      if preference.get("kind") == "face_item"}
    facing_subjects = {preference["itemId"] for preference in result.get("preferences", [])
                       if preference.get("kind") == "face_item"}
    movable.sort(key=lambda i: (0 if i["id"] in facing_targets else 1 if i["id"] in facing_subjects else 2,
                                i["category"] not in WALL_APPLIANCES,
                                i["category"] in ("nightstand", "rug"), i["category"] == "rug",
                                -i["width"] * i["depth"] * jitter[i["id"]]))
    for item in movable:
        options = []
        preferences = result.get("preferences", [])
        face_preferences = [p for p in preferences if p["itemId"] == item["id"] and p["kind"] == "face_window" and p.get("required")]
        for candidate in _dependent_placements(item, result, original, placed, rng):
            if budget and not budget.take():
                return None
            if face_preferences:
                windows = matching_windows(result["room"], face_preferences[0])
                if not windows:
                    return None
                window = min(windows, key=lambda w: math.dist(opening_center(result["room"], w), (candidate["x"], candidate["z"])))
                wx, wz = opening_center(result["room"], window)
                candidate["rotation"] = math.degrees(math.atan2(wx - candidate["x"], wz - candidate["z"])) % 360
            if not _required_item_passes(candidate, result["room"], preferences):
                continue
            if not placement_errors(candidate, result["room"], placed, gap=.025):
                local = _location_cost(candidate, result, original, placed, anchor_strength)
                options.append((local + rng.uniform(0, .025), local, candidate))
        if not options:
            return None
        options.sort(key=lambda row: row[0])
        shortlist = options[:min(6, len(options))]
        ranked = [(_candidate_quality_cost(candidate, result, placed, local) + jitter_score, candidate)
                  for jitter_score, local, candidate in shortlist]
        ranked.sort(key=lambda row: row[0])
        placed.append(ranked[rng.randrange(min(2, len(ranked)))][1])
    return placed


def _constraint_rule_candidate(original, rng, anchor_strength, budget):
    """Preserve unrelated items first; keep explicit window desk/chair grouping."""
    reference_ids = {preference["targetId"] for preference in original.get("preferences", [])
                     if preference["kind"] == "relative_position"}
    if any(item["id"] in reference_ids and not item.get("locked") for item in original["items"]):
        # Group generators also need to preserve references: a desk or vanity
        # group may otherwise replace an already staged anchor. Reuse their
        # locked-member paths inside the search without persisting a new lock.
        search_scene = deepcopy(original)
        for item in search_scene["items"]:
            if item["id"] in reference_ids:
                item["locked"] = True
        candidate = _constraint_rule_candidate(search_scene, rng, anchor_strength, budget)
        if candidate is None:
            return None
        result = deepcopy(original)
        by_id = {item["id"]: item for item in candidate["items"]}
        for item in result["items"]:
            for key in ("x", "z", "rotation"):
                item[key] = by_id[item["id"]][key]
        assert_invariants(original, result)
        return result
    assignments = bedside_assignments(original)
    # A requested floor lamp shares the bed head with any existing table.
    # Search that group together before sequential placement consumes the narrow
    # remaining space. The template independently verifies all explicit requests.
    if any(item["category"] == "floor_lamp" and item["id"] in assignments for item in original["items"]):
        grouped = functional_template(original, rng, budget)
        if grouped is not None:
            return grouped
    room = original["room"]
    preferences = original.get("preferences", [])
    items = {item["id"]: item for item in original["items"]}
    window_requests = [p for p in preferences if p.get("required") and p["kind"] in ("near_window", "face_window")]
    if any(not matching_windows(room, p) for p in window_requests):
        return None
    if any(items[p["itemId"]].get("locked") and not evaluate_window_preference(items[p["itemId"]], room, p)["satisfied"] for p in window_requests):
        return None
    groups, window_table_ids = [], set()
    work_partners = {}
    for kind, anchor_id, seat_id in functional_pairs(original):
        if kind == "work":
            work_partners.setdefault(anchor_id, []).append(seat_id)
    for preference in window_requests:
        table = items[preference["itemId"]]
        if preference["kind"] != "near_window" or table["category"] not in {"desk", "table", "dressing_table"}:
            continue
        if table["id"] in window_table_ids:
            continue
        seats = [items[seat_id] for seat_id in work_partners.get(table["id"], [])]
        requested_vanity = next((p for p in preferences if p["kind"] == "vanity_seating"
                                 and p.get("targetId") == table["id"]), None)
        if requested_vanity and requested_vanity["itemId"] not in {seat["id"] for seat in seats}:
            return None
        window_table_ids.add(table["id"])
        groups.append((table, seats, preference))

    # Apply the same capacity-aware assignment for window and vanity groups.
    window_table_ids = {table["id"] for table, _, _ in groups}
    seats_by_table = {}
    for kind, table_id, seat_id in functional_pairs(original):
        if kind == "work":
            seats_by_table.setdefault(table_id, []).append(items[seat_id])
    used_chairs = {seat["id"] for _, seats, _ in groups for seat in seats}
    vanity_groups = []
    explicitly_paired_tables = {table["id"] for table, _, _ in groups
                                if table["category"] == "dressing_table"}
    for preference in (p for p in preferences if p["kind"] == "vanity_seating"):
        table, chair = items.get(preference.get("targetId")), items.get(preference["itemId"])
        if not table or not chair or chair["id"] not in {seat["id"] for seat in seats_by_table.get(table["id"], [])}:
            return None
        if table["id"] in window_table_ids:
            continue
        vanity_groups.append((table, [chair]))
        explicitly_paired_tables.add(table["id"])
    for table in (item for item in original["items"] if item["category"] == "dressing_table"
                  and item["id"] not in window_table_ids and item["id"] not in explicitly_paired_tables):
        seats = seats_by_table.get(table["id"], [])
        if not seats:
            continue
        if table.get("locked") and all(seat.get("locked") for seat in seats):
            continue
        wall_ok = evaluate_wall_preference(table, room, {"kind": "near_wall", "itemId": table["id"]})["satisfied"]
        needs_pair_search = not wall_ok or any(pref["itemId"] == table["id"] for pref in preferences)
        table_seats = []
        for chair in seats:
            dx, dz = chair["x"] - table["x"], chair["z"] - table["z"]
            angle = math.radians(front_rotation(table))
            local_x = math.cos(angle) * dx - math.sin(angle) * dz
            local_z = math.sin(angle) * dx + math.cos(angle) * dz
            facing = math.radians(front_rotation(chair))
            length = math.hypot(dx, dz)
            facing_dot = ((math.sin(facing) * -dx + math.cos(facing) * -dz) / length if length > 1e-8 else -1.)
            gap = footprint(table).distance(footprint(chair))
            relation_ok = (.04 <= gap <= .30 and local_z > 0 and abs(local_x) <= .18
                           and facing_dot >= math.cos(math.radians(25)))
            if needs_pair_search or not relation_ok:
                table_seats.append(chair)
        if table_seats:
            vanity_groups.append((table, table_seats))

    # A soft wall request still names furniture that the user expects the
    # layout search to reconsider.  It must not be treated as an unrelated
    # item merely because a separate hard request (for example, a desk near a
    # window) sends us through the constraint-preserving branch.
    affected_ids = {p["itemId"] for p in preferences
                    if (p.get("required") and p["kind"] in EXPLICIT_SPATIAL_KINDS)
                    or p["kind"] in {"near_wall", "relative_position", "face_item"}} | used_chairs
    # Facing a movable target may require moving it first. Once placed, its
    # staged pose becomes the fixed reference used to orient the subject.
    affected_ids.update(p["targetId"] for p in preferences if p["kind"] == "face_item")
    affected_ids.update(p["targetId"] for p in preferences if p["kind"] == "vanity_seating")
    for table, seats in vanity_groups:
        affected_ids.update((table["id"], *(seat["id"] for seat in seats)))
    assignments = bedside_assignments(original)
    relative_target_ids = {preference["targetId"] for preference in preferences
                           if preference.get("kind") == "relative_position"}
    initial_relations = evaluate_bedside_groups(original)
    affected_ids.update(check["itemId"] for check in initial_relations["unsatisfied"])
    affected_ids.update(assignment["targetId"] for stand_id, assignment in assignments.items()
                        if assignment.get("required") and items[stand_id].get("locked")
                        and not items[assignment["targetId"]].get("locked"))
    affected_ids.update(stand_id for stand_id, assignment in assignments.items() if assignment["targetId"] in affected_ids)

    def finish_preserving_clear(placed, movable):
        """Backtrack remaining blockers before releasing unrelated furniture.

        Greedy placements can each fit while jointly cutting the route to a
        fixed wardrobe. Try a small set of complete alternatives under the
        original shared budget rather than treating that as a reason to move
        an otherwise unobstructing shelf.
        """
        facing_targets = {preference["targetId"] for preference in original.get("preferences", [])
                          if preference.get("kind") == "face_item"}
        facing_subjects = {preference["itemId"] for preference in original.get("preferences", [])
                           if preference.get("kind") == "face_item"}
        pending = sorted(movable, key=lambda item: (
            0 if item["id"] in facing_targets else 1 if item["id"] in facing_subjects else 2,
            item["category"] in ("nightstand", "rug"), item["category"] == "rug",
            -item["width"] * item["depth"]))
        nodes_left = 24

        def search(index, staged):
            nonlocal nodes_left
            nodes_left -= 1
            if nodes_left < 0 or (budget and not budget.take()):
                return None
            if index == len(pending):
                by_id = {item["id"]: item for item in staged}
                proposed = {**original, "items": [by_id[item["id"]] for item in original["items"]]}
                return staged if evaluate_layout_requirements(proposed)["satisfied"] and evaluate_bedside_groups(proposed, original)["satisfied"] and validate_scene(proposed)["valid"] else None
            item = pending[index]
            options = []
            face_preferences = [preference for preference in preferences if preference["itemId"] == item["id"] and preference["kind"] == "face_window" and preference.get("required")]
            for candidate in _dependent_placements(item, original, original, staged, rng):
                if budget and not budget.take():
                    return None
                if face_preferences:
                    windows = matching_windows(room, face_preferences[0])
                    if not windows:
                        return None
                    window = min(windows, key=lambda window: math.dist(opening_center(room, window), (candidate["x"], candidate["z"])))
                    wx, wz = opening_center(room, window)
                    candidate["rotation"] = math.degrees(math.atan2(wx - candidate["x"], wz - candidate["z"])) % 360
                if not _required_item_passes(candidate, room, preferences) or placement_errors(candidate, room, staged, gap=.025):
                    continue
                local = _location_cost(candidate, original, original, staged, max(anchor_strength, 2.5))
                options.append((local + rng.uniform(0, .025), candidate))
            options.sort(key=lambda option: option[0])
            # A larger shortlist than the fast greedy pass exposes alternate
            # approach paths; the expensive score is still bounded.
            ranked = [(_candidate_quality_cost(candidate, original, staged, local), candidate)
                      for local, candidate in options[:18]]
            ranked.sort(key=lambda option: option[0])
            for _, candidate in ranked[:12]:
                if budget and not budget.take():
                    return None
                partial = {**original, "items": [*staged, candidate]}
                if not validate_scene(partial)["valid"]:
                    continue
                completed = search(index + 1, [*staged, candidate])
                if completed is not None:
                    return completed
            return None

        return search(0, placed)

    for preserve_others in (True, "keep_clear", False):
        result = deepcopy(original)
        placed = [deepcopy(i) for i in original["items"]
                  if i.get("locked") or i["id"] in relative_target_ids
                  or (preserve_others is True and i["id"] not in affected_ids)]
        # Keeping an already colliding original arrangement is not a successful local edit.
        if any(placement_errors(item, room, placed[:index], gap=0) for index, item in enumerate(placed)):
            continue
        failed = False
        for table, seats, preference in groups:
            group_ids = {table["id"], *(seat["id"] for seat in seats)}
            obstacles = [item for item in placed if item["id"] not in group_ids]
            options = []
            for table_candidate in _window_placements(table, room, preference, rng):
                if budget and not budget.take():
                    return None
                if not _required_item_passes(table_candidate, room, preferences) or placement_errors(table_candidate, room, obstacles, gap=.025):
                    continue
                from .layout_templates import _chair_positions, _seat_offsets
                facing_ids = {p["itemId"] for p in window_requests if p["kind"] == "face_window"
                              and (not p.get("targetId") or not preference.get("targetId") or p["targetId"] == preference["targetId"])}
                seat_offsets = _seat_offsets(table_candidate, seats)
                def arrange_seats(index, arranged):
                    if index == len(seats):
                        yield arranged
                        return
                    seat = seats[index]
                    lateral, side = seat_offsets[index]
                    if seat["id"] in facing_ids:
                        poses = _chair_pair_placements(seat, table_candidate, room, preference)
                    else:
                        poses = _chair_positions(seat, table_candidate, lateral, side)
                    for seat_candidate in poses:
                        if budget and not budget.take():
                            return
                        if (not _required_item_passes(seat_candidate, room, preferences)
                                or placement_errors(seat_candidate, room, [*obstacles, table_candidate, *arranged], gap=.025)):
                            continue
                        yield from arrange_seats(index + 1, [*arranged, seat_candidate])
                for arranged in arrange_seats(0, []):
                    group = [table_candidate, *arranged]
                    cost = sum(_location_cost(member, result, original,
                        [*obstacles, *[other for other in group if other["id"] != member["id"]]],
                        max(anchor_strength, .7)) for member in group)
                    cost += evaluate_window_preference(table_candidate, room, preference)["metrics"].get("distanceMeters", 0) * .8
                    options.append((cost + rng.uniform(0, .015), group))
            if not options:
                failed = True
                break
            options.sort(key=lambda row: row[0])
            ranked = []
            for cost, group in options[:4]:
                partial = {**result, "items": [*obstacles, *group]}
                ranked.append((cost + layout_quality(partial)["penalty"] * .6, group))
            ranked.sort(key=lambda row: row[0])
            selected = ranked[rng.randrange(min(2, len(ranked)))][1]
            placed = [*obstacles, *selected]
        if failed:
            continue

        if vanity_groups:
            from .layout_templates import _anchor_positions, _facing_table, _group_positions
            for table, seats in vanity_groups:
                explicitly_paired = any(preference["kind"] == "vanity_seating"
                                        and preference["itemId"] in {seat["id"] for seat in seats}
                                        and preference.get("targetId") == table["id"]
                                        for preference in preferences)
                group_ids = {table["id"], *(seat["id"] for seat in seats)}
                obstacles = [item for item in placed if item["id"] not in group_ids]
                options = []
                for anchor_index, table_candidate in enumerate(_anchor_positions(table, seats, "table", result, rng)):
                    if explicitly_paired and anchor_index >= 120:
                        break
                    if budget and not budget.take():
                        return None
                    if (not _required_item_passes(table_candidate, room, preferences)
                            or placement_errors(table_candidate, room, obstacles, gap=.025)):
                        continue
                    for group in _group_positions(table_candidate, seats, "table", room):
                        if budget and not budget.take():
                            return None
                        chair_candidates = group[1:]
                        if not all(_facing_table(chair, table_candidate) for chair in chair_candidates):
                            continue
                        if not all(evaluate_vanity_preference(chair, table_candidate,
                                {"itemId": chair["id"], "targetId": table_candidate["id"]})["satisfied"]
                                   for chair in chair_candidates):
                            continue
                        if any(not _required_item_passes(chair, room, preferences)
                               or placement_errors(chair, room, [*obstacles, table_candidate,
                                   *[other for other in chair_candidates if other["id"] != chair["id"]]], gap=.025)
                               for chair in chair_candidates):
                            continue
                        cost = sum(_location_cost(member, result, original,
                                                  [*obstacles, *[other for other in group if other["id"] != member["id"]]],
                                                  max(anchor_strength, .7))
                                   for member in group)
                        options.append((cost + rng.uniform(0, .015), group))
                    # When the user names a specific chair/table relation, the
                    # current table location has priority. Move it only if no
                    # valid chair position fits there.
                    if explicitly_paired and options:
                        break
                if not options:
                    failed = True
                    break
                options.sort(key=lambda row: row[0])
                placed = [*obstacles, *options[0][1]]
            if failed:
                continue
        if preserve_others == "keep_clear":
            # Preserve every unrelated piece that does not block the new group.
            # Only blockers are searched again; a later broad pass remains a fallback.
            existing_ids = {item["id"] for item in placed}
            for item in original["items"]:
                assignment = assignments.get(item["id"])
                bed = next((candidate for candidate in placed if assignment and candidate["id"] == assignment["targetId"]), None)
                valid_bedside = not assignment or bool(bed and evaluate_bedside_preference(item, bed, assignment)["satisfied"])
                if item["id"] not in affected_ids and item["id"] not in existing_ids and valid_bedside and not placement_errors(item, room, placed):
                    placed.append(deepcopy(item))
        placed_ids = {item["id"] for item in placed}
        movable = [deepcopy(i) for i in original["items"] if i["id"] not in placed_ids]
        preserved_base = deepcopy(placed)
        placed = _place_remaining(result, original, placed, movable, rng, max(anchor_strength, 2.5), budget)
        if preserve_others == "keep_clear" and (placed is None or not validate_scene({**result, "items": placed})["valid"] or not evaluate_bedside_groups({**result, "items": placed}, original)["satisfied"]):
            placed = finish_preserving_clear(preserved_base, movable)
        if placed is None:
            continue
        by_id = {item["id"]: item for item in placed}
        result["items"] = [by_id[item["id"]] for item in original["items"]]
        assert_invariants(original, result)
        if evaluate_layout_requirements(result)["satisfied"] and evaluate_bedside_groups(result, original)["satisfied"] and validate_scene(result)["valid"]:
            return result
    return None


def rule_candidate(original: dict, rng: random.Random, anchor_strength=0, budget=None):
    if any((p.get("required") or p["kind"] in {"relative_position", "face_item"})
           and p["kind"] in EXPLICIT_SPATIAL_KINDS for p in original.get("preferences", [])):
        return _constraint_rule_candidate(original, rng, anchor_strength, budget)
    from .layout_templates import _anchor_positions, _group_positions

    result = deepcopy(original)
    room = result["room"]
    placed = [deepcopy(i) for i in result["items"] if i.get("locked")]
    movable = [deepcopy(i) for i in result["items"] if not i.get("locked")]
    vanilla_pairs = {(aid, bid) for kind, aid, bid in functional_pairs(result) if kind == "work"}
    vanity_seats = {}
    for table in (item for item in result["items"]
                  if item.get("category") == "dressing_table" and not item.get("locked")):
        seat = next((item for item in result["items"] if (table["id"], item["id"]) in vanilla_pairs), None)
        if seat:
            vanity_seats[table["id"]] = seat
    consumed_vanity_seats = {seat["id"] for seat in vanity_seats.values()}
    # Large solid furniture first; small pieces are inserted around it, rugs last.
    jitter = {i["id"]: rng.uniform(.85, 1.15) for i in movable}
    movable.sort(key=lambda i: (i["category"] not in WALL_APPLIANCES,i["category"] in ("nightstand", "rug"), i["category"] == "rug", -i["width"] * i["depth"] * jitter[i["id"]]))
    for item in movable:
        if item["id"] in consumed_vanity_seats:
            continue
        vanity_seat = vanity_seats.get(item["id"])
        if vanity_seat:
            # Keep a newly added vanity and its stool together through the
            # ordinary fallback too. Try wall-aligned poses first, then keep
            # the best valid pair if other furniture blocks every wall pose.
            obstacles = [other for other in placed if other["id"] != vanity_seat["id"]]
            options = []
            for wall_only in (True, False):
                poses = (_anchor_positions(item, [vanity_seat], "table", result, rng)
                         if wall_only else _placements(item, room, rng, result.get("preferences", [])))
                for table_candidate in poses:
                    if budget and not budget.take():
                        return None
                    if placement_errors(table_candidate, room, obstacles, gap=.025):
                        continue
                    for group in _group_positions(table_candidate, [vanity_seat], "table", room):
                        accepted = []
                        for member in group:
                            if placement_errors(member, room, [*obstacles, *accepted], gap=.025):
                                break
                            accepted.append(member)
                        if len(accepted) != len(group):
                            continue
                        local = sum(_location_cost(member, result, original,
                                                   [*obstacles, *[other for other in group if other["id"] != member["id"]]],
                                                   anchor_strength) for member in group)
                        quality = _candidate_quality_cost(group[-1], result,
                                                          [*obstacles, *group[:-1]], local)
                        options.append((quality + rng.uniform(0, .025), group))
                if options:
                    break
            if not options:
                return None
            options.sort(key=lambda row: row[0])
            placed = [*obstacles, *options[0][1]]
            continue
        options = []
        for candidate in _dependent_placements(item, result, original, placed, rng):
            if budget and not budget.take():
                return None
            if not placement_errors(candidate, room, placed, gap=.025):
                local = _location_cost(candidate, result, original, placed, anchor_strength)
                options.append((local + rng.uniform(0, .025), local, candidate))
        if not options:
            return None
        options.sort(key=lambda row: row[0])
        # Enumerating hundreds of possible positions is cheap; computing a
        # whole-layout polygon score for each position is not. Refine only a
        # small shortlist with the explainable global quality terms.
        shortlist = options[:min(6, len(options))]
        ranked = [(_candidate_quality_cost(candidate, result, placed, local) + jitter,
                   candidate)
                  for jitter, local, candidate in shortlist]
        ranked.sort(key=lambda row: row[0])
        selected = ranked[rng.randrange(min(2, len(ranked)))][1]
        placed.append(selected)
    by_id = {i["id"]: i for i in placed}
    result["items"] = [by_id[i["id"]] for i in original["items"]]
    assert_invariants(original, result)
    return result


def _fingerprint(scene):
    return tuple((i["id"], round(i["x"], 2), round(i["z"], 2), round(i.get("rotation", 0) % 360, 1)) for i in scene["items"])


def _candidate_pool_size(count):
    """Search beyond the requested preview count so selection can diversify."""
    return min(10, max(count + 3, count * 2))


def _diversity_features(scene):
    """Return coarse, reviewable layout features independent of coordinate jitter."""
    movable = [item for item in scene["items"] if not item.get("locked")]
    if not movable:
        return {}
    room = scene["room"]
    polygon = room_polygon(room)
    vertices = list(polygon.exterior.coords)[:-1]
    edges = [LineString((vertices[index], vertices[(index + 1) % len(vertices)]))
             for index in range(len(vertices))]
    wall_names = None
    if len(vertices) == 4 and room.get("width") and room.get("depth"):
        wall_names = []
        for start, end in zip(vertices, [*vertices[1:], vertices[0]]):
            dx, dz = end[0] - start[0], end[1] - start[1]
            if abs(dx) < 1e-6:
                wall_names.append("west" if abs(start[0]) < 1e-5 else "east" if abs(start[0] - room["width"]) < 1e-5 else "side")
            elif abs(dz) < 1e-6:
                wall_names.append("south" if abs(start[1]) < 1e-5 else "north" if abs(start[1] - room["depth"]) < 1e-5 else "side")
            else:
                wall_names.append("side")
    items = sorted(scene["items"], key=lambda item: item["id"])
    features = {}
    for item in movable:
        item_id = item["id"]
        forward, _ = target_axes(item)
        bearing = math.degrees(math.atan2(forward[0], forward[1])) % 360
        features[("facing", item_id)] = round(bearing / 45) % 8
        shape = footprint(item)
        distances = [shape.distance(edge) for edge in edges]
        nearest = min(distances)
        wall_band = "touch" if nearest <= .08 else "near" if nearest <= .32 else "open"
        near_edges = tuple(index for index, distance in enumerate(distances) if distance - nearest <= .08)
        wall = (tuple((wall_names[index] if wall_names else f"edge-{index + 1}") for index in near_edges)
                if wall_band != "open" else ())
        vertex_distances = [shape.distance(Point(vertex)) for vertex in vertices]
        corner_index = min(range(len(vertices)), key=vertex_distances.__getitem__)
        corner = None
        if vertex_distances[corner_index] <= .12:
            if wall_names:
                adjacent = (wall_names[(corner_index - 1) % len(wall_names)], wall_names[corner_index])
                corner_names = {frozenset(("south", "west")): "西南角",
                                frozenset(("south", "east")): "东南角",
                                frozenset(("north", "east")): "东北角",
                                frozenset(("north", "west")): "西北角"}
                corner = corner_names.get(frozenset(adjacent), f"房间角落{corner_index + 1}")
            else:
                corner = f"房间角落{corner_index + 1}"
        features[("anchor", item_id)] = (wall, wall_band, corner)

    def projection(item, axis):
        values = [x * axis[0] + z * axis[1] for x, z in footprint(item).exterior.coords]
        return min(values), max(values)

    direction_names = ("前方", "右前方", "右侧", "右后方", "后方", "左后方", "左侧", "左前方")

    def relation_side(subject, target, forward, right):
        subject_forward = projection(subject, forward)
        target_forward = projection(target, forward)
        subject_right = projection(subject, right)
        target_right = projection(target, right)
        forward_gap = max(subject_forward[0] - target_forward[1], target_forward[0] - subject_forward[1], 0.)
        right_gap = max(subject_right[0] - target_right[1], target_right[0] - subject_right[1], 0.)
        forward_overlap = forward_gap <= .01
        right_overlap = right_gap <= .01
        forward_offset = (sum(subject_forward) - sum(target_forward)) / 2
        right_offset = (sum(subject_right) - sum(target_right)) / 2
        actual_overlap = footprint(subject).intersection(footprint(target)).area > 1e-3
        if actual_overlap:
            return "重叠"
        if forward_overlap and right_overlap:
            angle = math.degrees(math.atan2(right_offset, forward_offset)) % 360
            return direction_names[round(angle / 45) % 8]
        if forward_overlap:
            return "右侧" if right_offset > 0 else "左侧"
        if right_overlap:
            return "前方" if forward_offset > 0 else "后方"
        # For diagonal separations, classify the gap direction instead of the
        # centres, so a wide or rotated item cannot be assigned to the wrong side.
        forward_sign = 1 if subject_forward[0] >= target_forward[1] else -1
        right_sign = 1 if subject_right[0] >= target_right[1] else -1
        diagonal = {(1, 1): 1, (1, -1): 7, (-1, 1): 3, (-1, -1): 5}
        return direction_names[diagonal[(forward_sign, right_sign)]]

    for index, subject in enumerate(items):
        for target in items[index + 1:]:
            if subject.get("locked") and target.get("locked"):
                continue
            forward, right = target_axes(target)
            side = relation_side(subject, target, forward, right)
            gap = footprint(subject).distance(footprint(target))
            gap_band = ("overlap" if gap <= .025 else "very_near" if gap <= .10 else "near" if gap <= .30
                        else "usable" if gap <= .60 else "wide" if gap <= 1.0 else "far")
            features[("relation", subject["id"], target["id"])] = (side, gap_band)
    return features


def _signature_hash(features):
    normalized = [[list(key), value] for key, value in sorted(features.items())]
    payload = json.dumps(normalized, ensure_ascii=False, separators=(",", ":"))
    return sha1(payload.encode("utf-8")).hexdigest()[:12]


def _diversity_distance(first, second):
    keys = first.keys() | second.keys()
    return sum(first.get(key) != second.get(key) for key in keys)


def _distinct_candidate_count(candidates):
    return len({candidate.get("_diversity_hash") for candidate in candidates})


def _candidate_search_full(candidates, requested_count, pool_limit, return_pool=False):
    """Continue past coordinate variants until enough layouts differ structurally."""
    if return_pool:
        return len(candidates) >= min(24, pool_limit * 4)
    return _distinct_candidate_count(candidates) >= requested_count


def _diversity_reason(first, second, scene):
    labels = {item["id"]: item["label"] for item in scene["items"]}
    preferred = ["relation", "facing", "anchor"]
    changed = []
    for kind in preferred:
        for key in sorted(first.keys() | second.keys()):
            if key[0] != kind or first.get(key) == second.get(key):
                continue
            if kind == "relation":
                side, gap_band = second[key]
                gap_name = {"overlap": "重叠", "very_near": "紧凑", "near": "较近",
                            "usable": "常用间距", "wide": "宽松", "far": "较远"}.get(gap_band, gap_band)
                changed.append(f"{labels.get(key[1], key[1])}位于{labels.get(key[2], key[2])}{side}（{gap_name}）")
            elif kind == "facing":
                direction = ("北", "东北", "东", "东南", "南", "西南", "西", "西北")
                changed.append(f"{labels.get(key[1], key[1])}朝向{direction[int(second[key]) % 8]}")
            elif kind == "anchor":
                walls, band, corner = second[key]
                if corner is not None:
                    changed.append(f"{labels.get(key[1], key[1])}位于{corner}")
                elif walls:
                    changed.append(f"{labels.get(key[1], key[1])}{'、'.join(walls)}墙（{band}）")
                else:
                    changed.append(f"{labels.get(key[1], key[1])}转为房间内侧")
            if len(changed) >= 2:
                return changed
    return changed


def _select_diverse(candidates, count, scene):
    """Keep the strongest candidate first, then require a meaningful difference."""
    if not candidates:
        return []
    for candidate in candidates:
        candidate["_diversity_features"] = _diversity_features(candidate["scene"])
        candidate["_diversity_hash"] = _signature_hash(candidate["_diversity_features"])
    remaining = sorted(candidates, key=lambda candidate: candidate["score"], reverse=True)
    selected = [remaining.pop(0)]
    while remaining and len(selected) < count:
        eligible = [candidate for candidate in remaining
                    if all(candidate["_diversity_hash"] != chosen["_diversity_hash"] for chosen in selected)]
        if not eligible:
            break
        next_candidate = max(eligible, key=lambda candidate: (
            sum(_diversity_distance(candidate["_diversity_features"], chosen["_diversity_features"])
                for chosen in selected), candidate["score"]))
        previous = selected[-1]
        reasons = _diversity_reason(previous["_diversity_features"], next_candidate["_diversity_features"], scene)
        next_candidate["diversity"] = {"signature": next_candidate["_diversity_hash"],
                                       "differentFrom": previous["id"], "reasons": reasons}
        if reasons:
            next_candidate["summary"] += "方案差异：" + "；".join(reasons) + "。"
        selected.append(next_candidate)
        remaining.remove(next_candidate)
    if selected:
        first = selected[0]
        first["diversity"] = {"signature": first["_diversity_hash"], "differentFrom": None, "reasons": []}
    for candidate in selected:
        candidate.pop("_diversity_features", None)
        candidate.pop("_diversity_hash", None)
    return selected


def _generate_supported_layouts(scene, mode, count, seed, pool_limit=None, return_pool=False):
    """Search floor furniture, then carry each box with its supporting surface."""
    children = [item for item in scene["items"] if item.get("supportId")]
    errors = support_errors(scene)
    if errors:
        return {"baseVersion": scene.get("version", 0), "candidates": [], "diagnostics": {"message": "请先修正箱子的台面承托关系。", "supportIssues": errors}}
    child_ids = {item["id"] for item in children}
    by_id = {item["id"]: item for item in scene["items"]}
    base = deepcopy(scene)
    base["items"] = [item for item in base["items"] if item["id"] not in child_ids]
    for item in base["items"]:
        if any(child.get("locked") and child["supportId"] == item["id"] for child in children):
            item["locked"] = True
    base["preferences"] = [pref for pref in base.get("preferences", []) if pref["itemId"] not in child_ids and pref.get("targetId") not in child_ids]
    requested_count = count
    pool_limit = pool_limit or _candidate_pool_size(count)
    response = generate_layouts(base, mode, pool_limit, seed, _pool_limit=pool_limit, _return_candidate_pool=True)
    accepted = []
    for candidate in response["candidates"]:
        proposed = candidate["scene"]
        parents = {item["id"]: item for item in proposed["items"]}
        for item in parents.values():
            item["locked"] = by_id[item["id"]].get("locked", False)
        for original in children:
            child = deepcopy(original)
            before, after = by_id[child["supportId"]], parents[child["supportId"]]
            if all(before.get(key, 0) == after.get(key, 0) for key in ("x", "z", "rotation")):
                parents[child["id"]] = child
                continue
            angle, turn = math.radians(before.get("rotation", 0)), math.radians(after.get("rotation", 0))
            dx, dz = child["x"] - before["x"], child["z"] - before["z"]
            lx, lz = math.cos(angle) * dx - math.sin(angle) * dz, math.sin(angle) * dx + math.cos(angle) * dz
            child.update(x=after["x"] + math.cos(turn) * lx + math.sin(turn) * lz,
                         z=after["z"] - math.sin(turn) * lx + math.cos(turn) * lz,
                         rotation=(child.get("rotation", 0) + after.get("rotation", 0) - before.get("rotation", 0)) % 360)
            parents[child["id"]] = child
        proposed["items"] = [parents[item["id"]] for item in scene["items"]]
        proposed["preferences"] = deepcopy(scene.get("preferences", []))
        assert_invariants(scene, proposed)
        validation, requirements = validate_scene(proposed), evaluate_layout_requirements(proposed)
        functional = evaluate_functional_spaces(proposed)
        if (not validation["valid"] or not requirements["satisfied"] or not functional["satisfied"]
                or not evaluate_functional_spaces(proposed, scene)["satisfied"]):
            continue
        candidate.update(validation=validation, requirements=requirements, functionalSpaces=functional,
                         summary=f"保留全部 {len(scene['items'])} 件物品，收纳箱随承托家具一起移动；通过高度、台面和空间检查。")
        accepted.append(candidate)
    if return_pool:
        selected = accepted[:min(24, pool_limit * 4)]
        distinct_count = len({_signature_hash(_diversity_features(candidate["scene"])) for candidate in selected})
    else:
        selected = _select_diverse(accepted, requested_count, scene)
        distinct_count = len({candidate["diversity"]["signature"] for candidate in selected})
    response["candidates"] = selected
    selected = response["candidates"]
    response["diversity"] = {"requestedCount": requested_count, "poolTarget": pool_limit, "poolCount": len(accepted),
                             "distinctCount": distinct_count,
                             "returnedCount": len(selected), "achieved": len(selected) >= requested_count}
    template_diagnostics = response["diagnostics"].setdefault(
        "functionalTemplates", {"attempts": 0, "accepted": 0, "poolAccepted": 0, "poolTarget": pool_limit})
    template_diagnostics["accepted"] = sum(
        candidate.get("provenance", {}).get("initialization") == "functional_group_template"
        for candidate in selected)
    if not accepted:
        response["diagnostics"]["message"] = "未找到同时满足台面承托、上方空间和布局要求的候选。"
    elif not return_pool:
        response["diagnostics"]["message"] = f"经过台面承托与空间检查，找到{len(selected)}种位置关系、朝向或靠墙位置不同的方案。"
        if len(selected) < requested_count:
            response["diagnostics"]["message"] += "没有用相似方案补足数量。"
    response["diagnostics"]["diversity"] = response["diversity"]
    return response


def generate_layouts(scene: dict, mode="hybrid", count=3, seed=42, *, _pool_limit=None, _return_candidate_pool=False):
    if mode == 'constraints':
        from .constraints import generate
        return generate(scene,count,seed)
    if mode == "instructscene":
        from .instructscene.provider import generate
        return generate(scene, count, seed)
    requested_count = count
    pool_limit = _pool_limit or _candidate_pool_size(count)
    if len(scene["items"]) <= MAX_GENERATION_ITEMS and any(item.get("supportId") for item in scene["items"]):
        return _generate_supported_layouts(scene, mode, requested_count, seed, pool_limit, _return_candidate_pool)
    started = time.monotonic()
    rng = random.Random(seed)
    candidates = []
    fingerprints = set()
    rejected = {"geometry": 0, "requirements": 0, "functionalRelations": 0, "functionalSpaces": 0, "placementFailed": 0, "model": 0}
    budget = None
    has_spatial_requirements = any(preference.get("required") and preference["kind"] in EXPLICIT_SPATIAL_KINDS
                                  for preference in scene.get("preferences", []))
    has_relative_preferences = any(preference["kind"] in {"relative_position", "face_item"}
                                   for preference in scene.get("preferences", []))
    # Keep arbitrary imports editable, but bound a single search request.
    if len(scene["items"]) > MAX_GENERATION_ITEMS:
        return {"baseVersion": scene.get("version", 0), "candidates": [], "diagnostics": {"message": f"单次自动布局最多支持{MAX_GENERATION_ITEMS}件家具，当前有{len(scene['items'])}件。请分房间或减少本次参与物品；系统未自动删除。", "generationItemLimit": MAX_GENERATION_ITEMS, "elapsedSeconds": 0}}
    locked_scene = deepcopy(scene)
    locked_scene["items"] = [i for i in scene["items"] if i.get("locked")]
    locked_check = validate_scene(locked_scene, check_access=False)
    status = learning_status()
    diagnostics = {"modelStatus": status, "seed": seed, "attempts": 0, "modelProposals": 0, "rawModelAccepted": 0, "repairedModelAccepted": 0, "rejected": rejected, "searchLimits": {"items": MAX_GENERATION_ITEMS, "seconds": SEARCH_SECONDS, "placementChecks": SEARCH_PLACEMENT_CHECKS}, "message": "", "limitations": ["候选必须通过独立占地、门口及近似可达性检查", "多样性按家具位置关系、朝向及房间锚点筛选", "未找到候选不能证明所有数学可能性都无解；请调整条件后重试"]}
    mesh_items = [item["id"] for item in scene["items"] if str(item.get("assetUrl") or "").startswith("/uploads/")]
    if mesh_items:
        diagnostics["meshCollision"] = {"itemIds": mesh_items, "search": "conservative_footprint", "finalValidation": "original_mesh",
                                        "note": "搜索时保守避开GLB占地重叠，候选仍用原网格复核；可能漏掉可穿插的紧凑摆法。"}
    if not locked_check["valid"]:
        reasons = "；".join(issue["message"] for issue in locked_check["issues"] if issue["severity"] == "error")
        diagnostics.update(message="锁定家具未通过空间检查：" + reasons + " 请先修正或明确解锁。", lockedIssues=locked_check["issues"])
        return {"baseVersion": scene.get("version", 0), "candidates": [], "diagnostics": diagnostics}
    original_requirements = evaluate_layout_requirements(scene)
    diagnostics["requirements"] = original_requirements
    diagnostics["functionalRelations"] = evaluate_bedside_groups(scene, scene)
    diagnostics["functionalSpaces"] = evaluate_functional_spaces(scene)
    locked_ids = {item["id"] for item in scene["items"] if item.get("locked")}
    item_ids = {item["id"] for item in scene["items"]}
    def blocked_requirement(check):
        kind = check["kind"]
        if kind in {"open_center", "clear_door"}:
            return any(key in locked_ids for key in check.get("blockers", [])) or not check.get("insideRoom", True)
        if kind == "center_item":
            return check["itemId"] in locked_ids
        item_id, target_id = check["itemId"], check.get("targetId")
        if kind == "relative_position":
            return item_id in locked_ids or target_id not in item_ids
        if kind == "face_item":
            return item_id in locked_ids or target_id not in item_ids
        if kind in ("bedside", "vanity_seating"):
            return (item_id in locked_ids and target_id in locked_ids) or target_id not in item_ids
        if item_id in locked_ids:
            return True
        if kind == "near_wall":
            return not matching_wall_segments(scene["room"], {"wall": check.get("requestedWall")})
        return not matching_windows(scene["room"], check)

    blocked_requirements = [check for check in original_requirements["unsatisfied"] if blocked_requirement(check)]
    if blocked_requirements:
        diagnostics["message"] = "未找到同时满足明确要求的布局：" + "；".join(check["message"] for check in blocked_requirements)
        blocking_ids = {item_id for check in blocked_requirements for item_id in check.get("blockers", []) if item_id in locked_ids}
        if blocking_ids:
            labels = "、".join(item["label"] for item in scene["items"] if item["id"] in blocking_ids)
            diagnostics["message"] += f"{labels}已锁定且占用了要求留空的区域，请先明确解锁或调整要求。"
        if any(check["itemId"] in locked_ids for check in blocked_requirements):
            diagnostics["message"] += "相关家具已锁定，请先解锁或调整要求。"
        return {"baseVersion": scene.get("version", 0), "candidates": [], "diagnostics": diagnostics}
    if mode == "model" and not _available(status):
        diagnostics["message"] = "尚无可用训练模型。模型模式不会使用规则冒充模型结果；可选择规则模式。"
        return {"baseVersion": scene.get("version", 0), "candidates": [], "diagnostics": diagnostics}
    # Validation and schema preprocessing are deterministic request overhead,
    # not search. Start the placement budget only after those checks so a busy
    # process cannot consume the entire candidate budget before trying a pose.
    budget = SearchBudget()
    diagnostics['searchLimits']['effectiveSeconds']=round(max(0.,budget.deadline-time.monotonic()),3)
    diagnostics['searchLimits']['sharedHouseDeadline']=_SEARCH_DEADLINE.get() is not None

    def accept(proposed, actual_method):
        if proposed is None:
            return False
        assert_invariants(scene, proposed)
        check = validate_scene(proposed)
        if not check["valid"]:
            rejected["geometry"] += 1
            if check.get("wallAppliances", {}).get("unsatisfied"):
                diagnostics["lastUnsatisfiedWallAppliances"] = check["wallAppliances"]["unsatisfied"]
            return False
        requirements = evaluate_layout_requirements(proposed)
        if not requirements["satisfied"]:
            rejected["requirements"] += 1
            diagnostics["lastUnsatisfiedRequirements"] = requirements["unsatisfied"]
            return False
        relations = evaluate_bedside_groups(proposed, scene)
        if not relations["satisfied"]:
            rejected["functionalRelations"] += 1
            diagnostics["lastUnsatisfiedFunctionalRelations"] = relations["unsatisfied"]
            return False
        vanity_seating = evaluate_vanity_seating(proposed)
        if not vanity_seating["satisfied"]:
            rejected["functionalRelations"] += 1
            diagnostics["lastUnsatisfiedVanitySeating"] = vanity_seating["unsatisfied"]
            return False
        functional = evaluate_functional_spaces(proposed, scene)
        repairs = []
        if mode != "model" and actual_method != "model" and functional["unsatisfied"]:
            proposed, functional, repairs = repair_functional_spaces(proposed, scene, budget)
            if repairs:
                check = validate_scene(proposed)
                requirements = evaluate_layout_requirements(proposed)
                relations = evaluate_bedside_groups(proposed, scene)
                vanity_seating = evaluate_vanity_seating(proposed)
        if not functional["satisfied"]:
            rejected["functionalSpaces"] += 1
            diagnostics["lastUnsatisfiedFunctionalSpaces"] = functional["unsatisfied"]
            return False
        # The page and a reopened scene validate without the input scene.
        # Do not return a candidate whose displayed checks would then fail.
        functional = evaluate_functional_spaces(proposed)
        if not functional["satisfied"]:
            rejected["functionalSpaces"] += 1
            diagnostics["lastUnsatisfiedFunctionalSpaces"] = functional["unsatisfied"]
            return False
        fingerprint = _fingerprint(proposed)
        if fingerprint in fingerprints:
            return False
        diversity_features = _diversity_features(proposed)
        diversity_hash = _signature_hash(diversity_features)
        if not _return_candidate_pool and sum(candidate.get("_diversity_hash") == diversity_hash
                                               for candidate in candidates) >= 2:
            # Keep a couple of high-quality examples per arrangement while
            # ensuring jitter variants cannot consume the bounded search pool.
            return False
        quality = layout_quality(proposed)
        preferences = preference_penalty(proposed, scene)
        # A candidate must first pass hard geometry checks. This soft score
        # ranks common arrangement cues; it is not a design-quality probability.
        total_penalty = preferences + quality["penalty"] + functional["penalty"]
        score = round(100 / (1 + total_penalty), 2)
        candidates.append({"id": uuid.uuid4().hex[:12], "scene": proposed, "validation": check, "score": score, "mode": actual_method, "summary": f"{len(proposed['items'])}件家具全部保留，{sum(i.get('locked', False) for i in proposed['items'])}件保持锁定；通过占地与入口近似检查。"})
        candidates[-1]["quality"] = {
            "penalty": round(quality["penalty"], 4),
            "components": quality["components"],
            "preferencePenalty": round(preferences, 4),
            "functionalPenalty": functional["penalty"],
        }
        candidates[-1]["requirements"] = requirements
        candidates[-1]["functionalRelations"] = relations
        candidates[-1]["vanitySeating"] = vanity_seating
        candidates[-1]["functionalSpaces"] = functional
        candidates[-1]["functionalRepair"] = repairs
        candidates[-1]["summary"] += f"功能空间检查 {functional['passed']}/{functional['total']} 项通过。"
        if repairs:
            candidates[-1]["summary"] += "已修正家具搭配位置，并重新核验空间与文字要求。"
        if relations["warnings"]:
            candidates[-1]["summary"] += "锁定的床头柜仍有床头位置问题，未自动移动；请查看功能关系提示。"
        requested_ids = {preference["itemId"] for preference in scene.get("preferences", []) if preference.get("required")}
        if requested_ids:
            before = {item["id"]: item for item in scene["items"]}
            moved = [item for item in proposed["items"]
                     if math.dist((item["x"], item["z"]), (before[item["id"]]["x"], before[item["id"]]["z"])) > .02
                     or abs((item.get("rotation", 0) - before[item["id"]].get("rotation", 0) + 180) % 360 - 180) > 1]
            other_moved = [item for item in moved if item["id"] not in requested_ids]
            candidates[-1]["changes"] = {"movedItemIds": [item["id"] for item in moved],
                                          "otherMovedItemIds": [item["id"] for item in other_moved]}
            candidates[-1]["summary"] += "已逐项核验明确提出的空间要求。"
            if other_moved:
                candidates[-1]["summary"] += "为完成布置，同时调整了未锁定的" + "、".join(item["label"] for item in other_moved) + "。"
            else:
                candidates[-1]["summary"] += "未提及的家具保持原位。"
        candidates[-1]["_diversity_features"] = diversity_features
        candidates[-1]["_diversity_hash"] = diversity_hash
        fingerprints.add(fingerprint)
        return True

    if mode in ("rules", "hybrid") and (scene.get("roomGoals") or (not has_spatial_requirements and not has_relative_preferences)):
        diagnostics["functionalTemplates"] = {"attempts": 0, "accepted": 0, "poolAccepted": 0, "poolTarget": pool_limit}
        template_limit = min(24, pool_limit * (4 if _return_candidate_pool else 3))
        for _ in range(min(template_limit + 2, 28)):
            if _candidate_search_full(candidates, requested_count, pool_limit, _return_candidate_pool) or not budget.take():
                break
            diagnostics["attempts"] += 1
            diagnostics["functionalTemplates"]["attempts"] += 1
            proposed = functional_template(scene, rng, budget)
            if accept(proposed, "rules"):
                diagnostics["functionalTemplates"]["poolAccepted"] += 1
                candidates[-1]["provenance"] = {"initialization": "functional_group_template",
                    "layoutNetwork": False, "geometricRepair": False, "functionalGroups": True}
                candidates[-1]["summary"] += "本次按床与床头柜、桌椅等功能组搜索摆放，使用规则模板，未运行布局网络。"

    if mode == "hybrid" and (has_spatial_requirements or has_relative_preferences or scene.get("roomGoals")):
        # The denoiser was trained on whole bedrooms, without window requests.
        # A local explicit edit must not first perturb unrelated furniture.
        diagnostics["explicitRequirementSearch"] = {"used": True, "layoutNetwork": False,
                                                     "reason": "明确空间要求使用优先保留未提及家具的约束搜索；未先运行全屋布局网络。"}
    needs_more_models = (not _candidate_search_full(candidates, requested_count, pool_limit, _return_candidate_pool)
                         if mode == "model" else len(candidates) < requested_count)
    if mode in ("model", "hybrid") and needs_more_models and _available(status) and not (
            mode == "hybrid" and (has_spatial_requirements or has_relative_preferences or scene.get("roomGoals"))):
        module = importlib.import_module("roomwise.learning")
        for trial in range(min(pool_limit + 2, 5)):
            if not budget.take():
                break
            diagnostics["attempts"] += 1
            try:
                # Pure model experiments must not secretly receive a rule-built
                # layout. Only hybrid may use the search to initialise attempts.
                initialization = "user_scene"
                input_scene = deepcopy(scene)
                if trial > 0 and mode == "hybrid":
                    input_scene = rule_candidate(scene, rng, budget=budget)
                    initialization = "rules_search"
                elif trial > 0:
                    initialization = "jittered_user_scene"
                    for item in input_scene["items"]:
                        if not item.get("locked"):
                            item["x"] += rng.uniform(-.15, .15)
                            item["z"] += rng.uniform(-.15, .15)
                if input_scene is None:
                    continue
                refined = module.refine_scene(input_scene, iterations=3)
                proposed = _sanitize_model_output(scene, refined)
                diagnostics["modelProposals"] += 1
                accepted = accept(proposed, "model")
                if accepted:
                    diagnostics["rawModelAccepted"] += 1
                    candidates[-1]["provenance"] = {"initialization": initialization, "layoutNetwork": True, "geometricRepair": False}
                    if initialization == "rules_search":
                        candidates[-1]["summary"] += "模型以规则布局为初始化，此后未进行几何修复。"
                elif mode == "hybrid":
                    # Geometry repair remains an explicit algorithm stage, not
                    # a raw model success. Prefer changes near the ML proposal.
                    repaired = rule_candidate(proposed, rng, anchor_strength=2.5, budget=budget)
                    if accept(repaired, "hybrid"):
                        diagnostics["repairedModelAccepted"] += 1
                        changes = [math.hypot(a["x"] - b["x"], a["z"] - b["z"]) for a, b in zip(proposed["items"], repaired["items"])]
                        candidates[-1]["repair"] = {"totalPositionChangeMeters": round(sum(changes), 3), "method": "constrained_geometric_search"}
                        candidates[-1]["provenance"] = {"initialization": initialization, "layoutNetwork": True, "geometricRepair": True}
                        candidates[-1]["summary"] += "模型建议经过几何规则修复，并非模型独立通过。"
            except Exception as exc:
                rejected["model"] += 1
                diagnostics["modelError"] = f"{type(exc).__name__}: {str(exc)[:180]}"
            if _candidate_search_full(candidates, requested_count, pool_limit, _return_candidate_pool):
                break
    if mode in ("rules", "hybrid") and not _candidate_search_full(candidates, requested_count, pool_limit, _return_candidate_pool):
        attempts = max(10, min(36, pool_limit * 6))
        for _ in range(attempts):
            if _candidate_search_full(candidates, requested_count, pool_limit, _return_candidate_pool) or not budget.take():
                break
            diagnostics["attempts"] += 1
            proposed = rule_candidate(scene, rng, budget=budget)
            if proposed is None:
                rejected["placementFailed"] += 1
                continue
            if accept(proposed, "rules") and (has_spatial_requirements or has_relative_preferences):
                candidates[-1]["provenance"] = {"initialization": "user_scene", "layoutNetwork": False,
                                                 "geometricRepair": False, "constraintSearch": True}
                candidates[-1]["summary"] += "本次使用空间约束搜索，包含所需的桌椅成组处理，未运行布局网络。"
    if not candidates and mode != "model" and validate_scene(scene)["valid"]:
        accept(deepcopy(scene), "current")
    candidates.sort(key=lambda c: c["score"], reverse=True)
    pool_count = len(candidates)
    if candidates:
        diagnostics["message"] = f"已找到{len(candidates)}个通过检查的候选；分数只表示定义的布局偏好，不代表设计质量概率。"
        if mode == "hybrid" and not _available(status):
            diagnostics["message"] += "当前模型不可用，本次使用规则搜索。"
        elif mode == "hybrid" and (has_spatial_requirements or has_relative_preferences):
            diagnostics["message"] += "为保留未提及家具，本次使用局部空间约束搜索，未运行布局网络。"
    else:
        diagnostics["message"] = "当前条件下未找到通过检查的布局。系统未删除家具、修改尺寸或移动锁定物品；可解锁部分位置或调整家具清单。"
        if any(preference.get("required") for preference in scene.get("preferences", [])):
            diagnostics["message"] = "当前搜索预算内未找到同时满足明确要求与占地、入口检查的布局。未返回违反靠墙、靠窗或朝向要求的替代方案；请检查目标位置空间、锁定家具，或调整要求。"
        if diagnostics.get("lastUnsatisfiedWallAppliances"):
            diagnostics["message"] += "壁挂使用检查：" + "；".join(check["message"] for check in diagnostics["lastUnsatisfiedWallAppliances"][:3])
    if "functionalTemplates" not in diagnostics:
        diagnostics["functionalTemplates"] = {"attempts": 0, "accepted": 0, "poolAccepted": 0, "poolTarget": pool_limit}
    if _return_candidate_pool:
        selected = candidates[:min(24, pool_limit * 4)]
        distinct_count = _distinct_candidate_count(selected)
        for candidate in selected:
            candidate.pop("_diversity_features", None)
            candidate.pop("_diversity_hash", None)
    else:
        selected = _select_diverse(candidates, requested_count, scene)
        distinct_count = len({candidate["diversity"]["signature"] for candidate in selected})
    diagnostics["functionalTemplates"]["accepted"] = sum(
        candidate.get("provenance", {}).get("initialization") == "functional_group_template"
        for candidate in selected)
    diagnostics["diversity"] = {"requestedCount": requested_count, "poolTarget": pool_limit,
                                 "poolCount": pool_count, "distinctCount": distinct_count,
                                 "returnedCount": len(selected), "achieved": len(selected) >= requested_count}
    if candidates and not _return_candidate_pool:
        details = []
        if mode == "hybrid" and not _available(status):
            details.append("本次使用规则搜索")
        elif mode == "hybrid" and (has_spatial_requirements or has_relative_preferences):
            details.append("本次使用局部空间约束搜索，未运行布局网络")
        diagnostics["message"] = f"找到{len(selected)}种位置关系、朝向或靠墙位置不同的可行方案。" + ("" if not details else " " + "；".join(details) + "。")
        if len(selected) < requested_count:
            diagnostics["message"] += "没有用相似方案补足数量。"
    diagnostics["elapsedSeconds"] = round(time.monotonic() - started, 3)
    diagnostics["searchBudgetExhausted"] = budget.exhausted
    if budget.exhausted:
        diagnostics["message"] += "已达到搜索预算；这不表示数学上不存在可行布局。"
    if not selected and diagnostics.get("lastUnsatisfiedFunctionalSpaces"):
        diagnostics["message"] += "功能空间未满足：" + "；".join(c["message"] for c in diagnostics["lastUnsatisfiedFunctionalSpaces"][:3])
    return {"baseVersion": scene.get("version", 0), "candidates": selected, "diagnostics": diagnostics}
