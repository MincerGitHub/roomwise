import * as THREE from 'three';
import type {Room,Scene} from './types';
import {finishes,type FinishChanges,type ColorKey,type TextureId} from './surfaceColors';

export type InteriorRoom={polygon:number[][];bathroom:boolean;room:Room};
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
 return rooms.map(room=>({room:room.room,bathroom:/卫|浴|bath|toilet/i.test(room.name),polygon:(room.room.polygon?.length?room.room.polygon:[[0,0],[room.room.width,0],[room.room.width,room.room.depth],[0,room.room.depth]]).map(([x,z])=>[x+room.originX,z+room.originZ])}));
}

// A continuous wall may pass several rooms. Split at the room boundaries on
// either side so the midpoint test picks the correct finish for each face.
export function wallBreaks(rooms:InteriorRoom[],x:number,z:number,ux:number,uz:number,offset:number){
 if(rooms.length<2)return [];
 const cuts=new Set<number>();
 for(const {polygon} of rooms)for(let i=0;i<polygon.length;i++){
  const [ax,az]=polygon[i],[bx,bz]=polygon[(i+1)%polygon.length];
  const a=(az-z)*ux-(ax-x)*uz,b=(bz-z)*ux-(bx-x)*uz;
  for(const side of [-offset,offset]){
   if((a>side)===(b>side))continue;
   const t=(side-a)/(b-a);
   cuts.add((ax-x+t*(bx-ax))*ux+(az-z+t*(bz-az))*uz);
  }
 }
 return [...cuts].sort((a,b)=>a-b);
}

/** Geometry UVs use metres so all room sizes share the same material scale. */
export function floorUV(geometry:THREE.BufferGeometry,metres=1){
 const position=geometry.getAttribute('position'),uv=new Float32Array(position.count*2);
 for(let i=0;i<position.count;i++){uv[i*2]=position.getX(i)/metres;uv[i*2+1]=-position.getY(i)/metres;}
 geometry.setAttribute('uv',new THREE.BufferAttribute(uv,2));return geometry;
}
export function wallUV(geometry:THREE.BufferGeometry,along:number,height:number){
 const position=geometry.getAttribute('position'),normal=geometry.getAttribute('normal'),uv=new Float32Array(position.count*2);
 for(let i=0;i<position.count;i++){
  uv[i*2]=(Math.abs(normal.getX(i))>.5?position.getZ(i):position.getX(i)+along);uv[i*2+1]=position.getY(i)+height;
 }
 geometry.setAttribute('uv',new THREE.BufferAttribute(uv,2));return geometry;
}


type SurfaceMaterial={
 material:THREE.MeshStandardMaterial;
 room:Room;
 key:ColorKey;
 fallback:TextureId;
};

export class InteriorMaterials{
 readonly plaster:THREE.MeshStandardMaterial;
 readonly caps=new THREE.MeshStandardMaterial({color:0xeee9de,roughness:.68});
 readonly plinth=new THREE.MeshStandardMaterial({color:0xded8cb,roughness:.66});
 readonly edge=new THREE.MeshStandardMaterial({color:0xc6b9a2,roughness:.8});
 private sources=new Map<TextureId,THREE.MeshStandardMaterial>();
 private surfaces:SurfaceMaterial[]=[];
 private loader:THREE.TextureLoader;
 private anisotropy:number;
 constructor(renderer:THREE.WebGLRenderer,onReady:()=>void,onError:()=>void){
  let failed=false;
  const manager=new THREE.LoadingManager(()=>{if(!failed)onReady();});
  manager.onError=()=>{failed=true;onError();};
  this.loader=new THREE.TextureLoader(manager);
  this.anisotropy=Math.min(8,renderer.capabilities.getMaxAnisotropy());
  this.plaster=this.source('plaster');
  for(const value of [this.caps,this.plinth,this.edge])value.userData.sharedInterior=true;
 }
 // Load one set of maps per finish on first use, shared by all rooms.
 private source(id:TextureId){
  const cached=this.sources.get(id);
  if(cached)return cached;
  const {metres,normal}=finishes[id];
  const texture=(kind:'color'|'normal'|'roughness')=>{
   const map=this.loader.load('/materials/interior/'+id+'-'+kind+'.webp');
   map.wrapS=map.wrapT=THREE.RepeatWrapping;
   map.colorSpace=kind==='color'?THREE.SRGBColorSpace:THREE.NoColorSpace;
   map.anisotropy=this.anisotropy;
   map.repeat.set(1/metres,1/metres);
   return map;
  };
  const source=new THREE.MeshStandardMaterial({
   map:texture('color'),normalMap:texture('normal'),roughnessMap:texture('roughness'),
   normalScale:new THREE.Vector2(normal,normal),envMapIntensity:.35,
  });
  source.userData.sharedInterior=true;
  this.sources.set(id,source);
  return source;
 }
 private clearFinishes(){
  for(const {material} of this.surfaces)material.dispose();
  this.surfaces=[];
 }
 roomFinishes(rooms:InteriorRoom[]){
  this.clearFinishes();
  const clone=(room:Room,key:ColorKey,fallback:TextureId)=>{
   const material=this.source(fallback).clone();
   this.surfaces.push({room,material,key,fallback});
   return material;
  };
  return rooms.map(info=>({
   ...info,
   floor:clone(info.room,'floorColor',info.bathroom?'limestone':'oak'),
   wall:clone(info.room,'wallColor',info.bathroom?'limestone':'plaster'),
   kitchen:clone(info.room,'floorColor','limestone'),
  }));
 }
 setFinishes(changes:FinishChanges={}){
  for(const {material,room,key,fallback} of this.surfaces){
   const textureKey=key==='wallColor'?'wallTexture':'floorTexture';
   const selected=changes[textureKey]===undefined?room[textureKey]:changes[textureKey];
   const id=selected??fallback;
   const source=this.source(id);
   if(material.map!==source.map){
    material.map=source.map;
    material.normalMap=source.normalMap;
    material.roughnessMap=source.roughnessMap;
    material.normalScale.copy(source.normalScale);
   }
   const color=changes[key]===undefined?room[key]:changes[key];
   if(!color){material.color.set(0xffffff);continue;}
   // Remove the base texture's median in linear RGB before tinting.
   const reference=new THREE.Color(finishes[id].median);
   const tint=material.color.set(color);
   tint.r/=reference.r;tint.g/=reference.g;tint.b/=reference.b;
  }
 }
 dispose(){
  this.clearFinishes();
  for(const source of this.sources.values()){
   source.map?.dispose();source.normalMap?.dispose();source.roughnessMap?.dispose();source.dispose();
  }
  this.sources.clear();
  this.caps.dispose();this.plinth.dispose();this.edge.dispose();
 }
}
