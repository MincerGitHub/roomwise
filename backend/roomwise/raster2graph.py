from __future__ import annotations

from argparse import Namespace
from collections import Counter
from functools import lru_cache
from pathlib import Path
import logging
import os
import shutil
import sys
from threading import RLock
import subprocess

import cv2
import numpy as np

logger = logging.getLogger(__name__)
APP_ROOT = Path(__file__).resolve().parents[2]
CHECKPOINT = APP_ROOT / "models" / "raster2graph-512" / "checkpoint.pth"
VENDOR = Path(__file__).resolve().parent / "raster2graph_vendor"
CHECKPOINT_SIZE = 1_130_134_240
REVISION = "58e66d2887a581e4c9750a905872901ea92e4318"
ROOM_CLASSES = {
    0: "unknown", 1: "living_room", 2: "kitchen", 3: "bedroom",
    4: "bathroom", 5: "restroom", 6: "balcony", 7: "closet",
    8: "corridor", 9: "washing_room", 10: "service_space", 11: "outside",
}
_LOCK = RLock()


def _checkpoint_path() -> Path:
    if CHECKPOINT.is_file() and CHECKPOINT.stat().st_size == CHECKPOINT_SIZE:
        return CHECKPOINT
    CHECKPOINT.parent.mkdir(parents=True, exist_ok=True)
    part = CHECKPOINT.with_suffix(".pth.part")
    endpoints = [os.getenv("HF_ENDPOINT"), "https://huggingface.co", "https://hf-mirror.com"]
    errors = []
    for endpoint in dict.fromkeys(value.rstrip("/") for value in endpoints if value):
        url = f"{endpoint}/haopt/Raster2Seq/resolve/{REVISION}/Raster2Graph-512/checkpoint.pth"
        offset = part.stat().st_size if part.exists() else 0
        curl = shutil.which("curl.exe") or shutil.which("curl")
        try:
            logger.info("Downloading Raster2Graph-512 checkpoint from %s", endpoint)
            if curl:
                subprocess.run([curl, "--fail", "--location", "--silent", "--show-error",
                                "--retry", "3", "--retry-delay", "2", "--continue-at", "-",
                                "--max-time", "1800", "--output", str(part), url], check=True)
            else:
                from urllib.request import urlretrieve
                urlretrieve(url, part)
            if part.stat().st_size == CHECKPOINT_SIZE:
                part.replace(CHECKPOINT)
                return CHECKPOINT
            errors.append(f"{endpoint}: downloaded {part.stat().st_size} bytes")
        except (OSError, subprocess.CalledProcessError) as exc:
            errors.append(f"{endpoint}: {exc}")
    raise RuntimeError("无法下载 Raster2Graph-512 权重：" + "; ".join(errors))


def _arguments(device) -> Namespace:
    return Namespace(
        input_channels=3, image_size=512, image_norm=False, ema4eval=True,
        use_anchor=True, poly2seq=True, seq_len=512, num_bins=32,
        pre_decoder_pos_embed=False, learnable_dec_pe=False, dec_qkv_proj=False,
        dec_attn_concat_src=True, per_token_sem_loss=True, add_cls_token=False,
        backbone="resnet50", lr_backbone=0, dilation=False,
        position_embedding="sine", position_embedding_scale=2 * np.pi,
        num_feature_levels=4, enc_layers=6, dec_layers=6, dim_feedforward=1024,
        hidden_dim=256, dropout=0.1, nheads=8, num_queries=800, num_polys=20,
        dec_n_points=4, enc_n_points=4, query_pos_type="sine",
        with_poly_refine=False, masked_attn=False, semantic_classes=13,
        aux_loss=True, dataset_name="r2g", device=str(device),
        disable_poly_refine=True,
    )


@lru_cache(maxsize=1)
def _load_model():
    import torch

    checkpoint_path = _checkpoint_path()
    vendor = str(VENDOR)
    if vendor not in sys.path:
        sys.path.insert(0, vendor)
    from datasets.discrete_tokenizer import DiscreteTokenizer
    from models import build_model

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    args = _arguments(device)
    tokenizer = DiscreteTokenizer(args.num_bins, args.seq_len, add_cls=args.add_cls_token)
    args.vocab_size = len(tokenizer)
    model = build_model(args, train=False, tokenizer=tokenizer)
    checkpoint = torch.load(checkpoint_path, map_location="cpu", weights_only=False)
    state = checkpoint["ema"] if args.ema4eval and "ema" in checkpoint else checkpoint["model"]
    state = {key.removeprefix("module."): value for key, value in state.items()}
    missing, unexpected = model.load_state_dict(state, strict=False)
    unexpected = [key for key in unexpected if "k_cache" not in key and "v_cache" not in key]
    if missing or unexpected:
        raise RuntimeError(f"Raster2Graph checkpoint mismatch: missing={missing[:8]}, unexpected={unexpected[:8]}")
    model.to(device).eval()
    for parameter in model.parameters():
        parameter.requires_grad_(False)
    return model, tokenizer, device


def _preprocess(image: np.ndarray):
    import torch

    height, width = image.shape[:2]
    scale = min(512 / height, 512 / width)
    resized_height, resized_width = max(1, int(height * scale)), max(1, int(width * scale))
    resized = cv2.resize(image, (resized_width, resized_height), interpolation=cv2.INTER_CUBIC)
    canvas = np.full((512, 512, 3), 255, dtype=np.uint8)
    top, left = (512 - resized_height) // 2, (512 - resized_width) // 2
    canvas[top:top + resized_height, left:left + resized_width] = resized
    tensor = torch.as_tensor(canvas.transpose(2, 0, 1), dtype=torch.float32) / 255.0
    return tensor, scale, left, top


def _decode(outputs, image_shape, transform):
    import torch
    from datasets.token_types import TokenType

    height, width = image_shape
    scale, left, top = transform
    generated = outputs["gen_out"][0]
    logits = outputs.get("pred_room_logits")
    labels = []
    if logits is not None:
        scores = torch.softmax(logits[0].detach().cpu(), dim=-1)[..., :-1]
        labels = scores.argmax(dim=-1).numpy().tolist()
    special = {TokenType.sep.value, TokenType.eos.value, TokenType.cls.value, -1}
    result, current, label_offset = [], [], 0

    def append(points):
        nonlocal label_offset
        if not points:
            return
        count = len(points)
        label_slice = labels[label_offset:label_offset + count]
        label_offset += count + 1
        label = Counter(label_slice).most_common(1)[0][0] if label_slice else 0
        if count < 3:
            return
        polygon = []
        for point in points:
            x = (float(point[0]) * 511 - left) / scale
            y = (float(point[1]) * 511 - top) / scale
            polygon.append([float(np.clip(x, 0, width - 1)), float(np.clip(y, 0, height - 1))])
        from shapely.geometry import Polygon
        shape = Polygon(polygon)
        if not shape.is_valid:
            shape = shape.buffer(0)
        if shape.geom_type == "Polygon" and shape.area > 100:
            result.append({"polygon": [[float(x), float(y)] for x, y in shape.exterior.coords[:-1]],
                           "label": ROOM_CLASSES.get(label, "unknown")})

    for token in generated:
        if isinstance(token, int) and token in special:
            append(current)
            current = []
            if token in {TokenType.eos.value, -1}:
                break
        else:
            current.append(token)
    append(current)
    return result


def predict_rooms(image: np.ndarray) -> list[dict]:
    model, _, device = _load_model()
    tensor, scale, left, top = _preprocess(image)
    with _LOCK, __import__("torch").inference_mode():
        outputs = model.forward_inference([tensor.to(device)], use_cache=True)
    return _decode(outputs, image.shape[:2], (scale, left, top))
