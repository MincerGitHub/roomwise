> 当前实现补充：FloorPlanNet-lite 负责墙体与基础房间分割；Raster2Graph-512 提供可选房间轮廓；YOLO11s-seg（RAQEEB-CCTV）检测原图中的门窗并输出轮廓候选。YOLO 坐标投影至墙线后生成门窗开口；Raster2Graph 候选逐个按 IoU（Intersection over Union，交并比）与基础房间匹配，房间数量不再设至少 4 个的门槛。房间候选还需与墙体围出的建筑内部区域有足够重叠，户型外孤立区域会被剔除。YOLO 权重放在 `artifacts/models/raqeeb-cctv-v1.0.0.pt`，许可为 CC BY-NC 4.0，依赖 Ultralytics；商用前须核查模型、数据集和运行库许可。门窗与墙体的匹配目前采用轴向 bbox 投影，生成结果仍应在校对画布确认。
当前功能的真实链路是：

```text
前端图片文件
  → /floorplan/analyze
  → 图片落盘
  → OCR 与尺寸标注提取
  → FloorPlanNet 语义分割
  → mask 向量化
  → 可选 Raster2Graph 房间轮廓修正
  → 像素坐标转米制坐标
  → 正交化、建立房间与共享墙体的拓扑
  → 生成全局结构 Room
  → 拆成多个局部 HouseRoom
  → 返回 Scene.house
  → Three.js 运行时生成墙体、地面和门窗
```

## 1. 前端上传组件

文件入口在 [`App.tsx:397`](D:/code/pythonProjects/roomwise/app/frontend/src/App.tsx)。

输入：

```text
<input type="file" accept="image/*">
```

用户选择一个浏览器 `File` 对象，包含：

```text
name
type
size
binary content
```

上传函数在 [`App.tsx:231`](D:/code/pythonProjects/roomwise/app/frontend/src/App.tsx)。

它构造：

```text
FormData {
  file: File
}
```

请求：

```http
POST /api/floorplan/analyze
Content-Type: multipart/form-data
```

前端还记录当前 `revision`。如果用户在识别期间修改了场景，返回结果会被丢弃：

```text
上传开始时 revision = N
返回时 revision != N
→ 不应用识别结果
```

## 2. 后端上传与文件落盘

接口在 [`main.py:206`](D:/code/pythonProjects/roomwise/app/backend/roomwise/main.py)。

后端接受的扩展名：

```text
.jpg
.jpeg
.png
.webp
```

前端的 `image/*` 范围更宽，因此前端可能允许选择 GIF 等图片，但后端会返回 `415`。

文件先保存到：

```text
runtime/uploads/floorplans/<uuid>.<suffix>
```

保存逻辑在 [`main.py:142`](D:/code/pythonProjects/roomwise/app/backend/roomwise/main.py)。

约束：

```text
最大 20 MB
文件不能为空
按随机 UUID 重命名
```

如果后续解析失败，后端删除这张图片。

这一步的输出是：

```text
Path:
runtime/uploads/floorplans/<uuid>.png
```

但此时还没有生成户型结构。

## 3. 图片读取与预处理

主函数在 [`floorplan.py:106`](D:/code/pythonProjects/roomwise/app/backend/roomwise/floorplan.py)。

图片被读取为：

```python
numpy.ndarray
dtype = uint8
shape = [height, width, 3]
color = RGB
```

同时执行 EXIF 方向修正：

```text
Image.open()
→ ImageOps.exif_transpose()
→ convert("RGB")
→ NumPy array
```

### 3.1 识别绘图区域

组件：`drawing_bounds()`  
文件：[`floorplan_preprocess.py:8`](D:/code/pythonProjects/roomwise/app/backend/roomwise/floorplan_preprocess.py)

输入：

```text
RGB 图像 [H, W, 3]
```

处理：

```text
RGB → 灰度图
灰度值 < 70 → 深色像素
4×4 形态学开运算
connected components
筛选大面积、长边明显的深色区域
```

输出：

```python
(x0, y0, x1, y1)
```

含义：

```text
户型主体在原图中的裁剪框
```

如果找不到合适区域，直接使用整张图片：

```text
(0, 0, image_width, image_height)
```

后续模型输入是：

```python
crop = image[y0:y1, x0:x1]
```

注意：原图中的尺寸标注、文字和外围留白不会直接送入 FloorPlanNet，而是通过裁剪框和 OCR 单独处理。

## 4. OCR 与尺寸标注提取

组件：`RapidOCR`  
调用位置：[`floorplan.py:114`](D:/code/pythonProjects/roomwise/app/backend/roomwise/floorplan.py)

OCR 原始输出大致是：

```python
[
    (
        box_points,
        text,
        confidence
    ),
    ...
]
```

例如：

```python
[
    (
        [[x1, y1], [x2, y2], [x3, y3], [x4, y4]],
        "8440",
        0.96
    )
]
```

### 4.1 尺寸证据

组件：`dimension_evidence()`  
文件：[`floorplan_dimensions.py:10`](D:/code/pythonProjects/roomwise/app/backend/roomwise/floorplan_dimensions.py)

输入：

```text
原始 RGB 图像
OCR 结果
```

处理：

```text
Canny 边缘检测
HoughLinesP 检测水平线、垂直线
OCR 文本筛选：
  - 只能是 3～5 位数字
  - confidence >= 0.65
  - 按毫米解析
  - 例如 "8440" → 8.440 米
将数字文字与附近尺寸线匹配
```

单条尺寸证据输出：

```json
{
  "axis": "x",
  "value": 8.44,
  "text": "8440",
  "confidence": 0.96,
  "textCenter": [512, 62],
  "line": [120, 950, 76],
  "pixelLength": 830,
  "metersPerPixel": 0.01017
}
```

所有证据组成：

```json
[
  {
    "axis": "x",
    "value": 8.44,
    "text": "8440",
    "confidence": 0.96,
    "textCenter": [512, 62],
    "line": [120, 950, 76],
    "pixelLength": 830,
    "metersPerPixel": 0.01017
  }
]
```

### 4.2 尺度估计

组件：`estimate_calibration()`  
文件：[`floorplan_dimensions.py:54`](D:/code/pythonProjects/roomwise/app/backend/roomwise/floorplan_dimensions.py)

它按 `x`、`y` 两个方向分别聚类比例：

```text
同一方向至少有 2 条尺寸证据
比例差异在 6% 内
取最大证据组
取 metersPerPixel 中位数
```

输出：

```json
{
  "x": {
    "metersPerPixel": 0.01017,
    "evidence": [],
    "maxRelativeError": 0.012
  },
  "y": {
    "metersPerPixel": 0.01004,
    "evidence": [],
    "maxRelativeError": 0.018
  }
}
```

如果某个方向没有足够证据：

```text
x 缺失或 y 缺失
→ 使用另一个方向的比例
→ 如果两个方向都缺失，使用 0.01 米/像素
```

## 5. FloorPlanNet 推理

模型加载位置：

[`floorplan.py:21`](D:/code/pythonProjects/roomwise/app/backend/roomwise/floorplan.py)

当前使用：

```text
artifacts/models/floorplannet_lite.onnx
```

模型类别数：

```text
5 类
```

类别定义在 [`classes.py:19`](D:/code/pythonProjects/roomwise/app/backend/roomwise/plan_net/classes.py)：

```text
0 background
1 wall
2 room
3 door
4 window
```

### 5.1 模型输入

模型调用：

```python
load_plan_model().predict(crop)
```

模型输入经过：

```text
裁剪图像
→ 长边缩放到最多 1536 像素
→ 按 512×512 切块
→ 25% 重叠
→ 白色 padding
→ RGB 转 CHW
→ float32
→ ImageNet normalization
```

最终张量形态：

```text
[N, 3, tile_height, tile_width]
```

通常是：

```text
[N, 3, 512, 512]
```

归一化公式在 [`transforms.py:91`](D:/code/pythonProjects/roomwise/app/backend/roomwise/plan_net/transforms.py)：

```python
x = image / 255
x = (x - ImageNetMean) / ImageNetStd
```

### 5.2 模型原始输出

ONNX 模型原始输出是：

```text
float32 logits
shape ≈ [N, 5, H, W]
```

推理器先进行：

```text
logits
→ softmax
→ 多切片 Gaussian blending
→ 可选 TTA
→ 每个像素取 argmax
```

`predict_proba()` 输出工作分辨率的概率图 `[5, H, W] float32` 及工作图相对于输入的缩放比例。

`predict()` 在默认配置下将类别图恢复到输入裁剪图分辨率，最终输出：

```text
[H, W] uint8
```

每个像素是类别编号：

```text
0 / 1 / 2 / 3 / 4
```

位置在 [`predictor.py:71`](D:/code/pythonProjects/roomwise/app/backend/roomwise/plan_net/inference/predictor.py) 和 [`predictor.py:98`](D:/code/pythonProjects/roomwise/app/backend/roomwise/plan_net/inference/predictor.py)。

这个 mask 不会写入数据库，也不会直接返回前端。

## 6. mask 向量化

组件：`vectorize()`  
文件：[`vectorizer.py:390`](D:/code/pythonProjects/roomwise/app/backend/roomwise/plan_net/vectorize/vectorizer.py)

输入：

```text
[H, W] uint8 label mask
```

### 6.1 mask 清理

```text
移除小于 12 像素的连通组件
使用最近的有效标签填充
```

### 6.2 墙体提取

输入：

```text
wall + door + window
```

处理：

```text
结构 mask
→ 形态学闭运算
→ skeletonize
→ 骨架路径
→ 删除短枝
→ Douglas-Peucker
→ 水平/垂直方向吸附
→ 共线墙体合并
→ T/L 连接修正
→ 估计墙厚
```

墙体输出对象：

```python
Wall(
    id,
    p1=(x1, y1),
    p2=(x2, y2),
    thickness,
    exterior
)
```

序列化后大致是：

```json
{
  "id": 3,
  "p1": [120.0, 240.0],
  "p2": [680.0, 240.0],
  "thickness": 14.0,
  "exterior": false
}
```

### 6.3 房间提取

房间不是从墙线 `polygonize()` 直接得到的，而是先从 `room` 类 mask 提取：

```text
room mask
→ 按 4 连通区域拆分
→ 薄通道区域分裂
→ 过滤面积小于 800 px² 的区域
→ 找轮廓
→ Douglas-Peucker
→ Manhattan 正交化
→ 提取 holes
```

房间输出对象：

```python
Room(
    id,
    label,
    polygon,
    holes,
    area_px,
    area_m2,
    centroid
)
```

字段定义在 [`geometry.py:12`](D:/code/pythonProjects/roomwise/app/backend/roomwise/plan_net/vectorize/geometry.py)。

示例：

```json
{
  "id": 2,
  "label": "room",
  "polygon": [[100, 120], [420, 120], [420, 380], [100, 380]],
  "holes": [],
  "area_px": 83200,
  "area_m2": null,
  "centroid": [260, 250]
}
```

### 6.4 门窗提取

输入：

```text
door mask
window mask
wall list
```

处理：

```text
连通组件
→ 最小外接旋转矩形
→ 角度吸附到 0° / 90°
→ 与最近墙体绑定
```

输出对象：

```python
Opening(
    id,
    kind,       # door | window
    polygon,
    center,
    width,
    depth,
    angle,
    wall_id
)
```

例如：

```json
{
  "id": 0,
  "kind": "door",
  "polygon": [[...]],
  "center": [510, 350],
  "width": 82,
  "depth": 15,
  "angle": 90,
  "wall_id": 7
}
```

### 6.5 FloorPlanGeometry 中间对象

`vectorize()` 最终得到：

```json
{
  "width": 1536,
  "height": 1180,
  "rooms": [],
  "walls": [],
  "openings": [],
  "wall_polygons": [],
  "px_per_meter": null,
  "meta": {
    "wall_thickness_px": 14.2,
    "taxonomy": "coarse"
  }
}
```

这个对象只在后端内存中存在，不直接返回前端。

## 7. Raster2Graph 可选房间轮廓修正

组件：`predict_rooms()`  
文件：[`raster2graph.py:170`](D:/code/pythonProjects/roomwise/app/backend/roomwise/raster2graph.py)

它只修正房间轮廓和房间类别，不替代 FloorPlanNet 的墙体、门窗结果。

输入：

```text
裁剪后的户型图 crop
```

预处理：

```text
保持比例缩放到 512×512
白色画布 padding
RGB → float32 tensor
```

模型输出内部包含：

```text
gen_out
pred_room_logits
```

解码后输出：

```json
[
  {
    "polygon": [[x1, y1], [x2, y2], "..."],
    "label": "bedroom"
  },
  {
    "polygon": [[x1, y1], [x2, y2], "..."],
    "label": "living_room"
  }
]
```

Raster2Graph 输出不设置最少房间数量。候选逐个检查有效几何与基础房间 IoU；无匹配候选会丢弃，有效匹配候选保留。若没有有效候选，则回退 FloorPlanNet 房间轮廓。房间融合以 FloorPlanNet 的房间轮廓为基础；Raster2Graph 和 YOLO11s-seg 的 `space_region` 仅补充未被已有房间覆盖的候选，过滤与已有房间高度重叠的碎片。最终房间还要与墙体围出的建筑内部区域核对，过滤明显位于外墙之外的假区域。门窗由 YOLO 对未裁切原图检测，之后投影到近似平行墙段；若权重未安装则回退 FloorPlanNet 门窗像素。

最终 `source` 字段：

```text
raster2graph-512+floorplannet
```

或：

```text
floorplannet-lite
```

## 8. 像素坐标转米制坐标

转换位置在 [`floorplan.py:136`](D:/code/pythonProjects/roomwise/app/backend/roomwise/floorplan.py)。

坐标过程：

```text
模型 crop 像素坐标
  → 加回 drawing_bounds 的 pixel_origin
  → 乘 metersPerPixel
  → 计算 low / high
  → 根据尺寸标注修正 correction
  → 得到全局米制坐标
```

最终坐标约定：

```text
x：水平向右
z：图像 y 方向对应的房间进深
y：三维模型中的垂直高度
```

其中：

```text
Floorplan 图像坐标：
(x, y)

Room / SVG 坐标：
(x, z)

Three.js 坐标：
(x, y, z)
```

墙体转换后变成：

```json
{
  "id": "wall-3",
  "x1": 4.39,
  "z1": 2.04,
  "x2": 8.44,
  "z2": 2.04,
  "thickness": 0.19,
  "height": 2.7
}
```

墙体高度当前统一默认：

```text
2.7m
```

门窗高度当前也是默认值：

```text
门：
  sillHeight = 0
  height = 2.1

窗：
  sillHeight = 0.9
  height = 1.2
```

这些值不是从图片真实测量得到的。

## 9. 最终全局 Room 结构

`floorplan()` 返回的 `room_data` 在 [`floorplan.py:231`](D:/code/pythonProjects/roomwise/app/backend/roomwise/floorplan.py)。

结构形态：

```json
{
  "width": 8.44,
  "depth": 7.79,
  "height": 2.7,
  "polygon": null,
  "door": null,
  "windows": [],
  "wallSegments": [],
  "openings": [],
  "spaces": [],
  "topology": {"version": 1, "roomBoundaries": [], "adjacency": [], "primaryRoomId": null, "selectionScores": []},
  "measurements": {},
  "referenceImageBounds": {},
  "source": "raster2graph-512+floorplannet"
}
```

### 9.1 `wallSegments`

```json
[
  {
    "id": "wall-0",
    "x1": 5.55,
    "z1": 0.04,
    "x2": 8.44,
    "z2": 0.04,
    "thickness": 0.13,
    "height": 2.7,
    "roomIds": ["room-0"]
  }
]
```

### 9.2 `openings`

```json
[
  {
    "id": "opening-0",
    "kind": "door",
    "wallId": "wall-13",
    "offset": 3.78,
    "width": 0.86,
    "sillHeight": 0,
    "height": 2.1
  }
]
```

### 9.3 `spaces`

```json
[
  {
    "id": "room-0",
    "name": "阳台",
    "polygon": [[x1, z1], [x2, z2], "..."]
  }
]
```

`spaces` 是全屋级别的房间列表，用于：

```text
总览显示
房间选择
房间身份保留
校对时的房间匹配
```

### 9.4 `measurements`

```json
{
  "width": 8.44,
  "depth": 7.79,
  "height": null,
  "wallThickness": 0.15,
  "dimensionEvidence": []
}
```

### 9.5 `referenceImageBounds`

```json
{
  "x": -1.7388,
  "y": -1.4654,
  "width": 12.0936,
  "height": 11.1936
}
```

它表示原图在当前米制坐标系中的位置和尺寸，用于“显示原图”时和墙体对齐。

## 10. `make_house()`：全局结构拆成多个房间

组件：`make_house()`  
文件：[`floorplan.py:233`](D:/code/pythonProjects/roomwise/app/backend/roomwise/floorplan.py)

输入：

```text
room_data
```

处理每一个 `space`：

```text
全局房间 polygon
→ 求 bounding box
→ minimum = [minX, minZ]
→ polygon 减去 minimum
→ 得到局部房间坐标
```

局部坐标特点：

```text
局部 x 从 0 开始
局部 z 从 0 开始
家具和墙体在局部房间内使用
```

全局墙体会被裁剪到当前房间边界：

```text
wall
→ 按平行房间边界的投影区间截取
→ 保留有效区间
→ 转成当前房间局部坐标
```

墙体 ID 会变成：

```text
wall-13-room-2-0
```

局部门窗则重新绑定到裁剪后的局部墙体。

输出：

```json
{
  "structure": {
    "...": "全局 Room"
  },
  "rooms": [
    {
      "id": "room-0",
      "name": "阳台",
      "originX": 5.57,
      "originZ": 0.0,
      "room": {
        "width": 2.86,
        "depth": 2.04,
        "height": 2.7,
        "polygon": [[...]],
        "door": null,
        "windows": [],
        "wallSegments": [[...]],
        "openings": [[...]],
        "spaces": [],
        "referenceImageBounds": {}
      },
      "items": [],
      "preferences": [],
      "roomGoals": []
    }
  ]
}
```

这里有一个重要区别：

```text
house.structure：
  全局坐标、全屋墙体、全屋 openings、全屋 spaces

house.rooms[i].room：
  单个房间局部坐标、局部墙体、局部 openings
```

局部房间的 `spaces` 当前为空，因为它已经是单个房间。

## 11. 后端 `/floorplan/analyze` 响应

接口返回位置在 [`main.py:227`](D:/code/pythonProjects/roomwise/app/backend/roomwise/main.py)。

响应形态：

```json
{
  "referenceImageUrl": "/uploads/floorplans/abc123.png",
  "room": {
    "...": "主房间的局部 Room"
  },
  "house": {
    "structure": {
      "...": "全局 Room"
    },
    "rooms": [
      {
        "id": "room-0",
        "name": "阳台",
        "originX": 5.57,
        "originZ": 0.0,
        "room": {},
        "items": [],
        "preferences": [],
        "roomGoals": []
      }
    ]
  },
  "activeRoomId": "room-2",
  "source": "raster2graph-512+floorplannet",
  "processing": {}
}
```

`processing` 包含本次识别的处理信息。`activeRoomId` 的选择规则：

```text
按房间语义、面积、中心位置和邻接关系综合评分
若没有匹配到主房间，则按包围盒面积选择
```

所以响应里的：

```text
room
```

不是整个房屋，而是当前主房间。

完整户型在：

```text
house.structure
```

## 12. 前端 Scene 状态

前端收到响应后，在 [`App.tsx:231`](D:/code/pythonProjects/roomwise/app/frontend/src/App.tsx) 合并成：

```json
{
  "id": "当前场景 id",
  "name": "我的家",
  "version": 0,
  "room": {
    "...": "当前 activeRoom 的局部 Room"
  },
  "items": [],
  "preferences": [],
  "roomGoals": [],
  "house": {
    "structure": {
      "...": "全局 Room"
    },
    "rooms": [
      {
        "id": "room-0",
        "name": "阳台",
        "originX": 5.57,
        "originZ": 0,
        "room": {},
        "items": [],
        "preferences": [],
        "roomGoals": []
      }
    ]
  },
  "activeRoomId": "room-2"
}
```

前端会补充：

```text
room.referenceImageUrl
house.structure.referenceImageUrl
```

上传户型图后：

```text
items = []
preferences = []
roomGoals = []
overviewMode = true
打开 FloorplanEditor
```

也就是说，当前“上传户型图，生成基础建模”不会自动生成家具。

## 13. 2D 校对编辑器

组件：`FloorplanEditor`  
文件：[`FloorplanEditor.tsx:25`](D:/code/pythonProjects/roomwise/app/frontend/src/FloorplanEditor.tsx)

输入：

```text
scene.house.structure
```

也就是全屋全局 `Room`。

编辑器内部维护：

```text
draft: Room
history: Room[]
viewport
selected wall / opening / room
```

画布输出是 SVG，不是图片：

```text
网格背景
原图 image
spaces 多边形
space label
wallSegments 线段
openings 线段
可拖动墙体端点
```

渲染位置在 [`FloorplanEditor.tsx:84`](D:/code/pythonProjects/roomwise/app/frontend/src/FloorplanEditor.tsx)。

编辑器的操作会修改以下字段：

```text
墙体拖动：
  wallSegments[].x1
  wallSegments[].z1
  wallSegments[].x2
  wallSegments[].z2

墙体新增：
  wallSegments 新增一项

门窗新增：
  openings 新增一项

门窗拖动：
  openings[].offset

房间重命名：
  spaces[].name

宽度/进深缩放：
  width
  depth
  polygon
  wallSegments
  openings
  spaces
  referenceImageBounds
```

原图的显示使用：

```text
referenceImageBounds
```

如果存在 `referenceImageBounds`，原图会使用：

```text
x
y
width
height
preserveAspectRatio="none"
```

所以原图和重建墙体使用同一套全局坐标。

## 14. 编辑保存接口

保存按钮把当前编辑后的 `Room` 传给 `App.tsx` 的 `onSave`。

全屋模式请求：

```http
POST /api/floorplan/rooms
```

请求体：

```json
{
  "room": {
    "...": "编辑后的全局 Room"
  },
  "original": {
    "...": "进入编辑器之前的全局 Room"
  }
}
```

后端数据模型：

```python
class FloorplanUpdate:
    room: Room
    original: Room
```

定义在 [`schemas.py:136`](D:/code/pythonProjects/roomwise/app/backend/roomwise/schemas.py)。

### 14.1 仅整体缩放

后端在 [`main.py:237`](D:/code/pythonProjects/roomwise/app/backend/roomwise/main.py) 比较：

```text
墙体 ID 是否完全一致
墙体坐标是否只按 width / depth 比例变化
坐标误差是否小于 0.015m
```

满足时：

```text
直接 make_house(room)
```

### 14.2 非整体缩放

如果墙体位置发生了真实编辑：

```text
reconcile_spaces(room)
→ make_house(reconciled_room)
```

`reconcile_spaces()` 根据现有拓扑中的房间墙环生成房间面；标记为未闭合的空间保留原轮廓。之后重新计算墙体归属和房间邻接关系。

响应仍是：

```json
{
  "structure": {},
  "rooms": []
}
```

前端随后：

```text
保留原房间中的家具
按 originX / originZ 变化修正家具坐标
保留 preferences
保留 roomGoals
重新设置 active room
```

## 15. 三维基础建模

当前没有把墙体导出为独立的 GLB 或 mesh 文件。

三维模型是在前端运行时由 Three.js 根据 `Room` 生成的，主要逻辑在 [`SceneView.tsx:121`](D:/code/pythonProjects/roomwise/app/frontend/src/SceneView.tsx)。

输入：

```text
Room.width
Room.depth
Room.height
Room.polygon
Room.wallSegments
Room.openings
```

生成：

```text
Floor：
  polygon → ShapeGeometry
  没有 polygon → 矩形地面

Wall：
  每个 wallSegment → BoxGeometry
  thickness → 墙厚
  height → 墙高

Opening：
  按 offset / width / sillHeight / height
  把墙体拆成多个 BoxGeometry

Window：
  使用 Room.windows
  但户型图生成结果主要使用 openings
```

因此当前基础建模的本质是：

```text
参数化二维户型结构
  +
运行时挤出的墙体、地面、门窗
```

不是：

```text
户型图 → 独立建筑 mesh 文件
```

## 16. 一次历史识别结果

此前一次识别结果示例如下；不同输入或重新识别的结果可能不同：

```json
{
  "source": "raster2graph-512+floorplannet",
  "width": 8.44,
  "depth": 7.79,
  "height": 2.7,
  "wallSegments": 19,
  "openings": 9,
  "spaces": 7,
  "house.rooms": 7
}
```

其中：

```text
全局结构：
  19 段墙体
  9 个门窗洞口
  7 个空间

单个局部房间：
  使用自己的局部坐标
  只保留与该房间相交的墙体和 openings
  items / preferences / roomGoals 初始为空
```

## 17. 当前没有保存的中间结果

以下结果只存在后端内存中，接口结束后不会保留：

```text
OCR 原始结果
Hough 尺寸线
FloorPlanNet logits
FloorPlanNet 概率图
FloorPlanNet class mask
FloorPlanGeometry
Raster2Graph 原始输出
模型置信度图
墙体向量化前的 skeleton
```

当前真正持久化的内容是：

```text
原始上传图片：
  runtime/uploads/floorplans/

用户点击“保存方案”后：
  Scene.house
  Room
  wallSegments
  openings
  spaces
  measurements
  referenceImageUrl
```

因此，如果需要调试某次识别为什么产生错误房间，当前数据结构还缺少：

```text
原始 class mask
OCR 原始证据
模型置信度
FloorPlanGeometry 中间 JSON
Raster2Graph 与 FloorPlanNet 的房间匹配分数
```

这也是当前排查“原图、墙体、房间轮廓为什么不一致”时，需要重新运行模型或增加中间结果导出的原因。

## 18. 当前实现补充：正交化、墙体归属与预览贴合

以下说明结构生成、编辑和预览中的几何规则。

### 18.1 生成阶段的正交化

`vectorize()` 对墙体中心线执行轴向吸附：每条墙体根据主方向投影为水平或竖直线段，再进行共线合并和 T/L 连接修正。房间轮廓也经过 `orthogonalize()`，斜边和弧形近似为矩形或矩形拼接的正交轮廓。

因此当前结构约束是：

```text
墙体：只允许 x 或 z 方向变化
房间轮廓：只保留水平、竖直边
```

这一步发生在米制坐标生成之前，属于结构生成规则，不是只在前端显示时修正。

### 18.2 墙体与房间的归属

`build_room_topology()` 先用房间轮廓边界与墙体中心线的覆盖长度计算归属分数：

```text
墙体覆盖某房间边界达到阈值
→ roomIds 包含该房间

同一墙体覆盖多个房间边界
→ roomIds 同时包含多个房间
```

`topology.roomBoundaries` 保存每个房间相关的墙体 ID，`topology.adjacency` 保存房间之间的共享墙体、共享长度和轮廓间距。

`make_house()` 再将全局墙体按房间边界裁剪为局部墙段，并重新绑定局部门窗。一个全局墙体可能在不同局部房间中出现多个裁剪副本。

### 18.3 墙体端点编辑

`FloorplanEditor` 的选择模式下，选中墙体会显示端点手柄：

```text
水平墙端点 → 只能沿 x 方向拖动
竖直墙端点 → 只能沿 z 方向拖动
```

拖动端点时，编辑器会沿正交墙体连接关系传播坐标变化，保持相交墙段连接。拖动墙体主体则平移相连的同向墙段，并调整交叉墙端点。新增墙体同样会将第二个点投影到水平或竖直方向。

### 18.4 编辑保存与空间重建

编辑器保存全局 `Room` 到 `POST /api/floorplan/rooms`。后端先判断是否只是整体缩放：

```text
墙体 ID 不变
且坐标只按 width/depth 比例变化
→ 直接 make_house()
```

如果发生真实墙体编辑：

```text
reconcile_spaces()
→ 根据 topology.roomBoundaries 重新 polygonize 墙环
→ 保留未闭合开放空间的原 polygon
→ 重新 build_room_topology()
→ make_house()
```

已标记为闭合的房间若墙环不完整、无法生成面积大于 0.25 平方米的面，或在存在多个候选面时与原房间交集不超过 0.05 平方米，会返回对应的错误。是否闭合由拓扑中的 `closed` 字段决定。

### 18.5 Three.js 单房间预览的墙地贴合

Three.js 运行时渲染前，`SceneView.tsx` 调用 `alignRoomWalls()`：

1. 将靠近房间 polygon 边界的墙体中心线匹配到对应边；
2. 根据轮廓方向和墙厚，将中心线偏向房间外侧半个墙厚，使墙内侧贴合地面边界；
3. 对相交的水平、竖直墙段补齐端点，避免不同墙厚在转角处留下缝；
4. 墙体底部向地面下嵌入约 2 cm，减少墙地接缝；
5. 端点存在门洞时保留洞口，不补齐该端点。

这套处理同时用于俯视和三维视图。它只修正预览几何，不回写识别结果中的 `wallSegments`。

