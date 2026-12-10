"""Offline room raster in the decoder's native x/z frame; no target poses."""
import numpy as np
from shapely.geometry import Point,LineString,Polygon
from .geometry import footprint,door_zone

CHANNELS=('floor','door_use','window_band','locked_footprint','window_sill',
          'window_top','verified_door_mask','verified_window_mask')
SIZE=48


def rasterize(task,stats,size=SIZE):
    scene=task['scene'];room=scene['room'];context=task['roomConditioning']
    origin=np.asarray(task['sourceOriginXZ'],dtype=float)
    bounds=stats['bounds_translations'];xlo,zlo,xhi,zhi=bounds[0],bounds[2],bounds[3],bounds[5]
    xs=np.linspace(xlo,xhi,size);zs=np.linspace(zlo,zhi,size)
    points=[Point(float(x-origin[0]),float(z-origin[1])) for z in zs for x in xs]
    ring=Polygon(room['polygon']);grid=np.zeros((len(CHANNELS),size,size),np.float32)
    def mask(shape):return np.asarray([shape.covers(p) for p in points],dtype=np.float32).reshape(size,size)
    grid[0]=mask(ring)
    zone=door_zone(room)
    if zone is not None:grid[1]=mask(zone)
    for item in scene['items']:
        if item['locked']:grid[3]=np.maximum(grid[3],mask(footprint(item)))
    walls={w['id']:w for w in room.get('wallSegments',[])}
    doors=windows=0
    for opening in room.get('openings',[]):
        wall=walls.get(opening['wallId'])
        if not wall:continue
        a=np.asarray([wall['x1'],wall['z1']]);delta=np.asarray([wall['x2']-wall['x1'],wall['z2']-wall['z1']])
        length=np.linalg.norm(delta)
        if not length:continue
        tangent=delta/length;start=a+tangent*opening['offset'];end=start+tangent*opening['width']
        band=LineString([start,end]).buffer(.18,cap_style=2).intersection(ring.buffer(.001))
        raster=mask(band)
        if opening['kind']=='door':grid[6]=np.maximum(grid[6],raster);doors+=1
        else:
            windows+=1;grid[2]=np.maximum(grid[2],raster);grid[7]=np.maximum(grid[7],raster)
            grid[4]=np.maximum(grid[4],raster*opening['sillHeight']/room['height'])
            grid[5]=np.maximum(grid[5],raster*(opening['sillHeight']+opening['height'])/room['height'])
    metadata=np.asarray([room['width']/10,room['depth']/10,room['height']/5,
        min(doors,10)/10,min(windows,10)/10,
        float(context.get('completeOpeningCoverageVerified',False)),
        min(len(context.get('unresolvedOpeningCandidates',[])),10)/10,
        float(context.get('missingOpeningsAreNotKnownAbsent',True))],dtype=np.float32)
    return grid,metadata


def assert_condition_input(task):
    """Do not accept reference-only pose maps or supplied source graph labels."""
    if 'scene' not in task or 'roomConditioning' not in task:raise ValueError('Missing observable room context')
    if task['scene']['room']['polygon']!=task['roomConditioning']['polygon']:
        raise ValueError('Room raster and scene polygon differ')
    if task['sourceOriginXZ']!=task['roomConditioning']['sourceModelOriginXZ']:
        raise ValueError('Room/model origin mismatch')
