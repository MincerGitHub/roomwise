import {test,expect} from '@playwright/test';
import {readFileSync} from 'node:fs';

function fixture(){return JSON.parse(readFileSync(new URL('../../demo/startup-bedroom/scene.json',import.meta.url),'utf8'));}
async function importScene(page:import('@playwright/test').Page,scene=fixture()){
 await page.goto('/');
 await page.locator('input[type=file][accept=".json"]').setInputFiles({name:'room-goals.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(scene))});
 await expect(page.locator('.canvas-header')).toContainText(scene.name);
}
async function send(page:import('@playwright/test').Page,text:string){
 const command=page.waitForResponse('**/api/command');
 const generation=page.waitForResponse('**/api/generate',{timeout:45000});
 await page.getByLabel('输入修改要求').fill(text);
 await page.getByLabel('发送要求',{exact:true}).click();
 expect((await(await command).json()).action).toBe('generate');
 return (await(await generation).json());
}

test('open-center intent is visible, checked, previewable and removable',async({page})=>{
 await importScene(page);
 const original=await page.locator('.scene-canvas').getAttribute('data-layout');
 const generated=await send(page,'我想要房间中间留出空间大一点');
 expect(generated.candidates.length).toBeGreaterThan(0);
 for(const candidate of generated.candidates){
  expect(candidate.scene.items).toHaveLength(6);
  const checked=await(await page.request.post('/api/validate',{data:{scene:candidate.scene}})).json();
  expect(checked.valid&&checked.requirements.satisfied&&checked.functionalSpaces.satisfied).toBe(true);
 }
 await expect(page.locator('.preview-banner')).toBeVisible();
 await page.getByRole('button',{name:'展开已识别的布局要求'}).click();
 await expect(page.locator('#identified-layout-requirements')).toContainText('房间中间留空 1.00 × 1.00 m');
 await page.getByRole('button',{name:'返回当前布局',exact:true}).click();
 await expect(page.locator('.scene-canvas')).toHaveAttribute('data-layout',original!);
 await page.getByRole('button',{name:'移除要求：房间中间留空 1.00 × 1.00 m'}).click();
 await expect(page.locator('#identified-layout-requirements')).toContainText('暂无要求');
});

test('bed centering moves blockers and only applies a validated preview',async({page})=>{
 const scene=fixture();
 await importScene(page,scene);
 const original=await page.locator('.scene-canvas').getAttribute('data-layout');
 const generated=await send(page,'把床移到房间中间，如果被某个家具挡住了，把那个家具移开');
 expect(generated.candidates.length).toBeGreaterThan(0);
 const candidate=generated.candidates[0];
 expect(candidate.requirements.checks).toEqual(expect.arrayContaining([expect.objectContaining({kind:'center_item',satisfied:true})]));
 expect(candidate.scene.items.find((i:{id:string})=>i.id==='cabinet-1')).toEqual(scene.items.find((i:{id:string})=>i.id==='cabinet-1'));
 await expect(page.locator('.preview-banner')).toBeVisible();
 await page.locator('.preview-banner').getByRole('button',{name:'应用此方案'}).click();
 await expect(page.getByRole('button',{name:'返回当前布局',exact:true})).toHaveCount(0);
 await page.getByRole('button',{name:'展开已识别的布局要求'}).click();
 await expect(page.locator('#identified-layout-requirements')).toContainText('放在房间中心附近');
 await expect(page.locator('#identified-layout-requirements .requirement-check.unmet')).toHaveCount(0);
 const undo=page.waitForResponse('**/api/command');
 await page.getByLabel('输入修改要求').fill('撤销');
 await page.getByLabel('发送要求',{exact:true}).click();
 expect((await(await undo).json()).action).toBe('undo');
 await expect(page.locator('.scene-canvas')).toHaveAttribute('data-layout',original!);
});

test('door corridor failure names the locked blocker in the conversation',async({page})=>{
 await importScene(page);
 const original=await page.locator('.scene-canvas').getAttribute('data-layout');
 const generated=await send(page,'我希望正对门的空间不要有任何家具');
 expect(generated.candidates).toHaveLength(0);
 await expect(page.locator('.editor-conversation')).toContainText('花格柜已锁定');
 await expect(page.locator('.editor-conversation')).toContainText('占用了要求留空的区域');
 await expect(page.locator('.scene-canvas')).toHaveAttribute('data-layout',original!);
 await expect(page.getByRole('button',{name:'返回当前布局',exact:true})).toHaveCount(0);
});

test('door corridor generates a usable preview after its blocker is explicitly unlocked',async({page})=>{
 const scene=fixture();
 scene.items.find((item:{id:string})=>item.id==='cabinet-1').locked=false;
 await importScene(page,scene);
 const generated=await send(page,'我希望正对门的空间不要有任何家具');
 expect(generated.candidates.length).toBeGreaterThan(0);
 for(const candidate of generated.candidates){
  const check=await(await page.request.post('/api/validate',{data:{scene:candidate.scene}})).json();
  expect(check.valid&&check.requirements.satisfied&&check.functionalSpaces.satisfied).toBe(true);
 }
 await expect(page.locator('.preview-banner')).toBeVisible();
});
