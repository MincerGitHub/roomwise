"""Explain finite-search failures and learn conservative access conflicts.

The continuous free-space check is used only to reject obstacle combinations.
Final delivery still goes through the application's independent acceptance.
"""
from collections import Counter
from shapely.geometry import Polygon, LineString
from shapely.ops import unary_union

from ..geometry import footprint,room_polygon,door_zone
from ..supports import elevation


def access_upper_bound(scene,target_id):
    """Allow entry through every door-zone component: a reachability upper bound.

    If a target remains unreachable in this optimistic continuous space,
    adding obstacles cannot make it reachable. This supports a smaller nogood
    than forbidding an entire scene, without relying on a grid seed changing.
    """
    room=scene['room']
    openings=[o for o in room.get('openings',[]) if o.get('kind')=='door']
    zones=[]
    if openings:
        walls={w['id']:w for w in room.get('wallSegments',[])}
        for opening in openings:
            wall=walls.get(opening['wallId'])
            if wall is None:return True  # No safe pruning proof on malformed data.
            dx,dz=wall['x2']-wall['x1'],wall['z2']-wall['z1']
            length=(dx*dx+dz*dz)**.5
            if length<=1e-8:return True
            ux,uz=dx/length,dz/length
            x,z=wall['x1']+ux*opening['offset'],wall['z1']+uz*opening['offset']
            zones.append(LineString([(x,z),(x+ux*opening['width'],z+uz*opening['width'])])
                         .buffer(.9,cap_style=2).intersection(room_polygon(room)))
    else:
        if not room.get('door'):return True
        zone=door_zone(room)
        if zone is None:return True
        zones=[zone]
    target=next((i for i in scene['items'] if i['id']==target_id),None)
    if target is None:return True
    solids=[footprint(i).buffer(.15,join_style=2) for i in scene['items']
            if i['category']!='rug' and not i.get('supportId')
            and (i['category'] not in {'wall_tv','air_conditioner','water_heater','range_hood','wall_cabinet'} or elevation(i)<1.8)]
    free=room_polygon(scene['room']).buffer(-.15).difference(unary_union(solids) if solids else Polygon())
    parts=[free] if free.geom_type=='Polygon' else [p for p in getattr(free,'geoms',[]) if p.geom_type=='Polygon']
    shape=footprint(target)
    return all(any(p.intersection(zone).area>1e-10 and p.distance(shape)<=.55+1e-9 for p in parts)
               for zone in zones)


def access_conflict(task,scene,domains,choices,validation,deadline):
    """Find an obstacle subset that still blocks a reported unreachable item."""
    import time
    errors=validation.get('base',{}).get('errors',[])
    targets=[key for e in errors if e['type']=='unreachable' for key in e['itemIds']]
    item_groups={key:j for j,d in enumerate(domains) for key in d['spec']['ids']}
    for target in targets:
        if target not in item_groups or time.perf_counter()>=deadline:break
        own=item_groups[target];retained=set(range(len(domains)))
        def reduced(indices):
            ids={key for j in indices for key in domains[j]['spec']['ids']}
            return {**scene,'items':[i for i in scene['items'] if i['id'] in ids or i.get('supportId') in ids]}
        if access_upper_bound(scene,target):continue
        # Try omitting small/movable context first. Mandatory singleton groups
        # remain in the proof but do not need a selector in the learned nogood.
        order=sorted(retained-{own},key=lambda j:len(domains[j]['options'])==1)
        for j in order:
            if time.perf_counter()>=deadline:break
            trial=retained-{j}
            if not access_upper_bound(reduced(trial),target):retained=trial
        variables=[j for j in sorted(retained) if len(domains[j]['options'])>1]
        assignments=[[choices[j] for j in variables]]
        if own in variables:
            # Eliminate the same disconnected pocket for every pose of this
            # target group under this blocker combination, not one centimetre
            # variation per CP solve. Every additional row is separately proved.
            slot=variables.index(own)
            context=reduced(retained-{own})
            for option_index,option in enumerate(domains[own]['options']):
                if option_index==choices[own]:continue
                if time.perf_counter()>=deadline:break
                ids={i['id'] for i in option}
                trial={**scene,'items':[*context['items'],*option,
                    *[i for i in scene['items'] if i.get('supportId') in ids]]}
                if not access_upper_bound(trial,target):
                    row=[choices[j] for j in variables];row[slot]=option_index;assignments.append(row)
        return {'kind':'access_obstacle_subset','targetId':target,'groupIndices':variables,
            'choices':[choices[j] for j in variables],
            'forbiddenAssignments':assignments,
            'blockingItemIds':[key for j in sorted(retained) if j!=own for key in domains[j]['spec']['ids']],
            'proof':'unreachable_even_with_continuous_space_and_all_door_zone_components',
            'wholeSceneGroups':len(domains),'proofGroups':len(retained)}
    return None


def describe_failure(task,domains,attempts,status):
    labels={i['id']:i['label'] for i in task['scene']['items']}
    empty=[{'itemIds':d['spec']['ids'],'labels':[labels[k] for k in d['spec']['ids']],
            'kind':d['spec']['kind'],'rejections':d.get('rejections',{}),
            'examples':d.get('rejectionExamples',[])} for d in domains if not d['options']]
    errors=[e for attempt in attempts for e in attempt.get('issues',[])]
    error_counts=dict(Counter(e['type'] for e in errors))
    ids=list(dict.fromkeys(k for e in errors for k in e.get('itemIds',[])))
    if empty:
        text='、'.join(empty[0]['labels'])
        blockers=list(dict.fromkeys(k for e in empty[0]['examples'] for k in e.get('itemIds',[])
            if k not in empty[0]['itemIds']))
        message=f'{text}没有找到同时满足边界、门窗和家具关系的候选位置。'
        cabinets=list(dict.fromkeys(e['cabinetId'] for e in empty[0]['examples'] if e.get('cabinetId')))
        if empty[0]['rejections'].get('cabinet_door_clearance'):
            message+='候选主要受'+('、'.join(labels.get(k,k) for k in cabinets[:2]) if cabinets else '柜体')+'的柜门前使用区限制。'
        ids=list(dict.fromkeys([*empty[0]['itemIds'],*blockers]))
        reason='empty_candidate_group'
    elif errors:
        text='、'.join(labels.get(k,k) for k in ids[:3])
        message=(f'当前尝试中，从入口无法走到{text}附近。' if 'unreachable' in error_counts else
                 f'{text}的候选组合未通过空间或使用关系检查。')
        reason='access_rejected' if 'unreachable' in error_counts else 'acceptance_rejected'
    elif status=='INFEASIBLE':
        message='已构造的家具候选位置无法同时满足占地和使用空间要求。';reason='finite_domain_infeasible'
    else:
        message='本轮搜索尚未找到通过全部检查的布局。';reason='search_incomplete'
    fixed=[i['id'] for i in task['scene']['items'] if i['locked'] or i['id'] in task.get('fixed_ids',[])]
    if fixed:message+='可检查锁定家具的位置，或调整相关布局要求。'
    return {'reason':reason,'message':message,'emptyGroups':empty,'errorCounts':error_counts,
        'itemIds':ids,'fixedItemIds':fixed,'provenGloballyInfeasible':False}
