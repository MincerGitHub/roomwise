"""House orchestration boundary, inventory, room locks and truthful provenance."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess

from fastapi.testclient import TestClient
import pytest

from roomwise.instructscene import house, provider
from roomwise.house_layout import generate_scoped_layouts, assert_house_invariants
from roomwise.house_validation import sync_active_room, validate_house
from roomwise.main import app
from roomwise.schemas import Scene


def fixture():
    return Scene.model_validate(json.loads((Path(__file__).parent / "fixtures/whole-house-two-rooms.json").read_text(encoding="utf-8"))).model_dump()


def two_native_rooms():
    value = fixture()
    for index, room in enumerate(value["house"]["rooms"]):
        room["items"][0].update(category="cabinet", x=2., z=2., width=.6, depth=.4, height=.8,
                                locked=False, roomLocked=True)
    value["items"] = deepcopy(value["house"]["rooms"][0]["items"])
    return sync_active_room(value)


def wrong_rooms():
    value = two_native_rooms()
    living, bedroom = value["house"]["rooms"]
    living["items"][0].update(category="double_bed", width=1.5, depth=2., height=.8, roomLocked=False)
    bedroom["items"][0].update(category="sofa", width=1.8, depth=.8, height=.8, roomLocked=False)
    value["items"] = deepcopy(living["items"])
    return sync_active_room(value)


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setattr(provider, "configuration", lambda: {"root": "fixture", "modelPython": "model",
        "solverPython": "solver", "seconds": 60., "houseSeconds": 180.})
    monkeypatch.setattr(provider, "engine_status", lambda: {"available": True, "message": "ready"})


def fake_stages(monkeypatch, *, mutate_solver=None, mutate_batch=None):
    calls = []
    def run(python, module, request, output, cfg, timeout, log):
        data = json.loads(request.read_text(encoding="utf-8"))
        calls.append((module, data))
        if module.endswith("model"):
            result = {"results": [{"roomId": t["room_id"], "scene": deepcopy(t["scene"]),
                       "weights": [{"sha256": "fixture"}], "appearance": "same_category_dataset_proxy"}
                       for t in data["tasks"]], "modelLoads": 1, "weights": [{"sha256": "fixture"}]}
            return mutate_batch(result) if mutate_batch else result
        answer = deepcopy(data["task"]["scene"])
        if mutate_solver:
            answer = mutate_solver(answer)
        return {"scenes": [answer], "attempts": [{"accepted": True}], "seconds": .1}
    monkeypatch.setattr(provider, "_run", run)
    return calls


def test_house_preflight_includes_non_native_rooms_and_reports_limits():
    value = two_native_rooms()
    value["house"]["rooms"][1]["items"][0].update(category="toilet", locked=True, roomLocked=True)
    result = provider.eligibility(value, "house")
    assert result["supported"] and result["roomCount"] == 2
    assert len(result["rooms"][1]["coverage"]["modelItemIds"]) == 0
    assert not provider.eligibility({**value, "house": None}, "house")["supported"]
    value["house"]["rooms"][1]["room"]["width"] = 11.
    bad = provider.eligibility(value, "house")
    assert not bad["supported"] and "bedroom" in " ".join(bad["reasons"])


def test_one_batch_generates_both_rooms_with_all_invariants(configured, monkeypatch):
    value = two_native_rooms()
    before = deepcopy(value)
    calls = fake_stages(monkeypatch)
    result = generate_scoped_layouts(value, "instructscene", 3, 89, "house")
    assert result["candidates"], result["diagnostics"]
    assert len([call for call in calls if call[0].endswith("model")]) == 1
    model_request = next(call[1] for call in calls if call[0].endswith('model'))
    assert {t["room_id"] for t in model_request["tasks"]} == {r["id"] for r in value["house"]["rooms"]}
    assert len([call for call in calls if call[0].endswith("worker")]) == 4
    for candidate in result["candidates"]:
        assert candidate["mode"] == "house_instructscene"
        assert candidate["scope"] == "house" and not candidate["provenance"]["layoutNetwork"]
        assert not any(r.get("layoutNetwork", False) for r in candidate["provenance"]["rooms"])
        assert_house_invariants(before, candidate["scene"], "house")
        assert validate_house(candidate["scene"])["valid"]
    assert result["diagnostics"]['augmentation']["modelBatches"][0]["modelLoads"] == 1
    assert value == before


def test_full_house_room_assignment_moves_bed_and_sofa(configured, monkeypatch):
    value = wrong_rooms()
    fake_stages(monkeypatch)
    result = generate_scoped_layouts(value, "instructscene", 1, 42, "house")
    assert result["candidates"], result["diagnostics"]
    candidate = result["candidates"][0]
    owners = {i["id"]: r["id"] for r in candidate["scene"]["house"]["rooms"] for i in r["items"]}
    assert owners == {"lamp-0": "bedroom", "lamp-1": "living"}
    assert len(candidate["roomTransfers"]) == 2
    assert_house_invariants(value, candidate["scene"], "house")


@pytest.mark.parametrize("lock", ["roomLocked", "locked"])
def test_room_and_position_locks_hold_during_instructscene_house_assignment(configured, monkeypatch, lock):
    value = wrong_rooms()
    value["items"][0][lock] = True
    fake_stages(monkeypatch)
    result = generate_scoped_layouts(value, "instructscene", 1, 42, "house")
    assert result["candidates"], result["diagnostics"]
    proposed = result["candidates"][0]["scene"]
    owner = next(r for r in proposed["house"]["rooms"] if any(i["id"] == "lamp-0" for i in r["items"]))
    assert owner["id"] == "living"
    assert_house_invariants(sync_active_room(value), proposed, "house")


def test_fixed_non_native_room_is_retained_and_not_claimed_as_neural(configured, monkeypatch):
    value = two_native_rooms()
    value["house"]["rooms"][1]["items"][0].update(category="toilet", locked=True)
    calls = fake_stages(monkeypatch)
    result = generate_scoped_layouts(value, "instructscene", 1, 42, "house")
    assert result["candidates"], result["diagnostics"]
    assert len(next(c[1] for c in calls if c[0].endswith('model'))['tasks']) == 1
    origins = {r["roomId"]: r for r in result["candidates"][0]["provenance"]["rooms"]}
    assert not origins["bedroom"]["layoutNetwork"]
    assert origins["bedroom"]["initialization"] in {"fixed_fixtures", "current"}


def test_non_native_movable_room_runs_solver_with_truthful_source(configured, monkeypatch):
    value = two_native_rooms()
    value["house"]["rooms"][1]["items"][0].update(category="floor_lamp")
    calls = fake_stages(monkeypatch)
    result = generate_scoped_layouts(value, "instructscene", 1, 42, "house")
    assert result["candidates"], result["diagnostics"]
    assert len([c for c in calls if c[0].endswith("worker")]) == 4
    generations = {r["roomId"]: r.get("generation", {}) for r in result["diagnostics"]["roomResults"]}
    assert generations["bedroom"]["modelProposals"] == 0


def test_empty_room_preserves_topology_without_inventing_furniture(configured, monkeypatch):
    value = two_native_rooms()
    value["house"]["rooms"][1]["items"] = []
    fake_stages(monkeypatch)
    result = generate_scoped_layouts(value, "instructscene", 1, 42, "house")
    assert result["candidates"], result["diagnostics"]
    assert result["candidates"][0]["scene"]["house"]["rooms"][1]["items"] == []


@pytest.mark.parametrize("error,status", [(RuntimeError("weights"), "engine_error"),
                                         (subprocess.TimeoutExpired("model", 1), "timeout")])
def test_house_model_errors_never_return_current_rooms_as_a_model_success(configured, monkeypatch, error, status):
    value = two_native_rooms()
    before = deepcopy(value)
    def fail(*args, **kwargs):
        raise error
    monkeypatch.setattr(provider, "_run", fail)
    result = generate_scoped_layouts(value, "instructscene", 1, 42, "house")
    assert not result["candidates"] and result["diagnostics"]["status"] == status
    assert value == before
    assert provider.BUSY.acquire(blocking=False)
    provider.BUSY.release()


def test_missing_room_in_batch_is_rejected(configured, monkeypatch):
    fake_stages(monkeypatch, mutate_batch=lambda result: {**result, "results": result["results"][:1]})
    result = generate_scoped_layouts(two_native_rooms(), "instructscene", 1, 42, "house")
    assert result["candidates"]
    assert not any(c['provenance']['layoutNetwork'] for c in result['candidates'])
    assert result['diagnostics']['augmentation']['status']=='engine_error'


def test_bad_structure_rejected_before_any_model_process(configured, monkeypatch):
    value = two_native_rooms()
    value["house"]["entryOpeningId"] = "between"
    monkeypatch.setattr(provider, "_run", lambda *args: pytest.fail("invalid house started model"))
    assert not generate_scoped_layouts(value, "instructscene", 1, 42, "house")["candidates"]


def test_house_limit_is_checked_before_inference(configured, monkeypatch):
    value = two_native_rooms()
    monkeypatch.setattr("roomwise.house_layout.MAX_HOUSE_ROOMS", 1)
    monkeypatch.setattr(provider, "_run", lambda *args: pytest.fail("over limit started model"))
    result = generate_scoped_layouts(value, "instructscene", 1, 42, "house")
    assert not result["candidates"] and not result["diagnostics"]["eligibility"]["supported"]


def test_wall_mount_stays_in_its_room_even_without_user_lock(configured, monkeypatch):
    value = two_native_rooms()
    ac = {**value["items"][0], "id": "ac", "category": "air_conditioner", "x": 3., "z": .17,
          "y": 2.1, "rotation": 0., "width": .8, "depth": .2, "height": .3, "roomLocked": False}
    value["items"].append(ac)
    value = sync_active_room(value)
    fake_stages(monkeypatch)
    result = generate_scoped_layouts(value, "instructscene", 1, 42, "house")
    assert result["candidates"], result["diagnostics"]
    assert house._fixed_mounts(value) == house._fixed_mounts(result["candidates"][0]["scene"])


def test_formal_api_reports_house_support_and_generates(configured, monkeypatch):
    fake_stages(monkeypatch)
    client = TestClient(app)
    value = two_native_rooms()
    check = client.post("/api/layout-engines/instructscene/check", json={"scene": value, "scope": "house"})
    assert check.status_code == 200 and check.json()["supported"]
    result = client.post("/api/generate", json={"scene": value, "scope": "house", "mode": "instructscene", "count": 1})
    assert result.status_code == 200 and result.json()["candidates"]


@pytest.mark.parametrize("mutation", ["size", "locked", "missing", "fixed_mount"])
def test_invalid_worker_result_aborts_entire_house(configured, monkeypatch, mutation):
    value = two_native_rooms()
    value["items"][0]["locked"] = True
    value = sync_active_room(value)
    if mutation == "fixed_mount":
        ac = {**value["items"][0], "id": "ac", "category": "air_conditioner", "x": 3., "z": .1,
              "y": 2.1, "rotation": 0., "width": .8, "depth": .2, "height": .3, "locked": False}
        value["items"].append(ac)
        value = sync_active_room(value)
    before = deepcopy(value)
    def corrupt(scene):
        if mutation == "size":
            scene["items"][0]["width"] += .1
        elif mutation == "locked":
            scene["items"][0]["x"] += .1
        elif mutation == "missing":
            scene["items"] = []
        else:
            next(i for i in scene["items"] if i["id"] == "ac")["x"] += .2
        return scene
    fake_stages(monkeypatch, mutate_solver=corrupt)
    result = generate_scoped_layouts(value, "instructscene", 1, 42, "house")
    assert not result["candidates"] and result["diagnostics"]["status"] == "engine_error"
    assert value == before


def test_verified_current_rooms_are_retained_without_claiming_neural_success(configured, monkeypatch):
    value = two_native_rooms()
    def outside(scene):
        scene["items"][0]["x"] = -1.
        return scene
    fake_stages(monkeypatch, mutate_solver=outside)
    result = generate_scoped_layouts(value, "instructscene", 1, 42, "house")
    assert result['candidates']
    assert all(not c['provenance']['layoutNetwork'] for c in result['candidates'])
    assert all(validate_house(c['scene'])['valid'] for c in result['candidates'])


def test_late_room_timeout_does_not_leak_earlier_completed_room(configured, monkeypatch):
    value = two_native_rooms()
    calls = fake_stages(monkeypatch)
    original_run = provider._run
    def fail_second_room(python, module, request, *args):
        if module.endswith("worker") and len([c for c in calls if c[0].endswith("worker")]) == 1:
            raise subprocess.TimeoutExpired("second-room", 1)
        return original_run(python, module, request, *args)
    monkeypatch.setattr(provider, "_run", fail_second_room)
    result = generate_scoped_layouts(value, "instructscene", 1, 42, "house")
    assert not result["candidates"] and result["diagnostics"]["status"] == "timeout"


def test_post_room_house_validator_rejects_broken_circulation(configured, monkeypatch):
    value = two_native_rooms()
    fake_stages(monkeypatch)
    original = house.validate_house
    def invalid(scene):
        return {**original(scene), "valid": False}
    monkeypatch.setattr(house, "validate_house", invalid)
    result = generate_scoped_layouts(value, "instructscene", 1, 42, "house")
    assert not result["candidates"]
