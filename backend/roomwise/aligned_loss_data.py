"""Observable application geometry for the isolated aligned-loss experiment."""
import math

import numpy as np

from .bedside_constraints import bedside_assignments
from .geometry import door_zone
from .window_clearance import _zones


def rectangle(shape, origin):
    """Encode exact rectangular regions, rejecting unsupported clipped shapes."""
    if shape.is_empty:
        raise ValueError('Empty clearance region')
    envelope = shape.minimum_rotated_rectangle
    if shape.symmetric_difference(envelope).area > 1e-7:
        raise ValueError('This diagnostic requires rectangular clearance regions')
    corners = list(envelope.exterior.coords)[:4]
    a, b, c = np.array(corners[:3])
    edge_x, edge_z = b - a, c - b
    width, depth = np.linalg.norm(edge_x), np.linalg.norm(edge_z)
    center = np.mean(corners, axis=0) + np.asarray(origin)
    # Three.js local +x=(cos,-sin), local +z=(sin,cos).
    return [*center, width / 2, depth / 2, edge_x[0] / width, -edge_x[1] / width]


def observable_geometry(task):
    scene = task['scene']; room = scene['room']; origin = task['sourceOriginXZ']
    window_zones = _zones(room['width'], room['depth'], room['height'],
        tuple(map(tuple, room.get('polygon') or [])),
        tuple((w['id'], w['wall'], w['offset'], w['width'], w['sillHeight'], w.get('height'))
              for w in room.get('windows', [])),
        tuple((w['id'], w['x1'], w['z1'], w['x2'], w['z2'], w['thickness'])
              for w in room.get('wallSegments', [])),
        tuple((o['id'], o['kind'], o['wallId'], o['offset'], o['width'], o['sillHeight'], o['height'])
              for o in room.get('openings', [])))
    windows = [rectangle(shape, origin) + [bottom, top] for _, shape, bottom, top in window_zones]
    zone = door_zone(room)
    parts = [] if zone is None else [zone] if zone.geom_type == 'Polygon' else list(zone.geoms)
    doors = [rectangle(shape, origin) for shape in parts]
    indices = {o['id']: j for j, o in enumerate(scene['items'])}
    objects = {o['id']: o for o in scene['items']}
    relations = []
    for stand_id, preference in bedside_assignments(scene, scene).items():
        required = bool(preference.get('required'))
        if objects[stand_id]['locked'] and not required:
            continue
        # Optional left/right is a preference; final acceptance permits either.
        side = {'left': -1, 'right': 1}.get(preference.get('side'), 0) if required else 0
        relations.append([indices[stand_id], indices[preference['targetId']], side])
    return {'window_rectangles': np.asarray(windows, np.float32).reshape(-1, 8),
            'door_rectangles': np.asarray(doors, np.float32).reshape(-1, 6),
            'bedside_pairs': np.asarray(relations, np.int64).reshape(-1, 3)}
