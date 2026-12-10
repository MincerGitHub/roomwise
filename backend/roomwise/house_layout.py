"""Compose existing room layouts with explicit scope and whole-house checks."""
from copy import deepcopy
import json
import time
import uuid

from .generator import generate_layouts,search_time_limit
from .geometry import assert_invariants
from .house_validation import (check_house_circulation, room_passes, room_scene,
                               sync_active_room, validate_house, validate_room)

MAX_HOUSE_ROOMS = 12
MAX_HOUSE_ITEMS = 160
HOUSE_SEARCH_SECONDS = 45.
BEAM_WIDTH = 12


def _replace_room(scene, room_id, layout):
    result = deepcopy(scene)
    target = next(room for room in result["house"]["rooms"] if room["id"] == room_id)
    target["items"] = deepcopy(layout["items"])
    if result["activeRoomId"] == room_id:
        result["items"] = deepcopy(target["items"])
    return result


def assert_house_invariants(original, proposed, scope):
    if original["house"]["structure"] != proposed["house"]["structure"]:
        raise ValueError("布局不得修改全屋结构")
    if original["house"].get("entryOpeningId") != proposed["house"].get("entryOpeningId"):
        raise ValueError("布局不得修改入户门")
    if original["activeRoomId"] != proposed["activeRoomId"]:
        raise ValueError("生成不得切换当前房间")
    old_rooms, new_rooms = original["house"]["rooms"], proposed["house"]["rooms"]
    if [room["id"] for room in old_rooms] != [room["id"] for room in new_rooms]:
        raise ValueError("布局不得增删或调换房间")
    if scope == "house":
        from .room_assignment import furniture_groups
        old_items = [item for room in old_rooms for item in room["items"]]
        new_items = [item for room in new_rooms for item in room["items"]]
        flat_old = {"room": original["house"]["structure"], "items": old_items}
        flat_new = {"room": proposed["house"]["structure"], "items": new_items}
        assert_invariants(flat_old, flat_new)
        old_by_id = {item["id"]: item for item in old_items}
        for item in new_items:
            old_item = old_by_id[item["id"]]
            if {k: v for k, v in old_item.items() if k not in {"x", "z", "rotation"}} != {
                    k: v for k, v in item.items() if k not in {"x", "z", "rotation"}}:
                raise ValueError("布局不得修改家具的身份、尺寸、资产或锁定要求")
        owners = {item["id"]: room["id"] for room in new_rooms for item in room["items"]}
        for group in furniture_groups(original):
            destinations = {owners[key] for key in group["itemIds"]}
            if len(destinations) != 1:
                raise ValueError("布局不得拆散已有功能组或家具关系")
            if group["pinnedReasons"] and destinations != {group["roomId"]}:
                raise ValueError("布局不得改变已锁定或受房间要求约束的家具所属房间")
        old_preferences = sorted(json.dumps(p, sort_keys=True, ensure_ascii=False) for room in old_rooms for p in room["preferences"])
        new_preferences = sorted(json.dumps(p, sort_keys=True, ensure_ascii=False) for room in new_rooms for p in room["preferences"])
        if old_preferences != new_preferences:
            raise ValueError("布局不得丢弃或修改明确的家具要求")
    for old, new in zip(old_rooms, new_rooms):
        if scope == "room" and old["id"] != original["activeRoomId"]:
            if old != new:
                raise ValueError("当前房间布局不得修改其他房间")
            continue
        if scope == "room":
            assert_invariants(room_scene(original, old), room_scene(proposed, new))
        excluded = {"items", "preferences"} if scope == "house" else {"items"}
        if {k: v for k, v in old.items() if k not in excluded} != {k: v for k, v in new.items() if k not in excluded}:
            raise ValueError("布局不得改变房间属性或明确要求")
    active = next(room for room in new_rooms if room["id"] == proposed["activeRoomId"])
    if any(proposed.get(key, []) != active.get(key, []) for key in ("room", "items", "preferences", "roomGoals")):
        raise ValueError("当前房间与全屋保存内容不一致")


def _failure(scene, message, **diagnostics):
    return {"baseVersion": scene.get("version", 0), "candidates": [],
            "diagnostics": {"message": message, **diagnostics}}


def _generate_assigned_layouts(scene, mode="hybrid", count=3, seed=42, scope="room", *, started=None, cache=None,
                               room_generator=None, seconds=HOUSE_SEARCH_SECONDS,require_model=True,
                               reuse_current=False,room_time_slice=None):
    if not scene.get("house"):
        if scope == "house":
            return _failure(scene, "请先导入或设置包含多个房间和门洞的全屋户型。", scope=scope)
        return generate_layouts(scene, mode, count, seed)
    source = sync_active_room(scene)
    rooms = source["house"]["rooms"]
    if len(rooms) > MAX_HOUSE_ROOMS or sum(len(room["items"]) for room in rooms) > MAX_HOUSE_ITEMS:
        return _failure(source, f"全屋布局单次最多支持{MAX_HOUSE_ROOMS}个房间、{MAX_HOUSE_ITEMS}件家具，请分区调整。", scope=scope)
    started = time.monotonic() if started is None else started
    cache = {} if cache is None else cache
    baseline = check_house_circulation(source)
    if scope == "room":
        target = next(room for room in rooms if room["id"] == source["activeRoomId"])
        response = generate_layouts(room_scene(source, target), mode, count, seed)
        prior_failures = {check["id"] for check in baseline["checks"] if not check["satisfied"]}
        accepted, rejected = [], []
        for candidate in response["candidates"]:
            if not room_passes(validate_room(candidate["scene"])):
                continue
            proposed = _replace_room(source, target["id"], candidate["scene"])
            assert_house_invariants(source, proposed, scope)
            circulation = check_house_circulation(proposed)
            added = [check for check in circulation["checks"] if not check["satisfied"] and check["id"] not in prior_failures]
            if added:
                rejected.extend(added)
                continue
            whole = validate_house(proposed)
            accepted.append({**candidate, "scene": proposed, "scope": scope, "roomId": target["id"],
                             "affectedRoomIds": [target["id"]], "houseValidation": whole,
                             "summary": f"仅调整{target['name']}，其他房间保持原样。"+candidate["summary"]})
        response["candidates"] = accepted
        response["diagnostics"].update(scope=scope, roomId=target["id"], untouchedRoomIds=[room["id"] for room in rooms if room != target],
                                       circulationRejected=rejected)
        if rejected and not accepted:
            response["diagnostics"]["message"] = "当前房间候选会阻断原有全屋通路，未应用："+"；".join(dict.fromkeys(c["message"] for c in rejected))
        elif accepted and not accepted[0]["houseValidation"]["valid"]:
            response["diagnostics"]["message"] = "当前房间候选通过检查；全屋仍有原有问题，其他房间未改动，请查看全屋检查。"
        return response

    permanent = [row for row in baseline["checks"] if not row["satisfied"] and
                 (row["id"] == "entry" or row["id"].startswith(("boundary:", "overlap:")))]
    if permanent:
        return _failure(source, "请先校对全屋结构："+"；".join(row["message"] for row in permanent),
                        scope=scope, circulation=baseline)
    options, statuses = {}, []
    for index, room in enumerate(rooms):
        if time.monotonic()-started > seconds:
            return _failure(source, "全屋搜索已达到本轮时间预算，未修改任何房间；可进入单个房间继续调整。",
                            scope=scope, roomResults=statuses, searchBudgetExhausted=True)
        local = room_scene(source, room)
        current = validate_room(local)
        can_retain=reuse_current and mode in {'hybrid','rules'} and room_passes(current)
        if can_retain:
            choices=[]
            response={'diagnostics':{'message':'保留当前已通过检查的房间，优先处理其他房间的冲突。'}}
        elif room["items"]:
            cache_key = ('repair_first:' if reuse_current else '')+json.dumps(local, sort_keys=True, ensure_ascii=False)
            if cache_key not in cache:
                remaining=started+seconds-time.monotonic()-2.
                if remaining<=.05:
                    return _failure(source,f"全屋剩余预算不足以处理{room['name']}，未修改任何房间。",
                        scope=scope,roomResults=statuses,failedRoomId=room['id'],searchBudgetExhausted=True)
                allowance=min(remaining,room_time_slice) if room_time_slice is not None else remaining
                with search_time_limit(time.monotonic()+allowance):
                    cache[cache_key] = (room_generator or generate_layouts)(local, mode, min(count, 3), (seed+index*1009) % (2**31-1))
            response = cache[cache_key]
            choices = response["candidates"]
        else:
            checks = validate_room(local)
            choices = [{"scene": local, "score": 100., "validation": checks,
                        "provenance": {"initialization": "empty_room", "layoutNetwork": False}}] if room_passes(checks) else []
            response = {"diagnostics": {"message": "空房间保留，未自动添加家具。"}}
        # Preserve a usable input as an additional choice so full-house
        # coordination can avoid disturbing an already satisfactory room.
        current_usable=room_passes(current)
        if mode=='instructscene' and current_usable:
            from .instructscene.provider import make_task
            from .instructscene.contract import accept
            current_usable=accept(make_task(local,seed),local)['accepted']
        if current_usable and mode != "model":
            current_score = 99.
            if mode == "instructscene":
                from .instructscene.quality import design_quality as layout_quality
                current_score = round(100/(1+layout_quality(local)["penalty"]), 2)
            choices = [*choices, {"scene": local, "score": current_score, "validation": current,
                                 "provenance": {"initialization": "current", "layoutNetwork": False}}]
        usable, seen = [], set()
        for candidate in choices:
            key = tuple((item["id"], item["x"], item["z"], item["rotation"]) for item in candidate["scene"]["items"])
            if key in seen:
                continue
            seen.add(key)
            check = validate_room(candidate["scene"])
            if room_passes(check):
                usable.append(candidate)
        statuses.append({"roomId": room["id"], "roomName": room["name"], "candidateCount": len(usable),
                         "message": response["diagnostics"]["message"],
                         'retainedCurrent':can_retain,
                         "generation": response['diagnostics']})
        if not usable:
            return _failure(source, f"{room['name']}未找到通过检查的布局，整套方案未修改。"+response["diagnostics"]["message"],
                            scope=scope, failedRoomId=room["id"], roomResults=statuses)
        options[room["id"]] = usable
    beam = [(0., source, [])]
    for room in rooms:
        if time.monotonic()-started > seconds:
            return _failure(source, "全屋组合搜索达到时间预算，未修改任何房间；请分房间继续调整。", scope=scope, roomResults=statuses)
        expanded = []
        for score, working, provenance in beam:
            for option in options[room["id"]]:
                proposed = _replace_room(working, room["id"], option["scene"])
                expanded.append((score+option["score"], proposed,
                                 [*provenance, {"roomId": room["id"], "mode": option.get("mode", "current"),
                                                **option.get("provenance", {})}]))
        expanded.sort(key=lambda value: (sum(not row["satisfied"] for row in check_house_circulation(value[1])["checks"]),
            not any(r.get("layoutNetwork") for r in value[2]) if mode == "instructscene" and require_model else False, -value[0]))
        # Rank by whole-house connectivity before the rooms' soft scores.
        # A bounded beam can miss a feasible combination; no result is a
        # search failure, never proof that the house has no possible layout.
        beam = expanded[:BEAM_WIDTH]
    candidates, rejected, seen = [], [], set()
    for score, proposed, provenance in beam:
        if time.monotonic()-started>seconds:break
        if mode == "instructscene" and require_model and not any(room.get("layoutNetwork") for room in provenance):
            continue
        assert_house_invariants(source, proposed, scope)
        checks = validate_house(proposed)
        if not checks["valid"]:
            rejected.append(checks)
            continue
        fingerprint = tuple((room["id"], tuple((i["id"], round(i["x"], 2), round(i["z"], 2), i["rotation"]) for i in room["items"]))
                            for room in proposed["house"]["rooms"])
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        candidates.append({"id": uuid.uuid4().hex[:12], "scene": proposed, "scope": scope,
                           "affectedRoomIds": [room["id"] for room in rooms], "validation": checks,
                           "requirements": checks["requirements"], "functionalRelations": checks["functionalRelations"],
                           "functionalSpaces": checks["functionalSpaces"], "houseValidation": checks,
                           "score": round(score/max(1, len(rooms)), 2), "mode": "house_"+mode,
                           "provenance": {"initialization": "room_candidate_composition", "rooms": provenance},
                           "summary": f"全屋{len(rooms)}个房间、{sum(len(room['items']) for room in rooms)}件家具，逐房间生成并通过全屋通路检查；家具身份、尺寸和锁定要求保留。"})
        if len(candidates) == count:
            break
    return {"baseVersion": source.get("version", 0), "candidates": candidates,
            "diagnostics": {"scope": scope, "roomResults": statuses, "elapsedSeconds": round(time.monotonic()-started, 3),
                            "combinationsChecked": len(candidates)+len(rejected), "beamWidth": BEAM_WIDTH,
                            "message": f"找到{len(candidates)}套通过逐房间与全屋通路检查的方案。" if candidates else
                                       "各房间已有候选，但组合后未通过全屋通路检查；未修改任何房间。",
                            "circulation": rejected[0]["circulation"] if rejected and not candidates else None}}


def generate_scoped_layouts(scene, mode="hybrid", count=3, seed=42, scope="room"):
    if mode=='constraints' and scope!='room':
        return _failure(scene,'约束搜索实验暂只支持单房间，请先选中房间。',scope=scope)
    if mode == "instructscene" and scope == "house":
        from .instructscene.house import generate_house
        return generate_house(scene, count, seed)
    if scope != "house" or not scene.get("house"):
        return _generate_assigned_layouts(scene, mode, count, seed, scope)
    from .room_assignment import allocate_scene, assignment_plans
    source = sync_active_room(scene)
    rooms = source["house"]["rooms"]
    if len(rooms) > MAX_HOUSE_ROOMS or sum(len(room["items"]) for room in rooms) > MAX_HOUSE_ITEMS:
        return _generate_assigned_layouts(source, mode, count, seed, scope)
    started, cache = time.monotonic(), {}
    groups, plans = assignment_plans(source)
    attempts, last, fallback = [], None, None
    phases=(('first_complete',1,True,3.),('alternatives',count,False,None)) if mode in {'rules','hybrid'} else (('model',count,False,None),)
    for phase,requested,reuse,slice_seconds in phases:
        for plan in plans:
            if time.monotonic()-started>HOUSE_SEARCH_SECONDS-2.:break
            allocated, transfers = allocate_scene(source, groups, plan["mapping"])
            response = _generate_assigned_layouts(allocated, mode, requested, seed, scope, started=started, cache=cache,
                reuse_current=reuse,room_time_slice=slice_seconds)
            attempts.append({"roomTransfers": transfers, "allocationCost": plan["cost"],
                             'phase':phase,"candidateCount": len(response["candidates"]),
                             'failedRoomId':response['diagnostics'].get('failedRoomId'),
                             "message": response["diagnostics"]["message"]})
            last = response
            for candidate in response["candidates"]:
                assert_house_invariants(source, candidate["scene"], "house")
                candidate["roomTransfers"] = transfers
                candidate["provenance"]["roomAssignment"] = "bounded_functional_group_search"
                if transfers:
                    candidate["summary"] += "房间调整："+"；".join(f"{row['label']}：{row['fromRoomName']}→{row['toRoomName']}" for row in transfers)+"。"
                else:
                    candidate["summary"] += "本方案沿用原房间分配。"
            if response['candidates']:
                # An unchanged valid house is a real fallback. Try one normal
                # search for alternatives, but never discard this verified whole.
                if mode!='model' and all(c['scene']['house']==source['house'] for c in response['candidates']):
                    fallback=response
                    break
                response["diagnostics"].update(roomAssignment={"enabled": True, "attempts": attempts,
                    "pinnedGroups": [{"itemIds": sorted(group["itemIds"]), "reasons": group["pinnedReasons"]}
                                     for group in groups if group["pinnedReasons"]]},
                    strategy='first_complete_then_alternatives',elapsedSeconds=round(time.monotonic()-started, 3))
                return response
        if fallback and (phase=='alternatives' or time.monotonic()-started>HOUSE_SEARCH_SECONDS-2.):break
    if fallback:
        fallback['diagnostics'].update(roomAssignment={'enabled':True,'attempts':attempts},
            strategy='verified_current_house_retained',elapsedSeconds=round(time.monotonic()-started,3),
            message='当前整套布局已通过检查；本轮未找到更好的替代方案，保留已验证的整套结果。')
        return fallback
    if last is None:
        last = _failure(source, "本轮全屋分房搜索达到预算，未修改任何家具；可调整或解除所属房间锁定后重试。", scope="house")
    pinned = [{"itemIds": sorted(group["itemIds"]), "reasons": group["pinnedReasons"]}
              for group in groups if group["pinnedReasons"]]
    last["diagnostics"].update(roomAssignment={"enabled": True, "attempts": attempts, "pinnedGroups": pinned},
                                elapsedSeconds=round(time.monotonic()-started, 3))
    failed=last['diagnostics'].get('failedRoomId')
    if failed:
        name=next((r['name'] for r in rooms if r['id']==failed),failed)
        last['diagnostics']['failedRoomName']=name
        if not last['diagnostics']['message'].startswith(name):
            last['diagnostics']['message']=f"全屋生成卡在{name}："+last['diagnostics']['message']
    if time.monotonic()-started>HOUSE_SEARCH_SECONDS-2.:
        last['diagnostics']['searchBudgetExhausted']=True
    return last
