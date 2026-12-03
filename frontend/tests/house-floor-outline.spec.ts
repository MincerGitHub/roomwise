import {test,expect} from '@playwright/test';

test('whole-house floor leaves an exterior cutout transparent instead of filling its bounding box',async({page})=>{
 const room={width:3,depth:5,height:2.7,polygon:[[0,0],[3,0],[3,5],[0,5]],door:null,windows:[]};
 const scene={id:'l-shaped-home',name:'L形全屋地板检查',version:0,room,items:[],preferences:[],activeRoomId:'left',
  house:{structure:{width:6,depth:5,height:2.7,door:null,windows:[],wallSegments:[],openings:[],spaces:[]},rooms:[
   {id:'left',name:'左房间',originX:0,originZ:0,room,items:[],preferences:[]},
   {id:'right',name:'右房间',originX:3,originZ:0,room:{...room,depth:3,polygon:[[0,0],[3,0],[3,3],[0,3]]},items:[],preferences:[]},
  ]}};
 await page.goto('/');await page.locator('input[type=file][accept=".json"]').setInputFiles({name:'l-shape.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(scene))});
 await expect(page.locator('.workspace-project-name')).toContainText(scene.name);
 await page.locator('.house-room-selector').getByRole('button',{name:'总览',exact:true}).click();await page.getByRole('button',{name:'俯视',exact:true}).click();
 const canvas=page.locator('.scene-canvas');await expect(canvas).toHaveAttribute('data-camera',/.+/);
 const sample=()=>canvas.evaluate(element=>{
  const camera=JSON.parse((element as HTMLElement).dataset.camera!),source=element.querySelector('canvas')!;
  const copy=document.createElement('canvas');copy.width=source.width;copy.height=source.height;const context=copy.getContext('2d')!;context.drawImage(source,0,0);
  const mul=(matrix:number[],vector:number[])=>Array.from({length:4},(_,row)=>matrix[row]*vector[0]+matrix[row+4]*vector[1]+matrix[row+8]*vector[2]+matrix[row+12]*vector[3]);
  const alpha=(x:number,z:number)=>{const clip=mul(camera.projection,mul(camera.view,[x,.003,z,1]));return context.getImageData(Math.round((clip[0]/clip[3]+1)/2*source.width),Math.round((1-clip[1]/clip[3])/2*source.height),1,1).data[3];};
  return {inside:alpha(1,2),cutout:alpha(5,4)};
 });
 await expect.poll(sample).toEqual({inside:255,cutout:0});
});

test('inset room floors meet thick walls and continue through internal and entrance doorways',async({page})=>{
 const room={width:2.66,depth:4.56,height:2.7,polygon:[[0,0],[2.66,0],[2.66,4.56],[0,4.56]],door:null,windows:[]};
 const wall=(id:string,x1:number,z1:number,x2:number,z2:number,thickness=.4)=>({id,x1,z1,x2,z2,thickness,height:2.7});
 const structure={width:6,depth:5,height:2.7,door:null,windows:[],spaces:[],wallSegments:[
  wall('top',0,0,6,0),wall('left',0,0,0,5),wall('bottom',0,5,3,5),wall('partition',3,0,3,5,.2),wall('right',6,0,6,3),wall('step',3,3,6,3),
 ],openings:[
  {id:'internal',kind:'door',wallId:'partition',offset:1,width:.8,sillHeight:0,height:2.1},
  {id:'entrance',kind:'door',wallId:'bottom',offset:1,width:.9,sillHeight:0,height:2.1},
 ]};
 const scene={id:'inset-home',name:'Inset floor regression',version:0,room,items:[],preferences:[],activeRoomId:'left',house:{structure,rooms:[
  {id:'left',name:'Left',originX:.22,originZ:.22,room,items:[],preferences:[]},
  {id:'right',name:'Right',originX:3.12,originZ:.22,room:{...room,depth:2.56,polygon:[[0,0],[2.66,0],[2.66,2.56],[0,2.56]]},items:[],preferences:[]},
 ]}};
 await page.goto('/');await page.locator('input[type=file][accept=".json"]').setInputFiles({name:'inset.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(scene))});
 await expect(page.locator('.workspace-project-name')).toContainText(scene.name);
 await page.locator('.house-room-selector button').first().click();await page.getByRole('button',{name:'俯视',exact:true}).click();
 const canvas=page.locator('.scene-canvas');await expect(canvas).toHaveAttribute('data-camera',/.+/);
 const sample=()=>canvas.evaluate(element=>{
  const camera=JSON.parse((element as HTMLElement).dataset.camera!),source=element.querySelector('canvas')!;
  const copy=document.createElement('canvas');copy.width=source.width;copy.height=source.height;const context=copy.getContext('2d')!;context.drawImage(source,0,0);
  const mul=(m:number[],v:number[])=>Array.from({length:4},(_,r)=>m[r]*v[0]+m[r+4]*v[1]+m[r+8]*v[2]+m[r+12]*v[3]);
  const pixel=(x:number,z:number)=>{const c=mul(camera.projection,mul(camera.view,[x,.003,z,1]));return [...context.getImageData(Math.round((c[0]/c[3]+1)/2*source.width),Math.round((1-c[1]/c[3])/2*source.height),1,1).data];};
  return {covered:[[1,.21],[.21,.21],[2.89,2.5],[3,1.4],[2.89,1.4],[3.11,1.4],[1.4,5],[1.4,5.18]].map(([x,z])=>pixel(x,z)[3]),cutout:pixel(5,4)[3],originalWall:pixel(1,.1),interior:pixel(1,.6)};
 });
 await expect.poll(async()=>{const s=await sample();return {covered:s.covered,cutout:s.cutout}}).toEqual({covered:Array(8).fill(255),cutout:0});
 // The wall retains its physical centerline rather than moving to the outside
 // of the structure's bounding box, where a floor-colored strip would appear.
 const colors=await sample();expect(colors.originalWall.slice(0,3)).not.toEqual(colors.interior.slice(0,3));
 await page.getByRole('button',{name:'三维',exact:true}).click();await page.getByRole('button',{name:'俯视',exact:true}).click();
 await expect.poll(async()=>{const s=await sample();return {covered:s.covered,cutout:s.cutout}}).toEqual({covered:Array(8).fill(255),cutout:0});
});
