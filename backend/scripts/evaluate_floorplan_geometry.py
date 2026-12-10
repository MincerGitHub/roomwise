"""Evaluate floorplan room polygons against CubiCasa5K SVG annotations.

Prediction JSON mirrors the dataset path and contains either {"rooms": [...]},
{"instances": [...]}, or a list of room records. Each room needs `label` and
`polygon` (or `polygons`) coordinates in source-image pixels. Multiple polygon
rings represent one multi-part room. Keep the same original-image coordinate frame.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path, PurePosixPath
import re
import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image, ImageDraw

APP = Path(__file__).resolve().parents[2]
DATA_ROOT = APP.parent / "data/cubicasa5k/cubicasa5k/cubicasa5k"
SPLIT_JSON = APP.parent / "data/cubicasa5k/cubicasa5k_coco/test_coco_pt.json"
CANVAS = 256
SKIP_CLASSES = {"wall", "door", "window", "staircase", "stairs", "furniture"}
LABEL_ALIASES = {
    "bed room": "bedroom", "bed_room": "bedroom", "master bedroom": "bedroom",
    "master_bedroom": "bedroom", "sleeping room": "bedroom",
    "bath": "bathroom", "bath room": "bathroom", "washroom": "bathroom",
    "toilet": "bathroom", "restroom": "bathroom",
    "kitchenette": "kitchen", "livingroom": "living room",
    "hall": "entry", "hallway": "entry", "corridor": "entry", "lobby": "entry",
    "balcony": "outdoor", "terrace": "outdoor",
    "closet": "storage", "store room": "storage", "utility": "storage",
    "undefined": "undefined", "room": "unknown", "space region": "unknown",
    "null": "unknown", "none": "unknown",
}


def normalize_label(label: str | None) -> str | None:
    if not label:
        return None
    value = re.sub(r"[_-]+", " ", str(label).strip().lower())
    value = " ".join(value.split())
    if value in {"", "room", "space", "space region", "unknown"}:
        return None
    return LABEL_ALIASES.get(value, value)


def multiply(a, b):
    return (a[0]*b[0]+a[2]*b[1], a[1]*b[0]+a[3]*b[1],
            a[0]*b[2]+a[2]*b[3], a[1]*b[2]+a[3]*b[3],
            a[0]*b[4]+a[2]*b[5]+a[4], a[1]*b[4]+a[3]*b[5]+a[5])


def svg_transform(value: str | None):
    matrix = (1., 0., 0., 1., 0., 0.)
    if not value:
        return matrix
    for name, args in re.findall(r"([A-Za-z]+)\s*\(([^)]*)\)", value):
        nums = [float(x) for x in re.findall(r"[-+]?(?:\d*\.\d+|\d+\.?\d*)(?:[eE][-+]?\d+)?", args)]
        local = (1., 0., 0., 1., 0., 0.)
        if name == "matrix" and len(nums) == 6:
            local = tuple(nums)
        elif name == "translate" and nums:
            local = (1., 0., 0., 1., nums[0], nums[1] if len(nums) > 1 else 0.)
        elif name == "scale" and nums:
            local = (nums[0], 0., 0., nums[1] if len(nums) > 1 else nums[0], 0., 0.)
        elif name == "rotate" and nums:
            angle = math.radians(nums[0]); c, s = math.cos(angle), math.sin(angle)
            local = (c, s, -s, c, 0., 0.)
            if len(nums) >= 3:
                cx, cy = nums[1:3]
                local = multiply((1.,0.,0.,1.,cx,cy), multiply(local,(1.,0.,0.,1.,-cx,-cy)))
        matrix = multiply(matrix, local)
    return matrix


def polygon_points(element, matrix, sx, sy):
    raw = element.attrib.get("points", "")
    nums = [float(x) for x in re.findall(r"[-+]?(?:\d*\.\d+|\d+\.?\d*)(?:[eE][-+]?\d+)?", raw)]
    points = []
    for x, y in zip(nums[::2], nums[1::2]):
        a,b,c,d,e,f = matrix
        points.append([((a*x+c*y+e)*sx), ((b*x+d*y+f)*sy)])
    return points if len(points) >= 3 else None


def walk_polygons(node, parent_matrix, sx, sy, output):
    matrix = multiply(parent_matrix, svg_transform(node.attrib.get("transform")))
    if node.tag.rsplit("}", 1)[-1] == "polygon":
        points = polygon_points(node, matrix, sx, sy)
        if points:
            output.append(points)
        return
    for child in node:
        walk_polygons(child, matrix, sx, sy, output)


def svg_rooms(svg_path: Path, image_width: int, image_height: int, image_name: str):
    root = ET.parse(svg_path).getroot()
    viewbox = [float(x) for x in re.findall(r"[-+]?(?:\d*\.\d+|\d+\.?\d*)(?:[eE][-+]?\d+)?", root.attrib.get("viewBox", ""))]
    if len(viewbox) == 4:
        vx, vy, vw, vh = viewbox
    else:
        vx = vy = 0.
        vw = float(root.attrib.get("width", image_width)); vh = float(root.attrib.get("height", image_height))
    sx, sy = image_width / vw, image_height / vh
    floor_name = re.match(r"F(\d+)_", image_name)
    target_floor = f"Floor-{floor_name.group(1)}" if floor_name else None
    floor_nodes = [node for node in root.iter()
                   if "Floorplan" in node.attrib.get("class", "").split()
                   and (target_floor is None or target_floor in node.attrib.get("class", "").split())]
    scope = floor_nodes[0] if floor_nodes else root
    base = (1., 0., 0., 1., -vx, -vy)
    rooms = []
    for node in scope.iter():
        classes = node.attrib.get("class", "").split()
        if node.tag.rsplit("}", 1)[-1] != "g" or "Space" not in classes:
            continue
        room_class = classes[classes.index("Space") + 1] if classes.index("Space") + 1 < len(classes) else None
        polygons = []
        matrix = multiply(base, svg_transform(node.attrib.get("transform")))
        for child in node:
            walk_polygons(child, matrix, sx, sy, polygons)
        if polygons:
            rooms.append({"label": normalize_label(room_class), "polygons": polygons})
    return rooms


def dataset_relative(filename: str) -> Path:
    parts = PurePosixPath(filename.replace("\\", "/")).parts
    groups = {"high_quality_architectural", "high_quality", "colorful"}
    for index, part in enumerate(parts):
        if part in groups:
            return Path(*parts[index:])
    raise ValueError(f"无法从 COCO file_name 解析数据集相对路径: {filename}")


def load_prediction(path: Path, width: int, height: int):
    data = json.loads(path.read_text(encoding="utf-8"))
    records = data if isinstance(data, list) else next(
        (data[k] for k in ("rooms", "instances", "predictions") if isinstance(data.get(k), list)), None)
    if records is None:
        raise ValueError(f"预测 JSON 缺少 rooms/instances/predictions 数组: {path}")
    size = data.get("image_size") if isinstance(data, dict) else None
    if size and len(size) >= 2 and size[0] and size[1]:
        sx, sy = width / float(size[0]), height / float(size[1])
    else:
        sx = sy = 1.
    rooms = []
    for item in records:
        label = item.get("label", item.get("class", item.get("room_type")))
        normalized_label = normalize_label(label)
        if normalized_label and normalized_label.split()[0] in SKIP_CLASSES:
            continue
        polygon = item.get("polygon_px", item.get("polygon", item.get("polygons", item.get("segmentation"))))
        if polygon is None:
            raise ValueError(f"房间预测缺少多边形坐标: {path} -> {label}")
        if polygon and isinstance(polygon[0], (int, float)):
            polygon = [polygon]
        elif polygon and isinstance(polygon[0], (list, tuple)) and polygon[0] and isinstance(polygon[0][0], (int, float)):
            polygon = [polygon]
        polygons = []
        for ring in polygon:
            if ring and isinstance(ring[0], (int, float)):
                ring = list(zip(ring[::2], ring[1::2]))
            if len(ring) >= 3:
                polygons.append([[float(x)*sx, float(y)*sy] for x,y in ring])
        if polygons:
            rooms.append({"label": normalize_label(label), "polygons": polygons})
    return rooms


def rasterize(room, width, height):
    mask = Image.new("1", (CANVAS, CANVAS), 0)
    draw = ImageDraw.Draw(mask)
    sx, sy = CANVAS / width, CANVAS / height
    for ring in room["polygons"]:
        pts = [(round(x*sx), round(y*sy)) for x,y in ring]
        if len(pts) >= 3:
            draw.polygon(pts, fill=1)
    return np.asarray(mask, dtype=bool)


def iou_matrix(predictions, truths, width, height):
    p_masks = [rasterize(r, width, height) for r in predictions]
    t_masks = [rasterize(r, width, height) for r in truths]
    result = np.zeros((len(p_masks), len(t_masks)), dtype=np.float32)
    for i, pm in enumerate(p_masks):
        for j, tm in enumerate(t_masks):
            union = np.count_nonzero(pm | tm)
            result[i,j] = np.count_nonzero(pm & tm) / union if union else 0.
    return result


def maximum_matching(edges, right_count):
    matched = [-1] * right_count
    def visit(left, seen):
        for right in edges[left]:
            if seen[right]:
                continue
            seen[right] = True
            if matched[right] == -1 or visit(matched[right], seen):
                matched[right] = left
                return True
        return False
    count = 0
    for left in range(len(edges)):
        count += int(visit(left, [False]*right_count))
    return [(left, right) for right,left in enumerate(matched) if left >= 0]


def polygon_area(points):
    return sum(points[i][0]*points[(i+1)%len(points)][1]-points[(i+1)%len(points)][0]*points[i][1]
               for i in range(len(points))) / 2


def simplified_vertices(points):
    points = [np.asarray(p, dtype=float) for p in points]
    changed = True
    while changed and len(points) > 3:
        changed = False
        kept = []
        n = len(points)
        for i, current in enumerate(points):
            prev, nxt = points[(i-1)%n], points[(i+1)%n]
            a, b = current-prev, nxt-current
            cross = abs(a[0]*b[1]-a[1]*b[0])
            scale = max(np.linalg.norm(a)*np.linalg.norm(b), 1.)
            if cross / scale < 0.015:
                changed = True
            else:
                kept.append(current)
        if len(kept) >= 3:
            points = kept
        else:
            break
    return points


def corner_records(rooms, width, height):
    corners=[]
    sx, sy = CANVAS/width, CANVAS/height
    for room in rooms:
        for polygon in room["polygons"]:
            vertices = simplified_vertices(polygon)
            if len(vertices) < 3:
                continue
            orientation = 1 if polygon_area([p.tolist() for p in vertices]) >= 0 else -1
            for i, cur in enumerate(vertices):
                prev, nxt = vertices[(i-1)%len(vertices)], vertices[(i+1)%len(vertices)]
                a, b = prev-cur, nxt-cur
                denom=max(np.linalg.norm(a)*np.linalg.norm(b),1e-9)
                angle=math.degrees(math.acos(float(np.clip(np.dot(a,b)/denom,-1,1))))
                cross=a[0]*b[1]-a[1]*b[0]
                if cross*orientation > 0:
                    angle=360-angle
                corners.append((np.array([cur[0]*sx,cur[1]*sy]), angle))
    return corners


def f1(tp, fp, fn):
    precision=tp/(tp+fp) if tp+fp else 0.
    recall=tp/(tp+fn) if tp+fn else 0.
    return {"precision":precision,"recall":recall,"f1":2*precision*recall/(precision+recall) if precision+recall else 0.,
            "tp":tp,"fp":fp,"fn":fn}


def evaluate_image(predictions, truths, width, height, room_iou_threshold, corner_tolerance, angle_tolerance):
    overlaps=iou_matrix(predictions,truths,width,height)
    room_edges=[sorted([j for j in range(len(truths)) if overlaps[i,j] > room_iou_threshold],
                        key=lambda j: overlaps[i,j],reverse=True) for i in range(len(predictions))]
    matches=maximum_matching(room_edges,len(truths))
    room=f1(len(matches),len(predictions)-len(matches),len(truths)-len(matches))
    room["matched_iou_mean"]=float(np.mean([overlaps[i,j] for i,j in matches])) if matches else 0.
    gt_corners=corner_records(truths,width,height); pred_corners=corner_records(predictions,width,height)
    corner_edges=[]
    angle_edges=[]
    for p,pa in pred_corners:
        ce=[]; ae=[]
        for j,(g,ga) in enumerate(gt_corners):
            dist=float(np.linalg.norm(p-g))
            da=abs(pa-ga)
            da=min(da,360-da)
            if dist<=corner_tolerance: ce.append((j,dist))
            if dist<=corner_tolerance and da<angle_tolerance: ae.append((j,dist))
        corner_edges.append([j for j,_ in sorted(ce,key=lambda x:x[1])])
        angle_edges.append([j for j,_ in sorted(ae,key=lambda x:x[1])])
    cm=maximum_matching(corner_edges,len(gt_corners)); am=maximum_matching(angle_edges,len(gt_corners))
    corner=f1(len(cm),len(pred_corners)-len(cm),len(gt_corners)-len(cm))
    angle=f1(len(am),len(pred_corners)-len(am),len(gt_corners)-len(am))
    semantic_truth_indices = [j for j, room in enumerate(truths) if room["label"] is not None]
    semantic_pred_indices = [i for i, room in enumerate(predictions)
                             if room["label"] is not None or any(
                                 overlaps[i, j] > room_iou_threshold for j in semantic_truth_indices)]
    semantic = None
    if semantic_truth_indices:
        semantic_edges = []
        for i in semantic_pred_indices:
            edges = [k for k, j in enumerate(semantic_truth_indices)
                     if predictions[i]["label"] is not None
                     and overlaps[i, j] > room_iou_threshold
                     and predictions[i]["label"] == truths[j]["label"]]
            semantic_edges.append(sorted(edges, key=lambda k: overlaps[i, semantic_truth_indices[k]], reverse=True))
        sm = maximum_matching(semantic_edges, len(semantic_truth_indices))
        semantic = f1(len(sm), len(semantic_pred_indices)-len(sm), len(semantic_truth_indices)-len(sm))
    return {"rooms":room,"corners":corner,"angles":angle,"semantic_rooms":semantic,
            "prediction_count":len(predictions),"ground_truth_count":len(truths)}


def aggregate(rows, key):
    counts={name:sum(row[key][name] for row in rows) for name in ("tp","fp","fn")}
    out=f1(counts["tp"],counts["fp"],counts["fn"])
    present=[row[key]["f1"] for row in rows]
    out["macro_f1"]=float(np.mean(present)) if present else 0.
    return out


def main(argv=None):
    parser=argparse.ArgumentParser(description="CubiCasa5K 户型房间轮廓几何评价。输入预测 JSON 与数据集目录同构。")
    parser.add_argument("--dataset-root",type=Path,default=DATA_ROOT)
    parser.add_argument("--split-json",type=Path,default=SPLIT_JSON)
    parser.add_argument("--predictions",required=True,type=Path,
                        help="预测 JSON 根目录，目录结构镜像 CubiCasa，例如 preds/high_quality_architectural/1191/F1_original.json")
    parser.add_argument("--output",required=True,type=Path,help="结果 JSON 文件")
    parser.add_argument("--room-iou",type=float,default=.5)
    parser.add_argument("--corner-tolerance",type=float,default=10.,help="在 256x256 评价平面上的距离阈值")
    parser.add_argument("--angle-tolerance",type=float,default=5.)
    parser.add_argument("--limit",type=int,help="只评测前 N 张，用于核对输出格式")
    args=parser.parse_args(argv)
    if not 0 < args.room_iou <= 1 or args.corner_tolerance <= 0 or args.angle_tolerance <= 0:
        parser.error("阈值必须为正数，room-iou 不得超过 1")
    split=json.loads(args.split_json.read_text(encoding="utf-8"))
    rows=[]; missing=[]; excluded_no_room_annotation=[]
    images=split["images"][:args.limit] if args.limit else split["images"]
    for image in images:
        relative=dataset_relative(image["file_name"])
        image_path=args.dataset_root/relative
        svg_path=image_path.parent/"model.svg"
        pred_path=args.predictions/relative.with_suffix(".json")
        if not image_path.is_file() or not svg_path.is_file():
            missing.append({"image":str(relative),"image_exists":image_path.is_file(),
                            "svg_exists":svg_path.is_file(),"prediction_exists":pred_path.is_file()})
            continue
        with Image.open(image_path) as im:
            width,height=im.size
        truth=svg_rooms(svg_path,width,height,image_path.name)
        if not truth:
            excluded_no_room_annotation.append(relative.as_posix())
            continue
        if not pred_path.is_file():
            missing.append({"image":str(relative),"image_exists":True,"svg_exists":True,"prediction_exists":False})
            continue
        pred=load_prediction(pred_path,width,height)
        metrics=evaluate_image(pred,truth,width,height,args.room_iou,args.corner_tolerance,args.angle_tolerance)
        rows.append({"image_id":image["id"],"image":relative.as_posix(),"metrics":metrics})
    if missing:
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(json.dumps({"error":"缺少输入或预测文件，未静默跳过","missing_count":len(missing),"missing":missing},ensure_ascii=False,indent=2),encoding="utf-8")
        raise SystemExit(f"缺少 {len(missing)} 张图像/标注/预测，详情已写入 {args.output}")
    summary={key:aggregate([r["metrics"] for r in rows],key) for key in ("rooms","corners","angles")}
    semantic_rows=[r["metrics"]["semantic_rooms"] for r in rows]
    summary["semantic_rooms"]=aggregate([{"semantic":r} for r in semantic_rows],"semantic") if semantic_rows and all(semantic_rows) else None
    report={"dataset":"CubiCasa5K","split":str(args.split_json),"requested_image_count":len(images),
            "image_count":len(rows),"coverage":len(rows)/len(images) if images else 0.,
            "excluded_no_room_annotation":excluded_no_room_annotation,
            "evaluation_canvas":[CANVAS,CANVAS],"thresholds":{"room_iou":args.room_iou,
            "corner_tolerance":args.corner_tolerance,"angle_tolerance_degrees":args.angle_tolerance},
            "summary":summary,"per_image":rows,
            "limitations":["当前脚本只计算房间几何、角点和标签；墙体、门窗、邻接拓扑和3D模型质量未纳入本轮。",
                           "CubiCasa5K 公共测试集与 Roomwise 中文彩色户型图存在分布差异。",
                           "当前结果是内部参考；与论文数值直接比较前需核对官方预处理和匹配实现。"]}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({"images":len(rows),"summary":summary,"output":str(args.output)},ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()

