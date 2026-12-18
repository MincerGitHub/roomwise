import {test,expect,type Page} from '@playwright/test';
import {readFileSync} from 'node:fs';

function fixture(){return JSON.parse(readFileSync(new URL('../../backend/tests/fixtures/whole-house-two-rooms.json',import.meta.url),'utf8'));}
async function importHouse(page:Page,scene=fixture()){
 await page.goto('/');
 await page.locator('input[type=file][accept=".json"]').setInputFiles({name:'house.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(scene))});
 await expect(page.locator('.canvas-header')).toContainText(scene.name);
}
async function exported(page:Page){
 const download=page.waitForEvent('download');await page.getByRole('button',{name:'导出JSON',exact:true}).click();
 const stream=await(await download).createReadStream();let text='';for await(const chunk of stream!)text+=chunk.toString();return JSON.parse(text);
}

test('whole-house preview applies and saves all rooms, undo restores all rooms',async({page})=>{
 await importHouse(page);const before=await exported(page);
 await page.locator('.house-room-selector').getByRole('button',{name:'总览',exact:true}).click();
 const result=page.waitForResponse('**/api/generate',{timeout:60000});
 await page.getByRole('button',{name:'生成全屋布局',exact:true}).click();const response=await result;
 expect(response.request().postDataJSON().scope).toBe('house');const generated=await response.json();expect(generated.candidates.length).toBeGreaterThan(0);
 await expect(page.getByRole('button',{name:'应用全屋方案',exact:true})).toBeVisible();
 const canvas=page.locator('.scene-canvas');await expect.poll(async()=>JSON.parse(await canvas.getAttribute('data-layout')||'[]').length).toBe(2);
 const candidate=generated.candidates[0];expect(candidate.houseValidation.valid).toBe(true);
 await page.getByRole('button',{name:'返回当前全屋',exact:true}).click();
 expect((await exported(page)).house).toEqual(before.house);
 await page.getByRole('button',{name:'展开方案',exact:true}).click();
 await page.getByLabel('预览方案 1',{exact:true}).click();await page.getByRole('button',{name:'应用全屋方案',exact:true}).click();
 const applied=await exported(page);expect(applied.house).toEqual(candidate.scene.house);
 const save=page.waitForResponse('**/api/scenes/save');await page.getByRole('button',{name:'保存方案',exact:true}).click();const saved=await(await save).json();
 const reopened=await(await page.request.get('/api/scenes/'+saved.id)).json();expect(reopened.house).toEqual(applied.house);
 await page.getByRole('button',{name:'撤销',exact:true}).click();expect((await exported(page)).house).toEqual(before.house);
});

test('current-room generation after whole-house generation leaves other room untouched',async({page})=>{
 await importHouse(page);
 await page.locator('.house-room-selector').getByRole('button',{name:'总览',exact:true}).click();
 let result=page.waitForResponse('**/api/generate',{timeout:60000});await page.getByRole('button',{name:'生成全屋布局',exact:true}).click();await result;
 await page.getByRole('button',{name:'应用全屋方案',exact:true}).click();
 await page.locator('.house-room-selector').getByRole('button',{name:'bedroom',exact:true}).click();
 const before=await exported(page);const other=before.house.rooms.find((r:{id:string})=>r.id!==before.activeRoomId);
 result=page.waitForResponse('**/api/generate',{timeout:60000});await page.getByRole('button',{name:'生成当前房间布局',exact:true}).click();
 const response=await result;expect(response.request().postDataJSON().scope).toBe('room');const generated=await response.json();expect(generated.candidates.length).toBeGreaterThan(0);
 await expect(page.locator('.preview-options')).toBeVisible();await expect(page.getByRole('button',{name:'应用当前房间方案',exact:true})).toBeVisible();
 for(const candidate of generated.candidates)expect(candidate.scene.house.rooms.find((r:{id:string})=>r.id===other.id)).toEqual(other);
 await page.getByRole('button',{name:'应用当前房间方案',exact:true}).click();
 const after=await exported(page);expect(after.house.rooms.find((r:{id:string})=>r.id===other.id)).toEqual(other);
 await page.getByRole('button',{name:'撤销',exact:true}).click();expect((await exported(page)).house).toEqual(before.house);
});

test('one impossible room prevents applying a partial whole-house result and names the room',async({page})=>{
 const scene=fixture();scene.house.rooms[1].items[0].width=20;
 await importHouse(page,scene);const before=await exported(page);
 await page.locator('.house-room-selector').getByRole('button',{name:'总览',exact:true}).click();
 const result=page.waitForResponse('**/api/generate',{timeout:60000});await page.getByRole('button',{name:'生成全屋布局',exact:true}).click();
 const generated=await(await result).json();expect(generated.candidates).toHaveLength(0);
 await expect(page.locator('.generation-result')).toContainText('bedroom');
 await expect(page.getByRole('button',{name:'应用全屋方案',exact:true})).toHaveCount(0);
 expect((await exported(page)).house).toEqual(before.house);
});

test('whole-house example opens the supplied furniture without saving over user scenes',async({page})=>{
 await page.goto('/');const savedBefore=await(await page.request.get('/api/scenes')).json();
 await page.getByRole('button',{name:'体验全屋布局',exact:true}).click();
 await expect(page.getByRole('button',{name:'生成全屋布局',exact:true})).toBeVisible({timeout:20000});
 await expect(page.locator('.canvas-header')).toContainText('全屋示例');
 await expect(page.getByLabel('全屋入户门')).toBeVisible();
 const state=await exported(page);expect(state.house.rooms.map((r:{name:string})=>r.name)).toEqual(['客餐厅','卧室','卫生间']);const items=state.house.rooms.flatMap((r:{items:any[]})=>r.items);expect(items.length).toBe(20);expect(items.filter((item:any)=>item.assetUrl).length).toBe(12);expect(items.filter((item:any)=>item.locked).length).toBe(13);
 expect(items.filter((item:any)=>item.category==='wall_cabinet')).toHaveLength(2);
 for(const category of ['refrigerator','washing_machine','water_heater','toilet','wall_tv','range_hood'])expect(items.filter((item:any)=>item.category===category)).toHaveLength(1);
 for(const item of items.filter((item:any)=>item.assetUrl)){const model=await page.request.get(item.assetUrl);expect(model.ok()).toBe(true);expect((await model.body()).subarray(0,4).toString()).toBe('glTF');}
 await expect.poll(async()=>JSON.parse(await page.locator('.scene-canvas').getAttribute('data-models')||'[]').filter((model:any)=>model.status==='loaded').length,{timeout:60000}).toBe(12);
 expect((await(await page.request.get('/api/scenes')).json()).scenes).toEqual(savedBefore.scenes);
});
