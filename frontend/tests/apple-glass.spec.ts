import {test,expect} from '@playwright/test';

test('cards lift softly and button release follows a spring without duplicating clicks',async({page})=>{
 await page.goto('/');
 await expect(page.locator('.scene-canvas canvas')).toBeVisible();
 const panel=page.locator('.sidebar');
 const material=await panel.evaluate(el=>({blur:getComputedStyle(el).backdropFilter,background:getComputedStyle(el).backgroundImage}));
 expect(material.blur).toContain('blur(28px)');
 expect(material.background).toContain('gradient');
 const card=page.locator('.item-card').first();
 await page.mouse.move(600,70);
 const before=await card.boundingBox();
 await card.hover();
 await expect.poll(async()=>{
  const rect=await card.boundingBox();return Math.round((before?.y??0)-(rect?.y??0));
 }).toBe(3);
 const shadow=await card.evaluate(el=>getComputedStyle(el).boxShadow);
 expect(shadow).not.toBe('none');

 const button=page.getByRole('button',{name:'房间',exact:true});
 await button.evaluate(el=>{
  el.setAttribute('data-clicks','0');
  el.addEventListener('click',()=>el.setAttribute('data-clicks',String(Number(el.getAttribute('data-clicks'))+1)));
 });
 await button.hover();
 await page.mouse.down();
 await expect.poll(()=>button.evaluate(el=>Number(getComputedStyle(el).getPropertyValue('--press-scale')))).toBeLessThan(.98);
 await page.mouse.up();
 await expect(button).toHaveAttribute('data-clicks','1');
 const spring=await button.evaluate(el=>el.getAnimations().map(animation=>animation.effect?.getKeyframes())
  .find(frames=>frames?.some(frame=>'--press-scale' in frame)));
 expect(spring).toBeTruthy();
 expect(spring!.some(frame=>Number(frame['--press-scale'])>1)).toBe(true);
 await expect.poll(()=>button.evaluate(el=>Number(getComputedStyle(el).getPropertyValue('--press-scale')))).toBe(1);
 await expect(page.locator('.sidebar-content').getByRole('heading',{name:'房间参数'})).toBeVisible();
});

test('keyboard activates one action and reduced motion skips bounce and hover displacement',async({page})=>{
 await page.emulateMedia({reducedMotion:'reduce'});
 await page.goto('/');
 await expect(page.locator('.scene-canvas canvas')).toBeVisible();
 const card=page.locator('.item-card').first();
 const before=await card.boundingBox();
 await card.hover();
 expect((await card.boundingBox())?.y).toBe(before?.y);
 const room=page.getByRole('button',{name:'房间',exact:true});
 await room.focus();
 await page.keyboard.down('Space');
 expect(await room.evaluate(el=>Number(getComputedStyle(el).getPropertyValue('--press-scale')))).toBe(1);
 await page.keyboard.up('Space');
 await expect(page.locator('.sidebar-content').getByRole('heading',{name:'房间参数'})).toBeVisible();
 expect(await room.evaluate(el=>el.getAnimations().length)).toBe(0);
});
