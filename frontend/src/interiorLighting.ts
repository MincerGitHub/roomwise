import * as THREE from 'three';
import {RoomEnvironment} from 'three/addons/environments/RoomEnvironment.js';
import {EffectComposer} from 'three/addons/postprocessing/EffectComposer.js';
import {RenderPass} from 'three/addons/postprocessing/RenderPass.js';
import {GTAOPass} from 'three/addons/postprocessing/GTAOPass.js';
import {OutputPass} from 'three/addons/postprocessing/OutputPass.js';
import {ShaderPass} from 'three/addons/postprocessing/ShaderPass.js';
import {FXAAShader} from 'three/addons/shaders/FXAAShader.js';
import type {Room} from './types';

/** Glass and the selection overlay must not become solid AO occluders. */
class InteriorAO extends GTAOPass{
 render(renderer:THREE.WebGLRenderer,writeBuffer:THREE.WebGLRenderTarget,readBuffer:THREE.WebGLRenderTarget){
  const hidden:THREE.Object3D[]=[];
  this.scene.traverse(object=>{
   if(!object.visible||!(object instanceof THREE.Mesh))return;
   const materials=Array.isArray(object.material)?object.material:[object.material];
   if(materials.every(material=>material.transparent||!material.depthWrite)){hidden.push(object);object.visible=false;}
  });
  try{super.render(renderer,writeBuffer,readBuffer,0,false);}finally{for(const object of hidden)object.visible=true;}
 }
}

export class InteriorLighting{
 private environment:THREE.WebGLRenderTarget;
 private sun=new THREE.DirectionalLight(0xffeed5,2.6);
 private fill=new THREE.DirectionalLight(0xdce6ef,.5);
 private hemisphere=new THREE.HemisphereLight(0xf8f5ec,0xc3b9a5,.8);
 private composer:EffectComposer;
 private renderPass:RenderPass;
 private ao:InteriorAO;
 private output=new OutputPass();
 private antialias=new ShaderPass(FXAAShader);
 private camera:THREE.Camera;
 constructor(renderer:THREE.WebGLRenderer,private world:THREE.Scene,camera:THREE.Camera){
  this.camera=camera;
  const studio=new RoomEnvironment(),pmrem=new THREE.PMREMGenerator(renderer);
  this.environment=pmrem.fromScene(studio,.05);studio.dispose();pmrem.dispose();
  world.environment=this.environment.texture;world.environmentIntensity=.35;
  this.sun.castShadow=true;this.sun.shadow.mapSize.set(2048,2048);this.sun.shadow.bias=-.00012;
  this.sun.shadow.normalBias=.018;this.sun.shadow.radius=3;
  this.fill.position.set(7,6,-4);
  world.add(this.sun,this.sun.target,this.fill,this.hemisphere);
  this.composer=new EffectComposer(renderer);
  this.renderPass=new RenderPass(world,camera);this.ao=new InteriorAO(world,camera);
  this.ao.blendIntensity=.42;
  this.ao.updateGtaoMaterial({radius:.22,distanceExponent:1.5,thickness:.8,distanceFallOff:1,samples:16});
  this.ao.updatePdMaterial({radius:9,samples:16,rings:2});
  this.composer.addPass(this.renderPass);this.composer.addPass(this.ao);this.composer.addPass(this.output);this.composer.addPass(this.antialias);
 }
 fit(room:Room){
  const span=Math.max(room.width,room.depth),centre=new THREE.Vector3(room.width/2,0,room.depth/2);
  this.sun.position.copy(centre).add(new THREE.Vector3(-span*.45,Math.max(7,span*1.2),-span*.55));
  this.sun.target.position.copy(centre);this.sun.target.updateMatrixWorld();
  const camera=this.sun.shadow.camera,extent=Math.hypot(room.width,room.depth)/2+.8;
  camera.left=camera.bottom=-extent;camera.right=camera.top=extent;camera.near=.3;camera.far=Math.max(20,span*3);camera.updateProjectionMatrix();
  this.sun.shadow.needsUpdate=true;
 }
 resize(width:number,height:number){this.composer.setSize(width,height);const ratio=this.composer.renderer.getPixelRatio();this.antialias.uniforms.resolution.value.set(1/(width*ratio),1/(height*ratio));}
 render(camera:THREE.Camera,top:boolean){
  if(this.camera!==camera){
   this.camera=camera;this.renderPass.camera=camera;this.ao.camera=camera;
   this.ao.gtaoMaterial.defines.PERSPECTIVE_CAMERA=camera instanceof THREE.PerspectiveCamera?1:0;this.ao.gtaoMaterial.needsUpdate=true;
  }
  // Leave the canvas transparent so tone mapping only affects the model.
  this.ao.enabled=!top;this.composer.render();
 }
 dispose(){
  this.world.environment=null;this.environment.dispose();this.ao.dispose();this.renderPass.dispose();this.output.dispose();this.antialias.dispose();this.composer.dispose();this.sun.shadow.dispose();
 }
}
