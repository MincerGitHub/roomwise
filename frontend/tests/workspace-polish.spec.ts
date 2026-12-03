import {test,expect,type Page} from '@playwright/test';
import {readFileSync} from 'node:fs';

const fixture=()=>JSON.parse(readFileSync(new URL('../../backend/tests/fixtures/whole-house-two-rooms.json',import.meta.url),'utf8'));
const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jp1sAAAAASUVORK5CYII=','base64');
async function load(page:Page,scene=fixture()){
 await page.goto('/');await page.locator('input[type=file][accept=".json"]').setInputFiles({name:'polish.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(scene))});
 await expect(page.locator('.canvas-header')).toContainText(scene.name);
}
async function exported(page:Page){
 const pending=page.waitForEvent('download');await page.getByRole('button',{name:'导出JSON',exact:true}).click();let text='';
 for await(const chunk of await(await pending).createReadStream())text+=chunk.toString();return JSON.parse(text);
}

test('room names follow navigation and renaming preserves the overall plan name when saving',async({page})=>{
 const original=fixture();await load(page,original);await page.getByRole('button',{name:'房间',exact:true}).click();
 await expect(page.locator('.workspace-title h1')).toHaveText('living');await expect(page.getByLabel('房间名称',{exact:true})).toHaveValue('living');
 await page.getByLabel('房间名称',{exact:true}).fill('阅读客厅');
 await expect(page.locator('.workspace-title h1')).toHaveText('阅读客厅');await expect(page.locator('.house-room-selector')).toContainText('阅读客厅');
 await page.locator('.house-room-selector').getByRole('button',{name:'bedroom',exact:true}).click();await expect(page.locator('.workspace-title h1')).toHaveText('bedroom');
 await page.locator('.house-room-selector').getByRole('button',{name:'总览',exact:true}).click();await expect(page.locator('.workspace-title h1')).toHaveText(original.name);
 const pending=page.waitForResponse('**/api/scenes/save');await page.getByRole('button',{name:'保存方案',exact:true}).click();const saved=await(await pending).json();
 const reopened=await(await page.request.get('/api/scenes/'+saved.id)).json();expect(reopened.name).toBe(original.name);
 expect(reopened.house.rooms.find((room:any)=>room.id==='living').name).toBe('阅读客厅');expect(reopened.house.structure.spaces.find((room:any)=>room.id==='living').name).toBe('阅读客厅');
});

test('validation count stays anchored to its icon on desktop and mobile, with sharper cards',async({page})=>{
 const scene=fixture();scene.items[0].x=-2;
 await load(page,scene);const check=page.getByRole('button',{name:'检查',exact:true});await expect(check.locator('.check-count')).toBeVisible();
 for(const width of [1440,390]){
  await page.setViewportSize({width,height:1000});
  const sizes=await check.evaluate(button=>{const badge=button.querySelector('.check-count')!.getBoundingClientRect(),icon=button.querySelector('.tool-icon')!.getBoundingClientRect(),bounds=button.getBoundingClientRect();return {badge:{x:badge.x,y:badge.y,right:badge.right,bottom:badge.bottom},icon:{x:icon.x,y:icon.y,right:icon.right},button:{x:bounds.x,y:bounds.y,right:bounds.right,bottom:bounds.bottom}};});
  expect(sizes.badge.x).toBeGreaterThan(sizes.icon.x);expect(sizes.badge.y).toBeLessThan(sizes.icon.y);
  expect(sizes.badge.right).toBeLessThanOrEqual(sizes.button.right);expect(sizes.badge.y).toBeGreaterThanOrEqual(sizes.button.y);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
 }
 for(const selector of ['.sidebar','.room-preview','.item-card'])expect(await page.locator(selector).first().evaluate(el=>parseFloat(getComputedStyle(el).borderTopLeftRadius))).toBeLessThanOrEqual(14);
});

test('floorplan upload previews a selected image and can cancel without changing the scene',async({page})=>{
 await load(page);await page.getByRole('button',{name:'房间',exact:true}).click();const before=await exported(page);
 await page.getByRole('button',{name:'上传户型图',exact:true}).click();const dialog=page.getByRole('dialog',{name:'上传户型图'});await expect(dialog).toBeVisible();
 await expect(dialog.getByRole('button',{name:'识别并生成'})).toBeDisabled();
 await dialog.getByLabel('选择户型图文件').setInputFiles({name:'bad.txt',mimeType:'text/plain',buffer:Buffer.from('text')});await expect(dialog.getByRole('alert')).toContainText('JPG');
 await dialog.getByLabel('选择户型图文件').setInputFiles({name:'户型.png',mimeType:'image/png',buffer:png});await expect(dialog.getByAltText('待识别的户型图')).toBeVisible();
 await expect(dialog.getByRole('button',{name:'识别并生成'})).toBeEnabled();await dialog.getByRole('button',{name:'取消',exact:true}).click();await expect(dialog).toHaveCount(0);
 expect(await exported(page)).toEqual(before);
});

test('floorplan recognition displays pending and retry states and opens the editor on success',async({page})=>{
 const scene=fixture();await load(page,scene);await page.getByRole('button',{name:'房间',exact:true}).click();
 let attempts=0,release!:()=>void;const gate=new Promise<void>(resolve=>release=resolve);
 await page.route('**/api/floorplan/analyze',async route=>{attempts++;if(attempts===1){await gate;await route.fulfill({status:400,json:{detail:'未识别到闭合房间，请使用清晰完整的户型图'}});}else await route.fulfill({json:{house:scene.house,room:scene.room,activeRoomId:scene.activeRoomId,referenceImageUrl:'/uploads/floorplans/test.png'}});});
 await page.route('**/uploads/floorplans/test.png',route=>route.fulfill({body:png,contentType:'image/png'}));
 await page.getByRole('button',{name:'上传户型图',exact:true}).click();const dialog=page.getByRole('dialog',{name:'上传户型图'});
 await dialog.getByLabel('选择户型图文件').setInputFiles({name:'plan.png',mimeType:'image/png',buffer:png});
 await dialog.getByRole('button',{name:'识别并生成'}).click();await expect(dialog.getByRole('status')).toContainText('正在识别');await expect(dialog.getByRole('button',{name:'取消',exact:true})).toBeDisabled();
 release();await expect(dialog.getByRole('alert')).toContainText('未识别到闭合房间');await expect(dialog.getByAltText('待识别的户型图')).toBeVisible();
 await expect(dialog.getByRole('button',{name:'重新识别'})).toBeEnabled();
 await dialog.getByRole('button',{name:'重新识别'}).click();await expect(dialog).toHaveCount(0);await expect(page.locator('.floorplan-workspace')).toBeVisible();expect(attempts).toBe(2);
});
