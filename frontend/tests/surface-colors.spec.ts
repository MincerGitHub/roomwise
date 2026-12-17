import {test,expect,type Page} from '@playwright/test';
import {readFileSync} from 'node:fs';

const button=(page:Page,name:string)=>page.getByRole('button',{name,exact:true});
async function loadScene(page:Page,scene:unknown){
 await page.goto('/');
 await page.locator('input[type=file][accept=".json"]').setInputFiles({
  name:'colors.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(scene))
 });
 await expect(page.locator('.canvas-header')).toContainText('配色测试');
 await expect(page.locator('.scene-canvas')).toHaveAttribute('data-materials','ready',{timeout:30000});
}
async function save(page:Page){
 const response=page.waitForResponse('**/api/scenes/save');
 await button(page,'保存方案').click();
 const saved=await(await response).json();
 expect(saved.id).toBeTruthy();
 return (await page.request.get('/api/scenes/'+saved.id)).json();
}

test('room and whole-house finishes survive save, undo and per-surface reset',async({page})=>{
 const fixture=JSON.parse(readFileSync(new URL('../../backend/tests/fixtures/whole-house-two-rooms.json',import.meta.url),'utf8'));
 fixture.name='配色测试';
 await loadScene(page,fixture);
 const room=(name:string)=>page.locator('.house-room-selector').getByRole('button',{name,exact:true});
 await room('bedroom').click();
 await button(page,'配色').click();
 await button(page,'胡桃木').click();
 await expect(button(page,'胡桃木')).toHaveCSS('background-color','rgb(130, 89, 66)');
 await button(page,'应用配色').click();
 await room('总览').click();
 await button(page,'配色').click();
 await expect(page.getByText('多种颜色',{exact:true})).toBeVisible();
 await button(page,'鼠尾草绿').click();
 await button(page,'应用配色').click();
 const scene=await save(page);
 const [living,bedroom]=scene.house.rooms;
 expect(living.room.floorColor).toBeUndefined();
 expect(living.room.wallColor).toBe('#a3b6a1');
 expect(bedroom.room).toMatchObject({floorColor:'#825942',wallColor:'#a3b6a1'});
 expect(scene.room).toEqual(bedroom.room);
 await button(page,'撤销').click();
 await button(page,'配色').click();
 await expect(button(page,'墙面恢复原色')).toBeDisabled();
 await button(page,'地板恢复原色').click();
 await button(page,'应用配色').click();
 for(const target of (await save(page)).house.rooms){
  expect(target.room.floorColor).toBeUndefined();
  expect(target.room.wallColor).toBeUndefined();
 }
});

test('changing bath tile colors previews independent wall and floor pixels and Escape discards it',async({page})=>{
 await loadScene(page,{name:'配色测试 卫生间',id:'bathroom',version:0,room:{width:4,depth:4,height:2.7,windows:[],door:null},items:[],preferences:[]});
 const canvas=page.locator('.scene-canvas');
 // Count strongly blue and strongly red pixels in the rendered WebGL canvas.
 const pixels=()=>canvas.evaluate(host=>{
  const source=host.querySelector('canvas')!,copy=document.createElement('canvas');
  copy.width=source.width;copy.height=source.height;
  const ctx=copy.getContext('2d')!;
  ctx.drawImage(source,0,0);
  const data=ctx.getImageData(0,0,copy.width,copy.height).data;
  let blue=0,red=0;
  for(let i=0;i<data.length;i+=4){
   if(data[i+2]>data[i]+70)blue++;
   if(data[i]>data[i+2]+70)red++;
  }
  return {red:red>1000,blue:blue>1000};
 });
 await button(page,'配色').click();
 await page.getByLabel('自定义地板颜色').fill('#1238fc');
 await expect.poll(pixels).toEqual({blue:true,red:false});
 await page.getByLabel('自定义墙面颜色').fill('#fa2510');
 await expect.poll(pixels).toEqual({blue:true,red:true});
 await page.keyboard.press('Escape');
 await expect.poll(pixels).toEqual({blue:false,red:false});
 await expect(page.locator('.surface-palette')).toBeHidden();
 await button(page,'配色').click();
 await page.getByLabel('自定义墙面颜色').fill('#814b6f');
 await button(page,'应用配色').click();
 expect((await save(page)).room.wallColor).toBe('#814b6f');
});

test('textures can be mixed with colors, saved per room and reset without repainting',async({page})=>{
 const fixture=JSON.parse(readFileSync(new URL('../../backend/tests/fixtures/whole-house-two-rooms.json',import.meta.url),'utf8'));
 fixture.name='配色测试';
 await loadScene(page,fixture);
 const choose=async(name:string)=>button(page,name).click();
 await choose('bedroom');
 await choose('纹理');
 await choose('人字拼');
 await choose('木格栅');
 await choose('配色');
 await choose('胡桃木');
 await choose('纹理');
 await expect(button(page,'人字拼')).toHaveAttribute('aria-pressed','true');
 await choose('应用全部更改');
 await choose('总览');
 await choose('纹理');
 await expect(page.getByText('多种纹理',{exact:true})).toHaveCount(2);
 await choose('小白砖');
 await choose('应用纹理');
 const scene=await save(page);
 const [living,bedroom]=scene.house.rooms;
 expect(living.room.floorTexture).toBeUndefined();
 expect(living.room.wallTexture).toBe('subway');
 expect(bedroom.room).toMatchObject({floorTexture:'parquet',wallTexture:'subway',floorColor:'#825942'});
 expect(scene.room).toEqual(bedroom.room);
 await choose('撤销');
 await choose('bedroom');
 await choose('纹理');
 await expect(button(page,'木格栅')).toHaveAttribute('aria-pressed','true');
 await choose('地板恢复默认纹理');
 await choose('应用纹理');
 const reset=await save(page);
 expect(reset.room.floorTexture).toBeUndefined();
 expect(reset.room).toMatchObject({wallTexture:'slats',floorColor:'#825942'});
});

test('texture preview draws new pixels, cancels and fits small screens',async({page})=>{
 const errors:string[]=[];
 page.on('pageerror',error=>errors.push(error.message));
 page.on('response',response=>{if(response.url().includes('/materials/')&&!response.ok())errors.push(response.url());});
 await page.setViewportSize({width:320,height:760});
 await loadScene(page,{name:'配色测试',id:'textures',version:0,room:{width:4,depth:4,height:2.7,windows:[],door:null},items:[],preferences:[]});
 await button(page,'纹理').click();
 const panel=page.locator('.surface-palette');
 await expect(panel.locator('img')).toHaveCount(10);
 await expect.poll(()=>panel.locator('img').evaluateAll(nodes=>nodes.every(n=>(n as HTMLImageElement).naturalWidth>0))).toBe(true);
 expect(await panel.evaluate(el=>el.scrollWidth<=el.clientWidth)).toBe(true);
 const canvas=page.locator('.scene-canvas canvas');
 const snapshot=()=>canvas.evaluate(el=>(el as HTMLCanvasElement).toDataURL());
 const original=await snapshot();
 await button(page,'人字拼').click();
 await expect.poll(async()=>await snapshot()!==original).toBe(true);
 await button(page,'木格栅').click();
 await page.keyboard.press('Escape');
 await expect(panel).toBeHidden();
 await button(page,'纹理').click();
 await expect(button(page,'地板恢复默认纹理')).toBeDisabled();
 await expect(button(page,'墙面恢复默认纹理')).toBeDisabled();
 await expect.poll(async()=>await snapshot()===original).toBe(true);
 expect(errors).toEqual([]);
});

test('mobile palette leaves the preview visible and fits the screen',async({page})=>{
 await page.setViewportSize({width:390,height:844});
 await page.goto('/');
 await button(page,'配色').click();
 const panel=page.locator('.surface-palette');
 await expect(panel).toBeVisible();
 const canvas=await page.locator('.preview-viewport').boundingBox();
 const box=await panel.boundingBox();
 expect(box!.y).toBeGreaterThanOrEqual(canvas!.y+canvas!.height-1);
 expect(box!.x+box!.width).toBeLessThanOrEqual(390);
 await button(page,'白蜡木').click();
 await button(page,'暖白').click();
 await button(page,'应用配色').click();
 await expect(panel).toHaveCount(0);
});
