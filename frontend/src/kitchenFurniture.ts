import * as THREE from 'three';
import {RoundedBoxGeometry} from 'three/addons/geometries/RoundedBoxGeometry.js';
import type {Item} from './types';

export const KITCHEN_FIXTURES=new Set(['kitchen_counter','kitchen_sink','stove','wall_cabinet']);

/** Small, deterministic material maps, owned and disposed with each fixture. */
export function surfaceTexture(kind:'stone'|'oak'|'steel'){
 const size=128,data=new Uint8Array(size*size*4);let seed=431;
 const random=()=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed/4294967296;};
 for(let y=0;y<size;y++)for(let x=0;x<size;x++){
  const noise=random()-.5,offset=(y*size+x)*4;
  const vein=Math.pow(Math.max(0,Math.sin(x*.042+y*.025+Math.sin(y*.08)*.5)),24);
  const grain=Math.sin(x*.34+Math.sin(y*.025)*2)*3+Math.sin(x*1.6+y*.015)*1.5;
  const value=kind==='stone'?235+noise*10-vein*9:kind==='oak'?225+grain+noise*3:211+Math.sin(y*1.7)*10+noise*7;
  data[offset]=value;data[offset+1]=value-(kind==='oak'?9:2);data[offset+2]=value-(kind==='oak'?22:5);data[offset+3]=255;
 }
 const texture=new THREE.DataTexture(data,size,size);texture.colorSpace=THREE.SRGBColorSpace;
 texture.wrapS=texture.wrapT=THREE.RepeatWrapping;texture.needsUpdate=true;return texture;
}

/** Local studio reflections keep steel readable under the room's existing lights. */
export function studioReflection(){
 const faces=Array.from({length:6},(_,index)=>{
  const canvas=document.createElement('canvas');canvas.width=canvas.height=64;const ctx=canvas.getContext('2d')!;
  const gradient=ctx.createLinearGradient(0,0,64,64);gradient.addColorStop(0,index===3?'#8c9295':'#e7ecee');gradient.addColorStop(.48,'#a4afb3');gradient.addColorStop(1,'#f8faf9');
  ctx.fillStyle=gradient;ctx.fillRect(0,0,64,64);ctx.fillStyle='rgba(255,255,255,.75)';ctx.fillRect(9,0,13,64);ctx.fillStyle='rgba(68,78,84,.28)';ctx.fillRect(45,0,6,64);return canvas;
 });
 const texture=new THREE.CubeTexture(faces);texture.colorSpace=THREE.SRGBColorSpace;texture.needsUpdate=true;return texture;
}

export function createKitchenFurniture(item:Item){
 const g=new THREE.Group();g.userData.itemId=item.id;
 const {width:w,depth:d,height:h}=item,upper=item.category==='wall_cabinet',sink=item.category==='kitchen_sink';
 const base=sink?h*.76:h,top=base-.012,envMap=studioReflection();
 const stoneMap=surfaceTexture('stone'),woodMap=surfaceTexture('oak'),steelMap=surfaceTexture('steel');
 const stone=new THREE.MeshStandardMaterial({map:stoneMap,bumpMap:stoneMap,bumpScale:.0015,color:0xf9f7f2,roughness:.3,envMap,envMapIntensity:.25});
 const wood=new THREE.MeshStandardMaterial({map:woodMap,bumpMap:woodMap,bumpScale:.0005,color:upper?0xfffaf1:0xe3ded2,roughness:.48});
 const steel=new THREE.MeshStandardMaterial({map:steelMap,color:0xe1e5e5,metalness:.78,roughness:.28,envMap,envMapIntensity:.8});
 const dark=new THREE.MeshStandardMaterial({color:0x333b3c,roughness:.6});
 const glass=new THREE.MeshPhysicalMaterial({color:0x10181c,metalness:.14,roughness:.12,clearcoat:1,clearcoatRoughness:.1,envMap,envMapIntensity:.38});
 function mesh(geometry:THREE.BufferGeometry,material:THREE.Material,x=0,y=0,z=0){const object=new THREE.Mesh(geometry,material);object.position.set(x,y,z);object.castShadow=true;object.receiveShadow=true;g.add(object);return object;}
 function block(width:number,height:number,depth:number,x:number,y:number,z:number,material:THREE.Material,radius=.003){return mesh(new RoundedBoxGeometry(width,height,depth,2,Math.min(radius,width/3,height/3,depth/3)),material,x,y,z);}
 function pipe(points:THREE.Vector3[],radius:number,material=steel){return mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(points),32,radius,10,false),material);}
 function cylinder(radius:number,height:number,x:number,y:number,z:number,material:THREE.Material){return mesh(new THREE.CylinderGeometry(radius,radius,height,32),material,x,y,z);}
 function handle(x:number,y:number,z:number,width:number){
  pipe([new THREE.Vector3(x-width/2,y,z),new THREE.Vector3(x-width/2,y,z+.016),new THREE.Vector3(x+width/2,y,z+.016),new THREE.Vector3(x+width/2,y,z)],.005);
 }
 if(upper){
  block(w,h,d,0,h/2,0,wood);
  block(w-.025,h-.026,.012,0,h/2,d/2-.002,dark);
  for(const side of [-1,1]){
   block(w/2-.008,h-.016,.021,side*w/4,h/2,d/2-.004,wood);
   handle(side*w/4,.09,d/2+.01,Math.min(.16,w*.3));
  }
  block(w-.03,.006,d*.65,0,.004,0,steel);
 }else{
  // Recessed plinth, individual door fronts and handles rather than a solid box.
  const bodyTop=top-.035,bodyBottom=.08;
  for(const sign of [-1,1])block(.018,bodyTop-bodyBottom,d-.025,sign*(w/2-.018),(bodyTop+bodyBottom)/2,-.008,wood);
  block(w-.03,bodyTop-bodyBottom,.018,0,(bodyTop+bodyBottom)/2,-d/2+.014,wood);
  block(w-.03,.018,d-.025,0,.089,-.008,wood);
  block(w-.055,.085,d-.08,0,.045,-.025,dark);
  const doorTop=base-.045,doorBottom=.105;
  block(w-.016,doorTop-doorBottom,.012,0,(doorTop+doorBottom)/2,d/2-.02,dark);
  for(const side of [-1,1]){
   block(w/2-.008,doorTop-doorBottom-.007,.022,side*w/4,(doorTop+doorBottom)/2,d/2-.014,wood);
   handle(side*w/4,base-.115,d/2-.002,Math.min(.16,w*.3));
  }
  if(sink){
   const bw=w*.72,bd=d*.61,bx=0,bz=d*.04,depth=Math.min(.16,base*.2),rim=.018;
   // Four countertop strips leave a real opening for the recessed steel basin.
   const side=(w-bw)/2;
   for(const sign of [-1,1])block(side,.035,d,sign*(bw/2+side/2),top-.0175,0,stone);
   const front=d/2-bz-bd/2,back=d/2+bz-bd/2;
   block(bw,.035,front,0,top-.0175,d/2-front/2,stone);
   block(bw,.035,back,0,top-.0175,-d/2+back/2,stone);
   for(const sign of [-1,1]){
    block(rim,.008,bd+rim*2,sign*(bw/2-rim/2),top+.001,bz,steel);
    block(bw,.008,rim,0,top+.001,bz+sign*(bd/2-rim/2),steel);
    block(.007,depth,bd-rim*2,sign*(bw/2-rim),top-depth/2,bz,steel);
    block(bw-rim*2,depth,.007,0,top-depth/2,bz+sign*(bd/2-rim),steel);
   }
   block(bw-rim*2,.008,bd-rim*2,0,top-depth,bz,steel,.02);
   cylinder(.029,.004,bx,top-depth+.006,bz,dark);cylinder(.021,.005,bx,top-depth+.009,bz,steel);
   const faucetZ=-d*.35,faucetTop=h-.013;
   cylinder(.021,.018,0,top+.012,faucetZ,steel);
   pipe([new THREE.Vector3(0,top+.02,faucetZ),new THREE.Vector3(0,faucetTop-.07,faucetZ),new THREE.Vector3(0,faucetTop-.01,faucetZ+.055),new THREE.Vector3(0,faucetTop-.035,faucetZ+.15),new THREE.Vector3(0,faucetTop-.095,faucetZ+.15)],.011);
   pipe([new THREE.Vector3(.023,top+.04,faucetZ),new THREE.Vector3(.07,top+.055,faucetZ+.01)],.006);
  }else{
   block(w,.035,d,0,top-.0175,0,stone);
   if(item.category==='stove'){
    const gw=w*.91,gd=d*.83,gy=top+.005;
    block(gw,.012,gd,0,gy,0,glass,.008);
    const ring=new THREE.MeshStandardMaterial({color:0x9da6a8,metalness:.3,roughness:.42,envMap,envMapIntensity:.2});
    for(const x of [-w*.23,w*.23])for(const z of [-d*.22,d*.19]){
     const radius=(x<0&&z<0?w*.142:w*.116);
     for(const r of [radius,radius*.91]){const outline=mesh(new THREE.TorusGeometry(r,.0012,5,64),ring,x,gy+.007,z);outline.rotation.x=Math.PI/2;}
     const dash=mesh(new THREE.RingGeometry(.002,.004,12),ring,x,gy+.007,z);dash.rotation.x=-Math.PI/2;
    }
    for(const x of [-.08,-.027,.027,.08]){const button=mesh(new THREE.RingGeometry(.003,.0045,16),ring,x,gy+.007,d*.34);button.rotation.x=-Math.PI/2;}
   }
  }
 }
 // Keep every material map owned by a visible part so normal disposal reaches it.
 const used=new Set<THREE.Material>();g.traverse(object=>{if(object instanceof THREE.Mesh)used.add(object.material as THREE.Material);});
 for(const material of [stone,wood,steel,dark,glass])if(!used.has(material))material.dispose();
 if(![...used].some(material=>Object.values(material).includes(stoneMap)))stoneMap.dispose();
 if(![...used].some(material=>Object.values(material).includes(steelMap)))steelMap.dispose();
 return g;
}
