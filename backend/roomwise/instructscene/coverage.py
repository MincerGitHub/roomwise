"""Bounded extra room-aligned anchors for the no-model experiment only."""
import math
import random
import time
import numpy as np

from ..generator import _wall_placements
from ..geometry import room_polygon
from ..functional_constraints import front_sign


def extra_anchors(item,room,seed,deadline=None):
    def check():
        if deadline is not None and time.perf_counter()>=deadline:
            raise TimeoutError('扩展候选达到总预算')
    check()
    walls=[]
    for pose in _wall_placements(item,room,{},random.Random(seed)):
        check();walls.append(pose)
    # Keep full coverage of wall directions, projecting from every real segment.
    if len(walls)>160:walls=[walls[int(k)] for k in np.linspace(0,len(walls)-1,160,dtype=int)]
    for pose in walls:
        if item['category'] not in {'double_bed','single_bed','kids_bed'} and front_sign(item)<0:
            pose={**pose,'rotation':(pose['rotation']+180)%360}
        yield pose
    polygon=room_polygon(room);directions={0.,90.,180.,270.}
    for start,end in zip(polygon.exterior.coords[:-1],polygon.exterior.coords[1:]):
        check()
        dx,dz=end[0]-start[0],end[1]-start[1]
        if math.hypot(dx,dz)<.05:continue
        angle=math.degrees(math.atan2(-dz,dx))%360
        directions.update([round(angle,5),round((angle+90)%360,5),round((angle+180)%360,5),round((angle+270)%360,5)])
    grids=[]
    for angle in sorted(directions):
        check()
        a=math.radians(angle);right=(math.cos(a),-math.sin(a));front=(math.sin(a),math.cos(a))
        projected=[(x*right[0]+z*right[1],x*front[0]+z*front[1]) for x,z in polygon.exterior.coords[:-1]]
        xs=np.arange(min(p[0] for p in projected)+item['width']/2+.02,
                     max(p[0] for p in projected)-item['width']/2-.019,.25)
        zs=np.arange(min(p[1] for p in projected)+item['depth']/2+.02,
                     max(p[1] for p in projected)-item['depth']/2-.019,.25)
        # Retain only coordinate axes; never materialize the Cartesian grid.
        if len(xs) and len(zs):grids.append((angle,right,front,xs,zs))
    # Round-robin directions, with evenly spaced positions across each grid.
    remaining=240;allocation=max(1,240//max(1,len(grids)))
    for angle,right,front,xs,zs in grids:
        check()
        if remaining<=0:break
        size=len(xs)*len(zs)
        indices=np.linspace(0,size-1,min(allocation,size,remaining),dtype=int)
        for index in indices:
            check();row,column=divmod(int(index),len(zs));x,z=xs[row],zs[column]
            yield {**item,'x':float(right[0]*x+front[0]*z),'z':float(right[1]*x+front[1]*z),'rotation':angle}
            remaining-=1
