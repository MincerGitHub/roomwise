import {test,expect,type Page} from '@playwright/test';
import {readFileSync} from 'node:fs';

const fixture=()=>JSON.parse(readFileSync(new URL('../../backend/tests/fixtures/whole-house-two-rooms.json',import.meta.url),'utf8'));
async function setup(page:Page){
 const scene=fixture();
 await page.route('**/api/startup-scene',route=>route.fulfill({json:{scene}}));
 await page.route('**/api/generate',route=>{const input=route.request().postDataJSON();return route.fulfill({json:{baseVersion:0,diagnostics:{message:'找到3套通过逐房间与全屋通路检查的方案。'},candidates:[1,2,3].map(index=>({id:'candidate-'+index,scope:input.scope,scene:input.scene,validation:{valid:true,issues:[],metrics:{}},summary:'通过检查',score:90,mode:'rules'}))}});});
 await page.goto('/');await expect(page.locator('.canvas-header')).toContainText('living');
 await expect(page.locator('.scene-canvas canvas')).toBeVisible();
}
async function expandPlans(page:Page){const toggle=page.getByRole('button',{name:'展开方案',exact:true});if(await toggle.count())await toggle.click();}

test('generation immediately previews switchable choices while preserving the collapsed plan list',async({page})=>{
 await setup(page);const panel=page.locator('#layout-candidates');
 await expect(page.getByRole('button',{name:'展开方案',exact:true})).toHaveAttribute('aria-expanded','false');await expect(panel).toBeHidden();
 await page.getByRole('button',{name:'生成当前房间布局',exact:true}).click();
 await expect(page.locator('.preview-options button')).toHaveCount(3);await expect(panel).toBeHidden();await expect(page.locator('.generation-result')).toHaveCount(0);
 await expect(page.locator('.preview-options button').first()).toHaveAttribute('aria-pressed','true');
 await page.locator('.preview-options button').nth(1).click();await expect(page.locator('.preview-options button').nth(1)).toHaveAttribute('aria-pressed','true');
 await page.getByRole('button',{name:'返回当前布局',exact:true}).click();await expect(panel).toBeHidden();
 await expect(page.getByRole('button',{name:'展开方案',exact:true})).toHaveAttribute('aria-expanded','false');
 await expandPlans(page);await expect(panel.locator('.candidate-card')).toHaveCount(3);
 await page.getByRole('button',{name:'折叠方案',exact:true}).click();await page.getByRole('button',{name:'生成当前房间布局',exact:true}).click();await expect(panel).toBeHidden();
 await expect(page.locator('.preview-options')).toBeVisible();await page.getByRole('button',{name:'返回当前布局',exact:true}).click();
 await expandPlans(page);await page.getByLabel('预览方案 1',{exact:true}).click();await expect(panel).toBeHidden();
 await page.getByRole('button',{name:'返回当前布局',exact:true}).click();await expect(panel).toBeVisible();
 await page.getByRole('button',{name:'折叠方案',exact:true}).click();
 await page.getByRole('button',{name:'生成当前房间布局',exact:true}).click();await expect(page.locator('.preview-options')).toBeVisible();
 await page.getByRole('button',{name:'应用当前房间方案',exact:true}).click();await expect(panel).toBeHidden();
 await page.locator('.house-room-selector').getByRole('button',{name:'总览',exact:true}).click();await page.getByRole('button',{name:'生成全屋布局',exact:true}).click();
 await expect(page.locator('.preview-options')).toBeVisible();await expect(panel).toBeHidden();
 await page.getByRole('button',{name:'应用全屋方案',exact:true}).click();await expect(panel).toBeHidden();await expect(page.locator('.generation-result')).toHaveCount(0);await expect(page.getByText('暂无方案，生成布局后可在这里查看。',{exact:true})).toBeHidden();
 await expect(page.getByRole('button',{name:'展开方案',exact:true})).toHaveAttribute('aria-expanded','false');
});

test('room heading has breathing room and opening the full furniture inspector keeps preview size and camera stable',async({page})=>{
 await setup(page);await page.setViewportSize({width:1440,height:844});
 const canvas=page.locator('.scene-canvas'),preview=page.locator('.room-preview');
 await expect(canvas).toHaveAttribute('data-camera',/.+/);
 await expect.poll(()=>canvas.evaluate(element=>{const camera=JSON.parse((element as HTMLElement).dataset.camera!);return Math.abs(camera.projection[5]/camera.projection[0]-element.clientWidth/element.clientHeight);})).toBeLessThan(.001);
 const before=await preview.boundingBox(),camera=await canvas.getAttribute('data-camera');
 const heading=await page.locator('.workspace-title').evaluate(el=>{const h=el.querySelector('h1')!.getBoundingClientRect(),sub=el.querySelector('.workspace-project-name')!.getBoundingClientRect(),name=el.getBoundingClientRect(),tabs=document.querySelector('.tool-rail')!.getBoundingClientRect();return {subtitleGap:sub.top-h.bottom,tabsGap:tabs.top-name.bottom};});
 expect(heading.subtitleGap).toBeGreaterThanOrEqual(5);expect(heading.tabsGap).toBeGreaterThanOrEqual(8);
 await page.locator('.item-card').first().click();await expect(page.locator('.inspector-fields')).toBeVisible();
 await expect.poll(async()=>Math.round((await preview.boundingBox())!.height)).toBe(Math.round(before!.height));
 await expect(canvas).toHaveAttribute('data-camera',camera!);
 await expect(page.getByLabel('家具所属房间',{exact:true})).toBeVisible();await expect(page.getByRole('button',{name:'移除这件家具',exact:true})).toBeVisible();
 await page.getByRole('button',{name:'返回家具列表',exact:true}).click();expect(Math.round((await preview.boundingBox())!.height)).toBe(Math.round(before!.height));
});

test('a failed generation keeps its reason while a collapsed empty list stays invisible',async({page})=>{
 await setup(page);await page.route('**/api/generate',route=>route.fulfill({json:{candidates:[],diagnostics:{message:'卧室的床无法放入，请调整尺寸或所属房间。'}}}));
 await page.getByRole('button',{name:'生成当前房间布局',exact:true}).click();await expect(page.locator('.generation-result')).toContainText('无法放入');
 await expect(page.locator('#layout-candidates')).toBeHidden();await expect(page.getByText('暂无方案，生成布局后可在这里查看。',{exact:true})).toBeHidden();
 await expandPlans(page);await expect(page.getByText('暂无方案，生成布局后可在这里查看。',{exact:true})).toBeVisible();
});
