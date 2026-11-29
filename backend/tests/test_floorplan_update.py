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

