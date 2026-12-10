import * as THREE from 'three';
import {RoundedBoxGeometry} from 'three/addons/geometries/RoundedBoxGeometry.js';
import {studioReflection,surfaceTexture} from './kitchenFurniture';
import type {Item} from './types';

export const BATHROOM_FIXTURES=new Set(['bathroom_sink','shower']);

/** Physical dimensions stay inside the item's declared bounding box. */
export function createBathroomFurniture(item:Item){
 const g=new THREE.Group();g.userData.itemId=item.id;
 const {width:w,height:h,depth:d}=item,envMap=studioReflection();
 const steelMap=surfaceTexture('steel'),stoneMap=surfaceTexture('stone');
 const metal=new THREE.MeshStandardMaterial({map:steelMap,color:0xdce3e5,metalness:.82,roughness:.22,envMap,envMapIntensity:.8});
 const stone=new THREE.MeshStandardMaterial({map:stoneMap,bumpMap:stoneMap,bumpScale:.0012,color:0xe5e4dc,roughness:.65,envMap,envMapIntensity:.12});
 const dark=new THREE.MeshStandardMaterial({color:0x3f494b,roughness:.5});
 function mesh(geometry:THREE.BufferGeometry,material:THREE.Material,x=0,y=0,z=0){
  const part=new THREE.Mesh(geometry,material);part.position.set(x,y,z);part.castShadow=true;part.receiveShadow=true;g.add(part);return part;
 }
 function block(width:number,height:number,depth:number,x:number,y:number,z:number,material:THREE.Material,radius=.003){
  return mesh(new RoundedBoxGeometry(width,height,depth,2,Math.min(radius,width/3,height/3,depth/3)),material,x,y,z);
 }
 function pipe(points:THREE.Vector3[],radius=.009,material=metal){return mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(points),32,radius,12,false),material);}
 function cylinder(radius:number,height:number,x:number,y:number,z:number,material:THREE.Material){return mesh(new THREE.CylinderGeometry(radius,radius,height,40),material,x,y,z);}
 if(item.category==='bathroom_sink'){
  const woodMap=surfaceTexture('oak');
  const wood=new THREE.MeshStandardMaterial({map:woodMap,bumpMap:woodMap,bumpScale:.0005,color:0xded4c2,roughness:.45});
  const ceramic=new THREE.MeshPhysicalMaterial({color:0xfffdf7,roughness:.16,clearcoat:1,clearcoatRoughness:.15,envMap,envMapIntensity:.35,side:THREE.DoubleSide});
  const top=h*.81,bz=d*.035,bw=w*.355,bd=d*.32,bowlDepth=Math.min(.13,top*.18);
  // Open cabinet shell keeps the recessed bowl visible from above.
  for(const side of [-1,1])block(.018,top-.11,d-.02,side*(w/2-.014),(top+.07)/2,-.006,wood);
  block(w-.025,top-.11,.018,0,(top+.07)/2,-d/2+.014,wood);
  block(w-.05,.07,d-.07,0,.035,-.02,dark);
  block(w-.025,.018,d-.025,0,.079,-.006,wood);
  const bottom=.09,frontTop=top-.035;
  block(w-.02,frontTop-bottom,.014,0,(frontTop+bottom)/2,d/2-.033,dark);
  for(let index=0;index<2;index++){
   const height=(frontTop-bottom)/2-.008,y=bottom+(index+.5)*(frontTop-bottom)/2;
   block(w-.014,height,.022,0,y,d/2-.03,wood);
   block(w*.4,.008,.008,0,y+height*.28,d/2-.006,metal);
   for(const side of [-1,1])block(.008,.008,.016,side*w*.2,y+height*.28,d/2-.014,metal);
  }
  const slab=new THREE.Shape();slab.moveTo(-w/2,-d/2);slab.lineTo(w/2,-d/2);slab.lineTo(w/2,d/2);slab.lineTo(-w/2,d/2);slab.closePath();
  const hole=new THREE.Path();hole.absellipse(0,-bz,bw,bd,0,Math.PI*2,true);slab.holes.push(hole);
  const counter=mesh(new THREE.ExtrudeGeometry(slab,{depth:.027,bevelEnabled:false}),ceramic,0,top-.027,0);counter.rotation.x=-Math.PI/2;
  const profile=[new THREE.Vector2(.03,-bowlDepth),new THREE.Vector2(.3,-bowlDepth),new THREE.Vector2(.58,-bowlDepth*.9),new THREE.Vector2(.82,-bowlDepth*.63),new THREE.Vector2(.96,-bowlDepth*.24),new THREE.Vector2(1,0)];
  const bowl=mesh(new THREE.LatheGeometry(profile,64),ceramic,0,top,bz);bowl.scale.set(bw,1,bd);
  cylinder(.019,.004,0,top-bowlDepth+.004,bz,dark);cylinder(.014,.005,0,top-bowlDepth+.007,bz,metal);
  const rim=mesh(new THREE.TorusGeometry(1,.007,8,64),ceramic,0,top,bz);rim.rotation.x=Math.PI/2;rim.scale.set(bw,bd,1);
  const tapZ=-d*.36,tapTop=h-.012;
  cylinder(.019,.012,0,top+.006,tapZ,metal);
  pipe([new THREE.Vector3(0,top+.012,tapZ),new THREE.Vector3(0,tapTop-.045,tapZ),new THREE.Vector3(0,tapTop-.022,tapZ+.04),new THREE.Vector3(0,tapTop-.024,tapZ+.115)],.01);
  block(.022,.008,.062,0,tapTop-.002,tapZ+.02,metal);
  // Both maps remain owned by visible objects for disposal.
  stone.dispose();stoneMap.dispose();
 }else{
  const glass=new THREE.MeshPhysicalMaterial({color:0xd9eee9,metalness:0,roughness:.05,transparent:true,opacity:.3,transmission:.45,thickness:.008,ior:1.5,envMap,envMapIntensity:.55,side:THREE.DoubleSide,depthWrite:false});
  const edge=new THREE.MeshBasicMaterial({color:0x85a9a1,transparent:true,opacity:.5,depthWrite:false});
  const grout=new THREE.MeshStandardMaterial({color:0xa9ada8,roughness:.9});
  const rubber=new THREE.MeshStandardMaterial({color:0x495451,roughness:.8});
  const tray=.045,glassBottom=tray+.012,glassTop=h-.06,glassHeight=glassTop-glassBottom;
  block(w,tray,d,0,tray/2,0,stone,.008);
  // Light stone tiles, subtle grout and a real slotted drain cover.
  const count=3,gap=.002,tw=(w-.024)/count,td=(d-.024)/count;
  block(w-.015,.002,d-.015,0,tray+.001,0,grout);
  for(let ix=0;ix<count;ix++)for(let iz=0;iz<count;iz++)block(tw-gap,.006,td-gap,(ix+ .5-count/2)*tw,tray+.004,(iz+.5-count/2)*td,stone,.001);
  const drainX=-w*.24,drainZ=-d*.2;
  block(w*.18,.006,d*.13,drainX,tray+.01,drainZ,metal);
  for(let slot=-2;slot<=2;slot++)block(.003,.001,d*.09,drainX+slot*.016,tray+.014,drainZ,dark,.0002);
  // +z faces the toilet/aisle in the default 90 degree placement. The old
  // screen was on -x and turned against the north wall. Stack the sliding
  // door at -x, preserving a clear entry on the +x side of the front edge.
  const fixedWidth=w*.33,doorWidth=w*.31,front=d/2-.04;
  const panels=[{width:fixedWidth,x:-w/2+fixedWidth/2+.004,z:front},{width:doorWidth,x:-w/2+doorWidth/2+.016,z:front-.014}];
  for(const [index,panel] of panels.entries()){
   const pane=block(panel.width,glassHeight,.006,panel.x,(glassTop+glassBottom)/2,panel.z,glass,.001);
   pane.name=index?'shower-sliding-door':'shower-toilet-screen';pane.userData.fixturePart=index?'open-sliding-door':'toilet-side-screen';pane.renderOrder=3+index;pane.castShadow=false;
   for(const side of [-1,1]){const border=block(.002,glassHeight,.007,panel.x+side*panel.width/2,(glassTop+glassBottom)/2,panel.z,edge,.0002);border.renderOrder=5;}
   if(index===1){
    const handleX=panel.x+panel.width/2-.03;
    pipe([new THREE.Vector3(handleX,h*.47,panel.z+.008),new THREE.Vector3(handleX,h*.47,panel.z+.025),new THREE.Vector3(handleX,h*.58,panel.z+.025),new THREE.Vector3(handleX,h*.58,panel.z+.008)],.006);
   }
  }
  // Return pane separates the washer side while the toilet-side door stays open.
  const sideX=w/2-.009;
  const sidePane=block(.006,glassHeight,d-.025,sideX,(glassTop+glassBottom)/2,0,glass,.001);sidePane.name='shower-side-screen';sidePane.renderOrder=2;sidePane.castShadow=false;
  for(const y of [glassBottom,glassTop]){
   block(w-.01,.016,.018,0,y,front,metal);
   block(.018,.016,d-.014,sideX,y,0,metal);
  }
  for(const x of [-w/2+.007,sideX])block(.012,glassHeight,.014,x,(glassTop+glassBottom)/2,front,metal);
  for(const z of [-d/2+.01,d/2-.01])block(.01,glassHeight,.01,sideX,(glassTop+glassBottom)/2,z,edge,.001);
  block(w-.025,.004,.01,0,tray+.008,front,rubber);
  // Rain head, mixer and hand shower sit at the local -z plumbing wall.
  const pipeX=-w*.13,back=-d/2+.045,headY=h-.07;
  pipe([new THREE.Vector3(pipeX,h*.36,back),new THREE.Vector3(pipeX,headY-.03,back),new THREE.Vector3(pipeX,headY,back+.055),new THREE.Vector3(pipeX,headY,back+d*.3)],.01);
  block(w*.27,.017,d*.23,pipeX,headY-.018,back+d*.3,metal,.008);
  block(w*.23,.005,d*.19,pipeX,headY-.03,back+d*.3,dark);
  for(let ix=-2;ix<=2;ix++)for(let iz=-2;iz<=2;iz++)cylinder(.002,.003,pipeX+ix*w*.035,headY-.034,back+d*.3+iz*d*.032,rubber);
  block(w*.23,.05,.055,pipeX,h*.38,back+.023,metal,.009);
  for(const side of [-1,1]){const knob=cylinder(.021,.032,pipeX+side*w*.075,h*.38,back+.061,metal);knob.rotation.x=Math.PI/2;}
  const handX=pipeX+w*.18;
  pipe([new THREE.Vector3(handX,h*.38,back+.04),new THREE.Vector3(handX+.02,h*.21,back+.07),new THREE.Vector3(handX+w*.12,h*.28,back+.06),new THREE.Vector3(handX,h*.64,back+.045)],.005);
  block(.022,h*.12,.026,handX,h*.7,back+.045,metal,.008);block(.05,.066,.025,handX,h*.77,back+.045,metal,.012);
  g.userData.showerScreen={side:'positive_z',entrySide:'positive_z',entryWidth:w-Math.max(fixedWidth+.004,doorWidth+.016)-.015,plumbingSide:'negative_z'};
 }
 return g;
}
