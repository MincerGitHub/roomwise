"""Whole-house coordination around room-level pretrained proposals and CP-SAT.

The checkpoint remains a bedroom decoder. House topology, room assignment,
non-native rooms and final circulation are handled by the application.
"""
from copy import deepcopy
import json
import subprocess
import tempfile
import time
from pathlib import Path

from ..house_validation import (check_house_circulation, room_passes, room_scene,
                               sync_active_room, validate_house, validate_room)
from ..room_assignment import allocate_scene, assignment_plans
from ..supports import WALL_APPLIANCES
from .adaptation import MAX_ITEMS
from . import provider


def house_eligibility(scene):
    from ..house_layout import MAX_HOUSE_ROOMS, MAX_HOUSE_ITEMS
    if not scene.get("house"):
        return {"supported": False, "reasons": ["请先打开或导入全屋户型。"], "rooms": []}
    source = sync_active_room(scene)
    rooms, reasons, reports = source["house"]["rooms"], [], []
    if not 1 <= len(rooms) <= MAX_HOUSE_ROOMS or sum(len(r["items"]) for r in rooms) > MAX_HOUSE_ITEMS:
        reasons.append(f"全屋生成最多支持 {MAX_HOUSE_ROOMS} 个房间、{MAX_HOUSE_ITEMS} 件家具，每房间最多 {MAX_ITEMS} 件。")
    for room in rooms:
        result = provider.eligibility(room_scene(source, room), require_model=False, allow_empty=True)
        reports.append({"roomId": room["id"], "roomName": room["name"], **result})
        reasons.extend(room["name"]+"："+reason for reason in result["reasons"])
    if not any(r["coverage"]["modelItemIds"] for r in reports):
        reasons.append("全屋没有可由本版权重生成建议的家具；请使用功能组布局。")
    return {"supported": not reasons, "reasons": reasons, "rooms": reports,
            "roomCount": len(rooms), "itemCount": sum(len(r["items"]) for r in rooms)}


def _key(scene):
    return json.dumps(scene, sort_keys=True, ensure_ascii=False)


def _unchanged(local, initialization):
    from .quality import design_quality as layout_quality
    check = validate_room(local)
    choices = [{"scene": deepcopy(local), "validation": check, "mode": "instructscene",
                "score": round(100/(1+layout_quality(local)["penalty"]), 2),
                "provenance": {"initialization": initialization, "layoutNetwork": False}}] if room_passes(check) else []
    return {"candidates": choices, "diagnostics": {"message": "保留已通过检查的固定设施。",
                                                 "strategy": initialization}}


def _fixed_mounts(scene):
    return {i["id"]: (r["id"], deepcopy(i)) for r in scene["house"]["rooms"] for i in r["items"]
            if i["category"] in WALL_APPLIANCES}


def _search_house(scene, count=3, seed=42, *, use_model=True, deadline=None):
    from ..house_layout import (_failure, _generate_assigned_layouts, assert_house_invariants)
    started = time.monotonic()
    check, status = house_eligibility(scene), provider.engine_status()
    if not check["supported"] or not status["available"]:
        return _failure(scene, " ".join(check["reasons"]) or status["message"], scope="house", engine="instructscene",
                        eligibility=check, engineAvailable=status["available"])
    source = sync_active_room(scene)
    baseline = check_house_circulation(source)
    permanent = [c for c in baseline["checks"] if not c["satisfied"] and
                 (c["id"] == "entry" or c["id"].startswith(("boundary:", "overlap:")))]
    if permanent:
        return _failure(scene, "请先校对全屋结构："+"；".join(c["message"] for c in permanent),
                        scope="house", engine="instructscene", circulation=baseline)
    attempts, batches, cache, last = [], [], {}, None
    cfg = provider.configuration()
    seconds = min(cfg.get("houseSeconds", 180.), max(0., deadline-started)) if deadline is not None else cfg.get("houseSeconds",180.)
    deadline = started+seconds
    mounts = _fixed_mounts(source)
    try:
        groups, plans = assignment_plans(source, max_room_items=MAX_ITEMS, pinned_item_ids=mounts)
        with tempfile.TemporaryDirectory(prefix="roomwise-instructscene-house-") as directory:
            job = Path(directory)
            for plan_index, plan in enumerate(plans):
                if time.monotonic() >= deadline-8.:
                    break
                allocated, transfers = allocate_scene(source, groups, plan["mapping"])
                locals_by_id = {r["id"]: room_scene(allocated, r) for r in allocated["house"]["rooms"]}
                tasks, errors = {}, []
                for index, room in enumerate(allocated["house"]["rooms"]):
                    local = locals_by_id[room["id"]]
                    supported = provider.eligibility(local, require_model=False, allow_empty=True)
                    errors.extend(room["name"]+"："+reason for reason in supported["reasons"])
                    tasks[room["id"]] = {**provider.make_task(local, (seed+index*1009) % (2**31-1)),
                                          "room_id": room["id"]}
                if errors:
                    last = _failure(source, " ".join(errors), scope="house", engine="instructscene")
                    attempts.append({"roomTransfers": transfers, "candidateCount": 0, "message": last["diagnostics"]["message"]})
                    continue
                pending = [task for rid, task in tasks.items() if task["model_item_ids"] and _key(locals_by_id[rid]) not in cache]
                proposals = {}
                if pending and use_model:
                    model_request = job / f"model-request-{plan_index}.json"
                    model_request.write_text(json.dumps({"tasks": pending}), encoding="utf-8")
                    allowance = min(max(40., 30.+len(pending)*10.), deadline-time.monotonic()-8.)
                    if allowance <= 0:
                        break
                    batch_started = time.monotonic()
                    batch = provider._run(cfg["modelPython"], "roomwise.instructscene.model", model_request,
                                          job / f"model-{plan_index}.json", cfg, allowance, job / "model.log")
                    results = batch["results"]
                    if len(results) != len(pending) or {r["roomId"] for r in results} != {t["room_id"] for t in pending}:
                        raise ValueError("模型批次缺少房间或重复了房间")
                    proposals = {r["roomId"]: r for r in results}
                    batches.append({"plan": plan_index, "modelLoads": batch["modelLoads"],
                                    "roomIds": list(proposals), "weights": batch["weights"],
                                    "seconds": round(time.monotonic()-batch_started, 3)})
                room_order = list(tasks)
                def generate_room(local, mode, requested_count, room_seed):
                    rid = next(key for key in room_order if locals_by_id[key] == local)
                    task, model = tasks[rid], proposals.get(rid)
                    if not task["model_item_ids"] and all(i["locked"] or i["id"] in task["fixed_ids"]
                                                           for i in local["items"] if not i.get("supportId")):
                        return _unchanged(local, "fixed_fixtures")
                    remaining_rooms = max(1, sum(_key(locals_by_id[key]) not in cache for key in room_order[room_order.index(rid):]))
                    remaining = deadline-time.monotonic()-6.
                    if remaining <= 2.:
                        return _failure(local, "全屋生成剩余时间不足，请进入此房间继续生成。", searchBudgetExhausted=True)
                    # Model proposals and unmodelled rooms share one total house
                    # budget; preserve time for every remaining room and topology.
                    allowance = min(cfg["seconds"], remaining/remaining_rooms)
                    if allowance <= 2.:
                        return _failure(local, "全屋剩余预算不足以处理此房间，请分房间生成。", searchBudgetExhausted=True)
                    proposal = (provider._restore_poses(task["scene"], task["scene"], model["scene"], task["fixed_ids"])
                                if model else task["scene"])
                    if use_model and task["model_item_ids"] and model is None:
                        raise ValueError("待生成房间缺少预训练模型建议")
                    request = job / f"solver-request-{plan_index}-{room_order.index(rid)}.json"
                    request.write_text(json.dumps({"task": task, "proposal": proposal, "count": requested_count,
                                                  "seconds": max(.01, allowance-2.), "seed": room_seed,
                                                  "modelProposal":bool(model),"preserveInputCoverage":bool(model),
                                                  "engineeringObjective":True}), encoding="utf-8")
                    solved = provider._run(cfg["solverPython"], "roomwise.instructscene.worker", request,
                                           job / f"solver-{plan_index}-{room_order.index(rid)}.json", cfg,
                                           allowance, job / "solver.log")
                    candidates, rejected = provider.accepted_candidates(local, task, solved["scenes"],
                                             count=requested_count, seed=room_seed, model=model,source_infos=solved.get("sceneSources"))
                    return {"baseVersion": local.get("version", 0), "candidates": candidates,
                            "diagnostics": {"engine": "instructscene", "coverage": task["coverage"],
                                "modelProposals": int(model is not None), "rejectedByApp": rejected,
                                "solver": {k: v for k, v in solved.items() if k != "scenes"},
                                "message": f"找到 {len(candidates)} 套房间候选。" if candidates else "本轮未找到通过全部检查的房间候选。"}}
                response = _generate_assigned_layouts(allocated, "instructscene", count, seed, "house", started=started,
                                                      cache=cache, seconds=seconds-3., room_generator=generate_room,require_model=False)
                attempts.append({"roomTransfers": transfers, "allocationCost": plan["cost"],
                                 "candidateCount": len(response["candidates"]), "message": response["diagnostics"]["message"]})
                last = response
                accepted = []
                for candidate in response["candidates"]:
                    proposed = candidate["scene"]
                    assert_house_invariants(source, proposed, "house")
                    if _fixed_mounts(proposed) != mounts:
                        raise ValueError("全屋布局不得改变壁挂设备的安装房间、位置或属性")
                    final = validate_house(proposed)
                    if not final["valid"]:
                        continue
                    candidate["roomTransfers"] = transfers
                    origins = candidate["provenance"]["rooms"]
                    candidate["provenance"].update(layoutNetwork=any(r.get("layoutNetwork") for r in origins),
                        roomAssignment="bounded_functional_group_search", constraintSolver="cp_sat",
                        hierarchy="room_assignment_then_room_proposals_then_house_circulation")
                    candidate["summary"] = (f"InstructScene 分房间提供布局建议，经过功能组约束与全屋通路检查；"
                        f"保留 {len(proposed['house']['rooms'])} 个房间、{sum(len(r['items']) for r in proposed['house']['rooms'])} 件家具。")
                    if transfers:
                        candidate["summary"] += "房间调整："+"；".join(f"{r['label']}：{r['fromRoomName']}→{r['toRoomName']}" for r in transfers)+"。"
                    if not candidate["provenance"]["layoutNetwork"]:
                        candidate["summary"] = candidate["summary"].replace("InstructScene", "CP-SAT")
                    accepted.append(candidate)
                response["candidates"] = accepted
                if accepted:
                    response["diagnostics"].update(engine="instructscene", modelBatches=batches, searchBudgetSeconds=seconds,
                        roomAssignment={"enabled": True, "attempts": attempts,
                            "pinnedGroups": [{"itemIds": sorted(g["itemIds"]), "reasons": g["pinnedReasons"]} for g in groups if g["pinnedReasons"]]},
                        elapsedSeconds=round(time.monotonic()-started, 3))
                    if time.monotonic() > deadline:
                        raise subprocess.TimeoutExpired("instructscene_house", seconds)
                    return response
                response["diagnostics"]["message"] = "本轮房间候选未能组成通过全屋复验且包含模型结果的方案，请调整要求或分房间生成。"
    except subprocess.TimeoutExpired:
        last = _failure(source, "InstructScene 全屋生成达到本轮时间预算，未应用部分房间；可进入单个房间继续调整。",
                        scope="house", status="timeout", lastProgress=cfg.get("lastProgress"))
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        last = _failure(source, "InstructScene 全屋生成未完成，请检查本地模型环境或查看房间检查。",
                        scope="house", status="engine_error", error=str(exc))
    if last is None:
        last = _failure(source, "全屋生成在本轮预算内未找到合格方案，请进入单个房间继续调整。", scope="house")
    last["candidates"] = []
    last["diagnostics"].update(engine="instructscene", modelBatches=batches, roomAssignment={"enabled": True, "attempts": attempts},
                                elapsedSeconds=round(time.monotonic()-started, 3), searchBudgetSeconds=seconds)
    return last


def generate_house(scene,count=3,seed=42):
    started=time.monotonic()
    cfg=provider.configuration()
    deadline=started+cfg.get('houseSeconds',180.)
    from ..house_layout import _failure
    if not provider.BUSY.acquire(blocking=False):
        return _failure(scene,'InstructScene 正在处理另一项生成，请稍后重试。',scope='house',engine='instructscene')
    try:
        baseline=_search_house(scene,count,seed,use_model=False,
                               deadline=min(deadline-6.,started+min(45.,cfg.get('houseSeconds',180.)*.4)))
        neural=(_search_house(scene,count,seed,use_model=True,deadline=deadline)
                if deadline-time.monotonic()>8. else {'candidates':[],'diagnostics':{'status':'skipped_budget'}})
        best=max((c['score'] for c in baseline['candidates']),default=-float('inf'))
        pool=[*baseline['candidates'],*[c for c in neural['candidates'] if c['score']>best+1e-8]]
        selected=[];seen=set()
        for candidate in sorted(pool,key=lambda c:-c['score']):
            key=_key(candidate['scene'])
            if key not in seen:
                seen.add(key);selected.append(candidate)
            if len(selected)>=count:break
        response=neural if not selected else {**baseline,'candidates':selected}
        response['diagnostics']={**response['diagnostics'],'engine':'instructscene',
            'strategy':'baseline_then_model_domain_union','baselineAccepted':len(baseline['candidates']),
            'baseline':baseline['diagnostics'],'augmentation':neural['diagnostics'],
            'selectedModelCandidates':sum(bool(c['provenance'].get('layoutNetwork')) for c in selected),
            'elapsedSeconds':round(time.monotonic()-started,3),'searchBudgetSeconds':cfg.get('houseSeconds',180.)}
        if selected and not response['diagnostics']['selectedModelCandidates']:
            response['diagnostics']['message']='采用已验证的基础全屋方案；模型建议本轮未提供更优合格方案。'
        return response
    finally:
        provider.BUSY.release()
