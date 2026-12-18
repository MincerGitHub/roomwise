from __future__ import annotations

import importlib
from contextlib import asynccontextmanager
import json
from pathlib import Path
import struct
import tempfile
import uuid

from fastapi import FastAPI, File, HTTPException, UploadFile, Depends, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from . import __version__
from .catalog import catalog, demo_scene, suggest_items
from .command_service import interpret_command
from .intent_planner import language_status
from .generator import generate_layouts, learning_status
from .geometry import validate_scene
from .schemas import CommandRequest, GenerateRequest, SceneRequest, SuggestRequest, Room, FloorplanUpdate, FloorplanAssistantRequest, ValidateRequest, FurnitureRoomRequest, Scene
from .storage import SceneStore, VersionConflict, runtime_directory
from .furniture_api import router as furniture_router, close_service as close_furniture_service, require_local_origin


APP_ROOT = Path(__file__).resolve().parents[2]
RUNTIME = runtime_directory()
UPLOADS = RUNTIME / "uploads"
UPLOADS.mkdir(parents=True, exist_ok=True)
# Multipart uploads spill to disk; keep them off a potentially full system drive.
UPLOAD_TEMP = RUNTIME / 'upload-tmp'
UPLOAD_TEMP.mkdir(parents=True, exist_ok=True)
tempfile.tempdir = str(UPLOAD_TEMP.resolve())
store = SceneStore(RUNTIME / "roomwise.sqlite3")

@asynccontextmanager
async def lifespan(application):
    try:
        yield
    finally:
        await run_in_threadpool(close_furniture_service)


app = FastAPI(title="Roomwise 搬家家具布局助手", version=__version__, lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "http://127.0.0.1:8765", "http://localhost:8765"], allow_credentials=False, allow_methods=["GET", "POST"], allow_headers=["*"])
app.mount("/uploads", StaticFiles(directory=str(UPLOADS)), name="uploads")
app.include_router(furniture_router)


@app.middleware("http")
async def api_prefix(request, call_next):
    """Same API works behind Vite and bundled production frontend.

    Legacy root endpoints remain usable for scripts. Strip only exact /api/
    prefix and leave /uploads and static files unchanged.
    """
    path = request.scope.get("path", "")
    if path.startswith("/api/"):
        request.scope["path"] = path[4:]
        request.scope["raw_path"] = request.scope["path"].encode("utf-8")
    return await call_next(request)


def _video_module():
    try:
        return importlib.import_module("roomwise.video")
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"视频模块不可用：{type(exc).__name__}") from exc


@app.get("/health")
def health():
    from .instructscene.provider import engine_status
    model = learning_status()
    try:
        video = _video_module().video_status()
    except HTTPException:
        video = {"available": False, "name": None, "limitations": ["视频模块不可用"]}
    language = language_status()
    return {"status": "ok", "application": "roomwise", "version": __version__, "modelLoaded": bool(model.get("loaded", model.get("available", model.get("modelLoaded", False)))), "model": model, "videoDetector": video, "commandParser": "language_model_with_validated_executor" if language.get("enabled") else "offline_restricted_chinese", "language": language, "units": "metres", "layoutEngines": {"instructscene": engine_status()}}


@app.post("/layout-engines/instructscene/check")
def check_instructscene(request: ValidateRequest):
    from .instructscene.provider import eligibility, engine_status
    return {**eligibility(request.scene.model_dump(), request.scope), **engine_status()}


@app.post("/layout-engines/constraints/check")
def check_constraints(request: ValidateRequest):
    from .constraints import eligibility,engine_status
    return {**eligibility(request.scene.model_dump(),request.scope),**engine_status()}


@app.get("/catalog")
def get_catalog():
    return catalog()


@app.get("/demo")
def get_demo():
    return demo_scene()


@app.get("/startup-scene")
def get_startup_scene():
    from .startup_scene import startup_scene

    return {"scene": startup_scene()}


@app.get("/house-example")
def house_example():
    from .house_example import house_example_scene
    # Reuse the shared GLBs; opening an example never saves a scene or adds
    # an asset to the user's furniture library.
    return {"scene": house_example_scene()}


@app.post("/validate")
def validate(request: ValidateRequest):
    from .house_validation import validate_layout
    return validate_layout(request.scene.model_dump(), request.scope, request.baseline.model_dump() if request.baseline else None)


@app.post("/generate")
def generate(request: GenerateRequest):
    from .house_layout import generate_scoped_layouts
    return generate_scoped_layouts(request.scene.model_dump(), request.mode, request.count, request.seed, request.scope)


@app.post("/house/furniture-room")
def change_furniture_room(request: FurnitureRoomRequest):
    from .room_assignment import move_furniture_room
    from .house_validation import validate_layout
    try:
        scene, transfers = move_furniture_room(request.scene.model_dump(), request.itemId, request.targetRoomId)
        scene = Scene.model_validate(scene).model_dump()
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"scene": scene, "roomTransfers": transfers, "validation": validate_layout(scene),
            "message": "已调整所属房间。"+("台面承托或明确关联的家具已一同移动。" if len(transfers) > 1 else "")+
                       "请生成布局或调整摆放，再检查空间；可以撤销。"}


@app.post("/command")
def command(request: CommandRequest):
    return interpret_command(request.scene.model_dump(), request.text, request.selectedId)


@app.post("/suggest")
def suggest(request: SuggestRequest):
    return suggest_items(request.scene.model_dump(), request.need)


@app.post("/scenes/save")
def save_scene(request: SceneRequest):
    try:
        return store.save(request.scene.model_dump())
    except VersionConflict as exc:
        raise HTTPException(status_code=409, detail={"message": str(exc), "currentVersion": exc.current_version}) from exc


@app.get("/scenes")
def list_scenes():
    return {"scenes": store.list()}


@app.get("/scenes/{scene_id}")
def load_scene(scene_id: str):
    scene = store.get(scene_id)
    if scene is None:
        raise HTTPException(status_code=404, detail="场景不存在")
    return scene


async def _save_upload(upload: UploadFile, destination: Path, limit: int):
    size = 0
    try:
        with destination.open("wb") as handle:
            while chunk := await upload.read(1024 * 1024):
                size += len(chunk)
                if size > limit:
                    raise HTTPException(status_code=413, detail=f"文件超过{limit // (1024 * 1024)}MB限制")
                handle.write(chunk)
        if not size:
            raise HTTPException(status_code=400, detail="文件为空")
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    finally:
        await upload.close()
    return size


@app.post("/assets")
async def upload_asset(file: UploadFile = File(...)):
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in {".glb", ".gltf", ".jpg", ".jpeg", ".png", ".webp"}:
        raise HTTPException(status_code=415, detail="仅接受 GLB、内嵌资源GLTF、JPG、PNG、WebP")
    directory = UPLOADS / "assets"
    directory.mkdir(exist_ok=True)
    destination = directory / f"{uuid.uuid4().hex}{suffix}"
    await _save_upload(file, destination, 50 * 1024 * 1024)
    try:
        if suffix == ".glb":
            binary = destination.read_bytes()
            if len(binary) < 20:
                raise ValueError("GLB文件头不完整")
            magic, version, length = struct.unpack_from("<4sII", binary, 0)
            if magic != b"glTF" or version != 2 or length != len(binary):
                raise ValueError("不是有效的GLB2.0文件")
            json_length, chunk_type = struct.unpack_from("<II", binary, 12)
            if chunk_type != 0x4E4F534A or json_length > len(binary) - 20:
                raise ValueError("GLB缺少有效JSON块")
            data = json.loads(binary[20:20 + json_length].decode("utf-8"))
            for entry in data.get("buffers", []) + data.get("images", []):
                uri = entry.get("uri")
                if uri and not uri.startswith("data:"):
                    raise ValueError("GLB须包含所有资源，不接受外部路径")
        elif suffix == ".gltf":
            data = json.loads(destination.read_text(encoding="utf-8"))
            if str(data.get("asset", {}).get("version", "")) != "2.0":
                raise ValueError("仅接受glTF2.0")
            for entry in data.get("buffers", []) + data.get("images", []):
                uri = entry.get("uri")
                if uri and not uri.startswith("data:"):
                    raise ValueError("GLTF须内嵌资源，请改用单文件GLB")
        else:
            from PIL import Image
            with Image.open(destination) as image:
                if image.width * image.height > 40_000_000:
                    raise ValueError("图片尺寸过大")
                image.verify()
    except Exception as exc:
        destination.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"资产校验失败：{str(exc)[:120]}") from exc
    return {"url": f"/uploads/assets/{destination.name}", "name": Path(file.filename or destination.name).name, "type": "model" if suffix in (".glb", ".gltf") else "image"}


@app.post("/floorplan/analyze")
async def analyze_floorplan(file: UploadFile = File(...)):
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in {".jpg", ".jpeg", ".png", ".webp"}:
        raise HTTPException(status_code=415, detail="户型图仅接受 JPG、PNG、WebP")
    directory = UPLOADS / "floorplans"
    directory.mkdir(exist_ok=True)
    destination = directory / f"{uuid.uuid4().hex}{suffix}"
    await _save_upload(file, destination, 20 * 1024 * 1024)
    try:
        from .floorplan import make_house
        from .floorplan_raster2seq_gpt import floorplan_raster2seq_gpt
        parsed = await run_in_threadpool(floorplan_raster2seq_gpt, destination)
        house = make_house(parsed)
        from .house_validation import check_house_circulation
        requested_entry = (parsed.get("processing") or {}).get("entryOpeningId")
        if requested_entry:
            house["entryOpeningId"] = requested_entry
        circulation = check_house_circulation({"house": house})
        if not circulation["entryOpeningId"] and house.get("entryOpeningId"):
            house.pop("entryOpeningId", None)
            circulation = check_house_circulation({"house": house})
        house["entryOpeningId"] = circulation["entryOpeningId"]
        if not house["rooms"]:
            raise ValueError("没有找到闭合房间轮廓")
        primary_id = house["structure"].get("topology", {}).get("primaryRoomId")
        primary = next((entry for entry in house["rooms"] if entry["id"] == primary_id), None)
        primary = primary or max(house["rooms"], key=lambda entry: entry["room"]["width"] * entry["room"]["depth"])
        room = Room.model_validate(primary["room"])
    except Exception as exc:
        destination.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"户型图解析失败：{str(exc)[:120]}") from exc
    return {"referenceImageUrl": f"/uploads/floorplans/{destination.name}", "room": room.model_dump(),
            "house": house, "activeRoomId": primary["id"], "source": parsed.get("source", "raster2seq-raster2graph512+gpt"),
            "processing": parsed.get("processing")}




@app.post("/floorplan/assistant")
async def floorplan_assistant(request: FloorplanAssistantRequest):
    from .floorplan_assistant import plan_floorplan_edit
    from .furniture_vision import VisionError
    try:
        selected_vertex = request.selectedVertex.model_dump() if request.selectedVertex else None
        return await run_in_threadpool(plan_floorplan_edit, request.room.model_dump(), request.text, request.selectedId, request.selectedRoomId, selected_vertex)
    except VisionError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except (ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=502, detail="GPT 返回的户型修改计划无效") from exc


@app.post("/floorplan/rooms")
def floorplan_rooms(update: FloorplanUpdate):
    from .floorplan import build_room_topology, make_house, reconcile_spaces
    try:
        room = update.room.model_dump()
        original = update.original.model_dump()
        # Space polygons are directly editable in the floorplan editor. Preserve
        # those vertices as the source geometry instead of rebuilding them from
        # the previous wall topology.
        if room["spaces"] != original["spaces"]:
            return make_house(build_room_topology(room, preserve_polygons=True))
        old_walls = {w["id"]: w for w in original["wallSegments"]}
        same_ids = set(old_walls) == {w["id"] for w in room["wallSegments"]}
        sx, sz = room["width"] / original["width"], room["depth"] / original["depth"]
        scaled = same_ids and all(
            abs(new[key] - old_walls[new["id"]][key] * (sx if key in ("x1", "x2") else sz if key in ("z1", "z2") else 1)) < .015
            for new in room["wallSegments"] for key in ("x1", "z1", "x2", "z2")
        )
        return make_house(room if scaled else reconcile_spaces(room))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

from pydantic import BaseModel, Field

class DoubaoVideoRequest(BaseModel):
    videoId: str = Field(min_length=1, max_length=64)
    frameIds: list[str] = Field(min_length=1, max_length=5)
    target: str = Field(min_length=1, max_length=200)
    requestId: str = Field(pattern=r"^[a-f0-9]{32}$")

@app.get("/video/doubao/status")
def doubao_status():
    from .doubao import status
    from .furniture_reconstruction import reconstruction_status
    result = status()
    result["hunyuanReady"] = reconstruction_status()["enabled"]
    return result

@app.get("/video/doubao/{identifier}")
def doubao_job(identifier: str):
    from .doubao_video import get
    result = get(UPLOADS, identifier)
    if result is None:
        raise HTTPException(404, "豆包建模任务不存在")
    return result

@app.post("/video/doubao", dependencies=[Depends(require_local_origin)])
def doubao_start(request: DoubaoVideoRequest):
    from .doubao_video import start
    from .furniture_api import service
    from .furniture_reconstruction import reconstruction_status
    if not reconstruction_status()["enabled"]:
        raise HTTPException(503, "混元建模配置尚未就绪")
    try:
        identifier = start(UPLOADS, request.videoId, request.frameIds, request.target, request.requestId, service())
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    return {"jobId": identifier}


@app.get("/video/automatic/status")
def automatic_status():
    from .zero123 import status
    return status()


@app.get("/video/automatic/{identifier}")
def automatic_job(identifier: str):
    from .automatic_video import get
    result = get(UPLOADS, identifier)
    if result is None:
        raise HTTPException(404, "自动建模任务不存在")
    return result


@app.post("/video/automatic", dependencies=[Depends(require_local_origin)])
async def automatic_upload(file: UploadFile = File(...), maxItems: int = Query(3, ge=1, le=3)):
    from .automatic_video import start
    from .zero123 import status
    from .furniture_api import service
    from .furniture_reconstruction import reconstruction_status
    from .furniture_segmentation import MODEL_PATH
    if not MODEL_PATH.is_file():
        raise HTTPException(503, '自动分割模型尚未安装')
    if not reconstruction_status()['enabled']:
        raise HTTPException(503, '混元建模配置尚未就绪')
    if not status()['ready']:
        raise HTTPException(503, status()['message'])
    suffix = Path(file.filename or '').suffix.lower()
    if suffix not in {'.mp4','.mov','.avi','.webm','.mkv'}:
        raise HTTPException(415, "请选择视频文件")
    directory = UPLOADS / 'videos'
    directory.mkdir(exist_ok=True)
    destination = directory / f'{uuid.uuid4().hex}{suffix}'
    await _save_upload(file, destination, 100 * 1024 * 1024)
    try:
        identifier = start(UPLOADS, destination, service(), maxItems)
    except ValueError as exc:
        destination.unlink(missing_ok=True)
        raise HTTPException(409, str(exc)) from None
    return {'jobId': identifier}


@app.post("/video/analyze")
async def analyze_video(file: UploadFile = File(...)):
    module = _video_module()
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in {".mp4", ".mov", ".avi", ".webm", ".mkv"}:
        raise HTTPException(status_code=415, detail="仅接受MP4、MOV、AVI、WEBM或MKV视频")
    directory = UPLOADS / "videos"
    directory.mkdir(exist_ok=True)
    destination = directory / f"{uuid.uuid4().hex}{suffix}"
    await _save_upload(file, destination, 100 * 1024 * 1024)
    try:
        job_id = module.submit_video(destination)
    except Exception as exc:
        destination.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"视频任务创建失败：{str(exc)[:120]}") from exc
    return {"jobId": job_id}


@app.get("/video/jobs/{job_id}")
def video_job(job_id: str):
    result = _video_module().get_job(job_id)
    if result is None:
        raise HTTPException(status_code=404, detail="视频任务不存在")
    return result


@app.get("/video/jobs/{job_id}/frames/{frame_id}/segment")
def video_frame_segment(job_id: str, frame_id: str, objectId: str | None = None):
    from .furniture_segmentation import SegmentationError
    try:
        return _video_module().segment_frame(job_id, frame_id, objectId)
    except SegmentationError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@app.get("/experiments")
def experiments():
    try:
        module = importlib.import_module("roomwise.learning")
        if hasattr(module, "experiments_summary"):
            return module.experiments_summary()
    except Exception:
        pass
    candidates = [APP_ROOT / "artifacts" / "experiments_summary.json", APP_ROOT / "artifacts" / "metrics.json"]
    for path in candidates:
        if path.is_file():
            try:
                return {"available": True, "source": str(path.relative_to(APP_ROOT)), "results": json.loads(path.read_text(encoding="utf-8"))}
            except (ValueError, OSError):
                continue
    return {"available": False, "results": None, "message": "尚无已完成实验结果；不以设计目标替代实测数据。"}


# Production frontend may be served by this local process; API route order stays first.
FRONTEND_DIST = APP_ROOT / "frontend" / "dist"
if FRONTEND_DIST.is_dir():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")
