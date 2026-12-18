"""No-model experimental API boundary, truthful output and baseline retention."""
from copy import deepcopy
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from roomwise import constraints
from roomwise.instructscene import provider
from roomwise.schemas import Scene
from roomwise.main import app


def fixture():
    return Scene.model_validate({'id':'constraint-entry','name':'constraint-entry','version':3,
        'room':{'width':4.,'depth':4.,'height':2.7,'door':None},
        'items':[{'id':'a','label':'a','category':'table','width':1.,'depth':.5,'height':.75,
                  'x':2.,'z':2.,'rotation':0.}], 'preferences':[]}).model_dump()


def configured(monkeypatch,tmp_path):
    python=tmp_path/'solver.exe';python.write_text('fixture',encoding='utf-8')
    monkeypatch.setattr(provider,'configuration',lambda:{'solverPython':str(python),'modelPython':'',
        'root':'','seconds':60.})
    monkeypatch.setattr(constraints,'_solver_dependencies',lambda *args:True)


def test_engine_available_without_model_or_checkpoint(monkeypatch,tmp_path):
    configured(monkeypatch,tmp_path)
    status=TestClient(app).post('/api/layout-engines/constraints/check',json={'scene':fixture()}).json()
    assert status['available'] and status['supported'] and status['layoutNetwork'] is False


def test_missing_solver_dependencies_make_experiment_unavailable(monkeypatch,tmp_path):
    configured(monkeypatch,tmp_path)
    monkeypatch.setattr(constraints,'_solver_dependencies',lambda *args:False)
    assert not constraints.engine_status()['available']


def test_only_no_model_worker_runs_and_input_is_unchanged(monkeypatch,tmp_path):
    configured(monkeypatch,tmp_path);before=fixture();original=deepcopy(before);calls=[]
    def run(python,module,request,*args):
        calls.append(module);value=json.loads(request.read_text(encoding='utf-8'))
        return {'scenes':[value['task']['scene']],'coverageStages':[{'stage':'baseline'}]}
    monkeypatch.setattr(provider,'_run',run)
    response=TestClient(app).post('/api/generate',json={'scene':before,'mode':'constraints','count':1}).json()
    assert len(response['candidates'])==1,response
    candidate=response['candidates'][0]
    assert candidate['mode']=='constraints' and not candidate['provenance']['layoutNetwork']
    assert candidate['provenance']['weights']==[] and not response['diagnostics']['modelAttempted']
    assert calls==['roomwise.instructscene.constraint_worker']
    assert before==original and candidate['scene']==original


@pytest.mark.parametrize('field',['room','preferences','dimension'])
def test_raw_output_mutations_are_rejected(monkeypatch,tmp_path,field):
    configured(monkeypatch,tmp_path)
    def run(python,module,request,*args):
        value=json.loads(request.read_text(encoding='utf-8'))['task']['scene']
        if field=='room':value['room']['width']+=.1
        elif field=='preferences':value['preferences']=[{'kind':'near_wall','itemId':'a'}]
        else:value['items'][0]['width']+=.1
        return {'scenes':[value]}
    monkeypatch.setattr(provider,'_run',run)
    result=constraints.generate(fixture(),1,17)
    assert not result['candidates'] and result['diagnostics']['status']=='engine_error'


def test_house_scope_is_explicitly_rejected_without_work(monkeypatch,tmp_path):
    configured(monkeypatch,tmp_path)
    monkeypatch.setattr(provider,'_run',lambda *args:pytest.fail('unsupported house started search'))
    client=TestClient(app)
    check=client.post('/api/layout-engines/constraints/check',json={'scene':fixture(),'scope':'house'}).json()
    assert not check['supported']
    response=client.post('/api/generate',json={'scene':fixture(),'scope':'house','mode':'constraints'}).json()
    assert not response['candidates']


def test_cleanup_error_cannot_return_candidate_with_error_status(monkeypatch,tmp_path):
    configured(monkeypatch,tmp_path)
    class Scratch:
        def __enter__(self):return str(tmp_path)
        def __exit__(self,*args):raise OSError('fixture cleanup error')
    monkeypatch.setattr(constraints.tempfile,'TemporaryDirectory',lambda **kwargs:Scratch())
    def run(python,module,request,*args):
        value=json.loads(request.read_text(encoding='utf-8'))
        return {'scenes':[value['task']['scene']]}
    monkeypatch.setattr(provider,'_run',run)
    result=constraints.generate(fixture(),1,17)
    assert result['diagnostics']['status']=='engine_error' and result['candidates']==[]


def test_verified_baseline_not_replaced_or_lost_by_expansion(monkeypatch,tmp_path):
    from roomwise.instructscene import constraint_worker
    scene=fixture();task=provider.make_task(scene,17);request=tmp_path/'request.json';output=tmp_path/'output.json'
    request.write_text(json.dumps({'task':task,'proposal':scene,'count':1,'seed':17,'seconds':20.}),encoding='utf-8')
    calls=[]
    def worker():
        request_path,output_path=map(Path,sys.argv[1:3]);value=json.loads(request_path.read_text(encoding='utf-8'))
        calls.append(value['domainLimit']);output_path.write_text(json.dumps({'scenes':[scene],'seconds':.1}),encoding='utf-8')
    monkeypatch.setattr(constraint_worker.worker,'main',worker)
    monkeypatch.setattr(sys,'argv',['worker',str(request),str(output)])
    constraint_worker.main();result=json.loads(output.read_text(encoding='utf-8'))
    assert calls==[96] and result['scenes']==[scene]


def test_expansion_is_bounded_and_only_after_empty_baseline(monkeypatch,tmp_path):
    from roomwise.instructscene import constraint_worker
    scene=fixture();request=tmp_path/'request.json';output=tmp_path/'output.json'
    request.write_text(json.dumps({'task':provider.make_task(scene,17),'proposal':scene,'count':1,'seed':17,'seconds':20.}),encoding='utf-8')
    calls=[]
    def worker():
        request_path,output_path=map(Path,sys.argv[1:3]);value=json.loads(request_path.read_text(encoding='utf-8'))
        calls.append(value['domainLimit']);output_path.write_text(json.dumps({'scenes':[] if len(calls)==1 else [scene],'seconds':.1}),encoding='utf-8')
    monkeypatch.setattr(constraint_worker.worker,'main',worker);monkeypatch.setattr(sys,'argv',['worker',str(request),str(output)])
    constraint_worker.main();result=json.loads(output.read_text(encoding='utf-8'))
    assert calls==[96,384] and result['scenes']==[scene]
