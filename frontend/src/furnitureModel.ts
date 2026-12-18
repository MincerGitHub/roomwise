import * as THREE from 'three';
import {createFurnitureLoader} from './furnitureLoader';

type AssetBytes={promise:Promise<ArrayBuffer>;bytes:number};
const assets=new Map<string,AssetBytes>();
const maxBytes=64*1024*1024;

function trim(){
 let bytes=[...assets.values()].reduce((total,entry)=>total+entry.bytes,0);
 for(const [url,entry] of assets){
  if(bytes<=maxBytes&&assets.size<=24)break;
  if(!entry.bytes)continue;
  assets.delete(url);bytes-=entry.bytes;
 }
}

function modelBytes(url:string){
 const cached=assets.get(url);
 if(cached){assets.delete(url);assets.set(url,cached);return cached.promise;}
 const loader=new THREE.FileLoader();loader.setResponseType('arraybuffer');
 const entry:AssetBytes={promise:Promise.resolve(new ArrayBuffer(0)),bytes:0};
 entry.promise=loader.loadAsync(url).then(value=>{
  if(!(value instanceof ArrayBuffer))throw new Error('Invalid furniture model');
  entry.bytes=value.byteLength;trim();return value;
 }).catch(error=>{if(assets.get(url)===entry)assets.delete(url);throw error;});
 assets.set(url,entry);
 return entry.promise;
}

/** Reuse downloaded bytes, but each consumer owns its geometry and textures. */
export async function loadFurnitureModel(url:string){
 const bytes=await modelBytes(url);
 const resourcePath=new URL('.',new URL(url,document.baseURI)).href;
 try{
  const gltf=await createFurnitureLoader().parseAsync(bytes,resourcePath);
  return gltf.scene;
 }catch(error){assets.delete(url);throw error;}
}

export function releaseFurnitureObject(object:THREE.Object3D){
 const geometries=new Set<THREE.BufferGeometry>(),materials=new Set<THREE.Material>(),textures=new Set<THREE.Texture>();
 object.traverse(child=>{
  if(!(child instanceof THREE.Mesh||child instanceof THREE.LineSegments))return;
  geometries.add(child.geometry);
  for(const material of Array.isArray(child.material)?child.material:[child.material]){
   materials.add(material);
   for(const value of Object.values(material))if(value instanceof THREE.Texture)textures.add(value);
  }
 });
 textures.forEach(texture=>texture.dispose());materials.forEach(material=>material.dispose());geometries.forEach(geometry=>geometry.dispose());
}
