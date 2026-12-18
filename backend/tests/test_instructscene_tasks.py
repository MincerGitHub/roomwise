"""Task expansion tests use the real finite solver, with no neural mock claims."""
from copy import deepcopy
import json
import math
from pathlib import Path
import time

import pytest

from roomwise.schemas import Scene
from roomwise.instructscene.adaptation import complete_scene, partition
from roomwise.instructscene.provider import eligibility, make_task
from roomwise.instructscene.solver import build_domains, cp_solve, make_scene
from roomwise.instructscene.contract import accept
from roomwise.geometry import assert_invariants, footprint, room_polygon
from roomwise.supports import fits_surface
from roomwise.functional_constraints import evaluate_functional_spaces


def item(key, category, x=2., z=2., **changes):
    return {"id": key, "label": key, "category": category, "width": .5, "depth": .4, "height": .6,
            "x": x, "z": z, "rotation": 0., "locked": False, "keep": True, "source": "brought", **changes}


def scene(*items, polygon=None):
    return Scene.model_validate({"id": "expanded", "name": "Test", "version": 0,
        "room": {"width": 5., "depth": 5., "height": 2.7, "polygon": polygon, "door": None},
        "items": list(items), "preferences": []}).model_dump()


def solve(value, seconds=15.):
    pytest.importorskip("ortools")
    task = make_task(value, 59)
    domains, _ = build_domains(task, value, deadline=time.perf_counter()+seconds)
    result = cp_solve(task, value, domains, seconds=seconds)
    assert result["accepted"], result
    proposed = result["scene"]
    assert_invariants(value, proposed)
    assert accept(task, proposed)["accepted"]
    return proposed, task, domains


def test_default_glb_scene_includes_lamp_and_keeps_ac_as_fixed_context():
    value = Scene.model_validate(json.loads((Path(__file__).resolve().parents[2] / "demo/startup-bedroom/scene.json").read_text(encoding="utf-8"))).model_dump()
    assert eligibility(value)["supported"]
    coverage = partition(value)
    assert "lamp-1" in coverage["solverOnlyItemIds"]
    assert "ac-1" in coverage["fixedIds"]
    assert "lamp-1" not in coverage["modelItemIds"]
    assert len(coverage["modelItemIds"]) == 4


@pytest.mark.parametrize("locked", [True, False])
def test_oversize_or_far_native_item_is_preserved_and_assigned_truthfully(locked):
    value = scene(item("big", "cabinet", x=9., width=6., locked=locked), item("desk", "desk"))
    value["room"]["width"] = 10.
    assert eligibility(value)["supported"]
    assert "big" in partition(value)["solverOnlyItemIds"]
    assert make_task(value, 3)["scene"] == value
    movable = scene(item("cabinet", "cabinet", x=9., locked=False))
    movable["room"]["width"] = 10.
    assert "cabinet" in partition(movable)["modelItemIds"]


def test_limit_counts_full_inventory_but_only_twelve_enter_network():
    value = scene(*(item(str(i), "cabinet") for i in range(24)))
    assert eligibility(value)["supported"]
    coverage = partition(value)
    assert len(coverage["modelItemIds"]) == 12
    assert len(coverage["solverOnlyItemIds"]) == 12
    value["items"].append(item("extra", "floor_lamp"))
    assert not eligibility(value)["supported"]


def test_solver_only_room_and_invalid_support_remain_explicit_failures():
    value = scene(item("lamp", "floor_lamp"))
    assert not eligibility(value)["supported"]
    value = scene(item("desk", "desk"), item("box", "storage_box", supportId="desk", y=.9, height=.2))
    assert not eligibility(value)["supported"]


def test_rigid_attachment_rotates_with_parent_and_keeps_metadata_and_elevation():
    value = scene(item("desk", "desk", width=1.4, depth=.8, height=.75),
                  item("box", "storage_box", x=2.25, z=2.1, width=.3, depth=.2, height=.2,
                       y=.75, supportId="desk", photoUrl="https://example.com/box.png"))
    task = make_task(value, 3)
    root = {**value["items"][0], "x": 3., "z": 3., "rotation": 90.}
    moved = complete_scene(task, [root])
    child = moved["items"][1]
    assert math.isclose(child["x"], 3.1) and math.isclose(child["z"], 2.75)
    assert child["y"] == .75 and child["rotation"] == 90.
    assert child["photoUrl"] == value["items"][1]["photoUrl"]
    assert fits_surface(child, root)
    assert_invariants(value, moved)
    assert value["items"][0]["x"] == 2.


def test_locked_child_pins_parent_without_changing_parent_locked_flag():
    value = scene(item("desk", "desk", width=1.4, depth=.8, height=.75),
                  item("box", "storage_box", width=.3, depth=.2, height=.2, y=.75, supportId="desk", locked=True))
    task = make_task(value, 3)
    domains, _ = build_domains(task, value, deadline=time.perf_counter()+4.)
    assert "desk" in task["fixed_ids"]
    assert len(domains) == 1 and len(domains[0]["options"]) == 1
    assert not domains[0]["options"][0][0]["locked"]
    assert make_scene(task, value, [domains[0]["options"][0]]) == value


def test_concave_room_preserves_notch_in_real_solver():
    value = scene(item("cabinet", "cabinet", x=4., z=4.), item("lamp", "floor_lamp", x=4., z=4.),
                  polygon=[[0,0],[5,0],[5,2.5],[2.5,2.5],[2.5,5],[0,5]])
    original = deepcopy(value)
    proposed, _, _ = solve(value)
    assert proposed["room"]["polygon"] == value["room"]["polygon"]
    assert all(room_polygon(value["room"]).covers(footprint(i)) for i in proposed["items"])
    assert value == original


def test_elevated_air_conditioner_does_not_reserve_floor_footprint():
    value = scene(item("cabinet", "cabinet", x=2., z=.2, width=.8, depth=.4, height=.8, locked=True),
                  item("ac", "air_conditioner", x=2., z=.1, width=.8, depth=.2, height=.3, y=2.1))
    proposed, _, _ = solve(value)
    assert proposed == value


def test_supported_box_does_not_become_a_floor_obstacle():
    value = scene(item("desk", "desk", width=1.4, depth=.8, height=.75),
                  item("box", "storage_box", width=.3, depth=.2, height=.2, y=.75, supportId="desk"))
    proposed, _, _ = solve(value)
    assert len(proposed["items"]) == 2
    assert fits_surface(proposed["items"][1], proposed["items"][0])


def test_dining_table_groups_all_seats():
    value = scene(item("table", "table", width=1.2, depth=.8, height=.75),
                  item("chair1", "chair", z=2.7, width=.48, depth=.5, height=.85, rotation=180.),
                  item("chair2", "chair", z=1.3, width=.48, depth=.5, height=.85, rotation=0.))
    proposed, task, _ = solve(value)
    assert task["functional_groups"] == [{"kind": "work", "ids": ["table", "chair1", "chair2"]}]
    checks = evaluate_functional_spaces(proposed, value)
    assert all(c["satisfied"] for c in checks["checks"] if c["kind"] in {"work_position", "chair_pullout"})


def test_required_center_is_enforced_during_domain_construction():
    value = scene(item("desk", "desk", x=.5, z=.5, width=1.2, depth=.6, height=.75),
                  item("lamp", "floor_lamp", x=4., z=4.))
    value["roomGoals"] = [{"kind": "center_item", "itemId": "desk"}]
    proposed, _, domains = solve(value)
    assert domains[0]["options"]
    assert math.dist((proposed["items"][0]["x"], proposed["items"][0]["z"]), (2.5, 2.5)) <= .150001


def test_explicit_bedside_lamp_moves_with_bed_without_changing_category():
    value = scene(item("bed", "double_bed", width=1.8, depth=2., height=.6),
                  item("lamp", "floor_lamp", x=.5, z=.5, width=.35, depth=.35, height=1.5))
    value["preferences"] = [{"kind": "bedside", "itemId": "lamp", "targetId": "bed",
                             "side": "right", "required": True}]
    proposed, task, _ = solve(value)
    assert task["functional_groups"] == [{"kind": "bed", "ids": ["bed", "lamp"]}]
    assert proposed["items"][1]["category"] == "floor_lamp"
    assert proposed["items"][1]["id"] not in task["model_item_ids"]


def test_diagonal_boundary_is_used_instead_of_bounding_rectangle():
    value = scene(item("cabinet", "cabinet", x=4., z=4.),
                  polygon=[[0,0],[5,0],[5,1],[1,5],[0,5]])
    proposed, _, _ = solve(value)
    assert all(room_polygon(value["room"]).covers(footprint(i)) for i in proposed["items"])


@pytest.mark.parametrize('rotation',[0.,90.,37.])
def test_locked_coffee_table_anchors_movable_sofa_without_changing_it(rotation):
    value=scene(item('sofa','sofa',x=4.5,z=4.5,width=1.8,depth=.8,height=.8,rotation=127.),
                item('coffee','coffee_table',x=2.5,z=2.5,width=.9,depth=.5,height=.4,
                     rotation=rotation,locked=True))
    before=deepcopy(value)
    task=make_task(value,59)
    domains,_=build_domains(task,value,deadline=time.perf_counter()+8.)
    group=next(d for d in domains if d['spec']['kind']=='lounge')
    assert group['options']
    assert all(option[1]==before['items'][1] for option in group['options'])
    assert any(abs(option[0]['rotation']-rotation)<1e-6 for option in group['options'])
    proposed,_,_=solve(value)
    assert proposed['items'][1]==before['items'][1]
    assert value==before


def test_fixed_reference_coffee_table_keeps_metadata_without_user_lock():
    from roomwise.instructscene.solver import group_variants,locked_lounge_anchors,unary_ok
    value=scene(item('sofa','sofa',width=1.8,depth=.8,height=.8),
                item('coffee','coffee_table',x=2.5,z=2.5,width=.9,depth=.5,height=.4,rotation=37.))
    task=make_task(value,17);task['fixed_ids']=['coffee']
    by_id={i['id']:i for i in value['items']};spec={'kind':'lounge','ids':['sofa','coffee']}
    poses=list(locked_lounge_anchors(by_id['sofa'],by_id['coffee']))
    groups=[group_variants(spec,pose,by_id,task)[0] for pose in poses]
    assert any(unary_ok(task,g) for g in groups)
    assert all(g[1]==by_id['coffee'] and not g[1]['locked'] for g in groups)
