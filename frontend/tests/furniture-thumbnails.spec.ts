import {test,expect,type Page} from '@playwright/test';

async function models(page:Page){
 await page.goto('/');
 const binaries=await page.evaluate(async()=>{
  const {exportFurnitureGLB}=await import('/src/furnitureMesh.ts' as string);
  const outputs=[];
  for(const color of ['#e83c36','#2868eb']){
   const blob=await exportFurnitureGLB({id:'fixture',label:'模型',category:'armchair',width:.6,height:.8,depth:.6,
    x:0,z:0,rotation:0,locked:false,keep:false,source:'brought',
    furnitureSnapshot:{parameters:{primaryColor:color,secondaryColor:color,material:'plastic'}}});
   outputs.push(Array.from(new Uint8Array(await blob.arrayBuffer())));
  }
  return outputs;
 });
 const urls=[];
 for(const [index,binary] of binaries.entries()){
  const response=await page.request.post('/api/assets',{multipart:{file:{name:`model-${index}.glb`,mimeType:'model/gltf-binary',buffer:Buffer.from(binary)}}});
  expect(response.ok()).toBe(true);urls.push((await response.json()).url as string);
 }
 return urls;
}

const furniture=(id:string,url:string)=>({id,label:id,category:'chair',width:.6,depth:.6,height:.8,x:2,z:2,rotation:0,locked:false,keep:false,source:'brought',assetUrl:url});
const scene=(items:unknown[])=>({id:'thumb-test',name:'模型缩略图回归',version:0,room:{width:6,depth:5,height:3,door:null,windows:[]},preferences:[],items});
async function load(page:Page,fixture:unknown){
 await page.locator('input[type=file][accept=".json"]').setInputFiles({name:'thumb-scene.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(fixture))});
 await expect(page.locator('.canvas-header')).toContainText('模型缩略图回归');
}

test('same-category cards show their actual different GLBs, ahead of photos, and reuse downloads on pose edits',async({page})=>{
 const urls=await models(page);
 const items=[{...furniture('red-chair',urls[0]),photoUrl:'/uploads/unused-photo.jpg'},furniture('blue-chair',urls[1])];
 const requests=new Map<string,number>();
 page.on('request',request=>{if(urls.includes(new URL(request.url()).pathname)){const key=new URL(request.url()).pathname;requests.set(key,(requests.get(key)||0)+1);}});
 await load(page,scene(items));
 const images=page.locator('.item-symbol img[data-thumbnail-source="model"]');
 await expect(images).toHaveCount(2);
 await expect.poll(()=>images.evaluateAll(elements=>elements.every(el=>(el as HTMLImageElement).complete&&(el as HTMLImageElement).naturalWidth>0))).toBe(true);
 await expect(page.locator('.scene-canvas')).toHaveAttribute('data-models',/loaded/);
 const sources=await images.evaluateAll(elements=>elements.map(el=>(el as HTMLImageElement).src));
 expect(sources[0]).not.toBe(sources[1]);
 const colors=await images.evaluateAll(elements=>elements.map(el=>{
  const image=el as HTMLImageElement,canvas=document.createElement('canvas');canvas.width=image.naturalWidth;canvas.height=image.naturalHeight;
  const context=canvas.getContext('2d')!;context.drawImage(image,0,0);
  const bytes=context.getImageData(0,0,canvas.width,canvas.height).data;
  let red=0,blue=0;
  for(let index=0;index<bytes.length;index+=4){if(bytes[index+3]<100)continue;if(bytes[index]>bytes[index+2]*1.5)red++;if(bytes[index+2]>bytes[index]*1.5)blue++;}
  return {red,blue};
 }));
 expect(colors[0].red).toBeGreaterThan(100);expect(colors[1].blue).toBeGreaterThan(100);
 expect(requests.get(urls[0])).toBe(1);expect(requests.get(urls[1])).toBe(1);
 await load(page,scene(items.map(item=>({...item,x:3.5,z:3,rotation:90}))));
 await expect(images).toHaveCount(2);
 expect(await images.evaluateAll(elements=>elements.map(el=>(el as HTMLImageElement).src))).toEqual(sources);
 expect(requests.get(urls[0])).toBe(1);expect(requests.get(urls[1])).toBe(1);
});

test('a changed model clears its old thumbnail while loading and does not show a template on failure',async({page})=>{
 const urls=await models(page);
 await load(page,scene([furniture('chair',urls[0])]));
 await expect(page.locator('.item-symbol img[data-thumbnail-source="model"]')).toHaveCount(1);
 let deliver!:()=>void;
 const gate=new Promise<void>(resolve=>{deliver=resolve});
 await page.route('**'+urls[1],async route=>{await gate;await route.fulfill({status:503});});
 await load(page,scene([furniture('chair',urls[1])]));
 const placeholder=page.locator('.item-symbol [data-thumbnail-state="loading"]');
 await expect(placeholder).toHaveAttribute('data-model-url',urls[1]);
 await expect(page.locator('.item-symbol img')).toHaveCount(0);
 deliver();
 await expect(page.locator('.item-symbol [data-thumbnail-state="error"]')).toHaveAttribute('data-thumbnail-source','model');
 await expect(page.locator('.item-symbol [data-thumbnail-source="template"]')).toHaveCount(0);
});
