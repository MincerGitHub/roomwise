import pytest

from roomwise.structural_walls import structural_wall_issues


@pytest.mark.parametrize("kind,sill,y,height,collision", [
    ("door", 0., 0., 1., False),
    ("door", 0., 2.05, .4, True),
    ("window", .9, 1., .5, False),
    ("window", .9, 0., .8, True),
    ("window", .9, 1.7, .5, True),
])
def test_global_wall_collision_respects_opening_height_and_room_origin(kind,sill,y,height,collision):
    scene = {"house": {"structure": {"height": 2.7, "wallSegments": [
        {"id": "wall", "x1": 3., "z1": 0., "x2": 3., "z2": 4., "thickness": .2, "height": 2.7}],
        "openings": [{"id": "hole", "kind": kind, "wallId": "wall", "offset": 1., "width": 1.,
                      "sillHeight": sill, "height": 2.1 if kind == "door" else 1.}]},
        "rooms": [{"id": "room", "originX": 2., "originZ": 1., "items": [
            {"id": "item", "label": "test", "category": "cabinet", "x": 1., "z": .5, "y": y,
             "width": .4, "depth": .4, "height": height, "rotation": 0.}]}]}}
    issues = structural_wall_issues(scene)
    assert bool(issues) == collision
    if collision:
        assert issues[0]["itemIds"] == ["item"] and issues[0]["wallIds"] == ["wall"]
