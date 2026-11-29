import * as THREE from 'three';
import {createFurniture,displayFurnitureVertexColors} from './furnitureMesh';
import {loadFurnitureModel,releaseFurnitureObject} from './furnitureModel';
import type {Item} from './types';

let renderer:THREE.WebGLRenderer|undefined;
const cache=new Map<string,Promise<string>>();

export function thumbnailKey(item:Item){
 return JSON.stringify([item.assetUrl||'',item.category,item.width,item.height,item.depth,item.furnitureSnapshot?.parameters]);
}

async function renderThumbnail(item:Item){
 const wrapper=new THREE.Group();
 try{
  if(item.assetUrl){
   const model=await loadFurnitureModel(item.assetUrl);
   wrapper.add(model);
   const bounds=new THREE.Box3().setFromObject(model),size=bounds.getSize(new THREE.Vector3());
   if(!size.toArray().every(value=>Number.isFinite(value)&&value>=.0001))throw new Error('Empty furniture model');
   displayFurnitureVertexColors(model);
   const center=bounds.getCenter(new THREE.Vector3());
   model.position.set(-center.x,-bounds.min.y,-center.z);
   wrapper.scale.set(item.width/size.x,item.height/size.y,item.depth/size.z);
  }else wrapper.add(createFurniture({...item,x:0,z:0,y:0,rotation:0}));
  // All cards share one offscreen context and store a static PNG afterwards.
  renderer??=new THREE.WebGLRenderer({antialias:true,alpha:true});
  renderer.setSize(320,240,false);
  renderer.outputColorSpace=THREE.SRGBColorSpace;
  renderer.toneMapping=THREE.ACESFilmicToneMapping;renderer.toneMappingExposure=1;
  const scene=new THREE.Scene();scene.add(wrapper,new THREE.HemisphereLight(0xffffff,0xd4d6ce,1.3));
  const light=new THREE.DirectionalLight(0xfff5e8,2.1);light.position.set(1,9,3);scene.add(light);
  const fill=new THREE.DirectionalLight(0xd8e4de,.6);fill.position.set(-5,3,-5);scene.add(fill);
  const bounds=new THREE.Box3().setFromObject(wrapper),center=bounds.getCenter(new THREE.Vector3());
  const radius=Math.max(.01,bounds.getBoundingSphere(new THREE.Sphere()).radius);
  const camera=new THREE.OrthographicCamera(-radius*1.39,radius*1.39,radius*1.04,-radius*1.04,.001,radius*10);
  camera.position.copy(center).add(new THREE.Vector3(1,.72,1.35).normalize().multiplyScalar(radius*4));camera.lookAt(center);
  renderer.render(scene,camera);
  return renderer.domElement.toDataURL('image/png');
 }finally{
  releaseFurnitureObject(wrapper);
  renderer?.renderLists.dispose();
 }
}

export function furnitureThumbnail(item:Item){
 const key=thumbnailKey(item),previous=cache.get(key);
 if(previous){cache.delete(key);cache.set(key,previous);return previous;}
 const promise=renderThumbnail(item).catch(error=>{if(cache.get(key)===promise)cache.delete(key);throw error;});
 cache.set(key,promise);
 while(cache.size>96)cache.delete(cache.keys().next().value!);
 return promise;
}
