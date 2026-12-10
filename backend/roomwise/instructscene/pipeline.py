"""Baseline first, optional neural additions, one deadline and truthful origins."""
from copy import deepcopy
import json
import math
import subprocess
import time

from .quality import design_quality as layout_quality
from . import provider


def dump(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False),encoding='utf-8')


def conditioned_model_task(task,baseline):
    """Supply verified group relations as hints without inventing room geometry."""
    result=deepcopy(task)
    if not baseline:return result
    chosen=min(baseline,key=lambda c:layout_quality(c['scene'])['penalty'])['scene']
    items={i['id']:i for i in chosen['items']}
    native=set(task['model_item_ids'])
    occupied={frozenset((a,b)) for a,_,b in task['graph_hints']}
    for group in task['functional_groups']:
        anchor=group['ids'][0]
        for child in group['ids'][1:]:
            pair=frozenset((anchor,child))
            if anchor not in native or child not in native or pair in occupied:continue
            dx,dz=items[child]['x']-items[anchor]['x'],items[child]['z']-items[anchor]['z']
            if math.hypot(dx,dz)<1e-6:continue
            predicate=('right of' if dx>0 else 'left of') if abs(dx)>abs(dz) else ('in front of' if dz>0 else 'behind')
            result['graph_hints'].append([child,predicate,anchor]);occupied.add(pair)
    result['graph_hint_source']='explicit_requests_and_verified_baseline_functional_groups'
    return result


def choose_candidates(baseline,additional,count,scene):
    """A neural candidate must improve the complete accepted scene's score."""
    from ..generator import _select_diverse
    def penalty(candidate):
        return layout_quality(candidate['scene'])['penalty']
    limit=min((penalty(c) for c in baseline),default=float('inf'))
    pool=[*baseline,*[c for c in additional if penalty(c)<limit-1e-8]]
    seen=set();unique=[]
    for candidate in sorted(pool,key=penalty):
        key=tuple((i['id'],*(round(i[k],6) for k in ('x','z','rotation')))
                  for i in candidate['scene']['items'])
        if key not in seen:
            seen.add(key);unique.append(candidate)
    return _select_diverse(unique,count,scene)


def solve_baseline(scene,task,cfg,job,count,seed,deadline):
    began=time.monotonic()
    # Keep the first search bounded so model loading and repair share the same
    # overall deadline. Its completed answers are retained through later errors.
    allowance=min(12.,max(.01,(deadline-began-4.)*.25))
    if deadline-began<3.:
        return [],{},None
    request,output=job/'baseline-request.json',job/'baseline-output.json'
    dump(request,{'task':task,'proposal':task['scene'],'count':count,'seed':seed,
                  'seconds':max(.01,allowance-1.),'exportDomains':True,'engineeringObjective':True})
    solved=provider._run(cfg['solverPython'],'roomwise.instructscene.worker',request,output,cfg,
                         allowance,job/'baseline.log')
    candidates,rejected=provider.accepted_candidates(scene,task,solved['scenes'],count=count,seed=seed)
    domain_path=output.with_suffix('.domains.json')
    saved=json.loads(domain_path.read_text(encoding='utf-8')) if domain_path.is_file() else None
    return candidates,{'seconds':time.monotonic()-began,'solver':{k:v for k,v in solved.items() if k!='scenes'},
                       'accepted':len(candidates),'rejectedByApp':rejected},saved


def augment(scene,task,cfg,job,count,seed,deadline,model,preserved):
    proposal=provider._restore_poses(task['scene'],task['scene'],model['scene'],task['fixed_ids'])
    remaining=deadline-time.monotonic()-3.
    if remaining<2.:
        raise subprocess.TimeoutExpired('augmentation_budget',0)
    request,output=job/'augmentation-request.json',job/'augmentation-output.json'
    # If baseline construction ran out of its stage budget, explicitly build
    # input domains in a new worker before merging; never pretend they exist.
    dump(request,{'task':task,'proposal':proposal,'count':count,'seed':seed,
                  'seconds':max(.01,remaining-1.),'modelProposal':True,
                  'preservedDomains':preserved,'preserveInputCoverage':preserved is None,'exportDomains':True})
    solved=provider._run(cfg['solverPython'],'roomwise.instructscene.worker',request,output,cfg,
                         remaining,job/'augmentation.log')
    candidates,rejected=provider.accepted_candidates(scene,task,solved['scenes'],count=count,seed=seed,
                              model=model,source_infos=solved.get('sceneSources'))
    return candidates,{'solver':{k:v for k,v in solved.items() if k!='scenes'},
                       'accepted':len(candidates),'rejectedByApp':rejected}


def generate_room(scene,count,seed,cfg,job,deadline,*,enable_model=True):
    task=provider.make_task(scene,seed)
    diagnostics={'strategy':'baseline_then_model_domain_union','modelProposals':0,
                 'modelAttempted':False,'modelStatus':'not_started','stages':[],'coverage':task['coverage']}
    baseline,additional,preserved=[],[],None
    try:
        baseline,info,preserved=solve_baseline(scene,task,cfg,job,count,seed,deadline)
        diagnostics['baseline']=info
        diagnostics['stages'].append({'stage':'baseline','seconds':info.get('seconds',0.)})
    except (OSError,ValueError,KeyError,RuntimeError,subprocess.TimeoutExpired) as exc:
        diagnostics['baselineError']=type(exc).__name__+': '+str(exc)
    if enable_model and task['model_item_ids'] and deadline-time.monotonic()>8.:
        diagnostics['modelAttempted']=True
        try:
            request,output=job/'model-request.json',job/'model-output.json'
            model_task=conditioned_model_task(task,baseline)
            dump(request,model_task)
            diagnostics['graphHints']=model_task['graph_hints']
            began=time.monotonic()
            model=provider._run(cfg['modelPython'],'roomwise.instructscene.model',request,output,cfg,
                min(40.,max(.01,deadline-time.monotonic()-6.)),job/'model.log')
            # Keep the actual, unrestored neural proposal for the offline audit.
            dump(job/'raw-model-proposal.json',model)
            diagnostics.update(modelProposals=1,modelStatus='completed',weights=model['weights'])
            diagnostics['stages'].append({'stage':'model','seconds':time.monotonic()-began})
            began=time.monotonic()
            additional,info=augment(scene,task,cfg,job,count,seed,deadline,model,preserved)
            diagnostics['augmentation']=info
            diagnostics['stages'].append({'stage':'augmentation','seconds':time.monotonic()-began})
        except (OSError,ValueError,KeyError,RuntimeError,subprocess.TimeoutExpired) as exc:
            diagnostics.update(modelStatus='timeout' if isinstance(exc,subprocess.TimeoutExpired) else 'error',
                               modelError=type(exc).__name__+': '+str(exc))
    else:
        diagnostics['modelStatus']='skipped_no_coverage_or_budget'
    selected=choose_candidates(baseline,additional,count,scene)
    diagnostics.update(baselineAccepted=len(baseline),augmentationAccepted=len(additional),
        selectedModelCandidates=sum(bool(c['provenance']['layoutNetwork']) for c in selected),
        baselineRetained=bool(baseline),
        message=f'找到 {len(selected)} 套通过检查的方案。' if selected else '本轮未找到通过全部检查的布局。')
    diagnostics['rejectedByApp']=sum(diagnostics.get(k,{}).get('rejectedByApp',0) for k in ('baseline','augmentation'))
    diagnostics['status']=('ok' if selected else 'timeout' if diagnostics['modelStatus']=='timeout'
        else 'engine_error' if diagnostics['modelStatus']=='error' or diagnostics.get('baselineError') else 'no_candidate')
    if not selected:
        failures=[diagnostics.get(k,{}).get('solver',{}).get('failure') for k in ('augmentation','baseline')]
        failure=next((f for f in failures if f),None)
        if failure:
            diagnostics['failure']=failure
            diagnostics['message']=failure['message']
    if selected and not diagnostics['selectedModelCandidates']:
        diagnostics['message']+='采用已验证的基础方案；模型建议本轮未提供更优合格方案。'
    return {'baseVersion':scene.get('version',0),'candidates':selected,'diagnostics':diagnostics}
