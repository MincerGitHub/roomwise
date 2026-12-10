"""The solver must share formal requirements and retain immutable furniture."""
from copy import deepcopy
import time

import pytest

from roomwise.schemas import Scene
from roomwise.functional_constraints import evaluate_functional_spaces
from roomwise.geometry import assert_invariants
from roomwise.instructscene.provider import make_task
from roomwise.instructscene.contract import accept,functional_check
from roomwise.instructscene.solver import build_domains,group_variants,unary_ok,cp_solve


def item(key,kind,x,z,**values):
    return {'id':key,'label':key,'category':kind,'x':x,'z':z,'width':.5,'depth':.5,'height':.7,
            'rotation':0.,'locked':False,'keep':True,'source':'brought',**values}


def scene(items,width=4.,depth=4.):
    return Scene.model_validate(dict(id='alignment',name='alignment',version=0,
        room=dict(width=width,depth=depth,height=2.7,door=None),items=items,preferences=[])).model_dump()


@pytest.mark.parametrize('declared',[False,True])
def test_default_pullout_warns_but_declared_pullout_still_blocks(declared):
    value=scene([item('desk','desk',2.,2.9),
        item('chair','chair',2.,3.6,rotation=180.,locked=True)])
    if declared:value['items'][1]['functionalProfile']={'rearUseDepth':.55}
    task=make_task(value,17)
    formal=evaluate_functional_spaces(value)
    check=functional_check(task,value)
    assert check['satisfied']==formal['satisfied']==(not declared)
    assert accept(task,value)['accepted']==(not declared)
    pullout=next(c for c in check['checks'] if c['kind']=='chair_pullout')
    assert not pullout['satisfied'] and not pullout['zone']['insideRoom']
    assert check['warnings'] if not declared else check['unsatisfied']


@pytest.mark.parametrize('kind',['work','lounge'])
def test_default_relation_warns_but_declared_relation_blocks(kind):
    a,b=('desk','chair') if kind=='work' else ('sofa','coffee_table')
    value=scene([item('a',a,1.,1.),item('b',b,3.,3.)])
    task=make_task(value,17)
    assert functional_check(task,value)['satisfied']
    assert functional_check(task,value)['warnings']
    value['items'][0]['functionalProfile']={'surfaceHeight':.75} if kind=='work' else {'frontUseDepth':.6}
    assert not functional_check(make_task(value,17),value)['satisfied']


def test_collision_still_blocks_with_only_advisory_functional_parameters():
    value=scene([item('desk','desk',2.,2.),item('chair','chair',2.,2.)])
    assert not accept(make_task(value,17),value)['accepted']


def test_fixed_reference_seat_retains_pose_and_original_unlocked_metadata():
    value=scene([item('desk','desk',2.,2.),item('chair','chair',2.,2.7,rotation=180.)])
    task=make_task(value,17);task['fixed_ids']=['chair']
    before=deepcopy(value);by_id={i['id']:i for i in value['items']}
    groups=group_variants({'kind':'work','ids':['desk','chair']},by_id['desk'],by_id,task)
    assert groups and all(g[1]==before['items'][1] for g in groups)
    assert value==before


def test_fixed_bed_can_use_rotated_stands_in_a_narrow_room():
    value=scene([item('bed','double_bed',1.4,1.6,width=1.8,depth=2.,locked=True),
        item('left','nightstand',1.4,3.5,width=.7,depth=.3),
        item('right','nightstand',1.4,3.5,width=.7,depth=.3)],width=2.8)
    before=deepcopy(value);task=make_task(value,17)
    domains,detail=build_domains(task,value,deadline=time.perf_counter()+8.)
    group=next(d for d in domains if d['spec']['kind']=='bed')
    assert group['options'],detail
    for option in group['options']:
        assert option[0]==before['items'][0]
        assert unary_ok(task,option)
        proposed={**value,'items':option}
        assert_invariants(value,proposed)
        assert accept(task,proposed)['accepted']
    assert any(abs(o[1]['rotation']%180-90)<1e-6 for o in group['options'])
    assert value==before


@pytest.mark.parametrize('declared',[False,True])
def test_cp_uses_declared_pullout_zones_and_retains_default_warnings(declared):
    pytest.importorskip('ortools')
    value=scene([item('desk','desk',2.,2.,locked=True),
        item('chair','chair',2.,2.7,rotation=180.,locked=True),
        item('blocker','cabinet',2.,3.4,depth=.3,locked=True)])
    if declared:value['items'][1]['functionalProfile']={'rearUseDepth':.55}
    task=make_task(value,17)
    domains,_=build_domains(task,value,deadline=time.perf_counter()+5.)
    result=cp_solve(task,value,domains,seconds=3.)
    assert result['accepted']==(not declared)
    if result['accepted']:
        assert result['scene']==value
        assert functional_check(task,result['scene'])['warnings']
