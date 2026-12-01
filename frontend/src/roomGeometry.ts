import type {FloorOpening,WallSegment} from './types';

type Boundary={horizontal:boolean;position:number;start:number;end:number;outwardX:number;outwardZ:number};

export function alignRoomWalls(polygon:number[][],walls:WallSegment[],openings:FloorOpening[]){
 const area=polygon.reduce((sum,a,index)=>{const b=polygon[(index+1)%polygon.length];return sum+a[0]*b[1]-b[0]*a[1]},0)/2,orientation=Math.sign(area)||1;
 const boundaries:Boundary[]=polygon.map((a,index)=>{
  const b=polygon[(index+1)%polygon.length],dx=b[0]-a[0],dz=b[1]-a[1],length=Math.hypot(dx,dz),horizontal=Math.abs(dx)>=Math.abs(dz);
  return {horizontal,position:horizontal?(a[1]+b[1])/2:(a[0]+b[0])/2,start:horizontal?Math.min(a[0],b[0]):Math.min(a[1],b[1]),end:horizontal?Math.max(a[0],b[0]):Math.max(a[1],b[1]),outwardX:orientation*dz/length,outwardZ:-orientation*dx/length};
 });
 const aligned=walls.map(wall=>{
  const horizontal=Math.abs(wall.x2-wall.x1)>=Math.abs(wall.z2-wall.z1);
  const position=horizontal?(wall.z1+wall.z2)/2:(wall.x1+wall.x2)/2;
  const start=horizontal?Math.min(wall.x1,wall.x2):Math.min(wall.z1,wall.z2),end=horizontal?Math.max(wall.x1,wall.x2):Math.max(wall.z1,wall.z2);
  const tolerance=Math.max(.08,Math.min(.2,wall.thickness*.55+.08));
  const boundary=boundaries.filter(edge=>edge.horizontal===horizontal&&Math.abs(edge.position-position)<=tolerance&&Math.min(edge.end,end)-Math.max(edge.start,start)>.03)
   .sort((a,b)=>Math.abs(a.position-position)-Math.abs(b.position-position))[0];
  const center=boundary?boundary.position+(horizontal?boundary.outwardZ:boundary.outwardX)*wall.thickness/2:position;
  return boundary?{...wall,...(horizontal?{z1:center,z2:center}:{x1:center,x2:center})}:{...wall};
 });
 return aligned.map(wall=>{
  const horizontal=Math.abs(wall.x2-wall.x1)>=Math.abs(wall.z2-wall.z1),length=Math.hypot(wall.x2-wall.x1,wall.z2-wall.z1);
  const direction=horizontal?Math.sign(wall.x2-wall.x1):Math.sign(wall.z2-wall.z1);
  const limits=[0,0];
  for(let index=0;index<2;index++){
   const endpoint=index===0?0:length;
   if(openings.some(o=>o.wallId===wall.id&&(index===0?o.offset<=.01:o.offset+o.width>=length-.01)))continue;
   for(const other of aligned){
    if(other.id===wall.id)continue;
    const otherHorizontal=Math.abs(other.x2-other.x1)>=Math.abs(other.z2-other.z1);
    if(horizontal===otherHorizontal)continue;
    const crossing=horizontal?other.x1:other.z1,wallPosition=horizontal?wall.z1:wall.x1;
    const otherStart=horizontal?Math.min(other.z1,other.z2):Math.min(other.x1,other.x2),otherEnd=horizontal?Math.max(other.z1,other.z2):Math.max(other.x1,other.x2);
    const tolerance=Math.max(.1,Math.min(.24,(wall.thickness+other.thickness)/2+.06));
    const distance=(crossing-(horizontal?wall.x1:wall.z1))*direction-endpoint;
    if(wallPosition<otherStart-tolerance||wallPosition>otherEnd+tolerance||Math.abs(distance)>tolerance)continue;
    const outward=index===0?-distance:distance;
    limits[index]=Math.max(limits[index],outward+.001);
   }
  }
  return {wall,startExtension:limits[0],endExtension:limits[1]};
 });
}
