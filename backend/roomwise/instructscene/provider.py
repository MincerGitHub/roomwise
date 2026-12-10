"""Optional production entry: pretrained proposal -> CP-SAT -> independent checks.

No torch/OR-Tools imports in the web process and no downloads. A verified
constraint baseline is retained; heavy stages use configured local environments.
"""
from copy import deepcopy
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import uuid

from ..bedside_constraints import bedside_assignments, evaluate_bedside_groups
from ..functional_constraints import functional_pairs, evaluate_functional_spaces
from ..geometry import assert_invariants, room_polygon
from ..house_validation import room_passes, validate_room
from ..storage import runtime_directory
from ..relative_constraints import target_axes
from .adaptation import partition, MAX_ITEMS, MAX_MODEL_ITEMS, attachment_errors

DATA = Path(__file__).resolve().parent
BUSY = threading.Lock()
PROXIES = json.loads((DATA / "appearance_proxies.json").read_text(encoding="utf-8"))["proxies"]
REQUIRED = ("upstream/src/models/sg2sc_diffusion.py", "upstream/src/models/objfeat_vqvae.py",
            "resources/bedroom_sg2scdiffusion_objfeat_epoch_01999.pth",
            "resources/threedfront_objfeat_vqvae_epoch_01999.pth", "resources/objfeat_bounds.pkl")


def configuration():
    path = Path(os.getenv("ROOMWISE_INSTRUCTSCENE_CONFIG", str(runtime_directory() / "instructscene.local.json")))
    try:
        value = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        if not isinstance(value, dict):
            value = {}
    except (OSError, ValueError):
        value = {}
    root = os.getenv("ROOMWISE_INSTRUCTSCENE_ROOT", value.get("root", ""))
    root = root if isinstance(root, str) else ""
    if not root:
        root = next((str(p / "experiments/instructscene") for p in DATA.parents
                     if (p / "experiments/instructscene/upstream").is_dir()), "")
    base = Path(root) if root else None
    solver = os.getenv("ROOMWISE_INSTRUCTSCENE_SOLVER_PYTHON", value.get("solverPython", ""))
    solver = solver if isinstance(solver, str) else ""
    if not solver and base:
        solver = str(base / "v3-capacity/.venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python"))
    model = os.getenv("ROOMWISE_INSTRUCTSCENE_MODEL_PYTHON", value.get("modelPython", ""))
    model = model if isinstance(model, str) else ""
    try:
        seconds = min(90., max(15., float(value.get("seconds", 60.))))
    except (TypeError, ValueError):
        seconds = 60.
    try:
        house_seconds = min(600., max(30., float(value.get("houseSeconds", 180.))))
    except (TypeError, ValueError):
        house_seconds = 180.
    return {"root": root, "solverPython": solver, "modelPython": model, "seconds": seconds,
            "houseSeconds": house_seconds}


def engine_status():
    cfg = configuration()
    missing = []
    if not cfg["root"] or not all((Path(cfg["root"]) / file).is_file() for file in REQUIRED):
        missing.append("模型资源")
    missing += [name for name, key in (("模型 Python 环境", "modelPython"), ("CP-SAT Python 环境", "solverPython"))
                if not cfg[key] or not Path(cfg[key]).is_file()]
    return {"available": not missing, "name": "InstructScene + CP-SAT",
            "message": "支持全屋与单房间、异形轮廓和混合家具；首次生成需要加载模型。" if not missing else
                       "尚未配置 InstructScene：缺少" + "、".join(missing) + "。",
            "scope": ["room", "house"], "maxItems": MAX_ITEMS, "maxModelItems": MAX_MODEL_ITEMS,
            "maxHouseRooms": 12, "maxHouseItems": 160,
            "categories": sorted(set(PROXIES)-{"ceiling_lamp", "pendant_lamp"}), "roomShapes": ["rectangle", "polygon"],
            "capabilities": ["mixed_categories", "fixed_wall_appliances", "surface_attachments", "multiple_seats"],
            "pretrainedComponent": "graph_to_layout_decoder",
            "appearance": "same_category_dataset_proxy", "textToGraphPrior": False}


def eligibility(scene, scope="room", *, require_model=True, allow_empty=False):
    if scope == "house":
        from .house import house_eligibility
        return house_eligibility(scene)
    reasons = []
    room, items = scene["room"], scene["items"]
    if not (0 if allow_empty else 1) <= len(items) <= MAX_ITEMS:
        reasons.append(f"引擎支持 1–{MAX_ITEMS} 件家具（含台面物品）。")
    if max(room["width"], room["depth"]) > 10 or not room_polygon(room).is_valid:
        reasons.append("引擎支持长宽不超过 10 米、轮廓有效的单房间。")
    reasons.extend(error["message"] for error in attachment_errors(scene))
    unsupported = [i["label"] for i in items if i["category"] in {"ceiling_lamp", "pendant_lamp"}]
    if unsupported:
        reasons.append("当前暂不支持吊灯布局："+"、".join(unsupported)+"。")
    coverage = partition(scene)
    if require_model and not coverage["modelItemIds"]:
        reasons.append("当前房间没有可由本版权重生成建议的家具；请使用功能组布局。")
    return {"supported": not reasons, "reasons": list(dict.fromkeys(reasons)), "coverage": coverage}


def make_task(scene, seed):
    local = deepcopy(scene)
    if local.get("house"):
        local.pop("house", None)
        local.pop("activeRoomId", None)
    groups, occupied = [], set()
    for preference in bedside_assignments(local).values():
        bed, stand = preference["targetId"], preference["itemId"]
        group = next((g for g in groups if g["ids"][0] == bed), None)
        if group:
            group["ids"].append(stand)
        else:
            groups.append({"kind": "bed", "ids": [bed, stand]})
        occupied.update((bed, stand))
    for kind, anchor, child in functional_pairs(local):
        group = next((g for g in groups if g["ids"][0] == anchor and g["kind"] == kind), None)
        if child not in occupied and (anchor not in occupied or group):
            if group:
                group["ids"].append(child)
            else:
                groups.append({"kind": kind, "ids": [anchor, child]})
            occupied.update((anchor, child))
    # Formal relative-position execution preserves the reference furniture.
    coverage = partition(local)
    fixed = coverage["fixedIds"]
    by_id = {i["id"]: i for i in local["items"]}
    hints = []
    for p in local.get("preferences", []):
        if p["kind"] not in {"relative_position", "bedside"}:
            continue
        anchor = by_id[p["targetId"]]
        side = p.get("side") if p["kind"] == "bedside" else p.get("direction")
        if side not in {"left", "right", "front", "back"}:
            continue
        lx, lz = {"left": (-1, 0), "right": (1, 0), "front": (0, 1), "back": (0, -1)}[side]
        forward, right = target_axes(anchor)
        dx, dz = right[0]*lx+forward[0]*lz, right[1]*lx+forward[1]*lz
        predicate = ("right of" if dx > 0 else "left of") if abs(dx) > abs(dz) else ("in front of" if dz > 0 else "behind")
        hints.append([p["itemId"], predicate, p["targetId"]])
    return {"scene": local, "relations": [], "functional_groups": groups, "fixed_ids": fixed,
            "graph_hints": hints, "seed": seed, "model_item_ids": coverage["modelItemIds"], "coverage": coverage}


def _run(python, module, request, output, cfg, timeout, log):
    env = {**os.environ, "PYTHONPATH": str(DATA.parents[1]), "PYTHONIOENCODING": "utf-8",
           "ROOMWISE_INSTRUCTSCENE_ROOT": cfg["root"]}
    with log.open("w", encoding="utf-8") as stream:
        process = subprocess.Popen([python, "-m", module, str(request), str(output)], env=env,
                                   stdout=stream, stderr=stream,
                                   creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
        try:
            code = process.wait(timeout=max(.01, timeout))
        except subprocess.TimeoutExpired:
            progress_path = output.with_suffix(".progress.json")
            if progress_path.is_file():
                try:
                    cfg["lastProgress"] = json.loads(progress_path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    pass
            try:
                if sys.platform == "win32":
                    subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW, timeout=5)
            finally:
                if process.poll() is None:
                    process.kill()
                process.wait(timeout=5)
            raise
    if code or not output.is_file():
        error_log = runtime_directory() / "instructscene-last-error.log"
        error_log.parent.mkdir(parents=True, exist_ok=True)
        error_log.write_text(log.read_text(encoding="utf-8", errors="replace")[-8000:], encoding="utf-8")
        raise RuntimeError(f"{module.rsplit('.', 1)[-1]} exited with code {code}")
    return json.loads(output.read_text(encoding="utf-8"))


def _restore_poses(original, task_scene, result, fixed_ids=()):
    if {i["id"] for i in result["items"]} != {i["id"] for i in original["items"]} or len(result["items"]) != len(original["items"]):
        raise ValueError("家具数量或身份被修改")
    before = {i["id"]: i for i in task_scene["items"]}
    for item in result["items"]:
        if {k: v for k, v in item.items() if k not in {"x", "z", "rotation"}} != {
                k: v for k, v in before[item["id"]].items() if k not in {"x", "z", "rotation"}}:
            raise ValueError("家具尺寸、资产或锁定要求被修改")
        if not all(isinstance(item[k], (int, float)) and not isinstance(item[k], bool) and math.isfinite(item[k])
                   for k in ("x", "z", "rotation")):
            raise ValueError("家具坐标无效")
        if item["id"] in fixed_ids and any(abs(item[k]-before[item["id"]][k]) > 1e-6 for k in ("x", "z", "rotation")):
            raise ValueError("参照家具必须保持原位")
    poses = {i["id"]: i for i in result["items"]}
    proposed = deepcopy(original)
    for item in proposed["items"]:
        item.update({key: poses[item["id"]][key] for key in ("x", "z", "rotation")})
    assert_invariants(original, proposed)
    return proposed


def accepted_candidates(scene, task, scenes, *, count, seed, model=None,source_infos=None):
    """One authoritative result boundary for both room and house entry points."""
    from .quality import design_quality as layout_quality
    from ..generator import _select_diverse
    candidates, rejected = [], 0
    from .contract import accept
    for index,raw in enumerate(scenes):
        proposed = _restore_poses(scene, task["scene"], raw, task["fixed_ids"])
        check = validate_room(proposed)
        if not accept(task,proposed)['accepted']:
            rejected += 1
            continue
        quality = layout_quality(proposed)
        origin=source_infos[index] if source_infos and index<len(source_infos) else {}
        used_model=bool(model) and origin.get('layoutNetwork',True)
        candidates.append({"id": uuid.uuid4().hex[:12], "scene": proposed,
            "validation": check, "requirements": check["requirements"],
            "functionalRelations": check["functionalRelations"], "functionalSpaces": check["functionalSpaces"],
            "score": round(100/(1+quality["penalty"]), 2), "mode": "instructscene",
            "quality":quality,
            "summary": "保留基础候选并补充 InstructScene 建议，经 CP-SAT 与房间、功能空间检查。" if used_model else
                       "该房间由 CP-SAT 处理原类别家具，并通过房间、家具关系与功能空间检查。",
            "provenance": {"initialization": "pretrained_instructscene" if used_model else "constraint_only_room",
                "layoutNetwork": used_model, "constraintSolver": "cp_sat", "weights": model["weights"] if used_model else [],
                "modelAddedGroups":origin.get('modelAddedGroups',0),
                "seed": seed, "coverage": task["coverage"],
                "roomConditioning": "bounding_box_proposal_actual_polygon_validation",
                "appearance": model["appearance"] if used_model else None, "textToGraphPrior": False,
                "graphHintSemantics": "global_hints_only_application_preferences_authoritative"}})
    return _select_diverse(candidates, count, scene), rejected


def generate(scene, count=3, seed=42):
    from .pipeline import generate_room
    started=time.monotonic()
    supported,status=eligibility(scene),engine_status()
    response={'baseVersion':scene.get('version',0),'candidates':[],
              'diagnostics':{'engine':'instructscene','seed':seed}}
    diagnostics=response['diagnostics']
    if not supported['supported'] or not status['available']:
        diagnostics.update(message=' '.join(supported['reasons']) or status['message'],
                           unsupported=supported['reasons'],engineAvailable=status['available'])
        return response
    if not BUSY.acquire(blocking=False):
        diagnostics['message']='InstructScene 正在处理另一项生成，请稍后重试。'
        return response
    try:
        cfg=configuration()
        with tempfile.TemporaryDirectory(prefix='roomwise-instructscene-') as directory:
            result=generate_room(scene,count,seed,cfg,Path(directory),started+cfg['seconds'])
        response['candidates']=result['candidates']
        diagnostics.update(result['diagnostics'])
    finally:
        diagnostics['elapsedSeconds']=round(time.monotonic()-started,3)
        BUSY.release()
    return response
