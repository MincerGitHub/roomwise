import type {FloorOpening,WallSegment,Room,HouseRoom} from './types';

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
  const center=boundary?boundary.position+(horizontal?boundary.outwardZ:boundary.outwardX)*Math.max(0,wall.thickness/2-.02):position;
  return boundary?{...wall,...(horizontal?{z1:center,z2:center}:{x1:center,x2:center})}:{...wall};
 });
 return aligned.map(wall=>{
  const horizontal=Math.abs(wall.x2-wall.x1)>=Math.abs(wall.z2-wall.z1),length=Math.hypot(wall.x2-wall.x1,wall.z2-wall.z1);
  const direction=horizontal?Math.sign(wall.x2-wall.x1):Math.sign(wall.z2-wall.z1);
  const limits=[0,0];
  for(let index=0;index<2;index++){
   const endpoint=index===0?0:length;
   if(openings.some(o=>o.kind==='door'&&o.wallId===wall.id&&(index===0?o.offset<=.01:o.offset+o.width>=length-.01)))continue;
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
    limits[index]=Math.max(limits[index],outward+other.thickness/2+.02);
   }
  }
  return {wall,startExtension:limits[0],endExtension:limits[1]};
 });
}

export function floorEdgeFills(polygon:number[][],walls:WallSegment[]){
 const area=polygon.reduce((sum,a,index)=>{const b=polygon[(index+1)%polygon.length];return sum+a[0]*b[1]-b[0]*a[1]},0)/2,orientation=Math.sign(area)||1;
 return polygon.flatMap((a,index)=>{
  const b=polygon[(index+1)%polygon.length],dx=b[0]-a[0],dz=b[1]-a[1],length=Math.hypot(dx,dz),horizontal=Math.abs(dx)>=Math.abs(dz);
  const position=horizontal?(a[1]+b[1])/2:(a[0]+b[0])/2,start=horizontal?Math.min(a[0],b[0]):Math.min(a[1],b[1]),end=horizontal?Math.max(a[0],b[0]):Math.max(a[1],b[1]);
  const outward=horizontal?-orientation*dx/length:orientation*dz/length;
  return walls.flatMap(wall=>{
   if((Math.abs(wall.x2-wall.x1)>=Math.abs(wall.z2-wall.z1))!==horizontal)return [];
   const wallPosition=horizontal?(wall.z1+wall.z2)/2:(wall.x1+wall.x2)/2,distance=(wallPosition-position)*outward;
   const from=Math.max(start,horizontal?Math.min(wall.x1,wall.x2):Math.min(wall.z1,wall.z2)),to=Math.min(end,horizontal?Math.max(wall.x1,wall.x2):Math.max(wall.z1,wall.z2));
   if(to-from<=.03||distance<-.03||distance>Math.max(.3,wall.thickness))return [];
   const inner=position-outward*.02,outer=wallPosition+outward*.01;
   return [{horizontal,start:from-.01,end:to+.01,inner,outer}];
  });
 });
}

export function roomPreviewGeometry(room:Room,structure:Room,houseRoom:HouseRoom):Room {
 const polygon=room.polygon;if(!polygon?.length||!structure.wallSegments?.length)return room;
 const walls:WallSegment[]=[],openings:FloorOpening[]=[];
 const near=(x:number,z:number,radius:number)=>{
  let inside=false,distance=Infinity;
  for(let i=0,j=polygon.length-1;i<polygon.length;j=i++){
   const [ax,az]=polygon[j],[bx,bz]=polygon[i],dx=bx-ax,dz=bz-az;
   if((az>z)!==(bz>z)&&x<(bx-ax)*(z-az)/(bz-az)+ax)inside=!inside;
   const t=Math.max(0,Math.min(1,((x-ax)*dx+(z-az)*dz)/(dx*dx+dz*dz||1)));
   distance=Math.min(distance,Math.hypot(x-ax-t*dx,z-az-t*dz));
  }
  return inside||distance<=radius;
 };
 for(const wall of structure.wallSegments){
  const x=wall.x1-houseRoom.originX,z=wall.z1-houseRoom.originZ,dx=wall.x2-wall.x1,dz=wall.z2-wall.z1,length=Math.hypot(dx,dz);if(!length)continue;
  const steps=Math.max(1,Math.ceil(length/.02)),radius=wall.thickness/2+.08;let start=-1;
  for(let i=0;i<=steps+1;i++){
   const t=Math.min(i,steps)/steps,hit=i<=steps&&near(x+dx*t,z+dz*t,radius);
   if(hit&&start<0)start=i;
   if(!hit&&start>=0){
    const a=Math.max(0,(start-.5)/steps)*length,b=Math.min(1,(i-.5)/steps)*length;start=-1;if(b-a<.04)continue;
    const id=`preview-${wall.id}-${walls.length}`;walls.push({...wall,id,x1:x+dx*a/length,z1:z+dz*a/length,x2:x+dx*b/length,z2:z+dz*b/length});
    for(const opening of structure.openings||[]){if(opening.wallId!==wall.id)continue;const from=Math.max(a,opening.offset),to=Math.min(b,opening.offset+opening.width);if(to>from)openings.push({...opening,id:`${opening.id}-${id}`,wallId:id,offset:from-a,width:to-from})}
   }
  }
 }
 return {...room,wallSegments:walls,openings};
}
