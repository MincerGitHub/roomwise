import * as THREE from 'three';
import type {Scene} from './types';

export type InteriorRoom={polygon:number[][];bathroom:boolean};
export function containsPoint(polygon:number[][],x:number,z:number){
 let inside=false;
 for(let i=0,j=polygon.length-1;i<polygon.length;j=i++){
  const [ax,az]=polygon[i],[bx,bz]=polygon[j];
  if((az>z)!==(bz>z)&&x<(bx-ax)*(z-az)/(bz-az)+ax)inside=!inside;
 }
 return inside;
}
export function interiorRooms(scene:Scene,wholeHouse:boolean):InteriorRoom[]{
 const rooms=wholeHouse&&scene.house?scene.house.rooms:[{name:scene.house?.rooms.find(room=>room.id===scene.activeRoomId)?.name??scene.name,room:scene.room,originX:0,originZ:0}];
 return rooms.map(room=>({bathroom:/卫|浴|bath|toilet/i.test(room.name),polygon:(room.room.polygon?.length?room.room.polygon:[[0,0],[room.room.width,0],[room.room.width,room.room.depth],[0,room.room.depth]]).map(([x,z])=>[x+room.originX,z+room.originZ])}));
}

/** Geometry UVs use metres so all room sizes share the same material scale. */
export function floorUV(geometry:THREE.BufferGeometry,metres=1){
 const position=geometry.getAttribute('position'),uv=new Float32Array(position.count*2);
 for(let i=0;i<position.count;i++){uv[i*2]=position.getX(i)/metres;uv[i*2+1]=-position.getY(i)/metres;}
 geometry.setAttribute('uv',new THREE.BufferAttribute(uv,2));return geometry;
}
export function wallUV(geometry:THREE.BufferGeometry,metres=1){
 const position=geometry.getAttribute('position'),normal=geometry.getAttribute('normal'),uv=new Float32Array(position.count*2);
 for(let i=0;i<position.count;i++){
  uv[i*2]=(Math.abs(normal.getX(i))>.5?position.getZ(i):position.getX(i))/metres;uv[i*2+1]=position.getY(i)/metres;
 }
 geometry.setAttribute('uv',new THREE.BufferAttribute(uv,2));return geometry;
}

export class InteriorMaterials{
 readonly wood:THREE.MeshStandardMaterial;
 readonly tile:THREE.MeshStandardMaterial;
 readonly plaster:THREE.MeshStandardMaterial;
 readonly caps=new THREE.MeshStandardMaterial({color:0xeee9de,roughness:.68});
 readonly plinth=new THREE.MeshStandardMaterial({color:0xded8cb,roughness:.66});
 readonly edge=new THREE.MeshStandardMaterial({color:0xc6b9a2,roughness:.8});
 private textures:THREE.Texture[]=[];
 constructor(renderer:THREE.WebGLRenderer,onReady:()=>void,onError:()=>void){
  let failed=false;const manager=new THREE.LoadingManager(()=>{if(!failed)onReady();});manager.onError=()=>{failed=true;onError();};
  const loader=new THREE.TextureLoader(manager);
  const texture=(name:string,color=false)=>{
   const map=loader.load(`/materials/interior/${name}.webp`);map.wrapS=map.wrapT=THREE.RepeatWrapping;
   map.colorSpace=color?THREE.SRGBColorSpace:THREE.NoColorSpace;map.anisotropy=Math.min(8,renderer.capabilities.getMaxAnisotropy());this.textures.push(map);return map;
  };
  const material=(name:string,color:number,roughness:number,normal:number)=>new THREE.MeshStandardMaterial({
   map:texture(name+'-color',true),normalMap:texture(name+'-normal'),roughnessMap:texture(name+'-roughness'),
   color,roughness,side:THREE.DoubleSide,normalScale:new THREE.Vector2(normal,normal),envMapIntensity:.35,
  });
  this.wood=material('oak',0xffffff,1,.3);
  this.tile=material('limestone',0xffffff,1,.3);
  this.plaster=material('plaster',0xffffff,1,.17);
  for(const value of [this.wood,this.tile])for(const map of [value.map,value.normalMap,value.roughnessMap])map?.repeat.set(1/2.4,1/2.4);
  for(const value of [this.wood,this.tile,this.plaster,this.caps,this.plinth,this.edge])value.userData.sharedInterior=true;
 }
 dispose(){for(const map of this.textures)map.dispose();for(const value of [this.wood,this.tile,this.plaster,this.caps,this.plinth,this.edge])value.dispose();}
}
