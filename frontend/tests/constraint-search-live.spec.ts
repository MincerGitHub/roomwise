import {test,expect} from '@playwright/test';
import {fileURLToPath} from 'node:url';

test('local no-model search returns a validated preview with declared use space before apply',async({page})=>{
 test.setTimeout(120000);
 const scene={id:'constraint-live',name:'本机约束搜索验证',version:0,
  room:{width:5.5,depth:4.5,height:2.7,door:{wall:'south',offset:.4,width:.9,clearance:.9},windows:[]},
  items:[
   {id:'bed',label:'床',category:'double_bed',width:1.5,depth:2,height:.62,x:3.7,z:2,rotation:0,locked:false,keep:false,source:'brought',functionalProfile:{bedsideAccess:.55}},
   {id:'desk',label:'书桌',category:'desk',width:1.2,depth:.6,height:.75,x:1.5,z:3.8,rotation:180,locked:false,keep:false,source:'brought'},
   {id:'chair',label:'椅子',category:'chair',width:.46,depth:.46,height:.88,x:1.5,z:3,rotation:0,locked:false,keep:false,source:'brought',functionalProfile:{rearUseDepth:.55}},
  ],preferences:[],roomGoals:[]};
 // Only provide a deterministic synthetic starting scene. Engine status,
 // generation and validation all use the isolated real local backend.
 await page.route('**/api/startup-scene',route=>route.fulfill({json:{scene}}));
 await page.goto('/');await expect(page.locator('.canvas-header')).toContainText(scene.name);
 await page.getByLabel('布局方法').selectOption('constraints');
 const generate=page.getByRole('button',{name:'生成布局',exact:true});await expect(generate).toBeEnabled({timeout:15000});
 const answer=page.waitForResponse(r=>r.url().endsWith('/api/generate')&&r.request().method()==='POST',{timeout:70000});
 await generate.click();const response=await answer;expect(response.status()).toBe(200);
 const data=await response.json();expect(data.candidates.length).toBeGreaterThan(0);
 expect(data.diagnostics.modelAttempted).toBe(false);
 for(const candidate of data.candidates){
  expect(candidate.mode).toBe('constraints');expect(candidate.provenance.layoutNetwork).toBe(false);
  expect(candidate.validation.valid).toBe(true);expect(candidate.functionalSpaces.satisfied).toBe(true);
  expect(candidate.scene.items.map((i:any)=>[i.id,i.width,i.depth,i.height])).toEqual(scene.items.map(i=>[i.id,i.width,i.depth,i.height]));
  expect(candidate.scene.items.find((i:any)=>i.id==='bed').functionalProfile.bedsideAccess).toBe(.55);
  expect(candidate.scene.items.find((i:any)=>i.id==='chair').functionalProfile.rearUseDepth).toBe(.55);
 }
 await expect(page.locator('.preview-candidates')).toBeVisible();
 await page.locator('.preview-inspection > summary').click();
 await expect(page.getByLabel('预览检查详情')).toContainText('通过 · 已声明参数');
 await expect(page.getByRole('button',{name:'应用当前房间方案',exact:true})).toBeEnabled();
 await page.screenshot({path:fileURLToPath(new URL('../../runtime/constraint-entry-study-20261208/web-entry-desktop.png',import.meta.url)),fullPage:true});
 await page.setViewportSize({width:390,height:844});
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
 await page.screenshot({path:fileURLToPath(new URL('../../runtime/constraint-entry-study-20261208/web-entry-mobile.png',import.meta.url)),fullPage:true});
 // User-facing application is an explicit action; merely generating a result
 // must leave the base scene available and require an apply button.
});
