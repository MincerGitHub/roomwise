from __future__ import annotations

import math
from typing import Literal
from urllib.parse import unquote, urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


CATEGORIES = (
    "armchair", "bookshelf", "cabinet", "chair", "children_cabinet", "coffee_table",
    "desk", "double_bed", "dressing_chair", "dressing_table", "kids_bed", "nightstand",
    "shelf", "single_bed", "sofa", "stool", "table", "tv_stand", "wardrobe", "rug", "storage_box", "floor_lamp",
    "laptop", "wall_tv", "air_conditioner", "refrigerator", "washing_machine", "water_heater", "range_hood",
    "kitchen_counter", "kitchen_sink", "stove", "wall_cabinet", "bathroom_sink", "toilet", "shower",
)


def validate_asset_url(value):
    if value and not (value.startswith("/uploads/") or value.startswith("https://") or value.startswith("http://")):
        raise ValueError("资产地址只允许 uploads 路径或 http(s) URL")
    if value:
        decoded_path = unquote(urlsplit(value).path)
        if "\\" in decoded_path or any(segment == ".." for segment in decoded_path.split("/")):
            raise ValueError("资产地址不能包含目录跳转")
    return value


class DataModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Door(DataModel):
    wall: Literal["south", "north", "west", "east"] = "south"
    offset: float = Field(default=0.4, ge=0, le=100)
    width: float = Field(default=0.9, gt=0.1, le=10)
    clearance: float = Field(default=0.9, ge=0.2, le=5)


class Window(DataModel):
    id: str = Field(min_length=1, max_length=100)
    wall: Literal["south", "north", "west", "east"] = "north"
    offset: float = Field(default=1, ge=0, le=100)
    width: float = Field(default=1.2, gt=0.1, le=20)
    sillHeight: float = Field(default=0.9, ge=0, le=10)
    height: float | None = Field(default=None, gt=0.1, le=20, exclude_if=lambda value: value is None)


class WallSegment(DataModel):
    id: str
    x1: float
    z1: float
    x2: float
    z2: float
    thickness: float = Field(default=0.12, gt=0.03, le=1)
    height: float = Field(default=2.7, gt=0.5, le=20)
    roomIds: list[str] = Field(default_factory=list, max_length=20)


class FloorOpening(DataModel):
    id: str
    kind: Literal["door", "window"]
    wallId: str
    offset: float = Field(ge=0)
    width: float = Field(gt=0)
    sillHeight: float = Field(ge=0)
    height: float = Field(gt=0)


class FloorSpace(DataModel):
    id: str
    name: str
    type: str | None = Field(default=None, max_length=40, exclude_if=lambda value: value is None)
    polygon: list[list[float]]


class FloorplanMeasurements(DataModel):
    width: float | None = None
    depth: float | None = None
    height: float | None = None
    wallThickness: float | None = None
    dimensionEvidence: list[dict] = Field(default_factory=list, max_length=100)


class RoomBoundary(DataModel):
    roomId: str
    wallIds: list[str] = Field(default_factory=list, max_length=200)
    closed: bool = True


class FloorplanAdjacency(DataModel):
    roomA: str
    roomB: str
    wallIds: list[str] = Field(default_factory=list, max_length=50)
    gap: float = Field(default=0, ge=0)
    sharedLength: float = Field(default=0, ge=0)


class FloorplanTopology(DataModel):
    version: int = Field(default=1, ge=1)
    roomBoundaries: list[RoomBoundary] = Field(default_factory=list, max_length=100)
    adjacency: list[FloorplanAdjacency] = Field(default_factory=list, max_length=500)
    primaryRoomId: str | None = None
    selectionScores: list[dict] = Field(default_factory=list, max_length=100)


class ReferenceImageBounds(DataModel):
    x: float
    y: float
    width: float
    height: float


class Room(DataModel):
    floorTexture: Literal["oak", "parquet", "limestone", "marble", "terrazzo"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    wallTexture: Literal["plaster", "slats", "limestone", "marble", "subway"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    floorColor: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$", exclude_if=lambda value: value is None)
    wallColor: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$", exclude_if=lambda value: value is None)
    width: float = Field(default=5.2, gt=0.5, le=100)
    depth: float = Field(default=4.2, gt=0.5, le=100)
    height: float = Field(default=2.7, gt=0.5, le=20)
    source: str | None = Field(default=None, max_length=100)
    polygon: list[list[float]] | None = None
    referenceImageUrl: str | None = Field(default=None, max_length=500)
    referenceImageBounds: ReferenceImageBounds | None = None
    topology: FloorplanTopology | None = None
    door: Door | None = Field(default_factory=Door)
    windows: list[Window] = Field(default_factory=list, max_length=20)
    wallSegments: list[WallSegment] = Field(default_factory=list, max_length=500)
    openings: list[FloorOpening] = Field(default_factory=list, max_length=200)
    spaces: list[FloorSpace] = Field(default_factory=list, max_length=100)
    measurements: FloorplanMeasurements | None = None

    @field_validator("referenceImageUrl")
    @classmethod
    def reference_image_url(cls, value):
        return validate_asset_url(value)

    @model_validator(mode="after")
    def openings_fit(self):
        for opening in ([self.door] if self.door else []) + self.windows:
            wall_length = self.width if opening.wall in ("south", "north") else self.depth
            if opening.offset + opening.width > wall_length + 1e-6:
                raise ValueError("门窗位置超出对应墙体长度")
        if len({w.id for w in self.windows}) != len(self.windows):
            raise ValueError("窗户 id 必须唯一")
        for window in self.windows:
            if window.height is not None and window.sillHeight + window.height > self.height + 1e-6:
                raise ValueError("窗台高度与窗高之和不能超过房间层高")
        if self.polygon is not None:
            from shapely.geometry import Polygon

            if len(self.polygon) < 3 or len(self.polygon) > 200:
                raise ValueError("房间轮廓需要 3～200 个点")
            for p in self.polygon:
                if len(p) != 2 or not all(math.isfinite(v) for v in p):
                    raise ValueError("房间轮廓点必须为有限的 [x,z]")
                if p[0] < -1e-6 or p[1] < -1e-6 or p[0] > self.width + 1e-6 or p[1] > self.depth + 1e-6:
                    raise ValueError("房间轮廓必须位于 [0,width] × [0,depth] 内")
            poly = Polygon(self.polygon)
            if not poly.is_valid or poly.area <= 0.25:
                raise ValueError("房间轮廓必须为有效的不自交多边形")
        return self


class FloorplanUpdate(DataModel):
    room: Room
    original: Room


class FloorplanVertexSelection(DataModel):
    target: Literal["space", "room"]
    spaceId: str | None = None
    index: int = Field(ge=0)


class FloorplanAssistantRequest(DataModel):
    room: Room
    text: str = Field(min_length=1, max_length=1000)
    selectedId: str | None = None
    selectedRoomId: str | None = None
    selectedVertex: FloorplanVertexSelection | None = None


class FurnitureParameters(DataModel):
    primaryColor: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    secondaryColor: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    material: Literal["wood", "fabric", "leather", "metal", "plastic", "glass", "mixed", "unknown"] = "unknown"
    hasBack: bool | None = None
    hasArms: bool | None = None
    hasLegs: bool | None = None
    drawerCount: int | None = Field(default=None, ge=0, le=12, strict=True)
    doorCount: int | None = Field(default=None, ge=0, le=8, strict=True)
    shelfCount: int | None = Field(default=None, ge=1, le=12, strict=True)
    seatCount: int | None = Field(default=None, ge=1, le=8, strict=True)
    seatHeightRatio: float | None = Field(default=None, ge=0.15, le=0.8)


class DimensionSources(DataModel):
    width: Literal["annotation", "estimated", "user", "template", "unknown"] = "unknown"
    depth: Literal["annotation", "estimated", "user", "template", "unknown"] = "unknown"
    height: Literal["annotation", "estimated", "user", "template", "unknown"] = "unknown"


class FunctionalProfile(DataModel):
    """Declared use dimensions in metres; omitted measurements stay unknown."""
    surfaceHeight: float | None = Field(default=None, gt=0, le=10)
    seatHeight: float | None = Field(default=None, gt=0, le=10)
    frontUseDepth: float | None = Field(default=None, gt=0, le=5)
    rearUseDepth: float | None = Field(default=None, gt=0, le=5)
    bedsideAccess: float | None = Field(default=None, gt=0, le=5)
    seatCapacity: int | None = Field(default=None, ge=1, le=8, strict=True)
    note: str = Field(default="", max_length=500)


class FurnitureSnapshot(DataModel):
    version: int = Field(ge=1)
    label: str = Field(min_length=1, max_length=100)
    category: str = Field(min_length=1, max_length=50)
    width: float = Field(gt=0.03, le=20)
    depth: float = Field(gt=0.03, le=20)
    height: float = Field(gt=0.01, le=10)
    dimensionsConfirmed: Literal[True]
    parameters: FurnitureParameters = Field(default_factory=FurnitureParameters)
    dimensionSources: DimensionSources = Field(default_factory=DimensionSources)
    photoUrls: list[str] = Field(max_length=3)
    frontDirection: Literal["positive_z", "negative_z"]
    subtype: str | None = Field(default=None, max_length=100)
    styleTags: list[str] = Field(default_factory=list, max_length=10)
    functionalProfile: FunctionalProfile | None = Field(default=None, exclude_if=lambda value: value is None)

    @field_validator("photoUrls")
    @classmethod
    def photo_urls(cls, values):
        return [validate_asset_url(value) for value in values]

    @field_validator("category")
    @classmethod
    def known_snapshot_category(cls, value):
        if value not in CATEGORIES:
            raise ValueError("未知家具类别")
        return value


class Item(DataModel):
    id: str = Field(min_length=1, max_length=100)
    label: str = Field(min_length=1, max_length=100)
    category: str
    width: float = Field(gt=0.03, le=20)
    depth: float = Field(gt=0.03, le=20)
    height: float = Field(gt=0.01, le=10)
    x: float = Field(default=0, ge=-100, le=200)
    z: float = Field(default=0, ge=-100, le=200)
    y: float = Field(default=0, ge=0, le=20, exclude_if=lambda value: value == 0)
    supportId: str | None = Field(default=None, min_length=1, max_length=100, exclude_if=lambda value: value is None)
    rotation: float = Field(default=0, ge=-36000, le=36000)
    locked: bool = False
    roomLocked: bool = Field(default=False, exclude_if=lambda value: not value)
    keep: bool = False
    source: Literal["brought", "existing", "new"] = "brought"
    assetUrl: str | None = Field(default=None, max_length=500)
    photoUrl: str | None = Field(default=None, max_length=500)
    furnitureAssetId: str | None = Field(default=None, min_length=1, max_length=100, exclude_if=lambda value: value is None)
    furnitureSnapshot: FurnitureSnapshot | None = Field(default=None, exclude_if=lambda value: value is None)
    functionalProfile: FunctionalProfile | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def confirmed_furniture(self):
        if self.furnitureAssetId and self.furnitureSnapshot is None:
            raise ValueError("自有家具实例必须包含已确认的资产快照")
        return self

    @field_validator("category")
    @classmethod
    def known_category(cls, value):
        if value not in CATEGORIES:
            raise ValueError("未知家具类别")
        return value

    @field_validator("assetUrl", "photoUrl")
    @classmethod
    def local_or_web_asset(cls, value):
        return validate_asset_url(value)


class Preference(DataModel):
    kind: Literal["near_window", "face_window", "face_item", "near_wall", "bedside", "vanity_seating", "relative_position", "min_move"]
    itemId: str = Field(min_length=1, max_length=100)
    targetId: str | None = Field(default=None, max_length=100)
    # Old saved scenes contain soft near-window preferences. Explicit commands
    # can require the constraint without silently changing those old scenes.
    required: bool = False
    # These are room coordinates, independent of the user's current camera.
    # None means any actual boundary segment, preferably the nearest one.
    wall: Literal["north", "south", "west", "east"] | None = None
    side: Literal["left", "right", "either"] | None = None
    direction: Literal["front", "back", "left", "right"] | None = None

    @model_validator(mode="after")
    def target_matches_kind(self):
        if self.kind in ("min_move", "near_wall") and self.targetId:
            raise ValueError("少移动和靠墙偏好不能指定窗户目标")
        if self.kind != "near_wall" and self.wall is not None:
            raise ValueError("只有靠墙要求可以指定墙体方向")
        if self.kind != "bedside" and self.side is not None:
            raise ValueError("只有床头柜关系可以指定床的左右侧")
        if self.kind in ("bedside", "vanity_seating", "face_item") and not self.targetId:
            raise ValueError("家具关系必须指定目标家具 ID")
        if self.kind == "relative_position":
            if not self.targetId or self.targetId == self.itemId or self.direction is None:
                raise ValueError("相对位置需要另一件家具和前后左右方向")
        elif self.direction is not None:
            raise ValueError("direction 只能用于相对家具位置")
        return self


class RoomGoal(DataModel):
    kind: Literal["open_center", "clear_door", "center_item"]
    itemId: str | None = Field(default=None, min_length=1, max_length=100, exclude_if=lambda value: value is None)
    clearance: float = Field(default=1.0, ge=.3, le=10)

    @model_validator(mode="after")
    def target_matches_goal(self):
        if (self.kind == "center_item") != bool(self.itemId):
            raise ValueError("只有家具居中目标需要指定家具")
        return self


class HouseRoom(DataModel):
    id: str
    name: str
    originX: float
    originZ: float
    room: Room
    items: list[Item] = Field(default_factory=list, max_length=60)
    preferences: list[Preference] = Field(default_factory=list, max_length=100)
    roomGoals: list[RoomGoal] = Field(default_factory=list, max_length=10, exclude_if=lambda value: not value)


class House(DataModel):
    structure: Room
    rooms: list[HouseRoom] = Field(default_factory=list, max_length=100)
    entryOpeningId: str | None = Field(default=None, max_length=100, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def unique_room_ids(self):
        if len({room.id for room in self.rooms}) != len(self.rooms):
            raise ValueError("房间 ID 必须唯一")
        return self


class Scene(DataModel):
    id: str = Field(default="scene", min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(default="我的房间", min_length=1, max_length=120)
    version: int = Field(default=0, ge=0)
    room: Room
    items: list[Item] = Field(default_factory=list, max_length=60)
    preferences: list[Preference] = Field(default_factory=list, max_length=100)
    roomGoals: list[RoomGoal] = Field(default_factory=list, max_length=10, exclude_if=lambda value: not value)
    house: House | None = None
    activeRoomId: str | None = None

    @model_validator(mode="after")
    def unique_items_and_valid_preferences(self):
        ids = {i.id for i in self.items}
        if len(ids) != len(self.items):
            raise ValueError("家具 id 必须唯一")
        if len({goal.kind for goal in self.roomGoals}) != len(self.roomGoals):
            raise ValueError("同一种房间目标只能设置一次")
        for goal in self.roomGoals:
            if goal.kind == "center_item":
                item = next((item for item in self.items if item.id == goal.itemId), None)
                if item is None or item.category in {"rug", "wall_tv", "air_conditioner", "water_heater", "range_hood", "wall_cabinet", "laptop"} or item.supportId:
                    raise ValueError("居中目标需要现有的落地实体家具")
            if goal.kind == "clear_door" and self.room.door is None:
                raise ValueError("门前通道要求需要先设置房门")
        relative_subjects = set()
        relative_targets = set()
        facing_subjects = set()
        facing_targets = set()
        for preference in self.preferences:
            if preference.itemId not in ids:
                raise ValueError("偏好引用了不存在的家具")
            if preference.kind == "bedside":
                stand = next(item for item in self.items if item.id == preference.itemId)
                bed = next((item for item in self.items if item.id == preference.targetId), None)
                if stand.category not in {"nightstand", "floor_lamp"} or not bed or bed.category not in {"double_bed", "single_bed", "kids_bed"}:
                    raise ValueError("床头关系必须从床头柜或落地灯指向存在的床")
            elif preference.kind == "vanity_seating":
                chair = next(item for item in self.items if item.id == preference.itemId)
                table = next((item for item in self.items if item.id == preference.targetId), None)
                if chair.category not in {"dressing_chair", "chair", "stool"} or not table or table.category != "dressing_table":
                    raise ValueError("梳妆椅关系必须从椅子指向存在的梳妆台")
            elif preference.kind == "relative_position":
                subject = next(item for item in self.items if item.id == preference.itemId)
                target = next((item for item in self.items if item.id == preference.targetId), None)
                if subject.category == "rug" or not target or target.category == "rug":
                    raise ValueError("相对位置只支持实体家具，不包括地毯")
                if preference.targetId == preference.itemId:
                    raise ValueError("相对位置的参照家具不能是自身")
                if preference.itemId in relative_subjects:
                    raise ValueError("同一件家具一次只能设置一个前后左右目标")
                relative_subjects.add(preference.itemId)
                relative_targets.add(preference.targetId)
            elif preference.kind == "face_item":
                subject = next(item for item in self.items if item.id == preference.itemId)
                target = next((item for item in self.items if item.id == preference.targetId), None)
                if subject.category == "rug" or not target or target.category == "rug":
                    raise ValueError("朝向关系只支持实体家具，不包括地毯")
                if preference.targetId == preference.itemId:
                    raise ValueError("朝向目标不能是家具自身")
                if preference.itemId in facing_subjects:
                    raise ValueError("同一件家具一次只能指定一个朝向目标")
                facing_subjects.add(preference.itemId)
                facing_targets.add(preference.targetId)
            elif preference.targetId and preference.targetId not in {w.id for w in self.room.windows}:
                raise ValueError("偏好引用了不存在的窗户")
        if (relative_subjects | facing_subjects) & (relative_targets | facing_targets):
            raise ValueError("相对位置的参照家具需要保持原位，不能同时作为待移动目标")
        if self.house:
            if self.activeRoomId is None and self.house.rooms:
                # Older floorplan scenes did not persist an active room.
                # Recover it only when the primary room or a sole room makes
                # the choice unambiguous; invalid explicit IDs still fail.
                primary = self.house.structure.topology.primaryRoomId if self.house.structure.topology else None
                if primary in {room.id for room in self.house.rooms}:
                    self.activeRoomId = primary
                elif len(self.house.rooms) == 1:
                    self.activeRoomId = self.house.rooms[0].id
            active = next((room for room in self.house.rooms if room.id == self.activeRoomId), None)
            if active is None:
                raise ValueError("全屋场景必须指定存在的当前房间")
            # Top-level fields are the editor's current room. Persist that one
            # copy before any generation, validation or save, including text edits.
            active.room, active.items, active.preferences = self.room, self.items, self.preferences
            active.roomGoals = self.roomGoals
            all_ids = set()
            for room in self.house.rooms:
                Scene.model_validate({"id": "house-room", "room": room.room.model_dump(),
                                      "items": [item.model_dump() for item in room.items],
                                      "preferences": [pref.model_dump() for pref in room.preferences],
                                      "roomGoals": [goal.model_dump() for goal in room.roomGoals]})
                for item in room.items:
                    if item.id in all_ids:
                        raise ValueError("全屋家具 ID 必须唯一，不能在不同房间重复同一件家具")
                    all_ids.add(item.id)
        return self


class SceneRequest(DataModel):
    scene: Scene


class GenerateRequest(SceneRequest):
    scope: Literal["room", "house"] = "room"
    mode: Literal["rules", "model", "hybrid", "instructscene", "constraints"] = "hybrid"
    count: int = Field(default=3, ge=1, le=5)
    seed: int = Field(default=42, ge=0, le=2**31 - 1)


class ValidateRequest(SceneRequest):
    scope: Literal["room", "house"] = "room"
    baseline: Scene | None = None


class FurnitureRoomRequest(SceneRequest):
    itemId: str = Field(min_length=1, max_length=100)
    targetRoomId: str = Field(min_length=1, max_length=100)


class CommandRequest(SceneRequest):
    text: str = Field(min_length=1, max_length=600)
    selectedId: str | None = Field(default=None, max_length=100)


class SuggestRequest(SceneRequest):
    need: Literal["work", "storage", "reading"] = "work"
