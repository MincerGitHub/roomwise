"""Generated drawings exercise gaps, exterior rejection and room ownership."""
from copy import deepcopy

import cv2
import numpy as np
import pytest
from shapely.geometry import Polygon

from roomwise.floorplan import _room_hint, _room_name, build_room_topology, make_house, reconcile_spaces
from roomwise.floorplan_strokes import stroke_geometry
from roomwise.house_validation import check_house_circulation
from roomwise.schemas import Scene


def generated_plan():
    image = np.full((730, 730, 3), 255, np.uint8)
    black = (0, 0, 0)
    for a, b, thick in [((30, 30), (690, 30), 20), ((30, 30), (30, 630), 20),
                        ((30, 630), (500, 630), 20), ((500, 400), (500, 630), 20),
                        ((430, 400), (690, 400), 20), ((690, 30), (690, 400), 20),
                        ((430, 30), (430, 400), 8), ((30, 440), (350, 440), 8),
                        ((350, 400), (350, 440), 8), ((260, 440), (260, 630), 8)]:
        cv2.line(image, a, b, black, thick)
    for x1, x2 in [(150, 300), (500, 640)]:
        cv2.rectangle(image, (x1, 19), (x2, 41), (240, 240, 250), -1)
        for y in (20, 30, 40):
            cv2.line(image, (x1, y), (x2, y), black, 1)
    cv2.rectangle(image, (425, 250), (435, 320), (255, 255, 255), -1)
    cv2.line(image, (430, 250), (500, 250), black, 1)
    cv2.ellipse(image, (430, 250), (70, 70), 0, 0, 90, black, 1)
    cv2.rectangle(image, (255, 440), (265, 510), (255, 255, 255), -1)
    cv2.line(image, (260, 440), (330, 440), black, 1)
    cv2.ellipse(image, (260, 440), (70, 70), 0, 0, 90, black, 1)
    cv2.rectangle(image, (370, 619), (440, 641), (255, 255, 255), -1)
    cv2.line(image, (370, 630), (370, 700), black, 1)
    cv2.ellipse(image, (370, 630), (70, 70), 0, 0, 90, black, 1)
    # Thin bathroom fixture: must never become a freestanding structural wall.
    cv2.line(image, (45, 540), (130, 540), black, 1)
    mask = np.zeros(image.shape[:2], np.uint8)
    cv2.fillPoly(mask, [np.array([[41, 41], [425, 41], [425, 411], [489, 411],
                                [489, 619], [266, 619], [266, 434], [41, 434]])], 2)
    cv2.rectangle(mask, (436, 41), (679, 389), 2, -1)
    cv2.rectangle(mask, (41, 446), (254, 619), 2, -1)
    mask[np.mean(image, axis=2) < 100] = 1
    cv2.rectangle(mask, (610, 560), (690, 640), 2, -1)  # Deliberate exterior hallucination.
    return image, mask


@pytest.mark.parametrize("turns", [0, 1, 2, 3])
def test_clean_plan_recovers_three_interiors_three_doors_two_windows_without_an_outside_room(turns):
    image, mask = generated_plan()
    image, mask = np.rot90(image, turns).copy(), np.rot90(mask, turns).copy()
    geometry = stroke_geometry(image, mask)
    assert geometry is not None
    assert len(geometry.rooms) == 3
    assert sum(opening.kind == "door" for opening in geometry.openings) == 3
    assert sum(opening.kind == "window" for opening in geometry.openings) == 2
    polygons = [Polygon(room.polygon) for room in geometry.rooms]
    for index, polygon in enumerate(polygons):
        assert polygon.is_valid
        for other in polygons[:index]:
            assert polygon.intersection(other).area == 0
    assert geometry.meta["geometryRefinement"] == "source_supported_orthogonal_strokes"
    assert max(polygon.area for polygon in polygons) > 2*min(polygon.area for polygon in polygons)


def test_source_strokes_require_model_agreement_and_do_not_accept_empty_drawings():
    image, mask = generated_plan()
    assert stroke_geometry(image, np.zeros_like(mask)) is None
    assert stroke_geometry(np.full_like(image, 255), mask) is None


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


def test_complete_room_word_abbreviations_and_model_hints_do_not_force_h_to_mean_bedroom():
    polygon = [[0, 0], [100, 0], [100, 100], [0, 100]]
    for text, expected in [("OH", "客餐厅"), ("KPH", "卫生间"), ("ET", "玄关"), ("H", "房间")]:
        assert _room_name([([[40, 40], [60, 40], [60, 60], [40, 60]], text, .9)], polygon, (0, 0)) == expected
    assert _room_hint("bedroom") == "卧室"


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
