from copy import deepcopy

import pytest

from roomwise.catalog import CATALOG
from roomwise.geometry import assert_invariants
from roomwise.house_example import house_example_scene
from roomwise.house_layout import assert_house_invariants, generate_scoped_layouts
from roomwise.relative_constraints import evaluate_relative_position, relative_position_placements
from roomwise.supports import wall_mount_errors
from roomwise.wall_appliance_constraints import window_conflicts
from roomwise.window_clearance import storage_window_conflicts
from roomwise.commands import apply_command
from roomwise.command_service import interpret_command
from roomwise.schemas import Scene
from roomwise.window_constraints import evaluate_layout_requirements


def television():
    return {**deepcopy(next(i for i in CATALOG if i["category"] == "wall_tv")),
            "id": "tv-1", "x": 2., "z": 4.579, "y": 1.3, "depth": .042, "height": .687,
            "rotation": 180., "locked": False, "keep": False, "source": "brought"}


def viewing_scene():
    return Scene.model_validate({'id':'opposite-test','name':'Test','room':{'width':5,'depth':5,'height':2.7,
        'door':None,'windows':[]},'items':[
        {'id':'sofa','label':'Hunyuan·灰色双人沙发','category':'sofa','width':1.9,'depth':.8,'height':.85,
         'x':2,'z':2,'rotation':0,'locked':False},
        {**television(),'x':2.,'z':4.959,'rotation':180.}], 'preferences':[]}).model_dump()


@pytest.mark.parametrize('text',['电视放在沙发对面','把电视机摆到沙发的正对面','壁挂电视放在沙发前方'])
def test_opposite_instruction_is_deterministic_and_preserves_reference(monkeypatch,text):
    monkeypatch.setattr('roomwise.command_service.language_status',lambda:{'enabled':True})
    monkeypatch.setattr('roomwise.command_service.plan_command',lambda *args:pytest.fail('clear TV instruction called language API'))
    source=viewing_scene();before=deepcopy(source)
    result=interpret_command(source,text)
    assert result['action']=='generate',result
    pref=next(p for p in result['scene']['preferences'] if p['kind']=='relative_position')
    assert pref['required'] and pref['direction']=='front' and pref['targetId']=='sofa'
    assert result['scene']['items']==before['items'] and source==before


def test_side_view_can_be_visible_but_must_not_satisfy_opposite_request():
    source=viewing_scene();sofa,tv=source['items']
    sofa.update(x=4.1,z=2.,rotation=90.)
    tv.update(x=4.959,z=2.8,rotation=270.)
    pref={'kind':'relative_position','itemId':tv['id'],'targetId':sofa['id'],'direction':'front','required':True}
    check=evaluate_relative_position(tv,sofa,pref)
    # The old gap / overlap test accepted this oblique side view.
    assert check['metrics']['gapMeters']>0 and check['metrics']['lateralOverlapMeters']>.12
    assert check['metrics']['viewerAngularErrorDegrees']>20
    assert not check['satisfied']
    source['preferences']=[pref]
    assert not evaluate_layout_requirements(source)['satisfied']


def test_opposition_checks_screen_orientation_and_reverse_instruction():
    source=viewing_scene();sofa,tv=source['items']
    result=apply_command(source,'沙发放在电视对面')
    assert result['action']=='generate',result
    assert evaluate_layout_requirements(result['scene'])['satisfied']
    tv['rotation']=0.
    pref={'kind':'relative_position','itemId':tv['id'],'targetId':sofa['id'],'direction':'front','required':True}
    check=evaluate_relative_position(tv,sofa,pref)
    assert not check['satisfied'] and check['metrics']['screenAngularErrorDegrees']==180


def test_opposition_respects_asset_front_direction():
    source=viewing_scene();sofa,tv=source['items']
    sofa.update(rotation=180.,furnitureSnapshot={'frontDirection':'negative_z'})
    pref={'kind':'relative_position','itemId':tv['id'],'targetId':sofa['id'],'direction':'front','required':True}
    assert evaluate_relative_position(tv,sofa,pref)['satisfied']


@pytest.mark.parametrize('mode',['rules','hybrid'])
def test_generated_candidates_all_face_the_requested_sofa(mode):
    source=viewing_scene();source['items'][1].update(x=4.959,z=2.7,rotation=270.)
    original=deepcopy(source)
    command=apply_command(source,'电视放在沙发对面')
    result=generate_scoped_layouts(command['scene'],mode,3,42,'room')
    assert result['candidates'],result['diagnostics']
    for candidate in result['candidates']:
        assert evaluate_layout_requirements(candidate['scene'])['satisfied']
        assert candidate['scene']['items'][0]==original['items'][0]
        tv=candidate['scene']['items'][1]
        assert not wall_mount_errors(tv,source['room'])
    assert source==original


@pytest.mark.parametrize("rotation", [0., 90., 180., 270.])
def test_tv_in_front_of_sofa_uses_actual_walls_and_does_not_require_adjacent_furniture_distance(rotation):
    from roomwise.relative_constraints import target_axes
    sofa = {"id": "sofa", "label": "Sofa", "category": "sofa", "width": 1.9, "depth": .8,
            "height": .85, "x": 3., "z": 3., "rotation": rotation}
    pref = {"kind": "relative_position", "itemId": "tv-1", "targetId": "sofa", "direction": "front", "required": True}
    room = {"width": 6., "depth": 6., "height": 2.7, "door": None, "windows": []}
    tv = television()
    forward, _ = target_axes(sofa)
    # A wall opposite this central sofa is more than 1.5 m from its front edge.
    poses = list(relative_position_placements(tv, sofa, pref, room))
    assert poses
    assert all(not wall_mount_errors(pose, room) for pose in poses)
    for pose in poses:
        assert (pose["x"]-sofa["x"])*forward[0]+(pose["z"]-sofa["z"])*forward[1] > 0
        check = evaluate_relative_position(pose, sofa, pref)
        assert check["satisfied"] and check["metrics"]["maxGapMeters"] is None
    far = {**tv, "x": sofa["x"]+forward[0]*2.5, "z": sofa["z"]+forward[1]*2.5,
           "rotation": (rotation+180)%360}
    assert evaluate_relative_position(far, sofa, pref)["satisfied"]
    # Ordinary relative furniture requests retain their existing gap limit.
    assert not evaluate_relative_position({**far, "category": "cabinet"}, sofa, pref)["satisfied"]


def test_tv_front_request_in_default_house_moves_blocking_cabinet_and_preserves_fixed_kitchen(tmp_path, monkeypatch):
    monkeypatch.setenv("ROOMWISE_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr("roomwise.generator.learning_status", lambda: {"available": False})
    scene = house_example_scene()
    tv = television()
    room = scene["house"]["rooms"][0]
    # Replace the default TV instead of creating two items with id tv-1.
    room["items"] = [item for item in room["items"] if item["id"] != tv["id"]]
    room["items"].append(tv)
    room["preferences"] = [{"kind": "relative_position", "itemId": tv["id"], "targetId": "sofa-1",
                            "direction": "front", "required": True}]
    scene.update(items=deepcopy(room["items"]), preferences=deepcopy(room["preferences"]))
    original = deepcopy(scene)
    before = {item["id"]: item for item in scene["items"]}
    response = generate_scoped_layouts(scene, "hybrid", 3, 42, "room")
    assert response["candidates"], response["diagnostics"]
    for candidate in response["candidates"]:
        proposed = candidate["scene"]
        after = {item["id"]: item for item in proposed["items"]}
        assert_house_invariants(scene, proposed, "room")
        assert_invariants(scene, proposed)
        assert candidate["validation"]["valid"]
        assert candidate["requirements"]["satisfied"] and candidate["houseValidation"]["valid"]
        assert candidate["validation"]["wallAppliances"]["satisfied"]
        assert not wall_mount_errors(after[tv["id"]], proposed["room"])
        assert not window_conflicts(after[tv["id"]], proposed["room"])
        assert after["sofa-1"] == before["sofa-1"]
        assert after["cabinet-1"] != before["cabinet-1"]
        assert not storage_window_conflicts(after["cabinet-1"], proposed["room"])
        for item in before.values():
            if item["locked"]:
                assert after[item["id"]] == item
    assert scene == original
