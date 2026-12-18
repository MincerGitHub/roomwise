"""Bounded local video-assisted furniture intake.

The detector produces provisional candidates, not an inventory or 3D scan.
Short-lived IoU tracks reduce adjacent-frame duplicates only. No physical size
or room coordinate is inferred. Every candidate requires human confirmation.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass
import json
import math
from pathlib import Path
import re
import threading
import time
from typing import Any
import uuid

from .storage import runtime_directory

APP_ROOT = Path(__file__).resolve().parents[2]
UPLOADS_ROOT = runtime_directory() / "uploads"
DETECTOR_ROOT = APP_ROOT / "artifacts" / "detectors"
from .furniture_segmentation import MODEL_PATH, CATEGORIES
OPEN_VOCAB_MODEL_PATH = APP_ROOT / "artifacts" / "detectors" / "yoloe-11s-seg-pf.pt"
FURNITURE_CATEGORIES = {name: category for category, names in {
    "chair": ("chair", "office chair", "dining chair", "stool"), "armchair": ("armchair",),
    "sofa": ("sofa", "couch", "loveseat"), "double_bed": ("bed", "bunk bed", "mattress"),
    "wardrobe": ("wardrobe", "closet"), "cabinet": ("cabinet", "cupboard", "dresser", "chest of drawers", "shoe cabinet", "storage cabinet"),
    "nightstand": ("nightstand", "bedside table"), "bookshelf": ("bookshelf", "bookcase", "shelf"),
    "desk": ("desk", "writing desk", "computer desk"), "table": ("table", "dining table", "console table"),
    "coffee_table": ("coffee table", "side table"), "tv_stand": ("tv stand",), "bench": ("bench",), "ottoman": ("ottoman",),
    "storage_box": ("storage box",), "dressing_table": ("vanity", "dressing table"), "dressing_chair": ("dressing stool",),
    "floor_lamp": ("floor lamp",), "table_lamp": ("table lamp",), "rug": ("rug",), "curtain": ("curtain",),
    "refrigerator": ("refrigerator",), "microwave": ("microwave",), "oven": ("oven",), "washing_machine": ("washing machine",),
    "dishwasher": ("dishwasher",), "toilet": ("toilet",), "sink": ("sink",), "wall_tv": ("television",),
    "air_conditioner": ("air conditioner",), "fan": ("fan",),
}.items() for name in names}
FURNITURE_LABELS = dict(zip(
    ("chair", "armchair", "sofa", "double_bed", "wardrobe", "cabinet", "nightstand", "bookshelf", "desk", "table", "coffee_table", "tv_stand", "bench", "ottoman", "storage_box", "dressing_table", "dressing_chair", "floor_lamp", "table_lamp", "rug", "curtain", "refrigerator", "microwave", "oven", "washing_machine", "dishwasher", "toilet", "sink", "wall_tv", "air_conditioner", "fan", "laptop"),
    ("椅子", "扶手椅", "沙发", "床（类型待确认）", "衣柜", "柜子", "床头柜", "书架", "书桌", "桌子", "茶几", "电视柜", "长凳", "脚凳", "收纳箱", "梳妆台", "梳妆椅", "落地灯", "台灯", "地毯", "窗帘", "冰箱", "微波炉", "烤箱", "洗衣机", "洗碗机", "马桶", "水槽", "电视", "空调", "风扇", "笔记本电脑"),
))
FURNITURE_CATEGORIES.update({"laptop": "laptop", "filing cabinet": "cabinet", "file cabinet": "cabinet", "wardrobe (cabinet)": "wardrobe", "tv": "wall_tv", "air conditioner": "air_conditioner"})

MAX_BYTES = 100 * 1024 * 1024
MAX_SECONDS = 120.0
MAX_VIDEO_FRAMES = 7200
MAX_KEYFRAMES = 32
MAX_FRAME_PIXELS = 3840 * 2160
MAX_ACTIVE_JOBS = 4
MAX_RETAINED_JOBS = 24
EXTENSIONS = {".mp4", ".mov", ".avi", ".webm", ".mkv", ".m4v"}
LIMITATIONS = [
    "候选物品须人工确认类别、数量、真实尺寸、房内位置和保留状态。",
    "模型按家具名称进行开放词汇分割，可识别床、椅子、沙发、柜类、桌类、灯具、家电等；长尾类别仍可能漏检或误分类。",
    "结合外观、位置和时间关联候选；相似家具或大幅换视角仍可能重复或误匹配，请核对数量。",
    "视频不提供绝对尺度、精确房间坐标或可独立拖动的完整三维网格。",
    "通用预训练检测器并未在本项目真实搬家视频上验证准确率。",
]
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="roomwise-video")
_jobs: dict[str, dict[str, Any]] = {}
_roots: dict[str, Path] = {}
_jobs_lock = threading.RLock()
_detector_lock = threading.Lock()
_detector: Any = None
_detector_signature: Any = None
_detector_error: str | None = None


def _cv_dependencies():
    try:
        import cv2
        import numpy as np
    except ImportError as exc:
        raise ValueError("视频抽帧依赖未安装，请运行项目安装步骤。") from exc
    return cv2, np


def _iou(a: list[float], b: list[float]) -> float:
    left, top = max(a[0], b[0]), max(a[1], b[1])
    right, bottom = min(a[2], b[2]), min(a[3], b[3])
    intersection = max(0.0, right - left) * max(0.0, bottom - top)
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    union = area_a + area_b - intersection
    return intersection / union if union > 0 else 0.0


class OpenVocabularyDetector:
    """Open-vocabulary instance segmentation for common home furnishings."""

    def __init__(self, path: Path):
        from ultralytics import YOLOE
        self.model = YOLOE(str(path))
        self.lock = threading.Lock()

    def detect(self, data):
        import numpy as np
        from PIL import Image
        from .furniture_segmentation import decode_image, cutout, encode_mask
        image = decode_image(data)
        detection_image = image.copy()
        detection_image.thumbnail((1280, 1280))
        with self.lock:
            result = self.model.predict(detection_image, device="cpu", imgsz=960, conf=.25, max_det=100, agnostic_nms=True, retina_masks=True, verbose=False)[0]
        if result.masks is None:
            return []
        objects = []
        for index, (box, raw_mask) in enumerate(zip(result.boxes, result.masks.data.cpu().numpy())):
            label = str(result.names[int(box.cls.item())]).lower().replace("_", " ").strip()
            category = FURNITURE_CATEGORIES.get(label)
            if category is None:
                continue
            mask = np.asarray(Image.fromarray((raw_mask > .5).astype(np.uint8) * 255).resize(image.size, Image.Resampling.NEAREST)) > 127
            item = cutout(image, mask)
            if item is None:
                continue
            item.update(id=str(index), label=FURNITURE_LABELS[category], detectedClass=label, category=category, confidence=round(float(box.conf.item()), 3),
                        detectionBox=[float(v) for v in box.xyxyn[0].tolist()], mask=encode_mask(mask))
            objects.append(item)
        return objects

class Yolo11SegDetector:
    """Existing local detector retained when the larger model is unavailable."""
    def __init__(self, path):
        if not path.is_file():
            raise FileNotFoundError(path)

    def detect(self, data):
        from .furniture_segmentation import segment
        return segment(data, refine=False, wait=True)["objects"]


def _get_detector():
    global _detector, _detector_signature, _detector_error
    signature = tuple((p.exists(), p.stat().st_mtime_ns if p.exists() else None) for p in (OPEN_VOCAB_MODEL_PATH, MODEL_PATH))
    with _detector_lock:
        if signature == _detector_signature:
            return _detector
        _detector_signature = signature
        _detector = None
        _detector_error = None
        if OPEN_VOCAB_MODEL_PATH.is_file():
            try:
                _detector = OpenVocabularyDetector(OPEN_VOCAB_MODEL_PATH)
                return _detector
            except Exception:
                _detector_error = "扩展识别模型加载失败，使用原有识别模型。"
        else:
            _detector_error = "扩展识别模型尚未安装，使用原有识别模型。"
        try:
            _detector = Yolo11SegDetector(MODEL_PATH)
        except Exception:
            _detector_error = "检测模型不可用，仅提供关键帧。"
        return _detector


def video_status() -> dict[str, Any]:
    detector = _get_detector()
    expanded = isinstance(detector, OpenVocabularyDetector)
    return {
        "available": detector is not None,
        "detectorUnavailable": detector is None,
        "name": ("YOLOE-11s-seg-pf" if expanded else "YOLO11s-seg") if detector is not None else "none",
        "expandedRecognition": expanded,
        "source": "https://github.com/ultralytics/ultralytics",
        "repositoryLicense": "AGPL-3.0",
        "categoryCoverage": sorted(set(FURNITURE_CATEGORIES.values())) if expanded else list(CATEGORIES.values()),
        "trainedByTeam": False,
        "message": _detector_error or "检测候选需要人工确认。",
        "limits": {"maxBytes": MAX_BYTES, "maxSeconds": MAX_SECONDS, "maxFrames": MAX_KEYFRAMES},
        "limitations": list(LIMITATIONS),
    }


def appearance_descriptor(frame, item):
    """Masked colour and spatial texture; ephemeral and never returned by the API."""
    import base64
    from io import BytesIO
    import cv2
    import numpy as np
    from PIL import Image
    if not item.get("mask"):
        return None
    with Image.open(BytesIO(base64.b64decode(item["mask"].split(",", 1)[1]))) as source:
        mask = np.asarray(source.convert("L")) > 127
    if mask.shape != frame.shape[:2] or mask.sum() < 256:
        return None
    ys, xs = np.nonzero(mask)
    crop = frame[ys.min():ys.max()+1, xs.min():xs.max()+1]
    region = mask[ys.min():ys.max()+1, xs.min():xs.max()+1].astype(np.uint8)
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1, 2], region, [12, 4, 4], [0, 180, 0, 256, 0, 256]).ravel()
    hist = np.sqrt(hist / max(float(hist.sum()), 1))
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255
    gray[region == 0] = float(gray[region > 0].mean())
    texture = cv2.resize(gray, (8, 8), interpolation=cv2.INTER_AREA).ravel()
    texture -= texture.mean()
    norm = float(np.linalg.norm(texture))
    # Plain surfaces have no distinctive texture; they cannot support re-identification.
    texture = texture / norm if norm > .1 else np.zeros(64, dtype=np.float32)
    return (hist, texture)


def appearance_similarity(a, b):
    if a is None or b is None:
        return None
    import numpy as np
    colour = float(np.clip(np.dot(a[0], b[0]), 0, 1))
    texture = float(np.clip(np.dot(a[1], b[1]), 0, 1))
    return .55 * colour + .45 * texture


def category_family(category):
    for family in ({"cabinet", "wardrobe", "children_cabinet", "nightstand", "tv_stand"},
                   {"chair", "armchair", "stool", "dressing_chair", "ottoman"},
                   {"table", "desk", "coffee_table", "dressing_table"},
                   {"bookshelf", "shelf"}, {"double_bed", "single_bed", "kids_bed"}):
        if category in family:
            return tuple(sorted(family))
    return (category,)


@dataclass
class _Track:
    id: str
    category: str
    bbox: list[float]
    last_timestamp: float
    candidate: dict[str, Any]
    observations: int = 1
    appearance: Any = None


class ShortTracker:
    """Conservative one-to-one matching with bounded appearance re-identification."""

    def __init__(self, max_gap: float = 4.5, min_iou: float = 0.30):
        self.max_gap = max_gap
        self.min_iou = min_iou
        self.tracks: list[_Track] = []

    def _score(self, track, detection, timestamp):
        gap = timestamp - track.last_timestamp
        if gap < 0 or gap > max(20, self.max_gap):
            return None
        if category_family(track.category) != category_family(detection["category"]):
            return None
        overlap = _iou(track.bbox, detection["bbox"])
        similarity = appearance_similarity(track.appearance, detection.get("_appearance"))
        same_class = track.category == detection["category"]
        if gap <= self.max_gap and overlap >= self.min_iou:
            if similarity is not None and similarity < .35:
                return None
            if not same_class and (similarity is None or similarity < .75):
                return None
            return (.6 * overlap + .4 * (similarity or 0), False)
        # Require distinctive appearance AND a plausible position/size, even on return.
        if similarity is None:
            return None
        a, b = track.bbox, detection["bbox"]
        distance = math.hypot((a[0]+a[2]-b[0]-b[2])/2, (a[1]+a[3]-b[1]-b[3])/2)
        area_a, area_b = (a[2]-a[0])*(a[3]-a[1]), (b[2]-b[0])*(b[3]-b[1])
        ratio = min(area_a, area_b) / max(area_a, area_b, 1e-9)
        threshold = .88 if gap <= self.max_gap else .95
        if similarity < threshold or ratio < .45 or distance > .45:
            return None
        return (.8 * similarity + .15 * (1-distance) + .05 * (1-gap/ max(20, self.max_gap)), True)

    def update(self, detections: list[dict[str, Any]], timestamp: float, frame_url: str) -> None:
        # Score the whole frame before changing tracks; each old track and detection
        # can be assigned once. Ambiguous appearance matches remain separate.
        edges = []
        for ti, track in enumerate(self.tracks):
            for di, detection in enumerate(detections):
                result = self._score(track, detection, timestamp)
                if result is not None:
                    score, uncertain = result
                    edges.append((score, ti, di, uncertain))
        assignments, used = {}, set()
        for score, ti, di, uncertain in sorted(edges, reverse=True):
            if ti in used or di in assignments:
                continue
            if uncertain and any((other_t == ti or other_d == di) and (other_t, other_d) != (ti, di)
                                 and other_score >= score - .08
                                 for other_score, other_t, other_d, _ in edges):
                continue
            assignments[di] = self.tracks[ti]
            used.add(ti)
        for di, detection in enumerate(detections):
            public = {k: deepcopy(v) for k, v in detection.items() if not k.startswith("_")}
            appearance = detection.get("_appearance")
            track = assignments.get(di)
            if track is None:
                track_id = f"candidate-{len(self.tracks) + 1}"
                candidate = dict(public, trackId=track_id, frameUrl=frame_url, timestamp=timestamp,
                                 bboxFormat="normalized_xyxy", requiresConfirmation=True,
                                 dimensions=None, roomPosition=None, observations=1)
                track = _Track(track_id, detection["category"], list(detection["bbox"]), timestamp,
                               candidate, appearance=appearance)
                self.tracks.append(track)
            else:
                track.observations += 1
                track.bbox = list(detection["bbox"])
                track.last_timestamp = timestamp
                if appearance is not None:
                    track.appearance = appearance
                if detection["confidence"] > track.candidate["confidence"]:
                    track.candidate.update(public, frameUrl=frame_url, timestamp=timestamp)
                    track.category = detection["category"]
                track.candidate["observations"] = track.observations

    def candidates(self) -> list[dict[str, Any]]:
        return [deepcopy(track.candidate) for track in self.tracks]


def _update_job(job_id: str, **fields: Any) -> None:
    with _jobs_lock:
        _jobs[job_id].update(fields)


def _safe_video_path(path: Path, uploads_root: Path) -> Path:
    path = Path(path).resolve(strict=True)
    root = uploads_root.resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError("视频文件必须位于项目上传目录。")
    if path.suffix.lower() not in EXTENSIONS:
        raise ValueError("不支持此视频格式，请使用MP4、MOV、AVI或WebM。")
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("视频不能超过100MB。")
    if path.stat().st_size == 0:
        raise ValueError("视频文件为空。")
    return path


def start_analysis(path: Path | str, uploads_root: Path | str | None = None, job_id: str | None = None) -> str:
    root = Path(uploads_root).resolve() if uploads_root is not None else UPLOADS_ROOT.resolve()
    path = _safe_video_path(Path(path), root)
    job_id = job_id or uuid.uuid4().hex
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", job_id):
        raise ValueError("无效任务编号。")
    with _jobs_lock:
        if job_id in _jobs:
            raise ValueError("任务编号已存在。")
        active = sum(job["status"] in {"queued", "processing"} for job in _jobs.values())
        if active >= MAX_ACTIVE_JOBS:
            raise ValueError("视频分析队列已满，请稍后重试。")
        while len(_jobs) >= MAX_RETAINED_JOBS:
            completed = next((key for key, job in _jobs.items() if job["status"] in {"complete", "failed"}), None)
            if completed is None:
                break
            _jobs.pop(completed)
            _roots.pop(completed, None)
        _jobs[job_id] = {
            "jobId": job_id,
            "status": "queued",
            "progress": 0,
            "frames": [],
            "candidates": [],
            "detector": {"available": False, "name": "pending"},
            "limitations": list(LIMITATIONS),
            "requiresConfirmation": True,
            "createdAt": time.time(),
        }
        _roots[job_id] = root
    _executor.submit(_analyze, path, root, job_id)
    return job_id


def submit_video(path: Path | str, job_id: str | None = None) -> str:
    return start_analysis(path, job_id=job_id)


def get_job(job_id: str) -> dict[str, Any] | None:
    with _jobs_lock:
        return deepcopy(_jobs.get(job_id))


def get_frame_path(job_id: str, filename: str) -> Path | None:
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", job_id) or not re.fullmatch(r"frame-[0-9]{3}\.jpg", filename):
        return None
    with _jobs_lock:
        root = _roots.get(job_id)
    if root is None:
        return None
    frame_root = (root / "video_frames" / job_id).resolve()
    path = (frame_root / filename).resolve()
    return path if path.is_relative_to(frame_root) and path.is_file() else None


def _analyze(path: Path, root: Path, job_id: str) -> None:
    capture = None
    try:
        cv2, np = _cv_dependencies()
        _update_job(job_id, status="processing", progress=0.02)
        capture = cv2.VideoCapture(str(path))
        if not capture.isOpened():
            raise ValueError("无法解码视频，请转换为常见H.264 MP4格式后重试。")
        fps = float(capture.get(cv2.CAP_PROP_FPS))
        frame_count = float(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        width = float(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = float(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        if not all(math.isfinite(value) and value > 0 for value in (fps, frame_count, width, height)):
            raise ValueError("无法确认视频帧数或时长，请转换为MP4后重试。")
        duration = frame_count / fps
        if duration > MAX_SECONDS + 0.01 or frame_count > MAX_VIDEO_FRAMES:
            raise ValueError("视频不能超过120秒或7200帧，请截取较短片段。")
        if width * height > MAX_FRAME_PIXELS:
            raise ValueError("视频分辨率过高，请转为1080p或较低分辨率。")
        _update_job(job_id, video={"duration": round(duration, 3), "fps": fps, "width": int(width), "height": int(height), "frameCount": int(frame_count)})
        folder = root / "video_frames" / job_id
        folder.mkdir(parents=True, exist_ok=True)
        sample_count = min(MAX_KEYFRAMES, max(1, math.ceil(duration / 1.0)))
        centers = np.linspace(0, max(0, frame_count - 1), sample_count).astype(int)
        selected = []
        previous_thumbnail = None
        for sample_index, center in enumerate(centers):
            best = None
            # At most three decode operations per temporal sample, choose sharpest.
            offsets = sorted({int(max(0, min(frame_count - 1, center + offset))) for offset in (-fps * 0.12, 0, fps * 0.12)})
            for index in offsets:
                capture.set(cv2.CAP_PROP_POS_FRAMES, index)
                success, frame = capture.read()
                if not success or frame is None:
                    continue
                if max(frame.shape[:2]) > 2560:
                    resize_ratio = 2560 / max(frame.shape[:2])
                    frame = cv2.resize(frame, (max(1, int(frame.shape[1] * resize_ratio)), max(1, int(frame.shape[0] * resize_ratio))))
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                sharpness = float(cv2.Laplacian(gray, cv2.CV_32F).var())
                if best is None or sharpness > best[0]:
                    best = (sharpness, frame, index / fps, gray)
            if best is not None:
                sharpness, frame, timestamp, gray = best
                thumbnail = cv2.resize(gray, (64, 48)).astype(np.float32)
                # Drop only near-identical adjacent views. No claim of object dedup here.
                difference = float(np.abs(thumbnail - previous_thumbnail).mean()) if previous_thumbnail is not None else math.inf
                if previous_thumbnail is None or difference >= 2.0:
                    selected.append((sharpness, frame, timestamp))
                    previous_thumbnail = thumbnail
            _update_job(job_id, progress=round(0.05 + 0.30 * (sample_index + 1) / sample_count, 3))
        if not selected:
            raise ValueError("未提取到可解码的画面，请换一个视频重试。")
        detector = _get_detector()
        status = video_status()
        _update_job(job_id, detector=status, detectorUnavailable=detector is None)
        tracker = ShortTracker(max_gap=max(4.5, duration / max(1, sample_count - 1) * 1.5))
        frames = []
        detector_failure = False
        for index, (sharpness, frame, timestamp) in enumerate(selected):
            filename = f"frame-{index:03d}.jpg"
            success, encoded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 95])
            if not success:
                continue
            (folder / filename).write_bytes(encoded.tobytes())
            url = f"/uploads/video_frames/{job_id}/{filename}"
            info = {"id": f"frame-{index}", "url": url, "timestamp": round(timestamp, 3), "sharpness": round(sharpness, 3), "width": int(frame.shape[1]), "height": int(frame.shape[0])}
            frames.append(info)
            if detector is not None:
                try:
                    objects = detector.detect(encoded.tobytes())
                    (folder / f"frame-{index:03d}.segments.json").write_text(json.dumps(objects, ensure_ascii=False), encoding="utf-8")
                    info["segmentUrl"] = f"/api/video/jobs/{job_id}/frames/{info['id']}/segment"
                    detections = [{key: item[key] for key in ("category", "label", "bbox", "confidence")} | {"objectId": item["id"], "segmentUrl": info["segmentUrl"]} for item in objects]
                    for detection, item in zip(detections, objects):
                        detection["_appearance"] = appearance_descriptor(frame, item)
                    tracker.update(detections, timestamp, url)
                except Exception:
                    detector_failure = True
                    detector = None
                    status = {**status, "available": False, "detectorUnavailable": True, "message": "检测运行失败，已保留关键帧，可继续手工录入。"}
            _update_job(job_id, progress=round(0.35 + 0.63 * (index + 1) / len(selected), 3), frames=deepcopy(frames), candidates=tracker.candidates(), detector=status)
        _update_job(job_id, status="complete", progress=1, frames=frames, candidates=tracker.candidates(), detector=status, detectorUnavailable=detector is None, detectorPartial=detector_failure, completedAt=time.time())
    except ValueError as exc:
        _update_job(job_id, status="failed", progress=1, error=str(exc), completedAt=time.time())
    except Exception:
        _update_job(job_id, status="failed", progress=1, error="视频处理失败，请检查编码或使用较短的视频。", completedAt=time.time())
    finally:
        if capture is not None:
            capture.release()


def segment_frame(job_id: str, frame_id: str, object_id: str | None = None):
    """Read the exact instances used by video candidates; never redetect."""
    from .furniture_segmentation import refine_saved
    if not re.fullmatch(r"frame-[0-9]{1,3}", frame_id):
        raise ValueError("无效关键帧")
    path = get_frame_path(job_id, f"frame-{int(frame_id.split('-')[1]):03d}.jpg")
    if path is None:
        raise ValueError("视频画面已失效，请重新分析视频。")
    cache = path.with_suffix(".segments.json")
    if not cache.is_file():
        raise ValueError("此画面没有缓存分割结果，请重新分析视频。")
    items = json.loads(cache.read_text(encoding="utf-8"))
    if object_id is not None:
        items = [item for item in items if item["id"] == object_id]
        if not items:
            raise ValueError("候选目标已失效，请重新分析视频。")
    return {"objects": refine_saved(path.read_bytes(), items), "model": "yolo11s-seg", "cached": True}
