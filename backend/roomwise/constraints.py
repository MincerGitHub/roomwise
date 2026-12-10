"""Optional local no-model room search, with explicit source-preservation checks."""
from copy import deepcopy
from functools import lru_cache
import json
from pathlib import Path
import subprocess
import tempfile
import time

from .instructscene import provider
from .schemas import Scene


@lru_cache(maxsize=4)
def _solver_dependencies(python,stamp):
    try:
        probe="import importlib.util,sys; sys.exit(0 if all(importlib.util.find_spec(name) is not None for name in ['ortools','numpy','shapely','pydantic']) else 1)"
        result=subprocess.run([python,'-c',probe],
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=6,
            creationflags=subprocess.CREATE_NO_WINDOW if __import__('os').name=='nt' else 0)
        return result.returncode==0
    except (OSError,subprocess.TimeoutExpired):return False


def engine_status():
    config=provider.configuration()
    python=Path(config['solverPython']) if config['solverPython'] else None
    available=bool(python and python.is_file() and _solver_dependencies(str(python),python.stat().st_mtime_ns))
    return {'available':available,'name':'约束搜索（实验）','scope':['room'],'maxItems':24,
            'layoutNetwork':False,'message':'本机求解，不调用布局模型；按已声明参数与房间检查筛选。' if available
            else '本地约束求解环境尚未配置。'}


def eligibility(scene,scope='room'):
    value=provider.eligibility(scene,require_model=False)
    reasons=list(value['reasons'])
    if scope!='room':reasons.insert(0,'约束搜索实验暂只支持单房间，请先选中房间。')
    return {**value,'supported':not reasons,'reasons':reasons}


def _verify_raw(original,proposed):
    before=Scene.model_validate(original).model_dump();after=Scene.model_validate(proposed).model_dump()
    if {k:v for k,v in before.items() if k!='items'}!={k:v for k,v in after.items() if k!='items'}:
        raise ValueError('求解结果修改了房间、门窗或布局要求')
    # This also verifies inventory, every non-pose item field and fixed poses.
    task=provider.make_task(before,0)
    provider._restore_poses(before,before,after,task['fixed_ids'])


def generate(scene,count=3,seed=42):
    started=time.monotonic();status=engine_status();supported=eligibility(scene)
    result={'baseVersion':scene.get('version',0),'candidates':[],
            'diagnostics':{'engine':'constraints','layoutNetwork':False,'modelAttempted':False,
                           'seed':seed,'experimental':True}}
    info=result['diagnostics']
    if not status['available'] or not supported['supported']:
        info.update(status='unavailable' if not status['available'] else 'unsupported',
                    message=status['message'] if not status['available'] else ' '.join(supported['reasons']))
        return result
    if not provider.BUSY.acquire(blocking=False):
        info.update(status='busy',message='本地布局搜索正在运行，请稍后重试。');return result
    try:
        config=provider.configuration();deadline=started+min(60.,config['seconds'])
        task=provider.make_task(scene,seed)
        # Owned scratch directory only. Scene database and furniture assets are
        # never written by this path; preview/apply/save remain user actions.
        with tempfile.TemporaryDirectory(prefix='roomwise-constraints-') as temporary:
            job=Path(temporary);request=job/'request.json';output=job/'output.json'
            request.write_text(json.dumps({'task':task,'proposal':task['scene'],'count':min(count,3),
                                           'seed':seed,'seconds':max(.01,deadline-time.monotonic()-3.)},ensure_ascii=False),encoding='utf-8')
            solved=provider._run(config['solverPython'],'roomwise.instructscene.constraint_worker',request,output,config,
                                 max(.01,deadline-time.monotonic()-1.),job/'worker.log')
            for candidate in solved['scenes']:_verify_raw(scene,candidate)
            candidates,rejected=provider.accepted_candidates(scene,task,solved['scenes'],count=min(count,3),seed=seed)
            if time.monotonic()<deadline:
                for candidate in candidates:
                    candidate['mode']='constraints'
                    candidate['scope']='room'
                    candidate['summary']='本地约束搜索方案，已通过当前几何与已声明要求检查；请预览检查明细并确认。'
                    candidate['provenance'].update(initialization='constraint_only_room',layoutNetwork=False,
                        weights=[],experimental=True,roomConditioning='actual_polygon_and_source_openings')
                result['candidates']=candidates
            info.update(status='ok' if result['candidates'] else 'no_candidate',
                        rejectedByApp=rejected,coverageStages=solved.get('coverageStages',[]),
                        message=f"找到 {len(result['candidates'])} 套通过检查的方案，请预览确认。" if result['candidates'] else
                        '本轮预算内未找到同时满足房间、家具和已声明使用要求的方案；这不表示房间一定装不下。')
            if not result['candidates'] and solved.get('failure'):
                info['failure']=solved['failure']
    except (ValueError,KeyError,OSError,RuntimeError,subprocess.TimeoutExpired) as exc:
        result['candidates']=[]
        info.update(status='timeout' if isinstance(exc,subprocess.TimeoutExpired) else 'engine_error',
                    message='本地约束搜索达到时间上限，请重试。' if isinstance(exc,subprocess.TimeoutExpired)
                    else '本地约束搜索未完成，请检查求解环境与输入。',error=type(exc).__name__+': '+str(exc))
    finally:
        info['elapsedSeconds']=round(time.monotonic()-started,3);provider.BUSY.release()
    return result
