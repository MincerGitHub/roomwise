"""Production engine boundary; heavy weights are covered by the opt-in smoke run."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess

from fastapi.testclient import TestClient
import pytest

from roomwise.instructscene import provider
from roomwise.house_layout import generate_scoped_layouts, assert_house_invariants
from roomwise.house_validation import room_passes, validate_room
from roomwise.main import app
from roomwise.schemas import Scene


def simple_scene():
    return Scene.model_validate({"id": "engine-test", "name": "Bedroom", "version": 7,
        "room": {"width": 4, "depth": 4, "height": 2.7},
        "items": [{"id": "a", "label": "Cabinet", "category": "cabinet", "width": .6,
                   "depth": .4, "height": 1.2, "x": 2, "z": 2, "rotation": 0,
                   "locked": False, "keep": True, "source": "brought", "assetUrl": None}],
        "preferences": []}).model_dump()


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setattr(provider, "engine_status", lambda: {"available": True, "message": "ready"})
    monkeypatch.setattr(provider, "configuration", lambda: {"root": "external-model", "modelPython": "model-python",
                                                          "solverPython": "solver-python", "seconds": 60})


def fake_stages(monkeypatch, scene, *, solver_scene=None):
    calls = []
    def run(python, module, request, output, cfg, timeout, log):
        calls.append(module)
        data = json.loads(request.read_text(encoding="utf-8"))
        if module.endswith("model"):
            return {"scene": deepcopy(data["scene"]), "weights": [{"sha256": "fixture"}],
                    "appearance": "same_category_dataset_proxy"}
        return {"scenes": [deepcopy(solver_scene if solver_scene is not None else data["task"]["scene"])],
                "domains": {}, "attempts": []}
    monkeypatch.setattr(provider, "_run", run)
    return calls


def test_mode_reaches_real_provider_and_keeps_rectangular_polygon_and_metadata(configured, monkeypatch):
    scene = simple_scene()
    scene["room"]["polygon"] = [[0, 0], [4, 0], [4, 4], [0, 4]]
    scene["items"][0]["locked"] = True
    before = deepcopy(scene)
    calls = fake_stages(monkeypatch, scene)
    result = generate_scoped_layouts(scene, "instructscene", 3, 89)
    assert len(result["candidates"]) == 1
    candidate = result["candidates"][0]
    assert candidate["scene"] == before
    assert scene == before
    assert room_passes(validate_room(candidate["scene"]))
    assert candidate["mode"] == "instructscene"
    assert candidate["provenance"]["constraintSolver"] == "cp_sat"
    assert calls == ["roomwise.instructscene.worker", "roomwise.instructscene.model", "roomwise.instructscene.worker"]
    assert not candidate['provenance']['layoutNetwork']  # Equal model output cannot replace baseline.
    assert result['diagnostics']['modelProposals']==1


@pytest.mark.parametrize("mutation", ["dimension", "locked_pose", "missing", "nan"])
def test_worker_cannot_change_inventory_or_locked_items(configured, monkeypatch, mutation):
    scene = simple_scene()
    scene["items"][0]["locked"] = True
    broken = deepcopy(scene)
    if mutation == "dimension":
        broken["items"][0]["width"] += .1
    elif mutation == "locked_pose":
        broken["items"][0]["x"] += .1
    elif mutation == "missing":
        broken["items"] = []
    else:
        broken["items"][0]["x"] = float("nan")
    fake_stages(monkeypatch, scene, solver_scene=broken)
    result = provider.generate(scene)
    assert not result["candidates"]
    assert result["diagnostics"]["status"] == "engine_error"


def test_formal_validator_rejects_geometry_even_if_solver_returns_it(configured, monkeypatch):
    scene = simple_scene()
    bad = deepcopy(scene)
    bad["items"][0]["x"] = -1
    fake_stages(monkeypatch, scene, solver_scene=bad)
    result = provider.generate(scene)
    assert not result["candidates"]
    assert result["diagnostics"]["baseline"]["rejectedByApp"] == 1


@pytest.mark.parametrize("error,status", [(RuntimeError("bad weights"), "engine_error"),
                                          (subprocess.TimeoutExpired("model", 1), "timeout")])
def test_both_stage_failures_do_not_invent_a_baseline_and_release_lock(configured, monkeypatch, error, status):
    calls = []
    def fail(*args):
        calls.append(args[1])
        raise error
    monkeypatch.setattr(provider, "_run", fail)
    result = provider.generate(simple_scene())
    assert result["diagnostics"]["status"] == status
    assert not result["candidates"]
    assert calls == ["roomwise.instructscene.worker","roomwise.instructscene.model"]
    assert provider.BUSY.acquire(blocking=False)
    provider.BUSY.release()


def test_unsupported_scope_and_invalid_mount_do_not_start_process(monkeypatch):
    monkeypatch.setattr(provider, "_run", lambda *args: pytest.fail("unsupported scene started a process"))
    scene = simple_scene()
    assert not generate_scoped_layouts(scene, "instructscene", scope="house")["candidates"]
    scene["items"][0]["category"] = "wall_tv"
    assert not provider.eligibility(scene)["supported"]
    assert not provider.generate(scene)["candidates"]
    scene = simple_scene()
    scene["room"]["polygon"] = [[0, 0], [4, 0], [4, 2], [2, 2], [2, 4], [0, 4]]
    assert provider.eligibility(scene)["supported"]


def test_missing_optional_resources_leave_formal_api_healthy(monkeypatch, tmp_path):
    for name in ("ROOT", "MODEL_PYTHON", "SOLVER_PYTHON"):
        monkeypatch.setenv("ROOMWISE_INSTRUCTSCENE_"+name, str(tmp_path / "absent"))
    monkeypatch.setenv("ROOMWISE_INSTRUCTSCENE_CONFIG", str(tmp_path / "absent.json"))
    client = TestClient(app)
    assert client.get("/health").json()["status"] == "ok"
    status = client.post("/layout-engines/instructscene/check", json={"scene": simple_scene()}).json()
    assert not status["available"] and status["supported"]
    result = client.post("/generate", json={"scene": simple_scene(), "mode": "instructscene"})
    assert result.status_code == 200 and not result.json()["candidates"]


def test_room_inside_house_preserves_other_rooms(configured, monkeypatch):
    scene = json.loads((Path(__file__).parent / "fixtures/whole-house-two-rooms.json").read_text(encoding="utf-8"))
    # Reuse a room proven usable by the ordinary engine as a mocked worker answer.
    local = generate_scoped_layouts(scene, "rules", 1, 42)["candidates"][0]
    monkeypatch.setattr(provider, "generate", lambda *args: {"candidates": [local], "diagnostics": {"message": "ready"}})
    result = generate_scoped_layouts(scene, "instructscene", 1, 42, "room")
    assert result["candidates"]
    assert_house_invariants(scene, result["candidates"][0]["scene"], "room")


def test_relative_hints_follow_furniture_axes_but_do_not_replace_hard_preferences():
    scene = simple_scene()
    target = {**scene["items"][0], "id": "b", "label": "Bed", "category": "double_bed", "rotation": 90}
    scene["items"].append(target)
    scene["preferences"] = [{"kind": "relative_position", "itemId": "a", "targetId": "b", "direction": "front", "required": True}]
    task = provider.make_task(scene, 42)
    assert task["graph_hints"] == [["a", "left of", "b"]]
    assert task["fixed_ids"] == ["b"] and task["relations"] == []
    assert task["scene"]["preferences"] == scene["preferences"]
    moved = deepcopy(scene)
    moved["items"][1]["x"] += .2
    with pytest.raises(ValueError, match="参照"):
        provider._restore_poses(scene, scene, moved, task["fixed_ids"])


def test_worker_returns_completed_result_when_next_search_cannot_fit_budget(monkeypatch, tmp_path):
    from roomwise.instructscene import worker
    value = simple_scene()
    task = provider.make_task(value, 42)
    request, output = tmp_path / "request.json", tmp_path / "result.json"
    request.write_text(json.dumps({"task": task, "proposal": value, "seconds": 10., "count": 3, "seed": 42}), encoding="utf-8")
    clock = [0.]
    monkeypatch.setattr(worker.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(worker.sys, "argv", ["worker", str(request), str(output)])
    original = value["items"][0]
    domains = [{"spec": {"kind": "single", "ids": ["a"]},
                "options": [[original], [{**original, "x": 2.5}]], "costs": [0, 1]}]
    monkeypatch.setattr(worker, "build_domains", lambda *args, **kwargs: (domains, {"sizes": [2]}))
    calls = []
    def slow_solver(*args, **kwargs):
        calls.append(kwargs["seconds"])
        clock[0] += 6.
        return {"accepted": True, "scene": value, "seconds": 6., "status": "FEASIBLE"}
    monkeypatch.setattr(worker, "cp_solve", slow_solver)
    monkeypatch.setattr(worker, "accept", lambda *args: {"accepted": True})
    worker.main()
    result = json.loads(output.read_text(encoding="utf-8"))
    assert len(calls) == 1 and result["scenes"] == [value]
    assert result["seconds"] < 10.
