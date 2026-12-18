from copy import deepcopy

import pytest
from pydantic import ValidationError

from roomwise.geometry import accessibility, placement_errors, validate_scene
from roomwise.schemas import Scene
from roomwise.storage import SceneStore


def fixture():
    return {'id': 'partition-test', 'name': '多房间测试', 'version': 0, 'preferences': [],
            'room': {'width': 6, 'depth': 4, 'height': 2.7,
                     'polygon': [[0, 0], [6, 0], [6, 4], [0, 4]],
                     'door': {'wall': 'south', 'offset': .5, 'width': .9, 'clearance': .9}, 'windows': [],
                     'floorPlan': {'id': 'two-rooms', 'sourceArea': 24,
                                   'rooms': [{'id': 'left', 'name': '左房间', 'kind': 'living',
                                              'polygon': [[0, 0], [3, 0], [3, 4], [0, 4]], 'label': [1, 2], 'color': 123456},
                                             {'id': 'right', 'name': '右房间', 'kind': 'bedroom',
                                              'polygon': [[3, 0], [6, 0], [6, 4], [3, 4]], 'label': [5, 2], 'color': 123456}],
                                   'walls': [{'id': 'partition', 'a': [3, 0], 'b': [3, 4], 'thickness': .16,
                                              'openings': [{'kind': 'door', 'offset': 1.5, 'width': 1., 'sill': 0, 'height': 2.1, 'swing': 1}]}]}},
            'items': [{'id': 'desk', 'label': '书桌', 'category': 'desk', 'width': 1, 'depth': .6,
                       'height': .75, 'x': 4.8, 'z': 2, 'rotation': 0, 'locked': False, 'keep': True, 'source': 'brought'}]}


def test_partition_collisions_and_real_door_passage():
    scene = Scene.model_validate(fixture()).model_dump()
    assert validate_scene(scene)['valid']
    item = scene['items'][0]
    item.update(x=3, z=.7)
    assert placement_errors(item, scene['room'], [])
    result = validate_scene(scene, check_access=False)
    assert result['metrics']['wallConflicts'] == 1
    assert any(issue['type'] == 'wall_collision' for issue in result['issues'])
    item.update(z=2, width=.4, depth=.4)
    assert not placement_errors(item, scene['room'], [])


def test_accessibility_respects_partitions_and_windows():
    scene = fixture()
    assert accessibility(scene)['reachable']
    scene['room']['floorPlan']['walls'][0]['openings'][0]['kind'] = 'window'
    assert not accessibility(scene)['reachable']
    scene['room']['floorPlan']['walls'][0]['openings'] = []
    assert not accessibility(scene)['reachable']


def test_save_load_preserves_room_geometry(tmp_path):
    scene = Scene.model_validate(fixture()).model_dump()
    store = SceneStore(tmp_path / 'floorplan.sqlite3')
    saved = store.save(scene)
    loaded = store.get(saved['id'])
    assert Scene.model_validate(loaded).model_dump()['room']['floorPlan'] == scene['room']['floorPlan']
    assert Scene.model_validate(loaded).room.floorPlan.id == 'two-rooms'


@pytest.mark.parametrize('fault', ['overlapping_openings', 'invalid_zone', 'outside_wall'])
def test_invalid_floorplan_data_is_rejected(fault):
    scene = fixture()
    plan = scene['room']['floorPlan']
    if fault == 'overlapping_openings':
        plan['walls'][0]['openings'].append(deepcopy(plan['walls'][0]['openings'][0]))
    elif fault == 'invalid_zone':
        plan['rooms'][0]['polygon'][0] = [-2, 0]
    else:
        plan['walls'][0]['b'] = [7, 4]
    with pytest.raises(ValidationError):
        Scene.model_validate(scene)
