"""Finish a whole house before asking every room for multiple alternatives."""
from copy import deepcopy
import time

import pytest

from roomwise import generator,house_layout
from roomwise.generator import SearchBudget,search_time_limit
from roomwise.house_validation import sync_active_room,validate_house
from test_house_layout import house_scene


def test_nested_deadline_cannot_reset_outer_budget_and_is_restored():
    outer=time.monotonic()+.1
    with search_time_limit(outer):
        assert SearchBudget().deadline==outer
        with search_time_limit(time.monotonic()+100):
            assert SearchBudget().deadline==outer
        with search_time_limit(time.monotonic()-1):
            budget=SearchBudget()
            assert not budget.take() and budget.exhausted
        assert SearchBudget().deadline==outer
    assert SearchBudget().deadline>outer


def test_deadline_is_request_local_not_a_shared_global():
    from concurrent.futures import ThreadPoolExecutor
    deadline=time.monotonic()-1
    with search_time_limit(deadline):
        with ThreadPoolExecutor(max_workers=1) as pool:
            independent=pool.submit(lambda:SearchBudget().deadline).result()
        assert independent>deadline and SearchBudget().deadline==deadline


def test_first_complete_repairs_only_invalid_room_and_returns_one_checked_house(monkeypatch):
    source=house_scene();active=source['house']['rooms'][0]
    good=deepcopy(active['items'][0]);active['items'][0]['x']=99.
    source['items']=deepcopy(active['items']);source=sync_active_room(source)
    before=deepcopy(source);calls=[]
    # Keep the test focused on room scheduling rather than allocation heuristics.
    from roomwise.room_assignment import furniture_groups
    groups=furniture_groups(source)
    monkeypatch.setattr('roomwise.room_assignment.assignment_plans',lambda *args:(groups,[
        {'mapping':{g['id']:g['roomId'] for g in groups},'cost':0}]))
    def repair(local,mode,count,seed):
        calls.append((local['name'],count,SearchBudget().deadline-time.monotonic()))
        proposed=deepcopy(local);proposed['items'][0]=deepcopy(good)
        return {'candidates':[{'id':'repaired','scene':proposed,'score':80.,'mode':'rules'}],
                'diagnostics':{'message':'repaired'}}
    monkeypatch.setattr(house_layout,'generate_layouts',repair)
    result=house_layout.generate_scoped_layouts(source,'hybrid',3,42,'house')
    assert result['candidates'] and len(result['candidates'])==1
    assert len(calls)==1 and calls[0][1]==1 and 0<calls[0][2]<=3.
    proposed=result['candidates'][0]['scene']
    assert validate_house(proposed)['valid']
    assert proposed['house']['rooms'][1]==before['house']['rooms'][1] and source==before
    assert result['diagnostics']['roomResults'][1]['retainedCurrent']


def test_valid_whole_house_is_not_lost_when_later_alternative_search_runs_out(monkeypatch):
    source=house_scene();before=deepcopy(source)
    def no_alternative(*args):
        return {'candidates':[],'diagnostics':{'message':'budget exhausted','searchBudgetExhausted':True}}
    monkeypatch.setattr(house_layout,'generate_layouts',no_alternative)
    result=house_layout.generate_scoped_layouts(source,'rules',3,42,'house')
    assert result['candidates']
    assert result['diagnostics']['strategy']=='verified_current_house_retained'
    assert validate_house(result['candidates'][0]['scene'])['valid']
    assert result['candidates'][0]['scene']['house']==before['house'] and source==before


def test_no_partial_house_returned_when_one_room_cannot_be_repaired(monkeypatch):
    source=house_scene();source['items'][0].update(x=99.,locked=True)
    source=sync_active_room(source);before=deepcopy(source)
    monkeypatch.setattr(house_layout,'generate_layouts',lambda *args:{'candidates':[],
        'diagnostics':{'message':'locked item outside room'}})
    result=house_layout.generate_scoped_layouts(source,'rules',3,42,'house')
    assert not result['candidates'] and source==before
    assert result['diagnostics']['failedRoomName']==source['house']['rooms'][0]['name']


def test_near_expired_house_deadline_is_inherited_by_room_search(monkeypatch):
    source=house_scene();calls=[]
    def inspect(*args):
        calls.append(SearchBudget().deadline-time.monotonic())
        return {'candidates':[],'diagnostics':{'message':'none'}}
    monkeypatch.setattr(house_layout,'generate_layouts',inspect)
    house_layout._generate_assigned_layouts(source,'rules',1,42,'house',seconds=2.4)
    assert calls and all(0<remaining<=.4 for remaining in calls)
