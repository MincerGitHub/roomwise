"""Expanded anchors must cover real wall axes without changing owned objects."""
from copy import deepcopy
import math
import time

import pytest
from roomwise.instructscene.coverage import extra_anchors
from roomwise.instructscene.solver import build_domains
from roomwise.instructscene.provider import make_task
from roomwise.schemas import Scene


def fixture():
    return Scene.model_validate({'id':'coverage','name':'coverage','room':{'width':5.,'depth':5.,'height':2.7,
        'door':None,'polygon':[[0,2],[2,0],[5,3],[3,5]]},
        'items':[{'id':'table','label':'owned-table','category':'table','width':1.,'depth':.6,'height':.75,
                  'x':2.5,'z':2.5,'rotation':0.,'locked':False,'keep':True,'photoUrl':'https://example.com/a.png'}],
        'preferences':[]}).model_dump()


def test_expansion_is_bounded_and_contains_wall_aligned_interior_poses():
    scene=fixture();item=scene['items'][0];before=deepcopy(item)
    anchors=list(extra_anchors(item,scene['room'],17))
    assert 0<len(anchors)<=400
    assert any(abs(p['rotation']%90-45)<.001 for p in anchors)
    for pose in anchors:
        assert {k:v for k,v in pose.items() if k not in {'x','z','rotation'}}=={k:v for k,v in before.items() if k not in {'x','z','rotation'}}
    assert item==before


def test_expanded_domain_respects_fixed_furniture_pose():
    scene=fixture();scene['items'][0]['locked']=True;before=deepcopy(scene)
    domains,info=build_domains(make_task(scene,17),scene,limit=384,expanded=True)
    assert len(domains)==1 and domains[0]['options']==[[scene['items'][0]]]
    assert info['cap_per_group']==384 and scene==before


def test_extra_anchors_respect_expired_deadline():
    scene=fixture()
    with pytest.raises(TimeoutError):
        list(extra_anchors(scene['items'][0],scene['room'],17,deadline=time.perf_counter()-1))
