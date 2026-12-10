"""Research objective aligned to declared bedside and rectangular clearance rules.

The existing loss, raster encoder, sampler and acceptance code are preserved.
Clearance rectangles come from the actual application regions, including wall
thickness. Full OBB tests avoid the old five-point window/door sampling holes.
These remain soft objectives; independent application acceptance is decisive.
"""
import torch
from torch.nn import functional as F

from .finetuning import fixed_channels, movable_loss
from .learnability_loss import estimate_clean, geometry_losses as previous_geometry, oriented_penetration, _axes, _weighted_mean


def physical_boxes(predicted, batch, stats):
    known = fixed_channels(batch['boxes'], batch['locks'], batch['mask'])
    boxes = torch.where(known, batch['boxes'], predicted)
    lo = boxes.new_tensor(stats['bounds_translations'][:3]); hi = boxes.new_tensor(stats['bounds_translations'][3:])
    slo = boxes.new_tensor(stats['bounds_sizes'][:3]); shi = boxes.new_tensor(stats['bounds_sizes'][3:])
    centers = (boxes[..., :3] + 1) * .5 * (hi - lo) + lo
    half = (batch['boxes'][..., 3:6] + 1) * .5 * (shi - slo) + slo
    return boxes, centers, half


def geometry_losses(predicted, batch, stats, *, active=None):
    parts = previous_geometry(predicted, batch, stats, active=active)
    boxes, centers, half = physical_boxes(predicted, batch, stats)
    valid = batch['mask'].bool()
    movable = valid & ~batch['locks']
    if active is not None:
        movable = movable & active[:, None]
    zero = boxes.sum() * 0.
    for kind in ('door', 'window'):
        regions = batch[kind + '_rectangles']
        if regions.shape[1] == 0:
            parts[kind] = zero
            continue
        penetration = oriented_penetration(centers[..., [0, 2]], half[..., [0, 2]], boxes[..., 6:8],
            regions[..., :2], regions[..., 2:4], regions[..., 4:6])
        region_mask = batch.get(kind + '_region_mask', torch.ones_like(regions[..., 0], dtype=torch.bool))
        mask = movable[:, :, None] & region_mask[:, None, :]
        if kind == 'window':
            floor = batch.get('source_floor_y', centers.new_zeros(len(boxes)))[:, None]
            bottom = centers[..., 1] - half[..., 1] - floor
            top = centers[..., 1] + half[..., 1] - floor
            vertical = (top[:, :, None] > regions[:, None, :, 6] + 1e-6) & (bottom[:, :, None] < regions[:, None, :, 7] - 1e-6)
            mask = mask & batch['storage_mask'][:, :, None].bool() & vertical
        parts[kind] = _weighted_mean(penetration.square(), mask)
    relations = batch['bedside_pairs']
    if relations.shape[1] == 0:
        parts['bedside'] = zero
        return parts
    batch_index = torch.arange(len(boxes), device=boxes.device)[:, None]
    stand, bed, side = relations.unbind(-1)
    stand_center, bed_center = centers[batch_index, stand][..., [0, 2]], centers[batch_index, bed][..., [0, 2]]
    stand_half, bed_half = half[batch_index, stand][..., [0, 2]], half[batch_index, bed][..., [0, 2]]
    sx, sz = _axes(boxes[batch_index, stand][..., 6:8])
    bx, bz = _axes(boxes[batch_index, bed][..., 6:8])
    delta = stand_center - bed_center
    local_x = (delta * bx).sum(-1); local_z = (delta * bz).sum(-1)
    projected_x = (sx * bx).sum(-1).abs() * stand_half[..., 0] + (sz * bx).sum(-1).abs() * stand_half[..., 1]
    projected_z = (sx * bz).sum(-1).abs() * stand_half[..., 0] + (sz * bz).sum(-1).abs() * stand_half[..., 1]
    gap = local_x.abs() - bed_half[..., 0] - projected_x
    desired_z = -bed_half[..., 1] + projected_z + .08
    value = F.relu(-gap).square() + F.relu(gap - .35).square() + F.relu((local_z - desired_z).abs() - .30).square()
    value = value + torch.where(side != 0, F.relu(-side.to(boxes.dtype) * local_x).square(), torch.zeros_like(value))
    relation_mask = (valid[batch_index, stand] & valid[batch_index, bed]
        & (movable[batch_index, stand] | movable[batch_index, bed]))
    relation_mask = relation_mask & batch.get('bedside_pair_mask', torch.ones_like(side, dtype=torch.bool))
    parts['bedside'] = _weighted_mean(value, relation_mask)
    return parts


def loss(model, adapter, batch, stats, seed, room_enabled=True, geometry_weight=.1, max_geometry_t=500):
    rng = torch.Generator(device=batch['boxes'].device).manual_seed(seed)
    noise = torch.randn(batch['boxes'].shape, generator=rng, device=batch['boxes'].device) * batch['mask'].unsqueeze(-1)
    t = torch.randint(1, model.scheduler.config.num_train_timesteps, (len(noise),), generator=rng, device=noise.device)
    noisy = model.scheduler.add_noise(batch['boxes'], noise, t) * batch['mask'].unsqueeze(-1)
    with adapter.conditioned(batch, room_enabled=room_enabled):
        prediction = model.network(noisy, batch['objects'], batch['edges'], batch['features'], t, mask=batch['mask'], cfg_scale=1.)
    supervision = batch.get('supervision_mask', batch['mask']).to(batch['mask'].dtype) * batch['mask']
    denoise = movable_loss(prediction, noise, supervision, batch['locks'])
    clean = estimate_clean(noisy, prediction, t, model.scheduler)
    parts = geometry_losses(clean, batch, stats, active=t <= max_geometry_t)
    regularizer = sum(parts[k] for k in ('outside', 'door', 'window', 'collision', 'cabinet', 'bedside')) + .05 * parts['yaw_norm']
    total = denoise + geometry_weight * regularizer
    return total, {'noise': denoise, 'total': total, **parts,
                   'geometry_active_fraction': (t <= max_geometry_t).to(noise.dtype).mean()}
