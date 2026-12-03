import {test,expect} from '@playwright/test';

test('many model-only library cards render on scroll without losing the room canvas',async({page})=>{
 await page.goto('/');
 const binary=await page.evaluate(async()=>{
  const module=await import('/src/furnitureMesh.ts' as string);
  const blob=await module.exportFurnitureGLB({id:'fixture',label:'测试椅',category:'armchair',width:.6,height:.9,depth:.7,
   x:0,z:0,rotation:0,locked:false,keep:true,source:'brought'});
  return Array.from(new Uint8Array(await blob.arrayBuffer()));
 });
 const properties={label:'模型椅',category:'armchair',subtype:null,width:.6,depth:.7,height:.9,
  dimensionSources:{width:'user',depth:'user',height:'user'},evidence:{width:'模型尺寸',depth:'模型尺寸',height:'模型尺寸'},
  parameters:{},styleTags:['模型尺寸'],frontDirection:'positive_z'};
 const assets=Array.from({length:20},(_,index)=>({id:'asset-'+index,version:1,properties:{...properties,label:'模型椅'+index},photoUrls:[],
  assetUrl:'/uploads/assets/preview.glb',snapshot:{...properties,label:'模型椅'+index,version:1,dimensionsConfirmed:true,photoUrls:[]},
  modelSource:{kind:'imported_glb',note:'test fixture'},updatedAt:'2026-11-22'}));
 await page.route('**/api/furniture',r=>r.fulfill({json:{assets,drafts:[]}}));
 await page.route('**/uploads/assets/preview.glb',r=>r.fulfill({body:Buffer.from(binary),contentType:'model/gltf-binary'}));
 await page.evaluate(()=>{(window as any).roomContextLost=false;document.querySelector('.scene-canvas canvas')!
  .addEventListener('webglcontextlost',()=>{(window as any).roomContextLost=true})});
 await page.getByRole('button',{name:'自有家具库',exact:true}).click();
 const cards=page.locator('.owned-furniture-card');await expect(cards).toHaveCount(20);
 const dialog=page.getByRole('dialog');const body=dialog.locator('.workspace-modal-body');
 expect(await dialog.evaluate(element=>element.matches(':modal'))).toBe(true);
 for(const width of [1440,390,320]){
  await page.setViewportSize({width,height:844});
  const bounds=await dialog.boundingBox();expect(bounds!.x).toBeGreaterThanOrEqual(0);expect(bounds!.y).toBeGreaterThanOrEqual(0);expect(bounds!.x+bounds!.width).toBeLessThanOrEqual(width);expect(bounds!.y+bounds!.height).toBeLessThanOrEqual(844);
  expect(await body.evaluate(element=>element.scrollWidth<=element.clientWidth)).toBe(true);
  await cards.last().scrollIntoViewIfNeeded();
  await expect(dialog.getByRole('heading',{name:'自有家具库 · 从图片添加'})).toBeInViewport();
  await expect(dialog.getByRole('button',{name:'关闭自有家具库'})).toBeInViewport();
  const button=cards.last().getByRole('button',{name:'加入当前房间'});await expect(button).toBeInViewport();
  expect(await button.evaluate(element=>{const r=element.getBoundingClientRect();return element.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2));})).toBe(true);
 }
 await page.setViewportSize({width:1440,height:1000});
 for(const index of [0,9,19]){
  await cards.nth(index).scrollIntoViewIfNeeded();await expect(cards.nth(index).locator('canvas')).toBeVisible();
  await expect.poll(()=>page.locator('.owned-furniture-card canvas').count()).toBeLessThan(16);
 }
 expect(await page.evaluate(()=>(window as any).roomContextLost)).toBe(false);
 await page.getByRole('button',{name:'关闭自有家具库'}).click();await expect(page.locator('.scene-canvas canvas')).toBeVisible();
 await expect(page.getByRole('button',{name:'自有家具库',exact:true})).toBeFocused();
 await page.getByRole('button',{name:'自有家具库',exact:true}).click();await page.keyboard.press('Escape');await expect(page.getByRole('dialog')).toHaveCount(0);
});

test('furniture library stays above the fullscreen workspace and preserves it on dismissal',async({page})=>{
 await page.route('**/api/furniture',route=>route.fulfill({json:{assets:[],drafts:[]}}));
 await page.goto('/');await page.getByRole('button',{name:'全屏预览',exact:true}).click();
 await expect(page.locator('.editor-workspace')).toHaveClass(/is-fullscreen/);
 // The normal header is hidden in fullscreen; the library is also available
 // through the furniture panel's image-import action.
 await page.getByRole('button',{name:'家具',exact:true}).click();
 await page.getByRole('button',{name:'从图片生成家具',exact:true}).click();
 const dialog=page.getByRole('dialog');await expect(dialog).toBeVisible();
 expect(await dialog.evaluate(element=>element.matches(':modal')&&document.fullscreenElement?.contains(element))).toBe(true);
 await expect(dialog.getByRole('button',{name:'关闭自有家具库'})).toBeInViewport();
 await page.keyboard.press('Escape');await expect(dialog).toHaveCount(0);
 await expect(page.locator('.editor-workspace')).toHaveClass(/is-fullscreen/);
 await page.getByRole('button',{name:'退出全屏',exact:true}).click();
});
