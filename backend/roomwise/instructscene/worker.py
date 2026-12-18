"""Isolated CP-SAT worker using the formal application's full acceptance checks."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import time

from .contract import accept
from .solver import build_domains, cp_solve, merge_domains,engineering_costs
from .search_feedback import describe_failure


def main():
    started = time.monotonic()
    request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    task, proposal = request["task"], request["proposal"]
    deadline = started + request["seconds"]
    progress_path = Path(sys.argv[2]).with_suffix(".progress.json")
    def progress(stage, **details):
        progress_path.write_text(json.dumps({"stage": stage, "seconds": time.monotonic()-started, **details}), encoding="utf-8")
    # Model proposals may be outside the room; preserve a bounded anchor so a
    # bad stochastic sample cannot exhaust domain construction with huge bounds.
    proposal = deepcopy(proposal)
    for item in proposal["items"]:
        if not item["locked"] and item["id"] not in task["fixed_ids"]:
            item["x"] = min(task["scene"]["room"]["width"], max(0., item["x"]))
            item["z"] = min(task["scene"]["room"]["depth"], max(0., item["z"]))
    scenes, scene_sources, attempts, seen = [], [], [], set()
    previous_solve_seconds = 0.
    try:
        progress("domains")
        limit=request.get('domainLimit',96)
        if limit not in (96,384):raise ValueError('Unsupported finite candidate limit')
        expanded=bool(request.get('expandPositions',False))
        if limit==96 and not expanded:
            domains, domain_info = build_domains(task, proposal, deadline=deadline)
        else:
            domains, domain_info = build_domains(task, proposal, limit=limit, deadline=deadline,expanded=expanded)
        domain_info['expandedPositions']=expanded
        if request.get('preserveInputCoverage') and request.get('preservedDomains') is None:
            base,_=build_domains(task,task['scene'],deadline=deadline)
            request['preservedDomains']={'task':deepcopy(task),'domains':base}
        if request.get('preservedDomains') is not None:
            saved=request['preservedDomains']
            if saved['task'] != task:
                raise ValueError('Preserved domains belong to another task')
            domains=merge_domains(task,saved['domains'],domains,deadline)
            domain_info={**domain_info,'sizes':[len(d['options']) for d in domains],
                'preservedSizes':[d['baseline_options'] for d in domains],
                'modelAddedSizes':[d['sources'].count('model_added') for d in domains],
                'cap_per_group':192,'baselineCoveragePreserved':True,
                'objective':'local_engineering_preference_full_scene_quality_checked_afterward'}
        elif request.get('engineeringObjective'):
            for domain in domains:
                domain['costs']=engineering_costs(task,domain['options'],deadline)
            domain_info['objective']='local_engineering_preference_full_scene_quality_checked_afterward'
        if request.get('exportDomains'):
            Path(sys.argv[2]).with_suffix('.domains.json').write_text(
                json.dumps({'task':task,'domains':domains},ensure_ascii=False),encoding='utf-8')
        progress("domains_complete", domains=domain_info)
        # Always run CP-SAT, including when the raw proposal happens to pass.
        # Each returned pose remains an actual member of the finite domains.
        for index in range(request["count"]):
            remaining = deadline-time.monotonic()
            # Leave time to write completed results. In particular, do not lose
            # two accepted layouts by starting an unaffordable third search.
            if remaining < 1. or (scenes and remaining < max(2., previous_solve_seconds*1.5+1.)):
                break
            task["seed"] = (request["seed"]+index) % (2**31-1)
            progress("cp_sat", candidate=index, domains=domain_info)
            allowance = (remaining-1.)/(request["count"]-index)
            result = cp_solve(task, proposal, domains, seconds=max(.01, allowance))
            previous_solve_seconds = result["seconds"]
            attempts.append({key: value for key, value in result.items() if key != "scene"})
            answer = result.get("scene")
            if not answer or time.monotonic() >= deadline:
                break
            fingerprint = tuple(round(item[key], 3) for item in answer["items"] for key in ("x", "z", "rotation"))
            if fingerprint not in seen and accept(task, answer)["accepted"]:
                seen.add(fingerprint)
                scenes.append(answer)
                choices=result.get('attempts',[])
                selected=result.get('selectedChoices',choices[-1]['choices'] if choices else [])
                model_options=sum(d.get('sources',['input']*len(d['options']))[k]=='model_added'
                                  for d,k in zip(domains,selected))
                scene_sources.append({'modelAddedGroups':model_options,
                    'layoutNetwork':bool(model_options) if request.get('preservedDomains') is not None
                                    else bool(request.get('modelProposal',False))})
            # Remove one selected movable group option to obtain a genuinely
            # different solution. Do not invent three copies of one layout.
            changed = False
            for domain in domains:
                ids = domain["spec"]["ids"]
                if len(domain["options"]) < 2:
                    continue
                chosen = {i["id"]: i for i in answer["items"]}
                nearby=[k for k,group in enumerate(domain['options']) if all(
                    ((i['x']-chosen[i['id']]['x'])**2+(i['z']-chosen[i['id']]['z'])**2)**.5<.22
                    and abs((i['rotation']-chosen[i['id']]['rotation']+180)%360-180)<15.
                    for i in group)]
                # A centimetre wall-gap variation is not another arrangement.
                # If this group cannot vary meaningfully, try a different group.
                if nearby and len(nearby)<len(domain['options']):
                    for k in reversed(nearby):
                        domain['options'].pop(k);domain['costs'].pop(k)
                        if 'sources' in domain:domain['sources'].pop(k)
                    changed=True
                if changed:
                    break
            if not changed:
                break
        output = {"scenes": scenes, "sceneSources":scene_sources,"domains": domain_info, "attempts": attempts}
        if not scenes:
            output['failure']=next((a['failure'] for a in reversed(attempts) if a.get('failure')),
                                  describe_failure(task,domains,[],attempts[-1].get('status','NOT_STARTED') if attempts else 'NOT_STARTED'))
    except TimeoutError:
        output = {"scenes": scenes,"sceneSources":scene_sources, "attempts": attempts, "status": "domain_budget_exhausted"}
    output["seconds"] = time.monotonic()-started
    Path(sys.argv[2]).write_text(json.dumps(output, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
