import type {WallSegment} from './types';

// Room polygons describe usable space; the visible slab also runs beneath walls
// and through doorways. Move only edges that adjoin an actual wall centerline.
export function extendFloorToWalls(polygon:number[][],walls:WallSegment[]):number[][]{
 const area=polygon.reduce((sum,a,i)=>{const b=polygon[(i+1)%polygon.length];return sum+a[0]*b[1]-b[0]*a[1]},0);
 if(polygon.length<3||Math.abs(area)<1e-8)return polygon;
 const orientation=Math.sign(area);
 const edges=polygon.map((a,i)=>{
  const b=polygon[(i+1)%polygon.length],dx=b[0]-a[0],dz=b[1]-a[1],length=Math.hypot(dx,dz);
  const ux=dx/(length||1),uz=dz/(length||1),nx=orientation*uz,nz=-orientation*ux;
  let offset=0,best=Infinity;
  for(const wall of walls){
   const wx=wall.x2-wall.x1,wz=wall.z2-wall.z1,wl=Math.hypot(wx,wz);
   if(!length||!wl||Math.abs(ux*wx+uz*wz)/wl<.9999)continue;
   const distance=((wall.x1+wall.x2)/2-a[0])*nx+((wall.z1+wall.z2)/2-a[1])*nz;
   if(distance<-.001||distance>wall.thickness/2+.04||distance>=best)continue;
   const t1=(wall.x1-a[0])*ux+(wall.z1-a[1])*uz,t2=(wall.x2-a[0])*ux+(wall.z2-a[1])*uz;
   if(Math.min(length,Math.max(t1,t2))-Math.max(0,Math.min(t1,t2))<.03)continue;
   offset=Math.max(0,distance);best=distance;
  }
  return {nx,nz,offset,c:nx*a[0]+nz*a[1]+offset};
 });
 const points=polygon.flatMap((a,i)=>{
  const prev=edges[(i+edges.length-1)%edges.length],next=edges[i],det=prev.nx*next.nz-prev.nz*next.nx;
  if(Math.abs(det)<1e-8){const offset=Math.max(prev.offset,next.offset);return [[a[0]+next.nx*offset,a[1]+next.nz*offset]];}
  const x=(prev.c*next.nz-prev.nz*next.c)/det,z=(prev.nx*next.c-prev.c*next.nx)/det;
  // Bevel an acute corner instead of creating an unbounded miter.
  if(Math.hypot(x-a[0],z-a[1])>Math.max(.001,prev.offset,next.offset)*4)return [[a[0]+prev.nx*prev.offset,a[1]+prev.nz*prev.offset],[a[0]+next.nx*next.offset,a[1]+next.nz*next.offset]];
  return [[x,z]];
 });
 return points.filter((p,i)=>Math.hypot(p[0]-points[(i+1)%points.length][0],p[1]-points[(i+1)%points.length][1])>1e-7);
}

export function wallFootprint(wall:WallSegment,startExtension=0,endExtension=0):number[][]{
 const dx=wall.x2-wall.x1,dz=wall.z2-wall.z1,length=Math.hypot(dx,dz);
 if(length<1e-8)return [];
 const ux=dx/length,uz=dz/length,nx=-uz*wall.thickness/2,nz=ux*wall.thickness/2;
 const ax=wall.x1-ux*startExtension,az=wall.z1-uz*startExtension,bx=wall.x2+ux*endExtension,bz=wall.z2+uz*endExtension;
 return [[ax+nx,az+nz],[bx+nx,bz+nz],[bx-nx,bz-nz],[ax-nx,az-nz]];
}
