"""Persistent selected-video-frames -> Seedream -> Hunyuan workflow."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
import re
import shutil
import threading
import time
import uuid
from . import video, doubao

_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="doubao-video")
_lock = threading.RLock()
_jobs = {}

def save(root, job):
    folder = root/"doubao_video"/job["id"]
    folder.mkdir(parents=True, exist_ok=True)
    temporary = folder/"job.tmp"
    temporary.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    temporary.replace(folder/"job.json")

def get(root, identifier):
    if not re.fullmatch("[a-f0-9]{32}", identifier):
        return None
    with _lock:
        if identifier in _jobs:
            return deepcopy(_jobs[identifier])
        path = root/"doubao_video"/identifier/"job.json"
        if not path.is_file():
            return None
        job = json.loads(path.read_text(encoding="utf-8"))
        if job["status"] in ("queued", "processing"):
            job.update(status="failed", stage="任务中断", error="服务重启中断流程；已生成图片和家具草稿保留，不会自动重复提交云端任务。")
            save(root, job)
        return job

def start(root, video_id, frame_ids, target, request_id, service):
    if not re.fullmatch("[a-f0-9]{32}", request_id):
        raise ValueError("请求编号无效")
    if not 1 <= len(frame_ids) <= 5 or len(set(frame_ids)) != len(frame_ids):
        raise ValueError("请选择 1–5 张不重复的照片")
    target = target.strip()
    if not target or len(target) > 200:
        raise ValueError("请用 1–200 字描述目标家具")
    fingerprint = {"videoId": video_id, "frameIds": frame_ids, "target": target}
    with _lock:
        existing = get(root, request_id)
        if existing:
            if existing["selection"] != fingerprint:
                raise ValueError("请求编号已用于另一组照片")
            return request_id
        if any(j["status"] in ("queued", "processing") for j in _jobs.values()):
            raise ValueError("另一件家具正在生成，请等待完成")
        result = video.get_job(video_id)
        if not result or result["status"] != "complete":
            raise ValueError("视频抽帧尚未完成或已失效，请重新上传")
        frames = {f["id"]: f for f in result["frames"]}
        paths = []
        for frame_id in frame_ids:
            if frame_id not in frames:
                raise ValueError("选择的照片不属于该视频")
            path = video.get_frame_path(video_id, Path(frames[frame_id]["url"]).name)
            if path is None or not path.is_file():
                raise ValueError("视频照片已失效，请重新上传")
            paths.append(path)
        if not doubao.status()["ready"]:
            raise ValueError(doubao.status()["message"])
        directory = root/"doubao_video"/request_id
        directory.mkdir(parents=True, exist_ok=True)
        references = []
        for i, path in enumerate(paths):
            destination = directory/f"reference_{i}.jpg"
            shutil.copyfile(path, destination)
            references.append(destination)
        job = {"id": request_id, "status": "queued", "stage": "等待生成", "progress": 0,
               "selection": fingerprint, "references": [f"/uploads/doubao_video/{request_id}/{p.name}" for p in references],
               "error": None}
        _jobs[request_id] = job
        save(root, job)
        _pool.submit(run, root, references, service, job)
        return request_id

def run(root, references, service, job):
    directory = root/"doubao_video"/job["id"]
    prefix = f"/uploads/doubao_video/{job['id']}"
    def update(**values):
        with _lock:
            job.update(values)
            save(root, job)
    try:
        update(status="processing", stage="豆包生成三视图", progress=.1)
        views = doubao.generate(references, job["selection"]["target"], directory)
        update(triptychUrl=prefix+"/triptych.jpg", views=[prefix+"/"+p.name for p in views],
               stage="三视图已切分，准备混元建模", progress=.5)
        identifier = uuid.uuid4().hex
        photos = root/"furniture"/identifier
        photos.mkdir(parents=True)
        for i, path in enumerate(views):
            shutil.copyfile(path, photos/f"photo_{i}.jpg")
            shutil.copyfile(path, photos/f"vision_{i}.jpg")
        service.create_local(identifier, [f"/uploads/furniture/{identifier}/photo_{i}.jpg" for i in range(3)], ["front","right","back"])
        with service.connect() as connection:
            draft = service.get(connection, "furniture_drafts", identifier)
            draft["properties"]["label"] = job["selection"]["target"][:60]
            draft["doubaoVideo"] = {"jobId": job["id"], "aiGeneratedViews": True, "mapping": "prompted front/right/back; layout checked, semantic accuracy unverified"}
            service.put(connection, "furniture_drafts", draft)
        update(draftId=identifier, stage="混元建模", progress=.6)
        task = service.start_reconstruction(identifier)
        update(reconstructionJobId=task["jobId"])
        deadline = time.monotonic()+2100
        while time.monotonic() < deadline:
            result = service.reconstruction_job(task["jobId"])
            if result["status"] == "complete":
                update(status="complete", stage="模型已生成", progress=1, modelUrl=result["modelUrl"])
                return
            if result["status"] == "failed":
                raise ValueError(result.get("error") or "混元建模失败")
            time.sleep(2)
        raise ValueError("等待混元超时，请到家具草稿查看结果；请勿重复提交。")
    except Exception as exc:
        extra = {"triptychUrl": prefix+"/triptych.jpg"} if (directory/"triptych.jpg").exists() else {}
        update(status="failed", stage="生成未完成", error=str(exc)[:500], **extra)
