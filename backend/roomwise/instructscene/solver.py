"""Finite functional-group domains selected by CP-SAT. Adapted from v4 trials.

Rotated candidates use exact polygon intersections with conservative full footprints. Final application and use-space
checks remain authoritative. No feasibility witnesses or raw datasets read here.
"""
from copy import deepcopy
from collections import Counter
import math
import time
import random
from itertools import islice

import numpy as np

from .contract import (accept,functional_check,groups_for,local_position,movement,
                    placement_errors,partial_requirements)
from roomwise.geometry import (footprint,cabinet_door_clearance_zone,assert_invariants,
    room_polygon,door_zone,storage_window_conflicts,cabinet_door_clearance_conflicts)
from roomwise.bedside_constraints import bedside_placements, bed_placements_for_locked_stands
from roomwise.supports import separated_vertically
from roomwise.layout_templates import _group_positions, _anchor_positions
from roomwise.bedside_constraints import bedside_assignments
from roomwise.functional_constraints import front_sign, front_rotation, functional_profile
from .adaptation import complete_scene
from .quality import design_quality,prefers_wall,wall_support
from .search_feedback import access_conflict,describe_failure


def pose_key(group):
    return tuple((i['id'], *(round(i[k], 6) for k in ('x','z','rotation'))) for i in group)


def engineering_costs(task,options,deadline=None):
    costs=[]
    for group in options:
        if deadline is not None and time.perf_counter()>=deadline:
            raise TimeoutError('Engineering ranking reached the shared deadline')
        ids={i['id'] for i in group}
        local=complete_scene(task,group)
        local['items']=[i for i in local['items'] if i['id'] in ids or i.get('supportId') in ids]
        local['preferences']=[p for p in local.get('preferences',[]) if p['itemId'] in ids
            and (not p.get('targetId') or p['targetId'] in ids)]
        costs.append(round(design_quality(local)['penalty']*100000))
    return costs


def merge_domains(task, baseline, additional,deadline=None):
    """Retain every baseline option; append up to one bounded model domain.

    The baseline is never re-ranked or truncated out of the feasible set.
    Local engineering preferences rank choices; full-scene acceptance and
    quality still decide which delivered scene to use.
    """
    if [d['spec'] for d in baseline] != [d['spec'] for d in additional]:
        raise ValueError('Cannot merge different functional groups')
    merged=[]
    for base,extra in zip(baseline,additional):
        options=deepcopy(base['options']);keys={pose_key(g) for g in options}
        sources=['input']*len(options)
        for group in extra['options']:
            key=pose_key(group)
            if key not in keys:
                keys.add(key);options.append(deepcopy(group));sources.append('model_added')
        costs=engineering_costs(task,options,deadline)
        merged.append({'spec':deepcopy(base['spec']),'options':options,'costs':costs,
                       'sources':sources,'baseline_options':len(base['options']),
                       'raw_options':len(options),
                       'rejections':dict(Counter(base.get('rejections',{}))+Counter(extra.get('rejections',{}))),
                       'rejectionExamples':[*base.get('rejectionExamples',[]),*extra.get('rejectionExamples',[])][:8]})
    return merged


def group_variants(spec,anchor,by_id,task):
    if spec['kind']=='single':return [[anchor]]
    children=[by_id[k] for k in spec['ids'][1:]]
    fixed=set(task.get('fixed_ids',[]))
    if spec['kind']=='lounge' and (children[0]['locked'] or children[0]['id'] in task.get('fixed_ids', [])):
        # A locked companion is an anchor, never regenerated from the sofa.
        # Unary and shared function checks still decide if this pair is usable.
        return [[anchor,deepcopy(children[0])]]
    if spec['kind']=='work' or (spec['kind']=='bed' and any(i['category']=='floor_lamp' for i in children)):
        kind='table' if spec['kind']=='work' else 'bed'
        protected=[{**i,'locked':True} if i['id'] in fixed else i for i in children]
        groups=list(islice(_group_positions(anchor,protected,kind,task['scene']['room'],bedside_assignments(task['scene'])),18))
        return [[by_id[i['id']] if i['id'] in fixed else i for i in group] for group in groups]
    if spec['kind']=='bed':
        # For two stands choose opposite sides; both arrangements are available.
        configurations=[]
        for side in ['left','right']:
            partial=[[anchor]]
            index=0
            for child in children:
                if child['locked'] or child['id'] in fixed:
                    partial=[[*p,deepcopy(child)] for p in partial]
                    continue
                which=side if index==0 else ('right' if side=='left' else 'left')
                index+=1
                options=list(bedside_placements(child,anchor,which))
                # Three representative gap/alignment choices keep domains bounded.
                options=[options[j] for j in [0,3,6] if j<len(options)]
                partial=[[*p,c] for p in partial for c in options][:9]
            configurations.extend(partial)
        return configurations
    child=children[0];variants=[]
    gaps=[.12,.25,.4] if spec['kind']=='work' else [.35,.5,.6]
    for gap in gaps:
        x,z=local_position(anchor,0,anchor['depth']/2+child['depth']/2+gap)
        variants.append([anchor,{**child,'x':x,'z':z,
                                  'rotation':(anchor['rotation']+(180 if spec['kind']=='work' else 0))%360}])
    return variants


def locked_lounge_anchors(anchor,companion):
    """Invert the exact sofa/coffee relation around an immutable companion."""
    for rotation in dict.fromkeys([anchor['rotation'],companion['rotation'],0.,90.,180.,270.]):
        pose={**anchor,'rotation':rotation}
        angle=math.radians(front_rotation(pose))
        forward=np.asarray([math.sin(angle),math.cos(angle)])
        right=np.asarray([math.cos(angle),-math.sin(angle)])
        for gap in (.35,.5,.6):
            distance=anchor['depth']/2+companion['depth']/2+gap
            for lateral in (0.,-.15,.15):
                position=np.asarray([companion['x'],companion['z']])-forward*distance-right*lateral
                yield {**pose,'x':float(position[0]),'z':float(position[1])}


def unary_ok(task,group):
    return not group_rejections(task,group)


def group_rejections(task,group):
    if not partial_requirements(task, group):
        return [{'type':'declared_or_bedside_relation','itemIds':[i['id'] for i in group]}]
    ids={i['id'] for i in group}
    completed=complete_scene(task,group)
    physical=[i for i in completed['items'] if i['id'] in ids or i.get('supportId') in ids]
    fixed_ids=set(task.get('fixed_ids',[]))|{i['id'] for i in task['scene']['items'] if i['locked']}
    context=[i for i in task['scene']['items'] if (i['id'] in fixed_ids or i.get('supportId') in fixed_ids)
             and i['id'] not in {p['id'] for p in physical}]
    for index,item in enumerate(physical):
        others=[*context,*physical[:index]]
        if placement_errors(item,task['scene']['room'],others):
            room=task['scene']['room'];fp=footprint(item)
            if not room_polygon(room).buffer(1e-6).covers(fp):kind='out_of_bounds';ids=[item['id']]
            elif item.get('y',0)+item['height']>room['height']+1e-6:kind='height';ids=[item['id']]
            elif storage_window_conflicts(item,room):kind='window_blocked';ids=[item['id']]
            elif door_zone(room) is not None and fp.intersection(door_zone(room)).area>1e-6:kind='door';ids=[item['id']]
            else:
                blocker=next((o for o in others if cabinet_door_clearance_conflicts(item,o)
                    or cabinet_door_clearance_conflicts(o,item)),None)
                if blocker:
                    return [{'type':'cabinet_door_clearance','itemIds':[item['id'],blocker['id']],
                        'cabinetId':item['id'] if cabinet_door_clearance_conflicts(item,blocker) else blocker['id']}]
                else:
                    blocker=next((o for o in others if not separated_vertically(item,o) and
                        fp.intersection(footprint(o)).area>1e-6),None)
                    kind='collision' if blocker else 'placement';ids=[item['id']]+([blocker['id']] if blocker else [])
            return [{'type':kind,'itemIds':ids}]
    original={i['id']:i for i in task['scene']['items']}
    for item in group:
        if (item['locked'] or item['id'] in task.get('fixed_ids', [])) and any(abs(item[k]-original[item['id']][k])>1e-6 for k in ['x','z','rotation']):
            return [{'type':'fixed_pose','itemIds':[item['id']]}]
    return []


def tight_bed_groups(spec,by_id,task):
    """Bounded fallback at actual group bounds, including quarter-turn stands.

    This expands the candidate set only. Bedside gaps, explicit sides, locks,
    cabinet opening space and independent acceptance keep their existing rules.
    """
    if spec['kind']!='bed':return
    from itertools import product
    members=[by_id[k] for k in spec['ids']];bed=members[0];children=members[1:]
    fixed=set(task.get('fixed_ids',[]))
    if any(i['category']!='nightstand' for i in children):return
    frozen=lambda i:i['locked'] or i['id'] in fixed
    movable=[i for i in children if not frozen(i)]
    if len(movable)>2:return
    # A fixed bed still permits quarter-turn bedside tables. A fixed bedside
    # table anchors the bed without changing its own flag or pose.
    if frozen(bed) or any(frozen(i) for i in children):
        anchors=[bed] if frozen(bed) else bed_placements_for_locked_stands(bed,[i for i in children if frozen(i)])
        for anchor in anchors:
            for side in (-1,1):
                for turns in product((0.,90.),repeat=len(movable)):
                    for gap in (.03,.08,0.):
                        for alignment in (.08,-.08,.25):
                            group=[anchor];index=0
                            for child in children:
                                if frozen(child):group.append(deepcopy(child));continue
                                turn=turns[index]
                                cross,along=(child['width'],child['depth']) if turn==0. else (child['depth'],child['width'])
                                x,z=local_position(anchor,side*(1 if index==0 else -1)*(bed['width']/2+cross/2+gap),
                                    -bed['depth']/2+along/2+alignment)
                                group.append({**child,'x':x,'z':z,'rotation':(anchor['rotation']+turn)%360})
                                index+=1
                            yield group
        return
    if len(children)>2:return
    room=task['scene']['room']
    for rotation in (0.,90.,180.,270.):
        anchor={**bed,'x':0.,'z':0.,'rotation':rotation}
        for side in (-1,1):
            for turns in product((0.,90.),repeat=len(children)):
                for gap in (.03,.08,0.):
                    for alignment in (.08,-.08,.25):
                        group=[anchor]
                        for j,(child,turn) in enumerate(zip(children,turns)):
                            cross,along=(child['width'],child['depth']) if turn==0. else (child['depth'],child['width'])
                            x,z=local_position(anchor,side*(1 if j==0 else -1)*(bed['width']/2+cross/2+gap),
                                               -bed['depth']/2+along/2+alignment)
                            group.append({**child,'x':x,'z':z,'rotation':(rotation+turn)%360})
                        bounds=[footprint(i).bounds for i in group]
                        lo_x=min(b[0] for b in bounds);hi_x=max(b[2] for b in bounds)
                        lo_z=min(b[1] for b in bounds);hi_z=max(b[3] for b in bounds)
                        if hi_x-lo_x>room['width'] or hi_z-lo_z>room['depth']:continue
                        # Corners and midpoints of the translation rectangle
                        # cover narrow pockets that the .6m anchor grid misses.
                        xs=[-lo_x+.002,room['width']-hi_x-.002,(room['width']-hi_x-lo_x)/2]
                        zs=[-lo_z+.002,room['depth']-hi_z-.002,(room['depth']-hi_z-lo_z)/2]
                        for dx in xs:
                            for dz in zs:yield [{**i,'x':i['x']+dx,'z':i['z']+dz} for i in group]


def tight_single_groups(spec,by_id,task):
    """Search room edges at bounded spacing when coarse anchors found nothing."""
    if spec['kind']!='single':return
    item=by_id[spec['ids'][0]]
    if item['locked'] or item['id'] in task.get('fixed_ids',[]):return
    room=task['scene']['room']
    for rotation in (0.,90.,180.,270.):
        hx=(item['width'] if rotation%180==0 else item['depth'])/2
        hz=(item['depth'] if rotation%180==0 else item['width'])/2
        if 2*hx>room['width'] or 2*hz>room['depth']:continue
        xs=[hx+.03,room['width']-hx-.03]
        zs=[hz+.03,room['depth']-hz-.03]
        for x in xs:
            for z in np.arange(hz+.03,room['depth']-hz-.029,.12):
                yield [{**item,'x':float(x),'z':float(z),'rotation':rotation}]
        for z in zs:
            for x in np.arange(hx+.03,room['width']-hx-.029,.12):
                yield [{**item,'x':float(x),'z':float(z),'rotation':rotation}]


def build_domains(task,proposal,*,limit=96,deadline=None,expanded=False):
    started=time.perf_counter();by_id={i['id']:i for i in proposal['items']}
    original_by_id={i['id']:i for i in task['scene']['items']}
    result=[]
    for spec in groups_for(task):
        if deadline is not None and time.perf_counter()>=deadline:raise TimeoutError('候选构造已达到总预算')
        anchor=by_id[spec['ids'][0]];options=[];seen=set();rejections=Counter();examples={};fallback_checks=0
        def add(group):
            key=tuple(round(i[k],4) for i in group for k in ['x','z','rotation'])
            if key in seen:return
            seen.add(key)
            partial_task={**task,'functional_groups':[] if spec['kind']=='single' else [spec]}
            partial_scene={**proposal,'items':group}
            errors=group_rejections(task,group)
            if not errors and not functional_check(partial_task,partial_scene)['satisfied']:
                errors=[{'type':'functional_group','itemIds':spec['ids']}]
            if errors:
                for e in errors:
                    kind=e.get('type','placement');rejections[kind]+=1
                    examples.setdefault(kind,e)
            else:options.append(group)
        add([deepcopy(by_id[k]) for k in spec['ids']])
        add([deepcopy(original_by_id[k]) for k in spec['ids']])
        anchors=[deepcopy(anchor)]
        anchors.append(deepcopy(original_by_id[anchor['id']]))
        room=task['scene']['room']
        if not anchor['locked'] and anchor['id'] not in task.get('fixed_ids', []):
            if prefers_wall(anchor,task['scene']):
                from roomwise.generator import _wall_placements
                # Give every actual wall a place in the bounded anchor pool.
                # Doors/windows are checked by unary geometry and backing score.
                walls={}
                for pose in _wall_placements(anchor,room,{},random.Random(task.get('seed',42))):
                    if anchor['category'] not in {'double_bed','single_bed','kids_bed'} and front_sign(anchor)<0:
                        pose={**pose,'rotation':(pose['rotation']+180)%360}
                    walls.setdefault(round(pose['rotation'],3),[]).append(pose)
                for poses in walls.values():
                    poses.sort(key=lambda p:(not wall_support(p,room)['satisfied'],
                        math.hypot(p['x']-anchor['x'],p['z']-anchor['z'])))
                for index in range(8):
                    for poses in walls.values():
                        if index<len(poses):anchors.append(poses[index])
            if spec['kind']=='lounge':
                companion=by_id[spec['ids'][1]]
                if companion['locked'] or companion['id'] in task.get('fixed_ids', []):
                    anchors.extend(locked_lounge_anchors(anchor,companion))
            kind='table' if spec['kind']=='work' else 'bed' if spec['kind']=='bed' else 'other'
            anchors.extend(islice(_anchor_positions(anchor,[by_id[k] for k in spec['ids'][1:]],kind,
                                          task['scene'],random.Random(task.get('seed',42))),160))
            if spec['kind']=='bed':
                locked_stands=[by_id[k] for k in spec['ids'][1:]
                    if by_id[k]['locked'] or k in task.get('fixed_ids',[])]
                anchors.extend(bed_placements_for_locked_stands(anchor,locked_stands))
            for rotation in [0.,90.,180.,270.]:
                r=math.radians(rotation);hx=(abs(math.cos(r))*anchor['width']+abs(math.sin(r))*anchor['depth'])/2
                hz=(abs(math.sin(r))*anchor['width']+abs(math.cos(r))*anchor['depth'])/2
                # Wall-adjacent and broad room coverage, independent of witness.
                xs=sorted(set([hx+.12,room['width']-hx-.12,anchor['x'],*np.arange(hx+.12,room['width']-hx,.6)]))
                zs=sorted(set([hz+.12,room['depth']-hz-.12,anchor['z'],*np.arange(hz+.12,room['depth']-hz,.6)]))
                for x in xs:
                    for z in zs:anchors.append({**anchor,'x':float(x),'z':float(z),'rotation':rotation})
        # Repeated current/model/wall/grid anchors otherwise repeat expensive
        # group generation and declared-profile checks for the same pose.
        unique_anchors={}
        for a in anchors:
            unique_anchors.setdefault(tuple(round(a[k],4) for k in ('x','z','rotation')),a)
        anchor_pool=list(unique_anchors.values())
        if len(anchor_pool)>160:
            # Keep request-specific anchors first, then sample the full room
            # and all cardinal turns. Dense equivalent grids must not consume
            # the entire wall budget before the constraint solver starts.
            tail=anchor_pool[32:]
            anchor_pool=anchor_pool[:32]+[tail[int(j)] for j in np.linspace(0,len(tail)-1,128,dtype=int)]
        if expanded and not anchor['locked'] and anchor['id'] not in task.get('fixed_ids',[]):
            from .coverage import extra_anchors
            added_keys={tuple(round(p[k],4) for k in ('x','z','rotation')) for p in anchor_pool}
            for pose in extra_anchors(anchor,room,task.get('seed',42),deadline=deadline):
                if deadline is not None and time.perf_counter()>=deadline:raise TimeoutError('扩展候选达到总预算')
                key=tuple(round(pose[k],4) for k in ('x','z','rotation'))
                if key not in added_keys:anchor_pool.append(pose);added_keys.add(key)
        for a in anchor_pool:
            if deadline is not None and time.perf_counter()>=deadline:raise TimeoutError('候选构造已达到总预算')
            for group in group_variants(spec,a,by_id,task):add(group)
        if not options:
            fallback=tight_bed_groups(spec,by_id,task) if spec['kind']=='bed' else tight_single_groups(spec,by_id,task)
            for group in fallback:
                if deadline is not None and time.perf_counter()>=deadline:raise TimeoutError('候选构造已达到总预算')
                add(group);fallback_checks+=1
                if fallback_checks>=3000 or len(options)>=limit:break
        def cost(group):
            return sum(math.hypot(i['x']-by_id[i['id']]['x'],i['z']-by_id[i['id']]['z'])
                       +.002*abs((i['rotation']-by_id[i['id']]['rotation']+180)%360-180) for i in group)
        options.sort(key=cost)
        # Mix nearby low-cost with evenly spaced domain coverage; retain a
        # representative of each cardinal orientation before filling remainder.
        design_cost=engineering_costs(task,options,deadline)
        ranked=sorted(range(len(options)),key=lambda j:design_cost[j])
        # Preserve both good design anchors and movement-nearby coverage.
        chosen=[options[j] for j in ranked[:min(24,limit)]];chosen_keys={id(x) for x in chosen}
        for option in options[:min(24,limit)]:
            if len(chosen)<limit and id(option) not in chosen_keys:
                chosen.append(option);chosen_keys.add(id(option))
        tail=[option for option in options if id(option) not in chosen_keys]
        if tail:
            for index in np.linspace(0,len(tail)-1,max(0,limit-len(chosen)),dtype=int):
                option=tail[int(index)]
                if id(option) not in chosen_keys:chosen.append(option);chosen_keys.add(id(option))
        result.append({'spec':spec,'options':chosen[:limit],'raw_options':len(options),
                       'costs':[int(round(cost(g)*1000)) for g in chosen[:limit]],
                       'rejections':dict(rejections),'rejectionExamples':list(examples.values())[:6],
                       'checkedPoses':len(seen),'tightFallbackChecks':fallback_checks})
    return result,{'seconds':time.perf_counter()-started,'sizes':[len(d['options']) for d in result],
                   'raw_sizes':[d['raw_options'] for d in result],'cap_per_group':limit,
                   'groups':[{'itemIds':d['spec']['ids'],'kind':d['spec']['kind'],'size':len(d['options']),
                              'checkedPoses':d['checkedPoses'],'rejections':d['rejections'],
                              'tightFallbackChecks':d['tightFallbackChecks']} for d in result]}


def make_scene(task,proposal,selected):
    items={i['id']:i for group in selected for i in group}
    scene=complete_scene(task,list(items.values()))
    assert_invariants(task['scene'],scene)
    return scene


def cp_solve(task,proposal,domains,seconds=3.):
    from ortools.sat.python import cp_model
    start=time.perf_counter();deadline=start+seconds
    if not all(d['options'] for d in domains):
        return {'accepted':False,'scene':None,'status':'empty_candidate_domain','seconds':time.perf_counter()-start,
                'failure':describe_failure(task,domains,[],'empty_candidate_domain')}
    model=cp_model.CpModel();selectors=[]
    def var(name, values):
        return model.new_int_var(min(values), max(values), name)
    for g, domain in enumerate(domains):
        selectors.append(model.new_int_var(0, len(domain['options'])-1, f'choice{g}'))
    from .polygon_conflicts import add_polygon_conflicts, add_bed_access_choices
    try:
        conflict_encoding = add_polygon_conflicts(model, selectors, domains, deadline)
        conflict_encoding.update(add_bed_access_choices(model, selectors, domains, task, deadline))
    except TimeoutError:
        return {'accepted':False,'scene':None,'status':'encoding_budget_exhausted',
                'seconds':time.perf_counter()-start,
                'failure':describe_failure(task,domains,[],'encoding_budget_exhausted')}
    costs=[]
    for j,d in enumerate(domains):
        cost=var(f'cost{j}',d['costs']);model.add_element(selectors[j],d['costs'],cost);costs.append(cost)
    model.minimize(sum(costs))
    solver=cp_model.CpSolver();solver.parameters.num_search_workers=1;solver.parameters.random_seed=task.get('seed', 883)
    # Obtain a quick incumbent, then improve within a bounded slice. Always
    # retain the best fully revalidated scene, including if a later solve times out.
    attempts=[];answer=None;best_quality=float('inf');selected_choices=[]
    status='NOT_STARTED';seen=set();rounds=[];cuts=[];cut_keys=set();fixed_access_conflict=False
    class Solutions(cp_model.CpSolverSolutionCallback):
        def __init__(self):
            super().__init__();self.rows=[]
        def on_solution_callback(self):
            choices=tuple(self.value(v) for v in selectors)
            self.rows.append((self.objective_value,choices))
            self.rows=sorted(set(self.rows))[:6]
    optimization_deadline=min(deadline,time.perf_counter()+6.)
    for stage in range(12):
        if stage>=3 and answer is not None:break
        remaining=optimization_deadline-time.perf_counter()
        if remaining<.15:break
        solver.parameters.stop_after_first_solution=stage==0
        solver.parameters.max_time_in_seconds=max(.01,min(1.5,remaining*.55) if stage==0 else remaining*.65)
        collected=Solutions()
        state=solver.solve(model,collected);status=solver.status_name(state)
        rounds.append({'stage':'first_feasible' if stage==0 else 'improve',
                       'status':status,'solutions':len(collected.rows)})
        for _,choices in collected.rows:
            if choices in seen or time.perf_counter()>=deadline:continue
            seen.add(choices)
            scene=make_scene(task,proposal,[d['options'][c] for d,c in zip(domains,choices)])
            validation=accept(task,scene)
            quality=design_quality(scene)['penalty'] if validation['accepted'] else None
            attempts.append({'choices':list(choices),'final_accepted':validation['accepted'],
                'designPenalty':quality,'base_errors':[e['type'] for e in validation['base']['errors']],
                'issues':[*validation['base']['errors'],
                    *[{'type':'declared_use_space','kind':c['kind'],'itemIds':c['itemIds'],
                        'message':c['message']} for c in validation['base'].get('checks',{}).get('functionalSpaces',{}).get('unsatisfied',[])]],
                'functional':validation['functional'],
                'validationWithinBudget':time.perf_counter()<deadline})
            if time.perf_counter()>=deadline:
                break
            if validation['accepted'] and quality<best_quality:
                answer,best_quality,selected_choices=scene,quality,list(choices)
            elif not validation['accepted']:
                cut=access_conflict(task,scene,domains,choices,validation,optimization_deadline)
                if cut is not None:
                    cut_key=tuple(zip(cut['groupIndices'],cut['choices']))
                    if cut_key not in cut_keys:
                        cut_keys.add(cut_key);cuts.append(cut)
                        if cut['groupIndices']:
                            model.add_forbidden_assignments([selectors[j] for j in cut['groupIndices']],cut['forbiddenAssignments'])
                        else:fixed_access_conflict=True
                # Always exclude this exact rejected combination as well.
                model.add_forbidden_assignments(selectors,[choices])
        if stage>0 and selected_choices:
            model.add_forbidden_assignments(selectors,[selected_choices])
        if state==cp_model.INFEASIBLE or fixed_access_conflict:break
    return {'accepted':answer is not None,'scene':answer,
            'status':'FEASIBLE' if answer and status not in {'OPTIMAL','FEASIBLE'} else status,
            'lastSearchStatus':status,
            'seconds':time.perf_counter()-start,'attempts':attempts,'branches':solver.num_branches if status!='NOT_STARTED' else 0,
            'selectedChoices':selected_choices,'optimizationRounds':rounds,
            'conflictEncoding':conflict_encoding,
            'accessConflictCuts':cuts,
            'failure':None if answer is not None else describe_failure(task,domains,attempts,status),
            'designPenalty':best_quality if answer else None,
            'movement':movement(proposal,answer) if answer else None,
            'note':'CP status only concerns the finite candidate model; room/use-space full acceptance checked separately.'}
