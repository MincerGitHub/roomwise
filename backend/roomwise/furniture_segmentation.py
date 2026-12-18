"""Local instance segmentation. Never return the unsegmented input as a result."""
from io import BytesIO
from pathlib import Path
import base64
import threading

import numpy as np
from PIL import Image, ImageOps, ImageFilter, UnidentifiedImageError

MODEL_PATH = Path(__file__).resolve().parents[2] / "artifacts" / "detectors" / "yolo11s-seg.pt"
CLASSES = {56: "椅子", 57: "沙发", 59: "床", 60: "桌子", 61: "马桶", 62: "电视", 63: "笔记本电脑", 68: "微波炉", 69: "烤箱", 71: "水槽", 72: "冰箱"}
CATEGORIES = {56: "chair", 57: "sofa", 59: "double_bed", 60: "table", 61: "toilet", 62: "wall_tv", 63: "laptop", 68: "microwave", 69: "oven", 71: "sink", 72: "refrigerator"}
REFINEMENT_MODEL_PATH = MODEL_PATH.with_name("isnet-general-use.onnx")
_refinement_session = None
_model = None
_lock = threading.Lock()


class SegmentationError(ValueError):
    pass


def decode_image(data):
    if not data or len(data) > 10 * 1024 * 1024:
        raise SegmentationError("请选择10MB以内的图片。")
    try:
        with Image.open(BytesIO(data)) as source:
            if source.width * source.height > 20_000_000:
                raise SegmentationError("图片分辨率过高，请使用视频关键帧或较小图片。")
            image = ImageOps.exif_transpose(source).convert("RGB")
            return image
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise SegmentationError("无法解码图片，请使用JPEG、PNG或WebP。") from exc


def clean_mask(mask):
    """Remove only tiny detached specks; keep disconnected legs and mask holes."""
    import cv2
    binary = np.asarray(mask, dtype=np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(binary, connectivity=8)
    if count <= 1:
        return binary.astype(bool)
    largest = int(stats[1:, cv2.CC_STAT_AREA].max())
    threshold = min(24, max(2, round(largest * .001)))
    keep = np.zeros(count, dtype=bool)
    keep[1:] = stats[1:, cv2.CC_STAT_AREA] >= threshold
    return keep[labels]


def refinement_bounds(image, mask, detection_box=None):
    ys, xs = np.nonzero(mask)
    if not len(xs):
        return (0, 0, image.width, image.height)
    left, top, right, bottom = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
    if detection_box is not None and len(detection_box) == 4 and all(np.isfinite(detection_box)):
        x1, y1, x2, y2 = detection_box
        if 0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1:
            left, top = min(left, int(x1 * image.width)), min(top, int(y1 * image.height))
            right, bottom = max(right, int(np.ceil(x2 * image.width))), max(bottom, int(np.ceil(y2 * image.height)))
    padding = max(16, round(max(right - left, bottom - top) * .2))
    return max(0, left-padding), max(0, top-padding), min(image.width, right+padding), min(image.height, bottom+padding)


def refinement_loses_parts(coarse, refined):
    """Detect interior loss and shortened extremities, allowing small edge corrections."""
    import cv2
    coarse = clean_mask(coarse)
    if not coarse.any():
        return False
    # Ignore up to two pixels of boundary movement in the refined result.
    nearby = cv2.dilate(refined.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    lost = coarse & ~nearby
    if lost.sum() >= max(16, coarse.sum() * .08):
        return True
    n, labels, stats, _ = cv2.connectedComponentsWithStats(coarse.astype(np.uint8), connectivity=8)
    for index in range(1, n):
        component = labels == index
        area = int(stats[index, cv2.CC_STAT_AREA])
        supported = component & nearby
        if supported.sum() < area * .65:
            return True
        ys, xs = np.nonzero(component)
        sy, sx = np.nonzero(supported)
        tolerance = max(3, round(max(xs.max()-xs.min()+1, ys.max()-ys.min()+1) * .05))
        contraction = max(sx.min()-xs.min(), xs.max()-sx.max(), sy.min()-ys.min(), ys.max()-sy.max())
        if contraction > tolerance and (component & lost).sum() >= 8:
            return True
    return False


def refine_mask(image, mask, detection_box=None):
    """Refine each detected instance in its original-image crop, including holes."""
    global _refinement_session
    if not REFINEMENT_MODEL_PATH.is_file():
        raise SegmentationError("精细抠图模型未安装，当前仅显示原始分割结果。")
    if _refinement_session is None:
        import onnxruntime as ort
        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        _refinement_session = ort.InferenceSession(str(REFINEMENT_MODEL_PATH), sess_options=options, providers=["CPUExecutionProvider"])
    ys, xs = np.nonzero(mask)
    if not len(xs):
        return np.zeros_like(mask, dtype=bool)
    left, top, right, bottom = refinement_bounds(image, mask, detection_box)
    crop = image.crop((left, top, right, bottom))
    pixels = np.asarray(crop.resize((1024, 1024), Image.Resampling.LANCZOS), dtype=np.float32)
    pixels = pixels / max(float(pixels.max()), 1e-6) - .5
    prediction = _refinement_session.run(None, {_refinement_session.get_inputs()[0].name: pixels.transpose(2, 0, 1)[None]})[0][0, 0]
    span = float(prediction.max()-prediction.min())
    if not np.isfinite(prediction).all() or span < 1e-6:
        raise SegmentationError("精细抠图未得到可靠结果，请对照原图或更换画面。")
    prediction = (prediction-prediction.min())/span
    alpha = Image.fromarray((prediction*255).astype(np.uint8)).resize(crop.size, Image.Resampling.LANCZOS)
    refined = np.zeros_like(mask, dtype=bool)
    refined[top:bottom, left:right] = np.asarray(alpha) > 127
    return select_instance(refined, mask)


def select_instance(refined, coarse):
    """Keep components supported by the detector, without clipping recovered legs."""
    import cv2
    n, labels, stats, _ = cv2.connectedComponentsWithStats(refined.astype(np.uint8), connectivity=8)
    keep = np.zeros(n, dtype=bool)
    for index in range(1, n):
        region = labels == index
        overlap = int((region & coarse).sum())
        keep[index] = overlap >= max(2, min(4, stats[index, cv2.CC_STAT_AREA] * .1))
    return clean_mask(keep[labels])


def encode_mask(mask):
    output = BytesIO()
    Image.fromarray(mask.astype(np.uint8)*255).save(output, "PNG")
    return "data:image/png;base64," + base64.b64encode(output.getvalue()).decode("ascii")


def quality_warnings(coarse, refined):
    warnings = []
    if coarse[0].any() or coarse[-1].any() or coarse[:, 0].any() or coarse[:, -1].any():
        warnings.append("家具触及画面边缘，可能被截断，建议选择更完整的关键帧。")
    ratio = float(refined.sum()) / max(1, int(coarse.sum()))
    if ratio < .65:
        warnings.append("清理后面积明显减少，请检查细腿和横档是否被误删。")
    if ratio > 1.4:
        warnings.append("清理后区域明显扩大，请检查是否混入其他家具或背景。")
    return warnings


def correct_mask(data, mask_data, points):
    import cv2
    image = decode_image(data)
    if not isinstance(points, list) or not 1 <= len(points) <= 30:
        raise SegmentationError("请提供1—30个纠错点。")
    if not isinstance(mask_data, str) or len(mask_data) > 12_000_000 or not mask_data.startswith("data:image/png;base64,"):
        raise SegmentationError("纠错掩膜无效。")
    try:
        raw = base64.b64decode(mask_data.split(",", 1)[1], validate=True)
        with Image.open(BytesIO(raw)) as source:
            if source.size != image.size:
                raise SegmentationError("纠错掩膜与原图尺寸不匹配。")
            mask = np.asarray(source.convert("L")) > 127
    except (ValueError, OSError) as exc:
        raise SegmentationError("纠错掩膜无效。") from exc
    original = mask.copy()
    pixels = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2LAB)
    for point in points:
        if not isinstance(point, dict) or point.get("mode") not in {"keep", "remove"}:
            raise SegmentationError("纠错模式无效。")
        x, y = point.get("x"), point.get("y")
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and np.isfinite(v) and 0 <= v <= 1 for v in (x, y)):
            raise SegmentationError("纠错位置无效。")
        x, y = min(image.width-1, int(x*image.width)), min(image.height-1, int(y*image.height))
        # Bounded, color-aware region growing. Explicit clicks never invent pixels.
        radius = max(12, round(max(image.size)*.06))
        left, top = max(0, x-radius), max(0, y-radius)
        right, bottom = min(image.width, x+radius+1), min(image.height, y+radius+1)
        crop = pixels[top:bottom, left:right].copy()
        flood = np.zeros((crop.shape[0]+2, crop.shape[1]+2), np.uint8)
        cv2.floodFill(crop, flood, (x-left, y-top), (0, 0, 0), (18, 10, 10), (18, 10, 10), cv2.FLOODFILL_MASK_ONLY | cv2.FLOODFILL_FIXED_RANGE | (255 << 8) | 4)
        region = flood[1:-1, 1:-1] > 0
        mask[top:bottom, left:right][region] = point["mode"] == "keep"
    result = cutout(image, mask)
    if result is None:
        raise SegmentationError("纠错后家具区域过小，请撤销或更换画面。")
    result.update(mask=encode_mask(mask), warnings=quality_warnings(original, mask))
    return result


def cutout(image, mask, clean=False):
    mask = np.asarray(mask, dtype=bool)
    if mask.shape != (image.height, image.width):
        raise SegmentationError("分割尺寸不匹配，请换一帧重试。")
    if clean:
        mask = clean_mask(mask)
    ys, xs = np.nonzero(mask)
    if len(xs) < 256 or xs.max() - xs.min() < 16 or ys.max() - ys.min() < 16:
        return None
    # Preserve holes between chair legs; do not fill contours or invent occluded parts.
    pixels = np.asarray(image).copy()
    pixels[~mask] = 255
    if clean:
        # Feather inward only: never bring background pixels back into the cutout.
        alpha = np.asarray(Image.fromarray(mask.astype(np.uint8) * 255).filter(ImageFilter.GaussianBlur(.45)), dtype=np.float32) / 255
        alpha[~mask] = 0
        alpha[alpha > .9] = 1
        pixels = np.round(np.asarray(image) * alpha[..., None] + 255 * (1 - alpha[..., None])).astype(np.uint8)
    bounds = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
    cropped = Image.fromarray(pixels).crop(bounds)
    margin = max(12, round(max(cropped.size) * .06))
    canvas = Image.new("RGB", (max(160, cropped.width + margin * 2), max(160, cropped.height + margin * 2)), "white")
    canvas.paste(cropped, ((canvas.width - cropped.width) // 2, (canvas.height - cropped.height) // 2))
    canvas.thumbnail((1280, 1280))
    output = BytesIO()
    canvas.save(output, "JPEG", quality=94, subsampling=0)
    return {"occupancy": float(mask.sum()) / max(1, (bounds[2]-bounds[0])*(bounds[3]-bounds[1])), "image": "data:image/jpeg;base64," + base64.b64encode(output.getvalue()).decode("ascii"), "bbox": [bounds[0] / image.width, bounds[1] / image.height, bounds[2] / image.width, bounds[3] / image.height]}


def segment(data, *, refine=True, wait=False):
    global _model
    image = decode_image(data)
    if not _lock.acquire(blocking=wait):
        raise SegmentationError("正在分割另一张图片，请稍后重试。")
    try:
        if not MODEL_PATH.is_file():
            raise SegmentationError("本机分割模型尚未安装，请先下载分割模型。")
        if _model is None:
            from ultralytics import YOLO
            _model = YOLO(str(MODEL_PATH))
        detection_image = image.copy()
        detection_image.thumbnail((1280, 1280))
        result = _model.predict(detection_image, device="cpu", imgsz=960, conf=.3, classes=list(CLASSES), max_det=12, retina_masks=True, verbose=False)[0]
        objects = []
        if result.masks is not None:
            masks = result.masks.data.cpu().numpy()
            for index, (box, mask) in enumerate(zip(result.boxes, masks)):
                mask = np.asarray(Image.fromarray((mask > .5).astype(np.uint8)*255).resize(image.size, Image.Resampling.NEAREST)) > 127
                item = cutout(image, mask)
                if item is not None:
                    item["mask"] = encode_mask(mask)
                    item["detectionBox"] = [float(v) for v in box.xyxyn[0].tolist()]
                    item.setdefault("warnings", quality_warnings(mask, mask))
                    class_id = int(box.cls.item())
                    item.update(id=str(index), label=CLASSES[class_id], category=CATEGORIES[class_id], confidence=round(float(box.conf.item()), 3))
                    if refine:
                        item = refine_object(image, item)
                    objects.append(item)
        return {"objects": objects, "model": "yolo11s-seg", "message": "" if objects else "没有找到可分割的家具，请换一张家具更完整、遮挡更少的画面。"}
    finally:
        _lock.release()


def refine_object(image, item):
    """Refine a saved instance without changing its class or identity."""
    item = dict(item)
    with Image.open(BytesIO(base64.b64decode(item["mask"].split(",", 1)[1]))) as source:
        if source.size != image.size:
            raise SegmentationError("缓存掩膜与画面尺寸不一致，请重新分析视频。")
        mask = np.asarray(source.convert("L")) > 127
    try:
        # Clear cached refined output before attempting a fresh refinement.
        for key in ("cleanImage", "cleanMask", "cleanOccupancy", "cleanError"):
            item.pop(key, None)
        refined = clean_mask(refine_mask(image, mask, item["detectionBox"]) if item.get("detectionBox") is not None else refine_mask(image, mask))
        fallback = refinement_loses_parts(mask, refined)
        if fallback:
            refined = mask.copy()
        # The mask and rendered cutout must use exactly the same retained pixels.
        cleaned = cutout(image, refined, clean=not fallback)
        if cleaned is not None:
            item.update(cleanImage=cleaned["image"], cleanMask=encode_mask(refined),
                        cleanOccupancy=cleaned["occupancy"], warnings=quality_warnings(mask, refined))
            if fallback:
                item["warnings"].append("精修可能删除家具部件，已保留原始分割；如仍有缺失，请点选补全或更换画面。")
        else:
            item["cleanError"] = "精细抠图未保留足够家具，请使用原始分割结果或换帧。"
    except Exception as exc:
        item["cleanError"] = str(exc) if isinstance(exc, SegmentationError) else "精细抠图失败，当前显示原始分割结果，请重试。"
    return item


def refine_saved(data, items):
    image = decode_image(data)
    if not _lock.acquire(blocking=False):
        raise SegmentationError("正在分割另一张图片，请稍后重试。")
    try:
        return [refine_object(image, item) for item in items]
    finally:
        _lock.release()
