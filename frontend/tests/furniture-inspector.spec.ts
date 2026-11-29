import {test,expect,type Page} from '@playwright/test';

async function fullInspector(page:Page){
 await expect(page.locator('.inventory-inspector')).toBeVisible();
 await expect(page.locator('.inspector-fields')).toBeVisible();
 const panel=page.locator('.sidebar-content');
 for(const label of ['名称','来源','家具宽','家具深','家具高','X','Z','角度°']){
  await expect(panel.getByLabel(label,{exact:true})).toBeVisible();
 }
 for(const label of ['切换保留状态','切换位置锁定','旋转90°','绑定模型/照片','移除这件家具']){
  await expect(panel.getByRole('button',{name:label,exact:true})).toBeVisible();
 }
 const bounds=await panel.evaluate(el=>{
  const panel=el.getBoundingClientRect();
  const last=el.querySelector('.inventory-inspector > .text-btn.danger')!.getBoundingClientRect();
  return {panelTop:panel.top,panelBottom:panel.bottom,lastBottom:last.bottom,
   overflow:getComputedStyle(el).overflowY,clientHeight:el.clientHeight,scrollHeight:el.scrollHeight};
 });
 expect(bounds.lastBottom).toBeLessThanOrEqual(bounds.panelBottom);
 expect(bounds.overflow).toBe('visible');
 expect(bounds.scrollHeight-bounds.clientHeight).toBeLessThanOrEqual(1);
}

test('compact cards open a complete inspector and rounded switches preserve keep and position locks',async({page})=>{
 await page.setViewportSize({width:1440,height:900});
 await page.goto('/');
 await expect(page.locator('.scene-canvas canvas')).toBeVisible();
 const first=page.locator('.item-card').first();
 expect((await first.boundingBox())!.height).toBeLessThan(155);
 await first.click();
 await fullInspector(page);
 await expect(page.locator('.inventory-list')).toBeHidden();
 const keep=page.getByRole('button',{name:'切换保留状态',exact:true});
 const lock=page.getByRole('button',{name:'切换位置锁定',exact:true});
 const position=page.locator('.sidebar-content').getByLabel('X',{exact:true});
 await expect(keep).toHaveAttribute('aria-pressed','false');
 await keep.click();await expect(keep).toHaveAttribute('aria-pressed','true');
 await expect(position).toBeEnabled();
 await lock.click();await expect(lock).toHaveAttribute('aria-pressed','true');
 await expect(position).toBeDisabled();
 await expect(page.getByRole('button',{name:'旋转90°',exact:true})).toBeDisabled();
 await expect.poll(()=>lock.locator('span').evaluate(el=>{
  const thumb=el.getBoundingClientRect(),track=el.parentElement!.getBoundingClientRect();
  return thumb.left>track.left+16&&thumb.right<=track.right&&thumb.top>=track.top&&thumb.bottom<=track.bottom;
 })).toBe(true);
 const shape=await lock.evaluate(el=>({radius:getComputedStyle(el).borderRadius,w:el.getBoundingClientRect().width,h:el.getBoundingClientRect().height}));
 expect(parseFloat(shape.radius)).toBeGreaterThanOrEqual(shape.h/2);
 await lock.click();await expect(position).toBeEnabled();
 await keep.focus();await page.keyboard.press('Space');await expect(keep).toHaveAttribute('aria-pressed','false');
 await page.getByRole('button',{name:'返回家具列表',exact:true}).click();
 await expect(first).toBeVisible();await expect(page.locator('.inventory-inspector')).toBeHidden();
});

for(const width of [390,320]){
 test(`mobile ${width} selection scrolls to a complete inspector without an inner clipping region`,async({page})=>{
  await page.setViewportSize({width,height:844});
  await page.goto('/');
  await expect(page.locator('.scene-canvas canvas')).toBeVisible();
  await page.locator('.item-card').first().click();
  await fullInspector(page);
  await expect.poll(()=>page.locator('.sidebar').evaluate(el=>Math.round(el.getBoundingClientRect().top))).toBeGreaterThanOrEqual(60);
  // A short document may clamp scrolling before the requested top margin;
  // the entire inspector then fits below the header without nested scrolling.
  await expect.poll(()=>page.locator('.sidebar').evaluate(el=>Math.round(el.getBoundingClientRect().top))).toBeLessThan(200);
  await expect.poll(()=>page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  const remove=page.getByRole('button',{name:'移除这件家具',exact:true});
  await remove.scrollIntoViewIfNeeded();
  const box=(await remove.boundingBox())!;
  expect(box.y+box.height).toBeLessThanOrEqual(844);
 });
}
