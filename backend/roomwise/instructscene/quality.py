"""Application design preferences, separate from physical feasibility checks."""
from functools import lru_cache
import json
import math

from ..functional_constraints import BEDS, evaluate_functional_spaces, front_rotation
from ..geometry import layout_quality
from ..window_constraints import matching_wall_segments, window_segment


def prefers_wall(item,scene):
    if any(g['kind']=='center_item' and g['itemId']==item['id'] for g in scene.get('roomGoals',[])):
        return False
    if any(p.get('required') and p['itemId']==item['id'] and
           p['kind'] in {'relative_position','face_item','near_window','face_window'}
           for p in scene.get('preferences',[])):
        return False
    return (item['category'] in BEDS|{'wardrobe','bookshelf','shelf','desk','dressing_table','sofa','tv_stand'}
            or item['category']=='cabinet' and item['height']>=1.1)


@lru_cache(maxsize=32)
def _walls(room_json):
    return matching_wall_segments(json.loads(room_json),{})


def _apertures(room):
    walls={w['id']:w for w in room.get('wallSegments',[])}
    for opening in room.get('openings',[]):
        wall=walls.get(opening['wallId'])
        if not wall:continue
        dx,dz=wall['x2']-wall['x1'],wall['z2']-wall['z1'];length=math.hypot(dx,dz)
        if length<1e-6:continue
        start=(wall['x1']+dx*opening['offset']/length,wall['z1']+dz*opening['offset']/length)
        end=(start[0]+dx*opening['width']/length,start[1]+dz*opening['width']/length)
        low=opening.get('sillHeight',0.)
        yield start,end,low,low+opening.get('height',2.1)
    legacy=[*room.get('windows',[])]
    if room.get('door'):legacy.append({**room['door'],'sillHeight':0.,'height':2.1})
    for opening in legacy:
        line=window_segment(room,opening)
        low=opening.get('sillHeight',.9)
        yield tuple(line.coords[0]),tuple(line.coords[-1]),low,low+opening.get('height',1.05)


def wall_support(item,room):
    """Measure the whole furniture back, excluding overlapping apertures.

    .15 m / 20 degrees / 80% backing are product preferences, not standards.
    A side touching a wall or a back spanning an opening is insufficient.
    """
    angle=math.radians(item['rotation'] if item['category'] in BEDS else front_rotation(item))
    forward=(math.sin(angle),math.cos(angle));right=(forward[1],-forward[0])
    center=(item['x']-forward[0]*item['depth']/2,item['z']-forward[1]*item['depth']/2)
    ends=[(center[0]+sign*right[0]*item['width']/2,center[1]+sign*right[1]*item['width']/2)
          for sign in (-1,1)]
    apertures=list(_apertures(room));checks=[]
    for wall in _walls(json.dumps(room,sort_keys=True)):
        start,tangent,inward=wall['start'],wall['tangent'],wall['inward']
        project=lambda point:(point[0]-start[0])*tangent[0]+(point[1]-start[1])*tangent[1]
        distances=[abs((p[0]-start[0])*inward[0]+(p[1]-start[1])*inward[1]) for p in ends]
        gap=max(distances);lo,hi=sorted(project(p) for p in ends)
        left,right_end=max(0.,lo),min(wall['length'],hi)
        cuts=[]
        for a,b,low,high in apertures:
            if high<=item.get('y',0.) or low>=item.get('y',0.)+item['height']:continue
            if max(abs((p[0]-start[0])*inward[0]+(p[1]-start[1])*inward[1]) for p in (a,b))>.08:continue
            al,ah=sorted((project(a),project(b)))
            if min(right_end,ah)>max(left,al):cuts.append((max(left,al),min(right_end,ah)))
        covered=0.;end=-float('inf')
        for a,b in sorted(cuts):
            covered+=max(0.,b-max(a,end));end=max(end,b)
        solid=max(0.,right_end-left-covered)
        ratio=min(1.,solid/max(item['width'],1e-6))
        error=math.degrees(math.acos(max(-1.,min(1.,sum(a*b for a,b in zip(forward,inward))))))
        ok=gap<=.15+1e-6 and error<=20.+1e-6 and ratio>=.8-1e-6
        cost=(0. if ok else 4.)+min(2.,max(0.,gap-.15)*2.)+error/90.+max(0.,.8-ratio)*2.
        checks.append({'itemId':item['id'],'satisfied':ok,'penalty':cost,'wall':wall['wall'],
                       'backGapMeters':round(gap,4),'angleErrorDegrees':round(error,3),
                       'solidBackingRatio':round(ratio,4)})
    return min(checks,key=lambda c:(not c['satisfied'],c['penalty'])) if checks else {
        'itemId':item['id'],'satisfied':False,'penalty':8.,'wall':None,
        'backGapMeters':None,'angleErrorDegrees':None,'solidBackingRatio':0.}


def design_quality(scene):
    base=layout_quality(scene)
    supports=[wall_support(i,scene['room']) for i in scene['items'] if prefers_wall(i,scene)]
    functional=evaluate_functional_spaces(scene)
    wall_penalty=sum(s['penalty'] for s in supports)
    return {'penalty':base['penalty']+wall_penalty+functional['penalty'],
        'components':{**base['components'],'solidWallSupport':round(wall_penalty,4),
                      'functionalUseWarnings':functional['penalty']},
        'wallSupport':supports,'functionalWarnings':functional['warnings'],
        'version':'solid_backing_and_use_space_v1',
        'note':'Application design preference; not human aesthetics or architectural certification'}
