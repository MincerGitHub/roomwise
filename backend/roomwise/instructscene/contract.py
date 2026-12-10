"""Finite domain contract adapted from our validated v3/v4 trials.

Application preferences keep furniture-local semantics. Graph hints supplied to
InstructScene are proposals only, never substitutes for these authoritative checks.
"""
from copy import deepcopy
import math
from roomwise.schemas import Scene
from roomwise.geometry import footprint, search_placement_errors as placement_errors, room_polygon, assert_invariants
from roomwise.house_validation import validate_room, room_passes
from roomwise.window_constraints import evaluate_layout_requirements
from roomwise.bedside_constraints import evaluate_bedside_groups
from roomwise.functional_constraints import evaluate_functional_spaces
from .adaptation import complete_scene


def canonical_scene(scene):
    return Scene.model_validate(scene).model_dump()


def partial_requirements(task, items):
    root_ids = {item["id"] for item in items}
    completed = complete_scene(task, items)
    items = [i for i in completed["items"] if i["id"] in root_ids or i.get("supportId") in root_ids]
    ids = {item["id"] for item in items}
    scene = {**task["scene"], "items": items,
             "roomGoals": [goal for goal in task["scene"].get("roomGoals", [])
                           if goal["kind"] != "center_item" or goal["itemId"] in ids],
             "preferences": [p for p in task["scene"].get("preferences", [])
                             if p["itemId"] in ids and (not p.get("targetId") or
                             p["targetId"] in ids or p["kind"] in {"near_window", "face_window"})]}
    if not evaluate_layout_requirements(scene)["satisfied"]:
        return False
    return evaluate_bedside_groups(scene, task["scene"])["satisfied"]


def check_task(task, scene):
    try:
        assert_invariants(task["scene"], scene)
        checks = validate_room(scene)
        valid = (room_passes(checks) and evaluate_bedside_groups(scene, task["scene"])["satisfied"]
                 and evaluate_functional_spaces(scene, task["scene"])["satisfied"])
        return {"accepted": valid, "checks": checks,
                "errors": [i for i in checks["issues"] if i["severity"] == "error"]}
    except (ValueError, KeyError) as exc:
        return {"accepted": False, "errors": [{"type": "invariants", "message": str(exc)}]}


def movement(before, after):
    if after is None:
        return None
    old = {i["id"]: i for i in before["items"]}
    return {"distance_m": sum(math.hypot(i["x"]-old[i["id"]]["x"], i["z"]-old[i["id"]]["z"]) for i in after["items"])}


def local_position(anchor,lx,lz):
    r=math.radians(anchor['rotation']);c,s=math.cos(r),math.sin(r)
    return anchor['x']+c*lx+s*lz,anchor['z']-s*lx+c*lz


def functional_check(task, scene):
    ready = {key for group in task.get('functional_groups', []) if group['kind'] != 'bed' for key in group['ids']}
    bed_ids = {group['ids'][0] for group in task.get('functional_groups', []) if group['kind'] == 'bed'}
    result = evaluate_functional_spaces(scene, task['scene'])
    checks = [check for check in result['checks']
              if (check['kind'] in {'work_position', 'chair_pullout', 'sofa_coffee'}
                  and set(check['itemIds']) <= ready)
              or (check['kind'] == 'bed_side_access' and check['itemId'] in bed_ids)]
    unsatisfied = [check for check in checks if check.get('blocking', check.get('required', False))
                   and not check['satisfied']]
    warnings = [check for check in checks if not check.get('blocking', check.get('required', False))
                and not check['satisfied']]
    return {'satisfied': not unsatisfied, 'checks': checks, 'unsatisfied': unsatisfied,
            'warnings': warnings,
            'note': 'Declared functional constraints block; default use-space suggestions rank candidates, as in the formal application.'}


def accept(task,scene):
    base=check_task(task,scene)
    function=functional_check(task,scene)
    return {'accepted':base['accepted'] and function['satisfied'],'base':base,'functional':function}


def groups_for(task):
    used=set();groups=[];items={i['id']:i for i in task['scene']['items']}
    for spec in task.get('functional_groups',[]):
        ids=spec['ids']
        if any(i in used or i not in items for i in ids):raise ValueError('Overlapping or missing functional group')
        used.update(ids);groups.append(spec)
    groups.extend({'kind':'single','ids':[i['id']]} for i in task['scene']['items'] if i['id'] not in used and not i.get('supportId'))
    return groups
