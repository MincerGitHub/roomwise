import {test,expect} from '@playwright/test';
import {readFileSync} from 'node:fs';

test('a generated lamp can be requested at the bed head by its unprefixed name',async({page})=>{
 await page.goto('/');await page.getByRole('button',{name:'体验全屋布局',exact:true}).click();
 await page.locator('.house-room-selector').getByRole('button',{name:'卧室',exact:true}).click();
 const before=await page.locator('.scene-canvas').getAttribute('data-layout');
 const commandReply=page.waitForResponse('**/api/command');
 const generation=page.waitForResponse('**/api/generate',{timeout:60000});
 await page.getByLabel('输入修改要求').fill('白罩落地灯放在床头');await page.getByLabel('发送要求').click();
 const command=await(await commandReply).json();expect(command.action).toBe('generate');
 expect(command.parser).toBe('offline_restricted_chinese');
 expect(command.scene.preferences).toEqual(expect.arrayContaining([expect.objectContaining({kind:'bedside',itemId:'lamp-1',targetId:'bed-1',required:true,side:'either'})]));
 const result=await(await generation).json();expect(result.candidates.length).toBeGreaterThan(0);
 for(const candidate of result.candidates){
  expect(candidate.validation.valid).toBe(true);expect(candidate.houseValidation.valid).toBe(true);
  const relation=candidate.requirements.checks.find((c:any)=>c.kind==='bedside'&&c.itemId==='lamp-1');
  expect(relation.satisfied).toBe(true);expect(relation.metrics.overlapAreaM2).toBe(0);
 }
 await expect(page.locator('.command-warning')).toHaveCount(0);
 const closePreview=page.getByRole('button',{name:'返回当前布局',exact:true});
 if(await closePreview.count())await closePreview.click();
 await expect(page.locator('.scene-canvas')).toHaveAttribute('data-layout',before!);
 await page.getByLabel('展开方案',{exact:true}).click();await page.getByLabel('预览方案 1',{exact:true}).click();
 await expect(page.locator('.preview-banner')).toBeVisible();
 const lamp=result.candidates[0].scene.items.find((i:any)=>i.id==='lamp-1');
 await expect.poll(async()=>JSON.parse(await page.locator('.scene-canvas').getAttribute('data-layout')||'[]').find((i:any)=>i[0]==='lamp-1')).toEqual([lamp.id,lamp.x,lamp.z,lamp.rotation]);
 await page.getByRole('button',{name:'返回当前布局',exact:true}).click();
 await expect(page.locator('.scene-canvas')).toHaveAttribute('data-layout',before!);
});

test('a narrow bedroom with wardrobe and bedside table can generate the lamp head request',async({page})=>{
 const scene=JSON.parse(readFileSync(new URL('../../backend/tests/fixtures/bedroom-bedside-lamp.json',import.meta.url),'utf8'));
 scene.preferences=[];scene.house.rooms[1].preferences=[];
 await page.goto('/');await page.locator('input[type=file][accept=".json"]').setInputFiles({name:'bedroom.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(scene))});
 await expect(page.locator('.item-card')).toHaveCount(5,{timeout:20000});
 const commandReply=page.waitForResponse('**/api/command');const generation=page.waitForResponse('**/api/generate',{timeout:60000});
 await page.getByLabel('输入修改要求').fill('落地灯放在床头');await page.getByLabel('发送要求').click();
 expect((await(await commandReply).json()).action).toBe('generate');
 const response=await(await generation).json();expect(response.candidates.length).toBeGreaterThan(0);
 for(const candidate of response.candidates){
  expect(candidate.scene.items.map((i:any)=>i.id).sort()).toEqual(scene.items.map((i:any)=>i.id).sort());
  expect(candidate.validation.valid).toBe(true);expect(candidate.requirements.satisfied).toBe(true);expect(candidate.houseValidation.valid).toBe(true);
  expect(candidate.functionalSpaces.satisfied).toBe(true);
  expect(candidate.validation.metrics.doorConflicts).toBe(0);expect(candidate.validation.metrics.cabinetDoorConflicts).toBe(0);
 }
 await expect(page.locator('.preview-options')).toBeVisible();
 await expect(page.getByRole('button',{name:'应用当前房间方案',exact:true})).toBeEnabled();
 await expect(page.locator('.generation-result')).toHaveCount(0);
});
