import * as THREE from 'three';
import {apartmentBounds,apartmentPlan,apartmentWalls,tracePoint,type Point,type PlanWall,type FloorPlan} from './apartmentPlan';

export type ModelOptions={height:number;wallHeight:number;selectedId?:string|null;planView?:boolean;floorPlan?:FloorPlan};
const material=(color:number)=>new THREE.MeshStandardMaterial({color,roughness:.83});
function block(parent:THREE.Object3D,w:number,h:number,d:number,x:number,y:number,z:number,mat:THREE.Material,name:string){
 if(w<=.0001||h<=.0001||d<=.0001)return;
 const mesh=new THREE.Mesh(new THREE.BoxGeometry(w,h,d),mat);mesh.position.set(x,y,z);mesh.name=name;mesh.castShadow=true;mesh.receiveShadow=true;parent.add(mesh);return mesh;
}
function segments(parent:THREE.Object3D,vertices:number[],color:number,opacity=1){
 const geometry=new THREE.BufferGeometry();geometry.setAttribute('position',new THREE.Float32BufferAttribute(vertices,3));
 const lines=new THREE.LineSegments(geometry,new THREE.LineBasicMaterial({color,transparent:opacity<1,opacity}));parent.add(lines);return lines;
}
// Intersect a scanline with a polygon; seams never extend into adjoining rooms.
function intervals(poly:Point[],z:number){
 const xs:number[]=[];poly.forEach((a,i)=>{const b=poly[(i+1)%poly.length];if((a[1]>z)!==(b[1]>z))xs.push(a[0]+(z-a[1])*(b[0]-a[0])/(b[1]-a[1]))});xs.sort((a,b)=>a-b);return xs;
}
function floorSeams(parent:THREE.Object3D,poly:Point[],wood:boolean){
 const minZ=Math.min(...poly.map(p=>p[1])),maxZ=Math.max(...poly.map(p=>p[1])),vertices:number[]=[],step=wood?.22:.5;
 for(let z=Math.ceil(minZ/step)*step;z<maxZ;z+=step){const xs=intervals(poly,z);for(let i=0;i+1<xs.length;i+=2)vertices.push(xs[i],.012,z,xs[i+1],.012,z)}
 // Wood staggered end joints / tile cross joints, clipped against both edges.
 for(let z=Math.ceil(minZ/step)*step;z<maxZ;z+=step){const a=intervals(poly,z+.001),b=intervals(poly,Math.min(z+step-.001,maxZ-.001));for(let i=0;i+1<a.length;i+=2)for(let j=0;j+1<b.length;j+=2){const start=Math.max(a[i],b[j]),end=Math.min(a[i+1],b[j+1]),length=wood?1.2:.5,offset=wood?(Math.round(z/step)%3)*.4:0;for(let x=Math.ceil((start-offset)/length)*length+offset;x<end;x+=length)if(x>start)vertices.push(x,.012,z,x,.012,Math.min(z+step,maxZ))}}
 segments(parent,vertices,wood?0xa89176:0x9ba69f,.22);
}
function buildWall(wall:PlanWall,options:ModelOptions,wallMat:THREE.Material,frame:THREE.Material,glass:THREE.Material,doorMat:THREE.Material){
 const group=new THREE.Group();group.name=wall.id;group.userData={type:'wall',id:wall.id};
 const dx=wall.b[0]-wall.a[0],dz=wall.b[1]-wall.a[1],length=Math.hypot(dx,dz),h=Math.min(options.wallHeight,options.height,wall.height??Infinity);
 group.position.set(wall.a[0],0,wall.a[1]);group.rotation.y=-Math.atan2(dz,dx);
 const solid=(start:number,end:number,bottom:number,top:number)=>{
  const mesh=block(group,end-start,top-bottom,wall.thickness,(start+end)/2,(top+bottom)/2,0,wallMat,'wall-solid');
  if(mesh)mesh.userData={type:'wall-solid',start,end,bottom,top};
 };
 let cursor=0;
 for(const opening of [...wall.openings].sort((a,b)=>a.offset-b.offset)){
  const {offset:start,width,height:openingHeight,kind}=opening,end=start+width,sill=options.planView?0:opening.sill;
  solid(cursor,start,0,h);solid(start,end,0,Math.min(sill,h));
  if(h>sill+openingHeight)solid(start,end,sill+openingHeight,h);
  const top=Math.min(sill+openingHeight,h);
  const trim=.035,depth=wall.thickness+.025;
  if(top>sill){
   for(const x of [start+trim/2,end-trim/2])block(group,trim,top-sill,depth,x,(top+sill)/2,0,frame,'opening-jamb');
   if(top>=sill+openingHeight)block(group,width,trim,depth,start+width/2,top-trim/2,0,frame,'opening-head');
   if(kind==='window'||kind==='sliding'){
    block(group,width,trim,depth,start+width/2,sill+trim/2,0,frame,'window-sill');
    const panes=kind==='sliding'?Math.max(2,Math.round(width/.75)):Math.max(2,Math.round(width/.9));
    for(let i=1;i<panes;i++)block(group,trim,top-sill,.05,start+width*i/panes,(top+sill)/2,0,frame,'window-mullion');
    const pane=block(group,width-2*trim,top-sill-2*trim,.018,start+width/2,(top+sill)/2,0,glass,kind==='sliding'?'sliding-glass':'window-glass');if(pane)pane.castShadow=false;
   }else{
    // Hinges observed on the drawing: entry and upper bedroom use the far jamb.
    const atEnd=['entry-north','bedroom-north-west'].includes(wall.id),hinge=atEnd?end:start;
    const direction=atEnd?-1:1,doorGroup=new THREE.Group();doorGroup.position.set(hinge,0,0);
    const angle=-opening.swing*Math.PI/2*direction;doorGroup.rotation.y=angle;group.add(doorGroup);
    block(doorGroup,width-.035,top-sill,.035,direction*(width-.035)/2,(top+sill)/2,0,doorMat,'door-leaf');
    const arc:number[]=[];for(let i=0;i<24;i++)for(const t of [i/24,(i+1)/24])arc.push(hinge+direction*Math.cos(t*Math.PI/2)*width,.025,opening.swing*Math.sin(t*Math.PI/2)*width);
    segments(group,arc,0x8b795e,.65);
   }
  }
  cursor=end;
 }
 solid(cursor,length,0,h);return group;
}
export function createApartmentModel(options:ModelOptions){
 const model=new THREE.Group();model.name='Roomwise-apartment-76';model.userData={source:'User supplied floorplan; manually traced',units:'metres',sourceArea:76,height:options.height,estimated:['height','wall thickness','southern depth','opening heights']};
 const wallMat=material(options.planView?0x7a8377:0xf4f0e6),frame=material(0x728d88),doorMat=material(0xc2a781),glass=new THREE.MeshStandardMaterial({color:0xa9d3ce,transparent:true,opacity:options.planView?.85:.38,roughness:.23,metalness:.08,depthWrite:false});
 const floors=new THREE.Group();floors.name='floors';model.add(floors);
 for(const room of options.floorPlan?.rooms??apartmentPlan.rooms){
  const group=new THREE.Group();group.name=room.name;group.userData={roomId:room.id};floors.add(group);
  const shape=new THREE.Shape(room.polygon.map(([x,z])=>new THREE.Vector2(x,-z)));
  const surface=material(room.color);if(options.selectedId===room.id){surface.emissive.set(0x4b7960);surface.emissiveIntensity=.27}
  const mesh=new THREE.Mesh(new THREE.ExtrudeGeometry(shape,{depth:.12,bevelEnabled:false}),surface);mesh.rotation.x=-Math.PI/2;mesh.position.y=-.12;mesh.receiveShadow=true;mesh.name=room.id+'-floor';mesh.userData={roomId:room.id,type:'floor'};group.add(mesh);
  floorSeams(group,room.polygon,['living','bedroom'].includes(room.kind));
  if(options.selectedId===room.id){const vertices:number[]=[];room.polygon.forEach(([x,z],i)=>{const b=room.polygon[(i+1)%room.polygon.length];vertices.push(x,.025,z,b[0],.025,b[1])});segments(group,vertices,0x47765b)}
 }
 const walls=new THREE.Group();walls.name='walls';model.add(walls);(options.floorPlan?.walls??apartmentWalls).forEach(wall=>walls.add(buildWall(wall,options,wallMat,frame,glass,doorMat)));
 // The basin and shower partition are the only fixtures explicitly drawn.
 if(options.floorPlan&&options.floorPlan.id!==apartmentPlan.id)return model;
 const fixtures=new THREE.Group();fixtures.name='bathroom-fixtures';if(options.floorPlan)fixtures.position.set(-apartmentBounds.minX,0,-apartmentBounds.minZ);model.add(fixtures);const [sinkX,sinkZ]=tracePoint(532,552),ceramic=material(0xf9f9f1);
 block(fixtures,.43,.72,.67,sinkX,.36,sinkZ,material(0xc8c5b4),'basin-cabinet');
 block(fixtures,.48,.06,.73,sinkX,.75,sinkZ,ceramic,'basin-rim');
 block(fixtures,.31,.012,.49,sinkX,.785,sinkZ,material(0xa1b8b5),'basin-bowl');
 const [screenX,screenZ]=tracePoint(589,423);const screenH=Math.min(1.9,options.wallHeight);
 block(fixtures,1.22,screenH,.018,screenX,screenH/2,screenZ,glass,'shower-screen');
 block(fixtures,1.22,.025,.035,screenX,screenH,screenZ,frame,'shower-screen-frame');
 return model;
}
export function disposeApartment(object:THREE.Object3D){
 const geometries=new Set<THREE.BufferGeometry>(),materials=new Set<THREE.Material>();object.traverse(child=>{if(child instanceof THREE.Mesh||child instanceof THREE.Line){geometries.add(child.geometry);(Array.isArray(child.material)?child.material:[child.material]).forEach(m=>materials.add(m))}});geometries.forEach(g=>g.dispose());materials.forEach(m=>m.dispose());
}
