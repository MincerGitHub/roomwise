"""Isolated training objectives for small, verified feasible developer scenes.

Footprint SAT and a 0.70 m cabinet use rectangle follow the conservative search
contract. They remain soft training proxies: component/GLB collision and final
application acceptance are authoritative. Existing experiment code is untouched.
"""
from __future__ import annotations

import torch
from torch.nn import functional as F

from .finetuning import fixed_channels, movable_loss


def estimate_clean(noisy, predicted_noise, timesteps, scheduler):
    """Exact epsilon prediction conversion, with no biased alpha floor/clipping."""
    if scheduler.config.prediction_type != "epsilon":
        raise ValueError("Learnability objective requires an epsilon scheduler")
    alpha = scheduler.alphas_cumprod.to(device=noisy.device, dtype=noisy.dtype)[timesteps]
    alpha = alpha.view(-1, 1, 1)
    if not bool(((alpha > 0) & (alpha <= 1)).all()):
        raise ValueError("Invalid diffusion alpha")
    return (noisy - (1 - alpha).sqrt() * predicted_noise) / alpha.sqrt()


def _axes(yaw):
    unit = F.normalize(yaw, dim=-1, eps=1e-6)
    default = torch.zeros_like(unit)
    default[..., 0] = 1
    unit = torch.where((yaw.square().sum(-1) > 1e-12)[..., None], unit, default)
    c, s = unit[..., 0], unit[..., 1]
    return torch.stack((c, -s), -1), torch.stack((s, c), -1)


def oriented_penetration(centers_a, half_a, yaw_a, centers_b, half_b, yaw_b):
    """Pairwise OBB penetration depth in metres using all four SAT axes.

    Inputs have shape (batch, count, 2), where yaw is (cos, sin) in the
    application's Three.js convention. Zero means disjoint or touching boxes.
    Rectangular occupancy is a conservative proxy for real mesh geometry.
    """
    ax, az = _axes(yaw_a)
    bx, bz = _axes(yaw_b)
    na, nb = centers_a.shape[1], centers_b.shape[1]
    axes = torch.stack((ax[:, :, None, :].expand(-1, -1, nb, -1),
                        az[:, :, None, :].expand(-1, -1, nb, -1),
                        bx[:, None, :, :].expand(-1, na, -1, -1),
                        bz[:, None, :, :].expand(-1, na, -1, -1)), -2)
    delta = centers_b[:, None, :, :] - centers_a[:, :, None, :]
    distance = (delta[..., None, :] * axes).sum(-1).abs()
    ra = (half_a[:, :, None, None, 0] * (axes * ax[:, :, None, None, :]).sum(-1).abs()
          + half_a[:, :, None, None, 1] * (axes * az[:, :, None, None, :]).sum(-1).abs())
    rb = (half_b[:, None, :, None, 0] * (axes * bx[:, None, :, None, :]).sum(-1).abs()
          + half_b[:, None, :, None, 1] * (axes * bz[:, None, :, None, :]).sum(-1).abs())
    return (ra + rb - distance).amin(-1).clamp_min(0.)


def signed_distance_from_mask(mask, bounds):
    """Raster SDF fallback, positive in the mask, negative outside, in metres.

    Prefer exact polygon SDFs computed during preparation. This torch-only
    fallback supports the existing 48 by 48 room raster in the model environment
    without installing Shapely/SciPy there. Constant masks have explicit values.
    """
    if mask.ndim == 3:
        mask = mask[:, None]
    if mask.ndim != 4 or mask.shape[1] != 1:
        raise ValueError("Distance mask must have shape B,1,H,W")
    b, _, h, w = mask.shape
    xlo, zlo, xhi, zhi = bounds
    xs = torch.linspace(xlo, xhi, w, dtype=mask.dtype, device=mask.device)
    zs = torch.linspace(zlo, zhi, h, dtype=mask.dtype, device=mask.device)
    zz, xx = torch.meshgrid(zs, xs, indexing="ij")
    points = torch.stack((xx, zz), -1).reshape(-1, 2)
    correction = min((xhi-xlo)/max(w-1, 1), (zhi-zlo)/max(h-1, 1))*.5
    result = torch.empty_like(mask)
    extent = ((xhi-xlo)**2+(zhi-zlo)**2)**.5
    with torch.no_grad():
        for batch_index in range(b):
            inside = mask[batch_index, 0].reshape(-1) > .5
            if inside.all():
                distance = torch.stack((points[:, 0]-xlo, xhi-points[:, 0],
                                        points[:, 1]-zlo, zhi-points[:, 1]), -1).amin(-1)
            elif not inside.any():
                distance = points.new_full((len(points),), -extent)
            else:
                distance = points.new_empty(len(points))
                for selected, sign in ((inside, 1.), (~inside, -1.)):
                    indices = selected.nonzero(as_tuple=False).flatten()
                    targets = points[~selected]
                    for chunk in indices.split(256):
                        nearest = torch.cdist(points[chunk], targets).amin(-1)
                        distance[chunk] = sign * (nearest-correction).clamp_min(0.)
            result[batch_index, 0] = distance.reshape(h, w)
    return result


def _weighted_mean(values, mask):
    weights = mask.to(values.dtype)
    return (values * weights).sum() / weights.sum().clamp_min(1.)


def geometry_losses(predicted, batch, stats, *, active=None):
    """Return differentiable floor, doorway/window, collision and cabinet terms.

    Additional batch fields:
    - floor_sdf: B,1,H,W signed metres, positive inside (optional raster fallback).
    - door_sdf: same, positive in the forbidden door-use area (optional fallback).
    - collision_mask: B,N bool; exclude rugs/unsupported surface attachments.
    - door_mask: B,N bool; use application's has_opening_doors authority/default.
    - front_sign: B,N +1/-1, from the furniture's actual front-direction metadata.
    - source_floor_y: B optional native model-frame floor Y (default 0).

    Locks, sizes, elevations and padding never gain geometry gradients. Pairs
    separated in Y, pairs with two locked objects, and diagonal pairs are omitted.
    """
    original = batch['boxes']
    known = fixed_channels(original, batch['locks'], batch['mask'])
    boxes = torch.where(known, original, predicted)
    valid = batch['mask'].bool()
    movable = valid & ~batch['locks']
    if active is not None:
        movable = movable & active[:, None]
    lo = boxes.new_tensor(stats['bounds_translations'][:3])
    hi = boxes.new_tensor(stats['bounds_translations'][3:])
    size_lo = boxes.new_tensor(stats['bounds_sizes'][:3])
    size_hi = boxes.new_tensor(stats['bounds_sizes'][3:])
    tr = (boxes[..., :3]+1)*.5*(hi-lo)+lo
    half = (original[..., 3:6]+1)*.5*(size_hi-size_lo)+size_lo
    centers = tr[..., [0, 2]]
    half_xz = half[..., [0, 2]]
    ax, az = _axes(boxes[..., 6:8])
    offsets = boxes.new_tensor([[-1.,-1.],[1.,-1.],[1.,1.],[-1.,1.],[0.,0.]])
    points_world = (centers[..., None, :] + ax[..., None, :]*half_xz[..., None, :1]*offsets[None, None, :, :1]
                    + az[..., None, :]*half_xz[..., None, 1:]*offsets[None, None, :, 1:])
    frame_lo, frame_hi = lo[[0, 2]], hi[[0, 2]]
    points = 2*(points_world-frame_lo)/(frame_hi-frame_lo)-1
    sdf = batch.get('floor_sdf')
    bounds = tuple(float(v) for v in (lo[0],lo[2],hi[0],hi[2]))
    if sdf is None:
        sdf = signed_distance_from_mask(batch['raster'][:, :1], bounds)
    signed = F.grid_sample(sdf, points, align_corners=True, padding_mode='border').squeeze(1)
    # Border sampling supplies the last known SDF; analytic overrun adds a
    # nonzero restoring gradient arbitrarily far outside the raster frame.
    frame_overrun = (F.relu(frame_lo-points_world) + F.relu(points_world-frame_hi)).sum(-1)
    outside = _weighted_mean((F.relu(-signed)+frame_overrun).square().mean(-1), movable)
    door_sdf = batch.get('door_sdf')
    if door_sdf is None:
        door_sdf = signed_distance_from_mask(batch['raster'][:, 1:2], bounds)
    forbidden = F.grid_sample(door_sdf, points, align_corners=True, padding_mode='border').squeeze(1)
    doorway = _weighted_mean(F.relu(forbidden).square().mean(-1), movable)

    occupancy = F.grid_sample(batch['raster'], points, align_corners=True, padding_mode='zeros').permute(0,2,3,1)
    floor_y = batch.get('source_floor_y', boxes.new_zeros(len(boxes)))[:, None]
    base = tr[..., 1]-half[..., 1]-floor_y
    top = tr[..., 1]+half[..., 1]-floor_y
    sill = occupancy[..., 4]*batch['room_height'][:, None, None]
    window_top = occupancy[..., 5]*batch['room_height'][:, None, None]
    vertical_window = (top[..., None] > sill+1e-6) & (base[..., None] < window_top-1e-6)
    window_mask = movable & batch.get('storage_mask', torch.zeros_like(valid)).bool()
    window = _weighted_mean((occupancy[...,2]*vertical_window.to(boxes.dtype)).mean(-1), window_mask)

    physical = valid & batch.get('collision_mask', valid).bool()
    vertical = ((tr[...,1]+half[...,1])[:, :, None] > (tr[...,1]-half[...,1])[:, None, :]+1e-6)
    vertical = vertical & ((tr[...,1]+half[...,1])[:, None, :] > (tr[...,1]-half[...,1])[:, :, None]+1e-6)
    affected = movable[:, :, None] | movable[:, None, :]
    pairs = physical[:, :, None] & physical[:, None, :] & vertical & affected
    count = boxes.shape[1]
    upper = torch.triu(torch.ones(count,count,dtype=torch.bool,device=boxes.device),diagonal=1)
    penetration = oriented_penetration(centers,half_xz,boxes[...,6:8],centers,half_xz,boxes[...,6:8])
    collision = _weighted_mean(penetration.square(), pairs & upper)

    if 'door_mask' not in batch or 'front_sign' not in batch:
        raise ValueError('Cabinet loss needs explicit door_mask and front_sign metadata')
    front = batch['front_sign'].to(boxes.dtype)
    if not bool(((front == 1) | (front == -1) | ~valid).all()):
        raise ValueError('front_sign must be +1 or -1 for valid objects')
    use_centers = centers + az*front[..., None]*(half_xz[...,1]+.35)[...,None]
    use_half = torch.stack((half_xz[...,0]+.05, torch.full_like(half_xz[...,1],.35)), -1)
    cabinet_penetration = oriented_penetration(use_centers,use_half,boxes[...,6:8],centers,half_xz,boxes[...,6:8])
    doors = valid & batch['door_mask'].bool()
    cabinet_pairs = doors[:, :, None] & physical[:, None, :] & vertical & affected & ~torch.eye(count,dtype=torch.bool,device=boxes.device)
    cabinet = _weighted_mean(cabinet_penetration.square(), cabinet_pairs)
    yaw_norm = _weighted_mean((boxes[...,6:8].norm(dim=-1)-1).square(),movable)
    return {'outside':outside,'door':doorway,'window':window,'collision':collision,'cabinet':cabinet,'yaw_norm':yaw_norm}


def loss(model, adapter, batch, stats, seed, room_enabled=True, geometry_weight=.1, max_geometry_t=500):
    """Epsilon loss plus geometry on low/mid-noise clean estimates.

    Geometry is withheld at highly noisy timesteps rather than biasing the
    clean reconstruction or hard-clipping positions and losing gradients.
    """
    rng = torch.Generator(device=batch['boxes'].device).manual_seed(seed)
    noise = torch.randn(batch['boxes'].shape,generator=rng,device=batch['boxes'].device)*batch['mask'].unsqueeze(-1)
    t = torch.randint(1,model.scheduler.config.num_train_timesteps,(len(noise),),generator=rng,device=noise.device)
    noisy = model.scheduler.add_noise(batch['boxes'],noise,t)*batch['mask'].unsqueeze(-1)
    with adapter.conditioned(batch,room_enabled=room_enabled):
        prediction = model.network(noisy,batch['objects'],batch['edges'],batch['features'],t,mask=batch['mask'],cfg_scale=1.)
    supervision = batch.get('supervision_mask',batch['mask']).to(batch['mask'].dtype)*batch['mask']
    denoise = movable_loss(prediction,noise,supervision,batch['locks'])
    predicted_clean = estimate_clean(noisy,prediction,t,model.scheduler)
    parts = geometry_losses(predicted_clean,batch,stats,active=t <= max_geometry_t)
    regularizer = parts['outside']+parts['door']+parts['window']+parts['collision']+parts['cabinet']+.05*parts['yaw_norm']
    total = denoise+geometry_weight*regularizer
    return total,{'noise':denoise,'total':total,**parts,'geometry_active_fraction':(t<=max_geometry_t).to(noise.dtype).mean()}
