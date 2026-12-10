"""Research decoder extension: learned room raster plus exact known channels.

The pretrained transformer stays frozen. A CNN encodes floor/openings/locks;
its global context and features at the noisy object centre enter every denoise
step through the node input. No source target poses enter the room encoder.
"""
from contextlib import contextmanager

import torch
from torch import nn
from torch.nn import functional as F

from .finetuning import fixed_channels,movable_loss


class RoomConditionAdapter(nn.Module):
    def __init__(self,network):
        super().__init__();width=network.node_proj_in.out_features
        self.fixed=nn.Linear(16,width)
        self.encoder=nn.Sequential(nn.Conv2d(8,16,3,padding=1),nn.SiLU(),
            nn.Conv2d(16,16,3,padding=1),nn.SiLU())
        self.global_context=nn.Sequential(nn.AdaptiveAvgPool2d((4,4)),nn.Flatten(),nn.Linear(256,64),nn.SiLU())
        self.room=nn.Linear(16+64+8,width)
        for layer in (self.fixed,self.room):nn.init.zeros_(layer.weight);nn.init.zeros_(layer.bias)
        self.context=None;self.handle=network.node_proj_in.register_forward_hook(self.inject)

    def inject(self,module,args,output):
        if self.context is None:return output
        known,mask,encoded,global_features,metadata=self.context
        if output.shape[:2]!=known.shape[:2]:raise ValueError('Condition/object batch differs')
        noisy_boxes=args[0][...,-8:]
        points=noisy_boxes[...,[0,2]].unsqueeze(2)
        local=F.grid_sample(encoded,points,mode='bilinear',padding_mode='zeros',align_corners=True).squeeze(-1).transpose(1,2)
        n=output.shape[1]
        room_input=torch.cat([local,global_features[:,None,:].expand(-1,n,-1),metadata[:,None,:].expand(-1,n,-1)],-1)
        return output+self.fixed(torch.cat([known*mask,mask.to(known.dtype)],-1))+self.room(room_input)

    @contextmanager
    def conditioned(self,batch,*,room_enabled=True):
        previous=self.context
        mask=fixed_channels(batch['boxes'],batch['locks'],batch['mask'])
        raster=batch['raster'] if room_enabled else torch.zeros_like(batch['raster'])
        metadata=batch['metadata'] if room_enabled else torch.zeros_like(batch['metadata'])
        encoded=self.encoder(raster)
        self.context=(batch['boxes'],mask,encoded,self.global_context(encoded),metadata)
        try:yield
        finally:self.context=previous

    def close(self):self.handle.remove()


def geometric_loss(predicted,batch,stats):
    """Soft training diagnostics only; application acceptance is independent."""
    lo=predicted.new_tensor(stats['bounds_translations'][:3]);hi=predicted.new_tensor(stats['bounds_translations'][3:])
    size_lo=predicted.new_tensor(stats['bounds_sizes'][:3]);size_hi=predicted.new_tensor(stats['bounds_sizes'][3:])
    tr=(predicted[...,:3]+1)/2*(hi-lo)+lo
    half=(batch['boxes'][...,3:6]+1)/2*(size_hi-size_lo)+size_lo
    yaw=F.normalize(predicted[...,6:8],dim=-1,eps=1e-6);co=yaw[...,0];si=yaw[...,1]
    offsets=predicted.new_tensor([[-1.,-1.],[1.,-1.],[1.,1.],[-1.,1.],[0.,0.]])
    dx=half[...,0,None]*offsets[:,0];dz=half[...,2,None]*offsets[:,1]
    x=tr[...,0,None]+co[...,None]*dx+si[...,None]*dz
    z=tr[...,2,None]-si[...,None]*dx+co[...,None]*dz
    points=torch.stack([2*(x-lo[0])/(hi[0]-lo[0])-1,2*(z-lo[2])/(hi[2]-lo[2])-1],-1)
    occupancy=F.grid_sample(batch['raster'],points,align_corners=True,padding_mode='zeros').permute(0,2,3,1)
    movable=(batch['mask'].bool()&~batch['locks']).to(predicted.dtype)
    denominator=movable.sum().clamp_min(1)
    outside=((1-occupancy[...,0]).mean(-1)*movable).sum()/denominator
    door=(occupancy[...,1].mean(-1)*movable).sum()/denominator
    high=batch['storage_mask'].to(predicted.dtype)
    object_top=(tr[...,1]+half[...,1])[...,None]
    sill=occupancy[...,4]*batch['room_height'][:,None,None]
    blocks_window=(object_top>sill+.001).to(predicted.dtype)
    window=((occupancy[...,2]*blocks_window).mean(-1)*movable*high).sum()/denominator
    return {'outside':outside,'door':door,'window':window}


def loss(model,adapter,batch,stats,seed,room_enabled=True):
    rng=torch.Generator(device=batch['boxes'].device).manual_seed(seed)
    noise=torch.randn(batch['boxes'].shape,generator=rng,device=batch['boxes'].device)*batch['mask'].unsqueeze(-1)
    t=torch.randint(1,model.scheduler.config.num_train_timesteps,(len(batch['boxes']),),generator=rng,device=noise.device)
    noisy=model.scheduler.add_noise(batch['boxes'],noise,t)*batch['mask'].unsqueeze(-1)
    with adapter.conditioned(batch,room_enabled=room_enabled):
        prediction=model.network(noisy,batch['objects'],batch['edges'],batch['features'],t,mask=batch['mask'],cfg_scale=1.)
    imitation_mask=batch['mask']*batch['supervision_mask'].to(batch['mask'].dtype)
    denoise=movable_loss(prediction,noise,imitation_mask,batch['locks'])
    alpha=model.scheduler.alphas_cumprod.to(noise.device)[t].view(-1,1,1)
    x0=((noisy-(1-alpha).sqrt()*prediction)/alpha.sqrt().clamp_min(.05)).clamp(-1.5,1.5)
    fixed=fixed_channels(batch['boxes'],batch['locks'],batch['mask'])
    x0=torch.where(fixed,batch['boxes'],x0)
    geometry=geometric_loss(x0,batch,stats)
    total=denoise+.03*geometry['outside']+.02*geometry['door']+.02*geometry['window']
    return total,{'noise':denoise,'total':total,**geometry}


@torch.no_grad()
def sample(model,adapter,batch,seed=17,steps=100,room_enabled=True):
    from .core import sample_fixed
    torch.manual_seed(seed)
    with adapter.conditioned(batch,room_enabled=room_enabled):
        return sample_fixed(model,batch['objects'],batch['edges'],batch['features'],batch['mask'],batch['boxes'],batch['locks'],steps)
