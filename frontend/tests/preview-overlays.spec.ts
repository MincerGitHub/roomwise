import {test,expect,type Page} from '@playwright/test';
import {readFileSync} from 'node:fs';

const fixture=()=>JSON.parse(readFileSync(new URL('../../backend/tests/fixtures/whole-house-two-rooms.json',import.meta.url),'utf8'));
async function setup(page:Page){
 const scene=fixture();
 await page.route('**/api/startup-scene',route=>route.fulfill({json:{scene}}));
 await page.route('**/api/scenes',route=>route.fulfill({json:{scenes:Array.from({length:35},(_,index)=>({id:'saved-'+index,name:`保存方案 ${index+1}`,version:1,updatedAt:'2026-12-02T07:30:00Z'}))}}));
 await page.route('**/api/scenes/saved-*',route=>route.fulfill({json:{...scene,id:'saved-opened',name:'已打开的方案',version:1}}));
 await page.route('**/api/generate',route=>{const data=route.request().postDataJSON();return route.fulfill({json:{baseVersion:0,diagnostics:{message:'找到3套方案'},candidates:[1,2,3].map(index=>({id:'preview-'+index,scene:data.scene,scope:data.scope,validation:{valid:true,issues:[],metrics:{}},summary:'布局通过',score:90-index,mode:'rules'}))}});});
 await page.goto('/');await expect(page.locator('.canvas-header')).toContainText('living');
 await page.getByRole('button',{name:'生成当前房间布局',exact:true}).click();
 await expect(page.locator('.preview-options')).toBeVisible();
 return scene;
}

test('preview has one set of scheme controls and returns to a collapsed list until manually opened',async({page})=>{
 await setup(page);
 await expect(page.locator('#layout-candidates')).toBeHidden();await expect(page.getByRole('button',{name:'折叠方案',exact:true})).toHaveCount(0);
 await expect(page.locator('.preview-options button')).toHaveCount(3);
 await page.locator('.preview-options').getByRole('button',{name:'方案 3',exact:true}).click();await expect(page.locator('.preview-options').getByRole('button',{name:'方案 3',exact:true})).toHaveAttribute('aria-pressed','true');
 await page.getByRole('button',{name:'返回当前布局',exact:true}).click();await expect(page.locator('#layout-candidates')).toBeHidden();
 await page.getByRole('button',{name:'展开方案',exact:true}).click();await expect(page.locator('#layout-candidates')).toBeVisible();
 await page.getByLabel('预览方案 2',{exact:true}).click();await expect(page.locator('#layout-candidates')).toBeHidden();
});

test('saved plan dialog covers the viewport, keeps its heading visible and scrolls internally',async({page})=>{
 await setup(page);
 const open=page.getByRole('button',{name:'打开已保存方案',exact:true});await open.click();const dialog=page.getByRole('dialog',{name:'本机保存的方案'});
 await expect(dialog).toBeVisible();await expect(page.locator('.room-preview .workspace-modal')).toHaveCount(0);
 expect(await dialog.evaluate(el=>(el as HTMLDialogElement).open)).toBe(true);
 await expect(dialog.locator('.saved-row')).toHaveCount(35);
 for(const width of [1440,390]){
  await page.setViewportSize({width,height:844});const bounds=await dialog.boundingBox();expect(bounds!.x).toBeGreaterThanOrEqual(0);expect(bounds!.y).toBeGreaterThanOrEqual(0);expect(bounds!.y+bounds!.height).toBeLessThanOrEqual(844);
  const body=dialog.locator('.workspace-modal-body');expect(await body.evaluate(el=>el.scrollHeight>el.clientHeight)).toBe(true);
  await body.evaluate(el=>el.scrollTo({top:el.scrollHeight}));await expect(dialog.getByRole('heading',{name:'本机保存的方案'})).toBeInViewport();await expect(dialog.getByRole('button',{name:'关闭窗口',exact:true})).toBeInViewport();await expect(dialog.locator('.saved-row').last()).toBeInViewport();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
 }
 await page.keyboard.press('Escape');await expect(dialog).toHaveCount(0);await expect(open).toBeFocused();await expect(page.locator('.preview-options')).toBeVisible();
 await open.click();await page.getByRole('dialog',{name:'本机保存的方案'}).locator('.saved-row').first().click();await expect(page.getByRole('dialog')).toHaveCount(0);await expect(page.locator('.workspace-project-name')).toContainText('已打开的方案');
});

test('workspace dialog remains visible above the fullscreen room preview',async({page})=>{
 await setup(page);await page.getByRole('button',{name:'全屏预览',exact:true}).click();await expect(page.locator('.editor-workspace')).toHaveClass(/is-fullscreen/);
 await page.getByRole('button',{name:'实验记录',exact:true}).click();const dialog=page.getByRole('dialog',{name:'训练与验证记录'});await expect(dialog).toBeVisible();
 expect(await dialog.evaluate(el=>document.fullscreenElement?.contains(el))).toBe(true);
 await page.keyboard.press('Escape');await expect(dialog).toHaveCount(0);await expect(page.locator('.editor-workspace')).toHaveClass(/is-fullscreen/);
 await page.getByRole('button',{name:'退出全屏',exact:true}).click();
});
