import * as THREE from 'three';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';

/** Decode embedded PNG/JPEG textures through HTMLImageElement for WebView compatibility. */
export function createFurnitureLoader(){
 const loader=new GLTFLoader();
 loader.register(parser=>({
  name:'ROOMWISE_material_integrity',
  beforeRoot:()=>{
   parser.textureLoader=new THREE.TextureLoader(parser.options.manager)
    .setCrossOrigin(parser.options.crossOrigin)
    .setRequestHeader(parser.options.requestHeader);
   return null;
  },
  afterRoot:async()=>{
   const materials=await parser.getDependencies('material') as THREE.Material[];
   for(let index=0;index<materials.length;index++){
    const definition=parser.json.materials?.[index],material=materials[index] as THREE.MeshStandardMaterial;
    if(definition?.pbrMetallicRoughness?.baseColorTexture&&!material.map){
     throw new Error('Furniture color texture failed to load');
    }
   }
  },
 }));
 return loader;
}
