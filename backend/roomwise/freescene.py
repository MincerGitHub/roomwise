"""Optional adapter from FreeScene scene synthesis to Roomwise proposals."""
from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile


APP = Path(__file__).resolve().parents[2]
DEFAULT_ROOT = APP.parent / "FreeScene"


def _settings():
    root = Path(os.environ.get("ROOMWISE_FREESCENE_ROOT", DEFAULT_ROOT)).resolve()
    output = Path(os.environ.get("ROOMWISE_FREESCENE_OUTPUT_DIR", root / "out")).resolve()
    tag = os.environ.get("ROOMWISE_FREESCENE_TAG", "mgdit")
    epoch = int(os.environ.get("ROOMWISE_FREESCENE_EPOCH", "1099"))
    vq_tag = os.environ.get("ROOMWISE_FREESCENE_VQVAE_TAG", "threedfront_objfeat_vqvae")
    vq_epoch = int(os.environ.get("ROOMWISE_FREESCENE_VQVAE_EPOCH", "1999"))
    python = Path(os.environ.get("ROOMWISE_FREESCENE_PYTHON", sys.executable)).resolve()
    checkpoint = output / tag / "checkpoints" / f"epoch_{epoch:05d}.pth"
    vq_checkpoint = output / vq_tag / "checkpoints" / f"epoch_{vq_epoch:05d}.pth"
    required = (
        root / "src/generate_freescene.py",
        root / "configs/bedroom_mgdit.yaml",
        root / "dataset/processed/threed_front_bedroom",
        root / "dataset/processed/threed_future_model_bedroom.pkl",
        checkpoint,
        output / vq_tag / "objfeat_bounds.pkl",
        vq_checkpoint,
        python,
    )
    missing = [str(path) for path in required if not path.exists()]
    return {"root": root, "output": output, "tag": tag, "epoch": epoch,
            "vq_tag": vq_tag, "vq_epoch": vq_epoch, "python": python,
            "missing": missing}


def model_status() -> dict:
    settings = _settings()
    available = not settings["missing"]
    return {
        "available": available,
        "loaded": False,
        "hybridEnabled": os.environ.get("ROOMWISE_FREESCENE_HYBRID", "0") == "1",
        "architecture": "FreeScene MG-DiT with VLM Graph Designer",
        "checkpoint": f"{settings['tag']}/checkpoints/epoch_{settings['epoch']:05d}.pth",
        "scope": "从自由文本生成卧室场景提案；Roomwise 负责匹配家具并独立验收",
        "limitation": "需要单独安装 FreeScene 依赖、训练权重和 3D-FUTURE 数据；仅支持模型词表中的类别",
        **({"reason": "FreeScene 配置或权重未就绪", "missing": settings["missing"]}
           if not available else {}),
    }


def _prompt(scene: dict) -> str:
    item_lines = [
        f"- {item['category']} (width {item['width']:.2f} m, depth {item['depth']:.2f} m)"
        for item in scene["items"]
    ]
    requirements = []
    for pref in scene.get("preferences", []):
        subject = next((item for item in scene["items"] if item["id"] == pref["itemId"]), None)
        target = next((item for item in scene["items"] if item["id"] == pref.get("targetId")), None)
        if subject and pref.get("kind") == "relative_position" and target:
            requirements.append(f"place the {subject['category']} {pref['direction']} of the {target['category']}")
        elif subject and pref.get("kind") == "near_wall":
            requirements.append(f"place the {subject['category']} against the {pref.get('wall') or 'a'} wall")
        elif subject and pref.get("kind") == "near_window":
            requirements.append(f"place the {subject['category']} near a window")
        elif subject and pref.get("kind") == "face_window":
            requirements.append(f"orient the {subject['category']} toward a window")
    constraints = "; ".join(requirements) if requirements else "arrange the furniture as a practical bedroom"
    return (
        f"Create one bedroom with exactly these furniture objects and no additions:\n"
        f"{os.linesep.join(item_lines)}\n"
        f"Room dimensions are {scene['room']['width']:.2f} by {scene['room']['depth']:.2f} meters. "
        f"Keep the furniture categories and counts exactly as listed. {constraints}. "
        "Use a clear walking path and a conventional, functional arrangement."
    )


def _map_layout(scene: dict, generated: dict) -> dict:
    objects = generated.get("objects")
    if not isinstance(objects, list) or not objects:
        raise ValueError("FreeScene 返回了空布局")
    expected = Counter(item["category"] for item in scene["items"])
    actual = Counter(obj.get("category") for obj in objects)
    if expected != actual:
        raise ValueError(f"FreeScene 家具类别或数量不匹配：期望 {dict(expected)}，得到 {dict(actual)}")
    if any(not all(math.isfinite(float(obj[key])) for key in ("x", "z", "rotation")) for obj in objects):
        raise ValueError("FreeScene 输出包含无效坐标")

    result = deepcopy(scene)
    source_by_category: dict[str, list[dict]] = defaultdict(list)
    target_by_category: dict[str, list[dict]] = defaultdict(list)
    for obj in objects:
        source_by_category[obj["category"]].append(obj)
    for item in result["items"]:
        target_by_category[item["category"]].append(item)

    generated_x = [float(obj["x"]) for obj in objects]
    generated_z = [float(obj["z"]) for obj in objects]
    cx, cz = sum(generated_x) / len(objects), sum(generated_z) / len(objects)
    room = result["room"]
    center_x, center_z = room["width"] / 2, room["depth"] / 2
    for category, targets in target_by_category.items():
        remaining = source_by_category[category][:]
        for item in targets:
            # Match duplicate categories to the generated pose nearest their current location.
            source = min(remaining, key=lambda obj: math.hypot(
                center_x + float(obj["x"]) - cx - item["x"],
                center_z + float(obj["z"]) - cz - item["z"],
            ))
            remaining.remove(source)
            if item.get("locked"):
                continue
            item["x"] = round(center_x + float(source["x"]) - cx, 5)
            item["z"] = round(center_z + float(source["z"]) - cz, 5)
            item["rotation"] = round(float(source["rotation"]) % 360, 3)
    return result


def propose_scene(scene: dict, seed: int = 42) -> dict:
    settings = _settings()
    if settings["missing"]:
        raise RuntimeError("FreeScene 未配置完整：" + ", ".join(settings["missing"][:4]))
    layout_path = None
    try:
        with tempfile.TemporaryDirectory(prefix="roomwise-freescene-") as work:
            layout_path = Path(work) / "layout.json"
            command = [
                str(settings["python"]), "-m", "src.generate_freescene",
                "--config_file", str(settings["root"] / "configs/bedroom_mgdit.yaml"),
                "--tag", settings["tag"], "--checkpoint_epoch", str(settings["epoch"]),
                "--fvqvae_tag", settings["vq_tag"], "--fvqvae_epoch", str(settings["vq_epoch"]),
                "--output_dir", str(settings["output"]), "--device",
                os.environ.get("ROOMWISE_FREESCENE_DEVICE", "0"), "--seed", str(seed),
                "--num_nodes", str(len(scene["items"])), "--text", _prompt(scene),
                "--roomwise_layout_json", str(layout_path),
            ]
            completed = subprocess.run(command, cwd=settings["root"], capture_output=True,
                                       text=True, timeout=int(os.environ.get("ROOMWISE_FREESCENE_TIMEOUT", "300")),
                                       check=False)
            if completed.returncode:
                message = (completed.stderr or completed.stdout).strip().splitlines()
                raise RuntimeError("FreeScene 推理失败：" + (message[-1][:240] if message else "未知错误"))
            generated = json.loads(layout_path.read_text(encoding="utf-8"))
            return _map_layout(scene, generated)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("FreeScene 推理超时") from exc
