import {test,expect,type Page} from '@playwright/test';
import {readFileSync} from 'node:fs';

function fixture(){return JSON.parse(readFileSync(new URL('../../backend/tests/fixtures/whole-house-two-rooms.json',import.meta.url),'utf8'));}
function owners(scene:any){return Object.fromEntries(scene.house.rooms.flatMap((room:any)=>room.items.map((item:any)=>[item.id,room.id])));}
async function importScene(page:Page,scene:any){
 await page.goto('/');await page.locator('input[type=file][accept=".json"]').setInputFiles({name:'room-assignment.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(scene))});
 await expect(page.locator('.canvas-header')).toContainText(scene.name);
}
async function exported(page:Page){
 const pending=page.waitForEvent('download');await page.getByRole('button',{name:'导出JSON',exact:true}).click();
 const stream=await(await pending).createReadStream();let text='';for await(const chunk of stream!)text+=chunk.toString();return JSON.parse(text);
}
function wrongRooms(){
 const scene=fixture();
 for(const room of scene.house.rooms){Object.assign(room.items[0],room.id==='living'?{category:'double_bed',width:1.5,depth:2,height:.8,label:'床'}:{category:'sofa',width:1.8,depth:.8,height:.8,label:'沙发'});}
 scene.items=structuredClone(scene.house.rooms[0].items);return scene;
}
async function generateHouse(page:Page){
 await page.locator('.house-room-selector').getByRole('button',{name:'总览',exact:true}).click();
 const pending=page.waitForResponse('**/api/generate',{timeout:65000});await page.getByRole('button',{name:'生成全屋布局',exact:true}).click();
 const response=await pending;expect(response.ok()).toBe(true);const generated=await response.json();expect(generated.candidates.length).toBeGreaterThan(0);return generated;
}

test('manual room assignment preserves its lock, saves, and undo restores the source room',async({page})=>{
 await importScene(page,fixture());await page.locator('.item-card').first().click();
 const toggle=page.getByRole('button',{name:'切换所属房间锁定',exact:true});
 await expect(toggle).toHaveAttribute('aria-pressed','false');await toggle.click();await expect(toggle).toHaveAttribute('aria-pressed','true');
 const before=await exported(page);const response=page.waitForResponse('**/api/house/furniture-room');
 await page.getByLabel('家具所属房间',{exact:true}).selectOption('bedroom');expect((await response).ok()).toBe(true);
 await expect(page.getByLabel('家具所属房间',{exact:true})).toHaveValue('bedroom');
 await expect(toggle).toHaveAttribute('aria-pressed','true');
 const moved=await exported(page);expect(owners(moved)['lamp-0']).toBe('bedroom');expect(moved.house.rooms.flatMap((r:any)=>r.items)).toHaveLength(2);
 const saved=page.waitForResponse('**/api/scenes/save');await page.getByRole('button',{name:'保存方案',exact:true}).click();const save=await(await saved).json();
 const reopened=await(await page.request.get('/api/scenes/'+save.id)).json();expect(reopened.house).toEqual(moved.house);
 await page.getByRole('button',{name:'撤销',exact:true}).click();expect((await exported(page)).house).toEqual(before.house);
 await expect(page.getByLabel('家具所属房间',{exact:true})).toHaveValue('living');
});

test('default generation shows actual cross-room changes before applying',async({page})=>{
 await importScene(page,wrongRooms());const before=await exported(page);const result=await generateHouse(page);
 for(const candidate of result.candidates){expect(owners(candidate.scene)).toEqual({'lamp-0':'bedroom','lamp-1':'living'});expect(candidate.houseValidation.valid).toBe(true);expect(candidate.roomTransfers).toHaveLength(2);}
 await page.locator('.preview-inspection summary').click();await expect(page.getByRole('region',{name:'家具房间调整'})).toBeVisible();
 await expect(page.locator('.room-transfers')).toContainText('床：living → bedroom');
 await expect(page.locator('.room-transfers')).toContainText('沙发：bedroom → living');
 await page.getByRole('button',{name:'返回当前全屋',exact:true}).click();expect((await exported(page)).house).toEqual(before.house);
 await page.getByRole('button',{name:'展开方案',exact:true}).click();
 await page.getByLabel('预览方案 1',{exact:true}).click();await page.getByRole('button',{name:'应用全屋方案',exact:true}).click();
 expect(owners(await exported(page))).toEqual({'lamp-0':'bedroom','lamp-1':'living'});
});

test('room lock pins ownership while position is unlocked, and position lock also disables manual transfer',async({page})=>{
 await importScene(page,wrongRooms());await page.locator('.item-card').first().click();
 await page.getByRole('button',{name:'切换所属房间锁定',exact:true}).click();
 await expect(page.getByRole('button',{name:'切换位置锁定',exact:true})).toHaveAttribute('aria-pressed','false');
 const result=await generateHouse(page);for(const candidate of result.candidates){expect(owners(candidate.scene)['lamp-0']).toBe('living');}
 await page.getByRole('button',{name:'返回当前全屋',exact:true}).click();
 await page.locator('.house-room-selector').getByRole('button',{name:'living',exact:true}).click();
 await page.getByRole('button',{name:'家具',exact:true}).click();await page.locator('.item-card').first().click();
 await page.getByRole('button',{name:'切换位置锁定',exact:true}).click();await expect(page.getByLabel('家具所属房间',{exact:true})).toBeDisabled();
 await expect(page.locator('.room-assignment-hint')).toHaveAttribute('aria-label',/位置已锁定/);
});
