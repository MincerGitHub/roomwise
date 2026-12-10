"""Approximate connectivity for every explicit source door, independent of legacy entry.

Each door is seeded separately. Neighbor grid edges must lie wholly in free
space. This checks furniture perimeters, not regulatory or ergonomic access.
"""
from collections import deque
import math
import numpy as np
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union
from .supports import WALL_APPLIANCES


def source_door_accessibility(scene, step=.18, radius=.15):
    from .geometry import ACCESS_CATEGORIES, footprint, room_polygon
    room = scene['room']
    shell = room_polygon(room)
    wall_by_id = {w['id']: w for w in room.get('wallSegments', [])}
    doors = []
    for opening in room.get('openings', []):
        if opening['kind'] != 'door':
            continue
        wall = wall_by_id.get(opening['wallId'])
        if wall is None:
            return {'evaluated': False, 'satisfied': False, 'reason': 'missing_wall', 'doors': []}
        dx, dz = wall['x2']-wall['x1'], wall['z2']-wall['z1']
        length = math.hypot(dx, dz)
        if length <= 1e-8:
            return {'evaluated': False, 'satisfied': False, 'reason': 'zero_length_wall', 'doors': []}
        if (opening['offset'] < 0 or opening['width'] <= 0
                or opening['offset'] + opening['width'] > length + 1e-6
                or opening['sillHeight'] < 0 or opening['height'] <= 0
                or opening['sillHeight'] + opening['height'] > room['height'] + 1e-6):
            return {'evaluated': False, 'satisfied': False, 'reason': 'invalid_opening_dimensions', 'doors': []}
        ux, uz = dx/length, dz/length
        start = (wall['x1']+ux*opening['offset'], wall['z1']+uz*opening['offset'])
        end = (start[0]+ux*opening['width'], start[1]+uz*opening['width'])
        segment = LineString([start, end])
        # This is one door's zone, never the union of disconnected entries.
        zone = segment.buffer(.9, cap_style=2).intersection(shell)
        doors.append({'id': opening['id'], 'segment': segment, 'zone': zone,
                      'center': segment.interpolate(.5, normalized=True),
                      'width': opening['width'], 'height': opening['height'],
                      'sillHeight': opening['sillHeight']})
    if not doors:
        return {'evaluated': False, 'satisfied': False, 'reason': 'no_declared_source_door', 'doors': []}
    solids = [footprint(i).buffer(radius, join_style=2) for i in scene['items']
              if i['category'] != 'rug' and not i.get('supportId')
              and (i['category'] not in WALL_APPLIANCES or i.get('y', 0) < 1.8)]
    space = shell.buffer(-radius).difference(unary_union(solids) if solids else Polygon())
    min_x, min_z, max_x, max_z = shell.bounds
    step = max(step, max(max_x-min_x, max_z-min_z)/180.)
    xs, zs = np.arange(min_x+step/2, max_x, step), np.arange(min_z+step/2, max_z, step)
    nodes = {(x, z): Point(float(xs[x]), float(zs[z]))
             for x in range(len(xs)) for z in range(len(zs))}
    free = {key: point for key, point in nodes.items() if space.covers(point)}
    labels, components = {}, []
    for root in free:
        if root in labels:
            continue
        label = len(components)
        queue = deque([root]); labels[root] = label; component = []
        while queue:
            current = queue.popleft(); component.append(current)
            for neighbor in ((current[0]-1, current[1]), (current[0]+1, current[1]),
                             (current[0], current[1]-1), (current[0], current[1]+1)):
                if neighbor in free and neighbor not in labels and space.covers(LineString([free[current], free[neighbor]])):
                    labels[neighbor] = label; queue.append(neighbor)
        components.append(component)
    checks = []
    access_items = [i for i in scene['items'] if i['category'] in ACCESS_CATEGORIES]
    for door in doors:
        starts = [key for key, point in free.items() if door['zone'].covers(point)]
        seed = min(starts, key=lambda key: free[key].distance(door['center'])) if starts else None
        label = labels[seed] if seed is not None else None
        reachable = [free[key] for key in components[label]] if label is not None else []
        unreachable = [item['id'] for item in access_items if not any(
            .12 <= point.distance(footprint(item)) <= .55 for point in reachable)]
        usable = door['width'] >= 2*radius and door['height'] >= 1.8 and door['sillHeight'] <= .05
        checks.append({'id': door['id'], 'satisfied': usable and bool(starts) and not unreachable,
                       'usableUnderPrototype': usable, 'hasFreeSeed': bool(starts),
                       'component': label, 'unreachableItemIds': unreachable,
                       'reachableCells': len(reachable)})
    door_components = [check['component'] for check in checks]
    connected = bool(checks) and None not in door_components and len(set(door_components)) == 1
    return {'evaluated': True, 'satisfied': all(c['satisfied'] for c in checks) and connected,
            'doors': checks, 'allDoorSeedsConnected': connected, 'gridStepM': float(step),
            'walkingDiameterM': 2*radius, 'freeCells': len(free),
            'scope': 'approximate source-door-to-furniture-perimeter connectivity; each source door independently seeded; not measured usability or code compliance'}
