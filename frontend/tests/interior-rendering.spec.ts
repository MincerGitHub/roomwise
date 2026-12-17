import {test,expect} from '@playwright/test';

test('interior materials load locally and lighting survives camera resize and idle',async({page})=>{
 const errors:string[]=[];
 await page.route('**/favicon.ico',route=>route.fulfill({status:204,body:''}));
 page.on('pageerror',error=>errors.push(error.message));
 page.on('console',message=>{if(message.type()==='error')errors.push(message.text());});
 await page.goto('/');const canvas=page.locator('.scene-canvas');
 await expect(canvas).toHaveAttribute('data-materials','ready',{timeout:30000});
 await expect.poll(async()=>Number(await canvas.getAttribute('data-rendered'))).toBeGreaterThan(0);
 const backgroundAlpha=()=>canvas.locator('canvas').evaluate(source=>{
  const pixel=document.createElement('canvas');pixel.width=pixel.height=1;
  const context=pixel.getContext('2d')!;
  context.drawImage(source as HTMLCanvasElement,0,0);
  return context.getImageData(0,0,1,1).data[3];
 });
 await expect.poll(backgroundAlpha).toBe(0);
 await expect(page.locator('.preview-viewport')).toHaveCSS('background-image',/radial-gradient/);
 const layout=await canvas.getAttribute('data-layout'),perspective=await canvas.getAttribute('data-camera');
 await page.getByRole('button',{name:'俯视',exact:true}).click();
 await expect.poll(()=>canvas.getAttribute('data-camera')).not.toBe(perspective);
 await page.getByRole('button',{name:'三维',exact:true}).click();
 const before=Number(await canvas.getAttribute('data-rendered'));
 await page.setViewportSize({width:1200,height:900});
 await expect.poll(async()=>Number(await canvas.getAttribute('data-rendered'))).toBeGreaterThan(before);
 await expect.poll(backgroundAlpha).toBe(0);
 await expect(canvas).toHaveAttribute('data-layout',layout!);
 await page.waitForTimeout(800);const settled=await canvas.getAttribute('data-rendered');
 await page.waitForTimeout(300);expect(await canvas.getAttribute('data-rendered')).toBe(settled);
 expect(errors).toEqual([]);
});
