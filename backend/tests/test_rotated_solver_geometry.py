"""Real CP-SAT regression cases for AABB false conflicts and source-door search."""
from copy import deepcopy
import math
import time

import pytest

from roomwise.schemas import Scene
from roomwise.geometry import footprint, validate_scene, accessibility, cabinet_door_clearance_zone
from roomwise.instructscene.provider import make_task
from roomwise.instructscene.contract import local_position, accept
from roomwise.instructscene.solver import cp_solve
from roomwise.instructscene.search_feedback import access_upper_bound
from roomwise.bedside_constraints import bedside_placements
from roomwise.instructscene.polygon_conflicts import _zone


def item(key, category='table', **kw):
    return dict(id=key,label=key,category=category,width=1.,depth=.3,height=.75,
                x=3.,z=3.,rotation=45.,locked=False,**kw)


def scene(items, **room):
    return Scene.model_validate(dict(id='rotation',name='rotation',
        room=dict(width=6.,depth=6.,height=2.7,door=None,**room),items=items,preferences=[])).model_dump()


def solve(value, specs=None):
    pytest.importorskip('ortools')
    task=make_task(value,17)
    if specs is None:specs=[{'kind':'single','ids':[i['id']]} for i in value['items']]
    by_id={i['id']:i for i in value['items']}
    domains=[{'spec':spec,'options':[[by_id[key] for key in spec['ids']]],'costs':[0]} for spec in specs]
    return cp_solve(task,value,domains,seconds=5.)


def test_rotated_bed_group_not_rejected_by_internal_aabb():
    bed=item('bed','double_bed');bed.update(width=1.5,depth=2.,height=.62,rotation=37.)
    stand=item('stand','nightstand');stand.update(width=.46,depth=.42,height=.52)
    stand=next(bedside_placements(stand,bed,'left'))
    value=scene([bed,stand]);before=deepcopy(value)
    assert footprint(bed).intersection(footprint(stand)).area==0
    assert footprint(bed).envelope.intersection(footprint(stand).envelope).area>0
    result=solve(value,[{'kind':'bed','ids':['bed','stand']}])
    assert result['accepted'],result
    assert accept(make_task(value,17),result['scene'])['accepted']
    assert value==before


@pytest.mark.parametrize('real_overlap',[False,True])
def test_cross_group_rotated_polygons_preserve_clearance_and_reject_overlap(real_overlap):
    a=item('a');a.update(width=2.)
    b=item('b');b.update(width=2.,x=3.05 if real_overlap else 3.5,z=3.05 if real_overlap else 3.5)
    value=scene([a,b])
    assert footprint(a).envelope.intersection(footprint(b).envelope).area>0
    result=solve(value)
    assert result['accepted']==(not real_overlap),result


@pytest.mark.parametrize('real_overlap',[False,True])
def test_rotated_cabinet_zone_uses_polygon_not_envelope(real_overlap):
    cabinet=item('cabinet','wardrobe');cabinet.update(width=1.,depth=.4,height=2.)
    x,z=local_position(cabinet,0. if real_overlap else .85,.55)
    stool=item('stool','stool');stool.update(width=.15,depth=.15,height=.5,x=x,z=z)
    zone=cabinet_door_clearance_zone(cabinet)
    assert zone.envelope.intersection(footprint(stool).envelope).area>0
    assert (zone.intersection(footprint(stool)).area>1e-6)==real_overlap
    result=solve(scene([cabinet,stool]))
    assert result['accepted']==(not real_overlap),result


@pytest.mark.parametrize('real_overlap',[False,True])
def test_declared_rotated_chair_rear_zone_is_exact(real_overlap):
    chair=item('chair','chair');chair.update(width=.46,depth=.46,height=.88,functionalProfile={'rearUseDepth':.55})
    x,z=local_position(chair,0.,.83)
    desk=item('desk','desk');desk.update(width=1.2,depth=.6,x=x,z=z,rotation=225.)
    x,z=local_position(chair,0. if real_overlap else .55,-.5)
    blocker=item('blocker','floor_lamp');blocker.update(width=.1,depth=.1,height=1.,x=x,z=z)
    rear=_zone(chair)
    assert rear.envelope.intersection(footprint(blocker).envelope).area>0
    assert (rear.intersection(footprint(blocker)).area>1e-6)==real_overlap
    value=scene([desk,chair,blocker])
    result=solve(value,[{'kind':'work','ids':['desk','chair']},{'kind':'single','ids':['blocker']}])
    assert result['accepted']==(not real_overlap),result


def test_invalid_same_group_manual_domain_still_rejected_by_final_acceptance():
    a=item('a');b=item('b')
    result=solve(scene([a,b]),[{'kind':'work','ids':['a','b']}])
    assert not result['accepted'] and result['scene'] is None


def test_expired_encoding_budget_never_reports_feasible_or_infeasible_proof():
    pytest.importorskip('ortools')
    value=scene([item('a'),item('b')]);task=make_task(value,17)
    domains=[{'spec':{'kind':'single','ids':[i['id']]},'options':[[i]],'costs':[0]} for i in value['items']]
    result=cp_solve(task,value,domains,seconds=0.)
    assert result['status']=='encoding_budget_exhausted'
    assert not result['accepted'] and not result['failure']['provenGloballyInfeasible']


def source_scene():
    value=scene([])
    room=value['room'];room.update(width=4.,depth=3.,wallSegments=[
        dict(id='west',x1=0.,z1=0.,x2=0.,z2=3.,thickness=.12,height=2.7),
        dict(id='east',x1=4.,z1=0.,x2=4.,z2=3.,thickness=.12,height=2.7)],openings=[
        dict(id=side,kind='door',wallId=side,offset=1.,width=1.,sillHeight=0.,height=2.) for side in ['west','east']])
    return value


def test_product_recognizes_explicit_doors_without_cardinal_entry():
    value=source_scene();check=validate_scene(value)
    assert check['metrics']['accessibility']['evaluated']
    assert check['metrics']['reachable'] and check['valid']
    assert 'missing_door' not in {i['type'] for i in check['issues']}


def test_split_explicit_doors_rejected_even_if_each_has_free_seed():
    value=source_scene()
    barrier=item('barrier','wardrobe');barrier.update(width=.2,depth=3.,height=2.,x=2.,z=1.5,rotation=0.,locked=True)
    target=item('target');target.update(width=.3,depth=.3,x=3.5,z=.5,rotation=0.)
    value['items']=[barrier,target]
    access=accessibility(value)
    assert access['evaluated'] and not access['reachable']
    assert not access['sourceDoors']['allDoorSeedsConnected']
    assert not access_upper_bound(value,'target')


def test_malformed_explicit_door_is_not_silently_accepted():
    value=source_scene();value['room']['openings'][0]['wallId']='missing'
    check=validate_scene(value)
    assert not check['valid']
    assert not check['metrics']['reachable']


def test_source_door_outside_its_wall_is_not_an_invented_entry():
    value=source_scene();value['room']['openings'][0].update(offset=2.5,width=1.)
    check=validate_scene(value)
    assert not check['valid']
    assert check['metrics']['accessibility']['sourceDoors']['reason']=='invalid_opening_dimensions'


def test_late_final_validation_cannot_create_a_new_accepted_answer(monkeypatch):
    pytest.importorskip('ortools')
    from roomwise.instructscene import solver
    original=solver.accept
    def late(*args):
        result=original(*args)
        time.sleep(.12)
        return result
    monkeypatch.setattr(solver,'accept',late)
    value=scene([item('a')]);task=make_task(value,17)
    domains=[{'spec':{'kind':'single','ids':['a']},'options':[[value['items'][0]]],'costs':[0]}]
    result=solver.cp_solve(task,value,domains,seconds=.10)
    assert not result['accepted'] and result['scene'] is None
