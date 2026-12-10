"""Research-only fixed-inventory adapter; never loaded by the production API.

The native pretrained network and fVQ-VAE are frozen except its last linear
projection. A zero-initialized adapter explicitly encodes fixed values/masks.
No boundary/opening encoder or pretrained text graph prior is claimed here.
"""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path

import numpy as np
import torch
from torch import nn


class FixedConditionAdapter(nn.Module):
    def __init__(self,network):
        super().__init__()
        self.projection=nn.Linear(16,network.node_proj_in.out_features)
        nn.init.zeros_(self.projection.weight);nn.init.zeros_(self.projection.bias)
        self.condition=None
        self.handle=network.node_proj_in.register_forward_hook(self.inject)

    def inject(self,module,args,output):
        if self.condition is None:return output
        if output.shape[:2]!=self.condition.shape[:2]:raise ValueError('Adapter condition/object batch differs')
        return output+self.projection(self.condition)

    @contextmanager
    def conditioned(self,clean,fixed_mask):
        before=self.condition
        self.condition=torch.cat([clean*fixed_mask,fixed_mask.to(clean.dtype)],dim=-1)
        try:yield
        finally:self.condition=before

    def close(self):
        self.handle.remove()


def fixed_channels(boxes,locks,objects):
    fixed=torch.zeros_like(boxes,dtype=torch.bool)
    fixed[:,:,1]=True;fixed[:,:,3:6]=True
    fixed|=locks.unsqueeze(-1)
    return fixed & objects.bool().unsqueeze(-1)


def movable_loss(prediction,target,objects,locks):
    """Noise loss only for movable x/z/cos/sin, never known sizes or locks."""
    channels=prediction.new_tensor([1.,0.,1.,0.,0.,0.,.4,.4])
    weight=(objects.bool() & ~locks).unsqueeze(-1).to(prediction.dtype)*channels
    denominator=weight.sum()
    if denominator.item()<=0:raise ValueError('Batch has no movable prediction channels')
    return ((prediction-target).square()*weight).sum()/denominator


def conditional_loss(model,adapter,batch,*,seed):
    device=batch['boxes'].device
    rng=torch.Generator(device=device).manual_seed(seed)
    boxes=batch['boxes'];mask=batch['mask']
    noise=torch.randn(boxes.shape,generator=rng,device=device)*mask.unsqueeze(-1)
    t=torch.randint(1,model.scheduler.config.num_train_timesteps,(len(boxes),),generator=rng,device=device)
    noisy=model.scheduler.add_noise(boxes,noise,t)*mask.unsqueeze(-1)
    fixed=fixed_channels(boxes,batch['locks'],mask)
    with adapter.conditioned(boxes,fixed):
        prediction=model.network(noisy,batch['objects'],batch['edges'],batch['features'],t,mask=mask,cfg_scale=1.)
    return movable_loss(prediction,noise,mask,batch['locks'])


def collate(rows,features,num_categories,*,seed,device='cpu',permute=False):
    rng=np.random.default_rng(seed)
    nmax=max(len(row['boxes']) for row in rows);bs=len(rows)
    boxes=np.zeros((bs,nmax,8),np.float32)
    objects=np.full((bs,nmax),num_categories,np.int64)
    edges=np.full((bs,nmax,nmax),10,np.int64)
    mask=np.zeros((bs,nmax),np.int64);locks=np.zeros((bs,nmax),bool)
    appearance=torch.zeros((bs,nmax,features[0].shape[-1]),dtype=torch.float32)
    for b,(row,feat) in enumerate(zip(rows,features)):
        n=len(row['boxes']);order=rng.permutation(n) if permute else np.arange(n)
        boxes[b,:n]=row['boxes'][order];objects[b,:n]=row['objects'][order]
        # Vary supplied graph density, without changing edge meaning or target.
        graph=row['edges'][np.ix_(order,order)].copy()
        if permute:
            keep=rng.random((n,n))<rng.uniform(.25,1.)
            keep=np.triu(keep,1);keep=keep|keep.T
            graph[~keep]=10
        edges[b,:n,:n]=graph
        mask[b,:n]=1
        locked=rng.random(n)<rng.uniform(0.,.45)
        if locked.all():locked[int(rng.integers(n))]=False
        locks[b,:n]=locked
        appearance[b,:n]=feat[torch.as_tensor(order.copy(),dtype=torch.long)]
    return {k:torch.as_tensor(v,device=device) for k,v in {
        'boxes':boxes,'objects':objects,'edges':edges,'mask':mask,'locks':locks,'features':appearance}.items()}


def verify_manifest(root):
    manifest=json.loads((root/'manifest.json').read_text(encoding='utf-8'))
    from ..instructscene_data import canonical_digest
    if canonical_digest({k:v for k,v in manifest.items() if k!='manifestSha256'})!=manifest['manifestSha256']:
        raise ValueError('Adaptation manifest hash mismatch')
    splits={k:{r['houseId'] for r in manifest['records'] if r['split']==k} for k in ('train','validation')}
    if splits['train']&splits['validation']:raise ValueError('Adaptation houses overlap')
    if (splits['train']|splits['validation'])&set(manifest['selection']['excludedHouses']):
        raise ValueError('Protected evaluation house entered adaptation data')
    if any(r['publishedSplit']!='train' for r in manifest['records']):
        raise ValueError('Published nontraining source entered adaptation data')
    for record in manifest['stats'].values():
        path=(root/record['path']).resolve()
        if not path.is_relative_to(root.resolve()) or hashlib.sha256(path.read_bytes()).hexdigest()!=record['sha256']:
            raise ValueError('Native normalization metadata changed')
    for row in manifest['records']:
        path=(root/row['file']).resolve()
        if not path.is_relative_to(root.resolve()):raise ValueError('Record path leaves data directory')
        if hashlib.sha256(path.read_bytes()).hexdigest()!=row['sha256']:raise ValueError('Adaptation record changed')
    return manifest


@torch.no_grad()
def sample_conditioned(model,adapter,batch,*,steps=100,seed=17):
    from .core import sample_fixed
    torch.manual_seed(seed)
    fixed=fixed_channels(batch['boxes'],batch['locks'],batch['mask'])
    with adapter.conditioned(batch['boxes'],fixed):
        return sample_fixed(model,batch['objects'],batch['edges'],batch['features'],batch['mask'],
                            batch['boxes'],batch['locks'],steps)
