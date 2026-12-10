"""Declared use-space constraints must participate in the finite search."""
from copy import deepcopy
import time
import pytest

from roomwise.schemas import Scene
from roomwise.instructscene.provider import make_task
from roomwise.instructscene.solver import cp_solve,build_domains
from roomwise.instructscene.contract import functional_check,accept


def fixture():
    return Scene.model_validate({'id':'bed-access','name':'bed-access',
        'room':{'width':5.,'depth':4.,'height':2.7,'door':None},
        'items':[
            {'id':'bed','label':'bed','category':'double_bed','width':1.5,'depth':2.,'height':.62,
             'x':2.5,'z':2.,'rotation':0.,'functionalProfile':{'bedsideAccess':.55}},
            {'id':'left','label':'left','category':'nightstand','width':.46,'depth':.42,'height':.52,
             'x':1.44,'z':1.29,'rotation':0.},
            {'id':'right','label':'right','category':'nightstand','width':.46,'depth':.42,'height':.52,
             'x':3.56,'z':1.29,'rotation':0.},
            {'id':'obstacle','label':'obstacle','category':'floor_lamp','width':.3,'depth':1.2,'height':1.,
             'x':1.5,'z':2.4,'rotation':0.},
        ],'preferences':[]}).model_dump()


def test_bed_group_filters_side_zone_outside_room_before_domain_cap():
    value=fixture();value['items']=value['items'][:3]
    # Both bed sides extend beyond the narrow room, although footprints fit.
    value['room']['width']=2.5
    for item in value['items']:item['x']-=1.25
    task=make_task(value,17)
    check=functional_check(task,value)
    assert not check['satisfied']
    assert any(c['kind']=='bed_side_access' for c in check['unsatisfied'])


def test_one_clear_side_is_enough_in_real_cp_model():
    pytest.importorskip('ortools')
    value=fixture();task=make_task(value,17);before=deepcopy(value)
    bed=value['items'][:3];obstacle=value['items'][3]
    assert accept(task,value)['accepted']
    domains=[{'spec':{'kind':'bed','ids':['bed','left','right']},'options':[bed],'costs':[0]},
             {'spec':{'kind':'single','ids':['obstacle']},'options':[[obstacle]],'costs':[0]}]
    result=cp_solve(task,value,domains,seconds=3.)
    assert result['accepted'],result
    assert result['conflictEncoding']['bedsWithDeclaredAccess']==1
    assert value==before


def test_two_blocked_sides_force_selection_of_unblocking_option():
    pytest.importorskip('ortools')
    value=fixture();extra=deepcopy(value['items'][3]);extra.update(id='other',label='other',x=3.5)
    value['items'].append(extra);task=make_task(value,17)
    good={**extra,'x':4.6,'z':1.5}
    domains=[{'spec':{'kind':'bed','ids':['bed','left','right']},'options':[value['items'][:3]],'costs':[0]},
             {'spec':{'kind':'single','ids':['obstacle']},'options':[[value['items'][3]]],'costs':[0]},
             {'spec':{'kind':'single','ids':['other']},'options':[[extra],[good]],'costs':[0,10]}]
    result=cp_solve(task,value,domains,seconds=3.)
    assert result['accepted'],result
    assert next(i for i in result['scene']['items'] if i['id']=='other')['x']==4.6
    assert accept(task,result['scene'])['accepted']
