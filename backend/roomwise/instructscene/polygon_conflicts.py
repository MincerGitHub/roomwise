"""Finite cross-group conflict tables using rotated polygons in metres.

The whole-footprint policy remains conservative for part-level seat tucks.
Unlike world-axis bounding rectangles, it does not reject disjoint rotated
footprints. Complete application validation remains authoritative.
"""
import time
import numpy as np
from shapely import intersects, intersection, area

from ..geometry import footprint, cabinet_door_clearance_zone
from ..supports import separated_vertically
from ..functional_constraints import functional_profile, front_sign
from .contract import local_position
from ..geometry import room_polygon

EPS = 1e-6


def _check_deadline(deadline):
    if time.perf_counter() >= deadline:
        raise TimeoutError('Rotated-footprint conflict encoding reached the shared deadline')


def _zone(chair):
    rear = functional_profile(chair).get('rearUseDepth')
    if rear is None:
        return None
    x, z = local_position(chair, 0, -front_sign(chair)*(chair['depth']/2+rear/2))
    return footprint({**chair, 'x': x, 'z': z, 'width': max(.55, chair['width']), 'depth': rear})


def _bed_sides(bed):
    depth = functional_profile(bed).get('bedsideAccess')
    if bed['category'] not in {'double_bed','single_bed','kids_bed'} or depth is None:
        return None
    length = min(1.2, bed['depth'])
    sides=[]
    for sign in (-1,1):
        x,z=local_position(bed,sign*(bed['width']/2+depth/2),bed['depth']/2-length/2)
        sides.append(footprint({**bed,'x':x,'z':z,'width':depth,'depth':length}))
    return sides


def prepare_domain(domain, deadline):
    result = []
    for local, first in enumerate(domain['options'][0]):
        _check_deadline(deadline)
        poses = [option[local] for option in domain['options']]
        use = [_zone(item) for item in poses] if domain['spec']['kind'] == 'work' and local > 0 else None
        result.append({'item': first, 'footprints': np.asarray([footprint(item) for item in poses], dtype=object),
                       'cabinetZones': np.asarray([cabinet_door_clearance_zone(item) for item in poses], dtype=object),
                       'useZones': np.asarray(use, dtype=object) if use else None})
    return result


def _mark_overlaps(conflicts, first, second, deadline, threshold=EPS):
    """Small row batches keep memory and deadline overshoot bounded."""
    for begin in range(0, len(first), 16):
        _check_deadline(deadline)
        left, right = first[begin:begin+16, None], second[None, :]
        mask = intersects(left, right)
        rows, cols = np.nonzero(mask)
        if len(rows):
            values = area(intersection(first[begin+rows], second[cols])) > threshold
            conflicts[begin+rows[values], cols[values]] = True


def forbidden_pairs(first_domain, second_domain, first, second, deadline):
    conflicts = np.zeros((len(first_domain['options']), len(second_domain['options'])), dtype=bool)
    for a in first:
        for b in second:
            _check_deadline(deadline)
            ai, bi = a['item'], b['item']
            if ai['category'] == 'rug' or bi['category'] == 'rug':
                continue
            if not separated_vertically(ai, bi):
                _mark_overlaps(conflicts, a['footprints'], b['footprints'], deadline)
                if any(zone is not None for zone in a['cabinetZones']):
                    _mark_overlaps(conflicts, a['cabinetZones'], b['footprints'], deadline)
                if any(zone is not None for zone in b['cabinetZones']):
                    _mark_overlaps(conflicts, a['footprints'], b['cabinetZones'], deadline)
            if a['useZones'] is not None and bi.get('y', 0) < 1.8:
                _mark_overlaps(conflicts, a['useZones'], b['footprints'], deadline, threshold=1e-5)
            if b['useZones'] is not None and ai.get('y', 0) < 1.8:
                _mark_overlaps(conflicts, a['footprints'], b['useZones'], deadline, threshold=1e-5)
    return np.argwhere(conflicts).tolist()


def add_polygon_conflicts(model, selectors, domains, deadline):
    prepared = [prepare_domain(domain, deadline) for domain in domains]
    tables = forbidden = 0
    for first in range(len(domains)):
        for second in range(first+1, len(domains)):
            _check_deadline(deadline)
            pairs = forbidden_pairs(domains[first], domains[second], prepared[first], prepared[second], deadline)
            if pairs:
                model.add_forbidden_assignments([selectors[first], selectors[second]], pairs)
                tables += 1; forbidden += len(pairs)
    return {'kind': 'rotated_polygon_cross_group_conflict_tables', 'tables': tables,
            'forbiddenOptionPairs': forbidden, 'sameGroupGeometry': 'unary_checks_and_full_application_acceptance',
            'collisionPolicy': 'conservative_whole_footprints_not_reconstructed_mesh'}


def add_bed_access_choices(model, selectors, domains, task, deadline):
    """Choose at least one clear bed side; never require both sides to be clear.

    For each bed option, either side can be chosen. Cross-group obstacles only
    rule out that chosen side. Final functional acceptance remains authoritative.
    """
    shell=room_polygon(task['scene']['room']).buffer(1e-6)
    beds=tables=0
    for own,domain in enumerate(domains):
        if domain['spec']['kind']!='bed':continue
        _check_deadline(deadline)
        if _bed_sides(domain['options'][0][0]) is None:continue
        beds+=1
        side=model.new_int_var(0,1,f'bed_access_side_{own}')
        forbidden=[];side_options=[[],[]]
        for option_index,option in enumerate(domain['options']):
            _check_deadline(deadline)
            for which,zone in enumerate(_bed_sides(option[0])):
                side_options[which].append(zone)
                blocked=not shell.covers(zone) or any(
                    item['category']!='rug' and item.get('y',0)<1.8
                    and zone.intersection(footprint(item)).area>1e-5 for item in option[1:])
                if blocked:forbidden.append([option_index,which])
        if forbidden:model.add_forbidden_assignments([selectors[own],side],forbidden);tables+=1
        for other,context in enumerate(domains):
            if other==own:continue
            _check_deadline(deadline)
            rows=[]
            for which,zones in enumerate(side_options):
                blocked=np.zeros((len(zones),len(context['options'])),dtype=bool)
                for local,item in enumerate(context['options'][0]):
                    if item['category']=='rug' or item.get('y',0)>=1.8:continue
                    footprints=np.asarray([footprint(option[local]) for option in context['options']],dtype=object)
                    # The use-space validator uses a 1e-5 m² tolerance.
                    for begin in range(0,len(zones),16):
                        _check_deadline(deadline)
                        a=np.asarray(zones[begin:begin+16],dtype=object)[:,None]
                        rr,cc=np.nonzero(intersects(a,footprints[None,:]))
                        if len(rr):
                            bad=area(intersection(np.asarray(zones,dtype=object)[begin+rr],footprints[cc]))>1e-5
                            blocked[begin+rr[bad],cc[bad]]=True
                rows.extend([int(a),which,int(b)] for a,b in np.argwhere(blocked))
            if rows:model.add_forbidden_assignments([selectors[own],side,selectors[other]],rows);tables+=1
    return {'bedsWithDeclaredAccess':beds,'bedSideConflictTables':tables,'semantics':'at_least_one_clear_side'}
