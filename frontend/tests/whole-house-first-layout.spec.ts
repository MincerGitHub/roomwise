import {test,expect} from '@playwright/test';
import {readFileSync} from 'node:fs';

test('whole-house generation repairs a room before requesting multiple room alternatives',async({page})=>{
 const scene=JSON.parse(readFileSync(new URL('../../backend/tests/fixtures/whole-house-two-rooms.json',import.meta.url),'utf8'));
 const active=scene.house.rooms.find((r:{id:string})=>r.id===scene.activeRoomId);
 active.items[0].x=99;
 scene.items=structuredClone(active.items);
 const ids=scene.house.rooms.flatMap((r:{items:{id:string}[]})=>r.items.map(i=>i.id)).sort();
 await page.route('**/api/startup-scene',r=>r.fulfill({json:{scene}}));
 await page.goto('/');
 await page.locator('.house-room-selector').getByRole('button',{name:'总览',exact:true}).click();
 const response=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/generate');
 await page.getByRole('button',{name:'生成全屋布局',exact:true}).click();
 const generated=await response;
 expect(generated.request().postDataJSON().scope).toBe('house');
 const result=await generated.json();
 expect(result.candidates.length,JSON.stringify(result.diagnostics)).toBeGreaterThan(0);
 expect(result.diagnostics.roomAssignment.attempts[0].phase).toBe('first_complete');
 for(const candidate of result.candidates){
  expect(candidate.scope).toBe('house');
  expect(candidate.houseValidation.valid).toBe(true);
  expect(candidate.scene.house.rooms.flatMap((r:{items:{id:string}[]})=>r.items.map(i=>i.id)).sort()).toEqual(ids);
 }
 await expect(page.getByRole('group',{name:'切换方案',exact:true})).toBeVisible();
 await expect(page.getByRole('button',{name:'应用全屋方案',exact:true})).toBeEnabled();
 await expect(page.locator('.preview-inspection summary')).toContainText('空间检查通过');
 await page.screenshot({path:'test-results/whole-house-first-layout.png',fullPage:true});
});
