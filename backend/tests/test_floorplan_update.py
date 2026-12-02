from copy import deepcopy

from fastapi.testclient import TestClient

from roomwise.main import app


def test_preserve_room_when_scaling_and_reject_disconnected_wall():
    room = {
        "width": 4, "depth": 3, "height": 2.7, "door": None, "windows": [],
        "spaces": [{"id": "room-a", "name": "卧室", "polygon": [[0, 0], [4, 0], [4, 3], [0, 3]]}],
        "wallSegments": [
            {"id": f"w{i}", "x1": a[0], "z1": a[1], "x2": b[0], "z2": b[1]}
            for i, (a, b) in enumerate([((0, 0), (4, 0)), ((4, 0), (4, 3)),
                                         ((4, 3), (0, 3)), ((0, 3), (0, 0))])
        ],
        "openings": [],
    }
    changed = deepcopy(room)
    changed["width"] = 8
    for wall in changed["wallSegments"]:
        wall["x1"] *= 2
        wall["x2"] *= 2
    changed["spaces"][0]["polygon"] = [[x * 2, z] for x, z in room["spaces"][0]["polygon"]]
    with TestClient(app) as client:
        response = client.post("/floorplan/rooms", json={"room": changed, "original": room})
        assert response.status_code == 200
        assert response.json()["rooms"][0]["id"] == "room-a"
        assert response.json()["rooms"][0]["room"]["width"] == 8


def test_floorplan_source_metadata_is_accepted_by_house_validation_and_update():
    from roomwise.catalog import demo_scene

    scene = demo_scene()
    structure = {
        **scene["room"],
        "source": "raster2graph-512+floorplannet",
        "spaces": [{"id": "room-a", "name": "\u5367\u5ba4", "polygon": [[0, 0], [4, 0], [4, 3], [0, 3]]}],
        "wallSegments": [
            {"id": f"w{i}", "x1": a[0], "z1": a[1], "x2": b[0], "z2": b[1], "thickness": .12, "height": 2.7}
            for i, (a, b) in enumerate([((0, 0), (4, 0)), ((4, 0), (4, 3)),
                                         ((4, 3), (0, 3)), ((0, 3), (0, 0))])
        ],
        "openings": [],
    }
    house = {"structure": structure, "rooms": [{
        "id": "room-a", "name": "\u5367\u5ba4", "originX": 0, "originZ": 0,
        "room": {**structure, "source": None, "polygon": [[0, 0], [4, 0], [4, 3], [0, 3]], "spaces": []},
        "items": [], "preferences": [], "roomGoals": [],
    }]}
    scene["house"] = house
    with TestClient(app) as client:
        validated = client.post("/validate", json={"scene": scene})
        assert validated.status_code == 200, validated.text
        updated = client.post("/floorplan/rooms", json={"room": structure, "original": structure})
        assert updated.status_code == 200, updated.text

def test_floorplan_topology_keeps_room_boundaries_and_primary_selection():
    from roomwise.floorplan import build_room_topology, reconcile_spaces

    room = {
        "width": 8, "depth": 4, "height": 2.7, "door": None, "windows": [],
        "spaces": [
            {"id": "living", "name": "客餐厅", "polygon": [[0, 0], [5, 0], [5, 4], [0, 4]]},
            {"id": "bed", "name": "卧室", "polygon": [[5, 0], [8, 0], [8, 4], [5, 4]]},
        ],
        "wallSegments": [
            {"id": "south", "x1": 0, "z1": 0, "x2": 8, "z2": 0, "thickness": .12, "height": 2.7},
            {"id": "shared", "x1": 5, "z1": 0, "x2": 5, "z2": 4, "thickness": .12, "height": 2.7},
            {"id": "north", "x1": 8, "z1": 4, "x2": 0, "z2": 4, "thickness": .12, "height": 2.7},
            {"id": "west", "x1": 0, "z1": 4, "x2": 0, "z2": 0, "thickness": .12, "height": 2.7},
            {"id": "east", "x1": 8, "z1": 0, "x2": 8, "z2": 4, "thickness": .12, "height": 2.7},
        ],
        "openings": [],
    }
    compiled = build_room_topology(room)
    assert compiled["topology"]["primaryRoomId"] == "living"
    assert len(compiled["topology"]["roomBoundaries"]) == 2
    shared = next(w for w in compiled["wallSegments"] if w["id"] == "shared")
    assert set(shared["roomIds"]) == {"living", "bed"}
    from roomwise.floorplan import make_house
    house = make_house(compiled)
    for room_id in ("living", "bed"):
        room = next(entry for entry in house["rooms"] if entry["id"] == room_id)
        shared_piece = next(wall for wall in room["room"]["wallSegments"] if wall["id"].startswith("shared-"))
        assert shared_piece["roomIds"] == ["living", "bed"]
        assert abs(((shared_piece["x2"]-shared_piece["x1"])**2 + (shared_piece["z2"]-shared_piece["z1"])**2)**.5 - 4) < .01
    living = next(entry for entry in house["rooms"] if entry["id"] == "living")
    bed = next(entry for entry in house["rooms"] if entry["id"] == "bed")
    lengths = lambda room, prefix: [((wall["x2"]-wall["x1"])**2 + (wall["z2"]-wall["z1"])**2)**.5 for wall in room["room"]["wallSegments"] if wall["id"].startswith(prefix)]
    assert abs(lengths(living, "south-")[0] - 5) < .01
    assert abs(lengths(bed, "south-")[0] - 3) < .01
    updated = reconcile_spaces(compiled)
    assert {space["id"] for space in updated["spaces"]} == {"living", "bed"}


def test_open_room_topology_preserves_region_without_inventing_walls():
    from roomwise.floorplan import build_room_topology, reconcile_spaces

    room = {
        "width": 6, "depth": 4, "height": 2.7, "door": None, "windows": [],
        "spaces": [{"id": "living-foyer", "name": "客餐厅", "polygon": [[0, 0], [6, 0], [6, 4], [0, 4]]}],
        "wallSegments": [
            {"id": "north", "x1": 0, "z1": 4, "x2": 3, "z2": 4, "thickness": .12, "height": 2.7},
            {"id": "partition", "x1": 3, "z1": 1, "x2": 3, "z2": 3, "thickness": .12, "height": 2.7},
        ],
        "openings": [],
    }
    compiled = build_room_topology(room)
    assert compiled["topology"]["roomBoundaries"][0]["closed"] is False
    updated = reconcile_spaces(compiled)
    from shapely.geometry import Polygon
    assert Polygon(updated["spaces"][0]["polygon"]).equals(Polygon(compiled["spaces"][0]["polygon"]))
    assert {wall["id"] for wall in updated["wallSegments"]} == {"north", "partition"}


def test_room_and_wall_rectification_produces_only_axis_aligned_edges():
    import numpy as np
    from shapely.geometry import Polygon
    from roomwise.floorplan import _room_polygon
    from roomwise.plan_net.vectorize.vectorizer import _Seg, _snap_axis

    trapezoid = Polygon([[0, 0], [4, 0], [4.4, 2], [.4, 2]])
    rectified = _room_polygon(trapezoid, .02)
    coords = list(rectified.exterior.coords)
    assert all(abs(a[0] - b[0]) < 1e-6 or abs(a[1] - b[1]) < 1e-6
               for a, b in zip(coords, coords[1:]))
    wall = _snap_axis(_Seg(0, 0, 2, 1, .12), 12)
    assert wall.y1 == wall.y2 or wall.x1 == wall.x2


def test_room_topology_removes_overlapping_room_floor_polygons():
    from shapely.geometry import Polygon
    from roomwise.floorplan import build_room_topology

    room = {
        "width": 5, "depth": 4, "height": 2.7, "door": None, "windows": [],
        "spaces": [
            {"id": "small", "name": "卫生间", "polygon": [[0, 0], [2, 0], [2, 2], [0, 2]]},
            {"id": "large", "name": "房间", "polygon": [[1.5, 0], [5, 0], [5, 4], [1.5, 4]]},
        ],
        "wallSegments": [], "openings": [],
    }
    result = build_room_topology(room)
    small, large = [Polygon(space["polygon"]) for space in result["spaces"]]
    assert small.intersection(large).area < 1e-6
    assert abs(small.area - 4) < 1e-6
    assert abs(large.area - 13) < 1e-6


def test_collinear_wall_fragments_merge_but_large_door_gaps_remain():
    from roomwise.floorplan import _merge_collinear_walls

    walls = [
        {"id": "a", "x1": 0, "z1": 0, "x2": 1, "z2": 0, "thickness": .12, "roomIds": ["r"]},
        {"id": "b", "x1": 1.3, "z1": .02, "x2": 2, "z2": .02, "thickness": .12, "roomIds": ["r"]},
        {"id": "c", "x1": 3, "z1": 0, "x2": 4, "z2": 0, "thickness": .12, "roomIds": ["r"]},
    ]
    remap = _merge_collinear_walls(walls)
    assert len(walls) == 2
    assert remap["a"] == remap["b"]
    merged = next(wall for wall in walls if wall["id"] == "a")
    assert (merged["x1"], merged["x2"]) == (0, 2)
    assert remap["c"] == "c"


def test_room_fusion_keeps_complete_regions_over_nested_model_predictions():
    from types import SimpleNamespace
    from roomwise.floorplan import _fuse_room_candidates

    base = [SimpleNamespace(polygon=[[0, 0], [10, 0], [10, 8], [0, 8]]),
            SimpleNamespace(polygon=[[10, 0], [14, 0], [14, 4], [10, 4]])]
    fragments = [
        {"polygon": [[1, 1], [4, 1], [4, 4], [1, 4]]},
        {"polygon": [[2, 2], [8, 2], [8, 7], [2, 7]]},
    ]
    result = _fuse_room_candidates(base, None, fragments)
    assert len(result) == 2
    assert all(room["source"] == "floorplannet" for room in result)



def test_exterior_filter_starts_outside_crop_when_wall_covers_corner():
    from roomwise.floorplan import _room_candidates_inside
    from roomwise.plan_net.vectorize.geometry import FloorPlanGeometry, Wall

    walls = [Wall(0, (0, 0), (80, 0), 4), Wall(1, (80, 0), (80, 80), 4),
             Wall(2, (80, 80), (0, 80), 4), Wall(3, (0, 80), (0, 0), 4)]
    geometry = FloorPlanGeometry(width=120, height=120, walls=walls,
                                 meta={"wall_thickness_px": 4})
    rooms = [{"polygon": [[10, 10], [70, 10], [70, 70], [10, 70]]},
             {"polygon": [[90, 90], [110, 90], [110, 110], [90, 110]]}]
    assert _room_candidates_inside(rooms, geometry, (120, 120)) == rooms[:1]


def test_window_mask_step_aligns_to_room_side_of_wall():
    from roomwise.floorplan import _align_window_room_boundaries

    rooms = [{"polygon": [[0, .2], [1, .2], [1, 0], [3, 0], [3, .2],
                            [4, .2], [4, 3], [0, 3]]}]
    walls = [{"id": "top", "x1": 0, "z1": 0, "x2": 4, "z2": 0, "thickness": .25}]
    openings = [{"kind": "window", "wallId": "top", "offset": .8, "width": 2.4}]
    _align_window_room_boundaries(rooms, walls, openings)
    assert sorted(set(round(p[1], 3) for p in rooms[0]["polygon"])) == [.2, 3]
    assert len(rooms[0]["polygon"]) == 4
