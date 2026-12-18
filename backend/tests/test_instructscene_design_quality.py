"""Concrete backing, usable gaps and optimization regressions, without weights."""
from copy import deepcopy
import time

import pytest

from roomwise.schemas import Scene
from roomwise.instructscene.provider import make_task
from roomwise.instructscene.quality import wall_support,design_quality,prefers_wall
from roomwise.instructscene.pipeline import conditioned_model_task
from roomwise.instructscene.solver import build_domains,cp_solve,engineering_costs
from roomwise.instructscene.contract import accept


def room():
    return Scene.model_validate({'id':'design-test','name':'Test','version':0,
        'room':{'width':4,'depth':4,'height':2.7},'preferences':[],
        'items':[{'id':'wardrobe','label':'wardrobe','category':'wardrobe','width':1.2,'depth':.55,
                  'height':2.1,'x':2.,'z':2.,'rotation':0.,'locked':False}]}).model_dump()


def test_middle_wardrobe_is_physical_but_wall_backing_ranks_far_better():
    source=room();middle=source['items'][0]
    wall=deepcopy(source);wall['items'][0].update(z=.305)
    assert accept(make_task(source,17),source)['accepted']
    assert not wall_support(middle,source['room'])['satisfied']
    assert wall_support(wall['items'][0],wall['room'])['satisfied']
    assert design_quality(source)['penalty']>design_quality(wall)['penalty']+4.


@pytest.mark.parametrize('kind',['door','window'])
def test_aperture_behind_furniture_is_not_solid_backing(kind):
    source=room();item=source['items'][0];item.update(z=.305)
    assert wall_support(item,source['room'])['satisfied']
    opening={'wall':'south','offset':1.4,'width':1.2}
    if kind=='door':source['room']['door']={**opening,'clearance':.9}
    else:source['room']['windows']=[{**opening,'id':'window','sillHeight':.9,'height':1.05}]
    check=wall_support(item,source['room'])
    assert not check['satisfied'] and check['solidBackingRatio']<.8
    item['x']=3.35
    assert wall_support(item,source['room'])['satisfied']


def test_segment_end_and_side_touch_do_not_count_as_backing():
    source=room();item=source['items'][0]
    item.update(x=.62,z=2.,rotation=0.)
    assert not wall_support(item,source['room'])['satisfied']
    # Back lies across the outside wall and a concave recess opening.
    source['room']['polygon']=[[0,0],[2,0],[2,1],[4,1],[4,4],[0,4]]
    item.update(x=1.95,z=.305,width=1.4)
    assert not wall_support(item,source['room'])['satisfied']


def test_negative_front_assets_and_slanted_boundaries_use_actual_back():
    source=room();item=source['items'][0]
    item.update(z=.305,rotation=180.,furnitureSnapshot={'frontDirection':'negative_z'})
    assert wall_support(item,source['room'])['satisfied']
    item.pop('furnitureSnapshot');item.update(x=2.,z=1.,rotation=135.,width=.8,depth=.4)
    source['room']['polygon']=[[0,0],[2,0],[4,2],[4,4],[0,4]]
    # Real southeast diagonal runs (2,0)->(4,2), inward (-1,+1).
    import math
    item.update(x=3.-.23/math.sqrt(2),z=1.+.23/math.sqrt(2),rotation=315.)
    assert wall_support(item,source['room'])['satisfied']


def test_window_above_low_furniture_does_not_erase_backing():
    source=room();item=source['items'][0];item.update(z=.305,height=.7)
    source['room']['windows']=[{'id':'w','wall':'south','offset':1.4,'width':1.2,'sillHeight':.9,'height':1.05}]
    assert wall_support(item,source['room'])['satisfied']


def test_explicit_center_and_relative_requests_override_default_wall_preference():
    source=room();item=source['items'][0]
    source['roomGoals']=[{'kind':'center_item','itemId':item['id']}]
    assert not prefers_wall(item,source)
    source.pop('roomGoals');source['preferences']=[{'kind':'relative_position','itemId':item['id'],
        'targetId':'bed','direction':'front','required':True}]
    assert not prefers_wall(item,source)


def test_actual_solver_improves_and_keeps_locked_inventory():
    pytest.importorskip('ortools')
    source=room();source['items'].append({**source['items'][0],'id':'fixed','label':'fixed',
        'category':'floor_lamp','width':.4,'depth':.4,'height':1.5,'x':3.7,'z':3.7,'locked':True})
    before=deepcopy(source);task=make_task(source,17)
    domains,_=build_domains(task,source,deadline=time.perf_counter()+10.)
    for domain in domains:domain['costs']=engineering_costs(task,domain['options'])
    result=cp_solve(task,source,domains,seconds=5.)
    assert result['accepted'],result
    assert len(result['optimizationRounds'])>=2
    assert wall_support(result['scene']['items'][0],source['room'])['satisfied']
    assert result['scene']['items'][1]==before['items'][1] and source==before
    assert result['selectedChoices']


def test_domain_keeps_wall_anchors_away_from_original_middle_position():
    source=room();task=make_task(source,17)
    domains,_=build_domains(task,source,deadline=time.perf_counter()+10.)
    checks=[wall_support(g[0],source['room']) for g in domains[0]['options']]
    assert len({c['wall'] for c in checks if c['satisfied']})==4
    assert len(domains[0]['options'])<=96


def test_verified_group_hints_are_added_without_overwriting_explicit_relation():
    source=room();task=make_task(source,17)
    bed={**source['items'][0],'id':'bed','category':'double_bed','width':1.4,'depth':2.,'x':1.5,'z':2.}
    stand={**source['items'][0],'id':'stand','category':'nightstand','width':.4,'depth':.4,'x':2.5,'z':1.2}
    source['items']=[bed,stand];task=make_task(source,17)
    before=deepcopy(task);baseline=[{'scene':source}]
    result=conditioned_model_task(task,baseline)
    assert result['graph_hints']==[['stand','right of','bed']]
    task['graph_hints']=[['stand','left of','bed']]
    assert conditioned_model_task(task,baseline)['graph_hints']==task['graph_hints']
    assert before['graph_hints']==[]
