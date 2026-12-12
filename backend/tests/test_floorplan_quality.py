"""Generated drawings exercise gaps, exterior rejection and room ownership."""
from copy import deepcopy

import pytest
from shapely.geometry import Polygon

from roomwise.floorplan import _room_hint, build_room_topology, make_house, reconcile_spaces
from roomwise.house_validation import check_house_circulation
from roomwise.schemas import Scene


def test_a_rooms_boundary_must_close_its_own_region_not_an_adjacent_bathroom():
    data = {"width": 6., "depth": 5., "height": 2.7, "windows": [], "door": None, "openings": [],
            "spaces": [{"id": "open-living", "name": "客厅", "polygon": [[0, 0], [6, 0], [6, 5], [2, 5], [2, 3], [0, 3]]},
                       {"id": "bath", "name": "卫生间", "polygon": [[0, 3], [2, 3], [2, 5], [0, 5]]}],
            "wallSegments": [{"id": "b"+str(i), "x1": a[0], "z1": a[1], "x2": b[0], "z2": b[1], "thickness": .12, "height": 2.7}
                             for i, (a, b) in enumerate([((0, 3), (2, 3)), ((2, 3), (2, 5)), ((2, 5), (0, 5)), ((0, 5), (0, 3))])]}
    compiled = build_room_topology(data)
    assert not next(b for b in compiled["topology"]["roomBoundaries"] if b["roomId"] == "open-living")["closed"]
    rebuilt = reconcile_spaces(compiled)
    assert Polygon(rebuilt["spaces"][0]["polygon"]).equals(Polygon(data["spaces"][0]["polygon"]))
    corrupt = deepcopy(compiled)
    corrupt["topology"]["roomBoundaries"][0].update(closed=True, wallIds=["b0", "b1", "b2", "b3"])
    with pytest.raises(ValueError, match="对应其他房间"):
        reconcile_spaces(corrupt)


def test_room_names_are_normalized_from_model_labels():
    for label, expected in [("living_room", "客餐厅"), ("kitchen", "厨房"),
                            ("bedroom", "卧室"), ("H", "H")]:
        assert _room_hint(label) == expected


def test_house_keeps_a_door_that_starts_at_a_thick_wall_junction():
    room = {"width": 6., "depth": 3., "height": 2.7, "door": None, "windows": [],
            "spaces": [{"id": "left", "name": "左房", "polygon": [[.1, .1], [2.9, .1], [2.9, 2.9], [.1, 2.9]]},
                       {"id": "right", "name": "右房", "polygon": [[3.1, .1], [5.9, .1], [5.9, 2.9], [3.1, 2.9]]}],
            "wallSegments": [{"id": "wall-"+str(i), "x1": a[0], "z1": a[1], "x2": b[0], "z2": b[1], "thickness": .2, "height": 2.7}
                             for i, (a, b) in enumerate([((0, 0), (6, 0)), ((6, 0), (6, 3)), ((6, 3), (0, 3)),
                                                         ((0, 3), (0, 0)), ((3, 0), (3, 3))])],
            "openings": [{"id": "entry", "kind": "door", "wallId": "wall-3", "offset": 1., "width": .9, "sillHeight": 0., "height": 2.1},
                         {"id": "between", "kind": "door", "wallId": "wall-4", "offset": 0., "width": .9, "sillHeight": 0., "height": 2.1}]}
    house = make_house(build_room_topology(room))
    assert all(any(o["id"] == "between" for o in r["room"]["openings"]) for r in house["rooms"])
    active = house["rooms"][0]
    scene = Scene.model_validate({"id": "thick-junction", "room": active["room"], "items": [], "preferences": [], "house": house, "activeRoomId": active["id"]}).model_dump()
    assert check_house_circulation(scene)["satisfied"]
