"""Small, actual pretrained graph-to-layout trial, without asset rendering.

Stage-one text graph generation is intentionally outside this controlled trial.
All states are loaded strictly; random initialization cannot substitute weights.
"""
from __future__ import annotations

import os
import hashlib
import io
import json
import math
from pathlib import Path
import pickle
import sys
import types

import numpy as np
import torch

ROOT = Path(os.environ['ROOMWISE_INSTRUCTSCENE_ROOT']).resolve()
RES = ROOT/'resources'
sys.path.insert(0,str(ROOT/'upstream'))
# Avoid optional dataset/rendering imports when loading the actual numeric core.
utils=types.ModuleType('src.utils')
utils.__path__=[str(ROOT/'upstream/src/utils')]
sys.modules['src.utils']=utils
from src.models.sg2sc_diffusion import Sg2ScDiffusion
from src.models.objfeat_vqvae import ObjectFeatureVQVAE

CHECKPOINTS = {
    'bedroom_sg2scdiffusion_objfeat_epoch_01999.pth': '1ba66bad5b1e158681c0d251bbcdeadd305a0e666a6b71ac764d691dc3a950d0',
    'threedfront_objfeat_vqvae_epoch_01999.pth': 'e1c577fd55681138c7191394db5113cedcb4da5ffab2eac7272d399c33bb9cb4',
}

PREDICATES=['above','left of','in front of','closely left of','closely in front of',
            'below','right of','behind','closely right of','closely behind']


class DataOnlyUnpickler(pickle.Unpickler):
    def find_class(self,module,name):
        allowed={('numpy.core.multiarray','scalar'):np.core.multiarray.scalar,
                 ('numpy','dtype'):np.dtype}
        if (module,name) not in allowed:
            raise pickle.UnpicklingError(f'Unexpected global: {module}.{name}')
        return allowed[(module,name)]


def read_pickle(path):
    return DataOnlyUnpickler(io.BytesIO(path.read_bytes())).load()


def load_weights(model,name,ema=True):
    record={'sha256': CHECKPOINTS[name]}
    path=RES/name
    hasher=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):hasher.update(block)
    digest=hasher.hexdigest()
    if digest!=record['sha256']:raise ValueError(f'Checkpoint digest mismatch: {name}')
    checkpoint=torch.load(path,map_location='cpu',weights_only=True)
    model.load_state_dict(checkpoint['model'],strict=True)
    if ema:
        shadows=checkpoint['ema_states']['shadow_params']
        parameters=list(model.parameters())
        if len(shadows)!=len(parameters):raise ValueError('EMA parameter count mismatch')
        with torch.no_grad():
            for parameter,value in zip(parameters,shadows):
                if parameter.shape!=value.shape:raise ValueError('EMA shape mismatch')
                parameter.copy_(value)
    model.eval()
    return {'file':name,'sha256':digest,'strict_state_dict':True,'ema_applied':ema,
            'parameters':sum(p.numel() for p in model.parameters())}


def scale(values,bounds):
    lo,hi=np.asarray(bounds[:3]),np.asarray(bounds[3:])
    if np.any(values<lo-1e-5) or np.any(values>hi+1e-5):
        raise ValueError('Physical fixed conditions outside trained scaling range; not clipped.')
    return (2*(values-lo)/(hi-lo)-1).astype(np.float32)


def decode(boxes,stats):
    result=boxes.detach().cpu().numpy() if torch.is_tensor(boxes) else np.asarray(boxes)
    tr=np.asarray(stats['bounds_translations']);sz=np.asarray(stats['bounds_sizes'])
    return {'translations':((result[...,:3]+1)/2*(tr[3:]-tr[:3])+tr[:3]).tolist(),
            'half_sizes':((result[...,3:6]+1)/2*(sz[3:]-sz[:3])+sz[:3]).tolist(),
            'angles_radians':np.arctan2(result[...,7],result[...,6]).tolist()}


def sample_fixed(model,x,e,features,mask,fixed,locks,steps):
    # Inpainting-style noised known conditions at each diffusion level. Exact
    # fixed values are restored at the final level. Experimental adaptation.
    fixed_mask=torch.zeros_like(fixed,dtype=torch.bool)
    fixed_mask[:,:,1]=True;fixed_mask[:,:,3:6]=True
    fixed_mask|=locks.unsqueeze(-1)
    boxes=torch.randn_like(fixed)
    fixed_noise=torch.randn_like(fixed)
    model.scheduler.set_timesteps(steps)
    for index,t in enumerate(model.scheduler.timesteps):
        known=model.scheduler.add_noise(fixed,fixed_noise,t)
        boxes=torch.where(fixed_mask,known,boxes)
        pred=model.network(boxes,x,e,features,t,mask=mask,cfg_scale=1.)
        boxes=model.scheduler.step(pred,t,boxes).prev_sample
        if index+1==len(model.scheduler.timesteps):
            boxes=torch.where(fixed_mask,fixed,boxes)
    if not torch.equal(boxes[fixed_mask],fixed[fixed_mask]):raise RuntimeError('Fixed condition changed')
    return boxes
