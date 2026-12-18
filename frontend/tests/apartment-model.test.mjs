import {test,after} from 'node:test';
import assert from 'node:assert/strict';
import {buildSync} from 'esbuild';
import {createRequire} from 'node:module';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import * as THREE from 'three';

// Compile in memory, resolving Three from this project without generated files.
const root=fileURLToPath(new URL('..',import.meta.url));
const compiled=buildSync({stdin:{contents:"export * from './src/apartmentPlan'; export * from './src/apartmentModel'",resolveDir:root},bundle:true,write:false,platform:'node',format:'cjs',external:['three']}).outputFiles[0].text;
const module={exports:{}};new Function('require','module','exports',compiled)(createRequire(path.join(root,'package.json')),module,module.exports);
const {apartmentPlan,apartmentWalls,tracePoint,createApartmentModel,disposeApartment}=module.exports;
const model=createApartmentModel({height:2.7,wallHeight:2.7});model.updateMatrixWorld(true);
after(()=>disposeApartment(model));
const inside=(point,polygon)=>{let result=false;for(let i=0,j=polygon.length-1;i<polygon.length;j=i++){const [x,z]=polygon[i],[px,pz]=polygon[j];if((z>point[1])!==(pz>point[1])&&point[0]<(px-x)*(point[1]-z)/(pz-z)+x)result=!result}return result};

test('the source scale and all three bedrooms survive reconstruction without overlapping floors',()=>{
 assert.equal(apartmentPlan.rooms.filter(r=>r.kind==='bedroom').length,3);
 assert.ok(Math.abs(tracePoint(493,180)[0]-3.1)<.005);
 assert.ok(Math.abs(tracePoint(919,180)[0]-7.9)<.00001);
 for(let x=-.2;x<8;x+=.137)for(let z=.031;z<10.4;z+=.137){
  const rooms=apartmentPlan.rooms.filter(room=>inside([x,z],room.polygon));assert.ok(rooms.length<=1,`Overlapping rooms at ${x},${z}: ${rooms.map(r=>r.id)}`);
 }
});
test('all door and window apertures are real holes, with solid sills and headers',()=>{
 const wallRoot=model.getObjectByName('walls');
 for(const wall of apartmentWalls){const group=wallRoot.getObjectByName(wall.id),solids=group.children.filter(child=>child.name==='wall-solid');
  const intersects=(x,y)=>{const start=new THREE.Vector3(x,y,-wall.thickness-1).applyMatrix4(group.matrixWorld),end=new THREE.Vector3(x,y,wall.thickness+1).applyMatrix4(group.matrixWorld);return new THREE.Raycaster(start,end.clone().sub(start).normalize(),0,start.distanceTo(end)).intersectObjects(solids).length>0};
  for(const o of wall.openings){const x=o.offset+o.width/2;assert.ok(!intersects(x,o.sill+.4),`${wall.id} has a sealed ${o.kind}`);if(o.sill>.1)assert.ok(intersects(x,o.sill/2),`${wall.id} lost its sill`);if(o.sill+o.height<2.65)assert.ok(intersects(x,o.sill+o.height+.02),`${wall.id} lost its header`)}
 }
});
test('all internal living spaces are reachable through the modeled door openings',()=>{
 const blockers=[];model.traverse(o=>{if(o.name==='wall-solid')blockers.push(new THREE.Box3().setFromObject(o).expandByScalar(.07))});
 const step=.12,columns=70,rows=88,walkable=new Set(),world=(x,z)=>[-.3+x*step,.02+z*step];
 for(let iz=0;iz<rows;iz++)for(let ix=0;ix<columns;ix++){const [x,z]=world(ix,iz);if(apartmentPlan.rooms.some(r=>inside([x,z],r.polygon))&&!blockers.some(b=>b.containsPoint(new THREE.Vector3(x,.6,z))))walkable.add(iz*columns+ix)}
 const [entryX,entryZ]=tracePoint(300,300),start=Math.round((entryZ-.02)/step)*columns+Math.round((entryX+.3)/step),seen=new Set([start]),queue=[start];assert.ok(walkable.has(start));
 for(let i=0;i<queue.length;i++){const current=queue[i];for(const next of [current-1,current+1,current-columns,current+columns])if(walkable.has(next)&&!seen.has(next)){seen.add(next);queue.push(next)}}
 for(const room of apartmentPlan.rooms.filter(r=>r.kind!=='outdoor'))assert.ok([...seen].some(cell=>inside(world(cell%columns,Math.floor(cell/columns)),room.polygon)),`No route to ${room.id}`);
});
test('full height geometry uses metre units and preserves the L shaped footprint',()=>{
 const bounds=new THREE.Box3().setFromObject(model),size=bounds.getSize(new THREE.Vector3());assert.ok(size.x>7.9&&size.x<8.3);assert.ok(size.z>10.2&&size.z<10.6);assert.ok(Math.abs(bounds.max.y-2.7)<1e-6);
 const vacant=tracePoint(780,250);assert.ok(apartmentPlan.rooms.every(r=>!inside(vacant,r.polygon)),'Recess above the upper bedroom was filled');
 const raised=createApartmentModel({height:3,wallHeight:3});assert.ok(Math.abs(new THREE.Box3().setFromObject(raised).max.y-3)<1e-6);disposeApartment(raised);
});
