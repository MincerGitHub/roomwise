import {test,expect,type Page} from '@playwright/test';

const canvas=(page:Page)=>page.getByTestId('scene-canvas');
async function point(page:Page,x:number,z:number){const bounds=(await canvas(page).boundingBox())!,width=(900-198)/(701/7.9),depth=(1090-180)/(701/7.9),half=Math.max(width,depth)*.6/Math.min(1,bounds.width/bounds.height),scale=bounds.height/(2*half);return {x:bounds.x+bounds.width/2+(x-width/2)*scale,y:bounds.y+bounds.height/2+(z-depth/2)*scale}}
async function drag(page:Page,from:{x:number;y:number},to:{x:number;y:number}){await page.mouse.move(from.x,from.y);await page.mouse.down();await page.mouse.move(to.x,to.y,{steps:14});await page.mouse.up()}

test('multiroom house replaces the room inside the existing furniture workbench',async({page},testInfo)=>{
 const errors:string[]=[];page.on('pageerror',error=>errors.push(error.message));await page.goto('/');
 await expect(canvas(page)).toHaveAttribute('data-floor-plan','apartment-76');await expect(canvas(page)).toHaveAttribute('data-room-count','8');
 await expect(page.locator('.item-card')).toHaveCount(5);await expect(page.locator('.scene-room-label')).toHaveCount(8);await expect(page.locator('.apartment-workspace')).toHaveCount(0);await expect(page.locator('canvas')).toHaveCount(1);
 await expect(page.locator('.canvas-validation')).toContainText('当前空间检查通过');
 await page.screenshot({path:testInfo.outputPath('integrated-3d.png'),fullPage:true});
 await page.getByRole('button',{name:'俯视',exact:true}).click();
 const before=JSON.parse((await canvas(page).getAttribute('data-layout'))!);
 await drag(page,await point(page,7.43,5.9),await point(page,1.8,6.6));
 const after=JSON.parse((await canvas(page).getAttribute('data-layout'))!),desk=after.find((row:unknown[])=>row[0]==='desk-1');
 expect(desk[1]).toBeCloseTo(1.8,1);expect(desk[2]).toBeCloseTo(6.6,1);expect(after.find((row:unknown[])=>row[0]==='wardrobe-1')).toEqual(before.find((row:unknown[])=>row[0]==='wardrobe-1'));
 await expect(page.locator('.canvas-validation')).toContainText('当前空间检查通过');
 await page.getByRole('button',{name:'撤销',exact:true}).click();await expect(canvas(page)).toHaveAttribute('data-layout',JSON.stringify(before));
 await drag(page,await point(page,7.43,5.9),await point(page,3.3245,8.1));await expect(page.locator('.canvas-validation')).toContainText('冲突');
 await page.getByRole('button',{name:'撤销',exact:true}).click();await expect(page.locator('.canvas-validation')).toContainText('当前空间检查通过');
 const saving=page.waitForResponse('**/api/scenes/save');await page.getByRole('button',{name:'另存',exact:true}).click();const saved=await (await saving).json();
 const loaded=await (await page.request.get(`/api/scenes/${saved.id}`)).json();expect(loaded.room.floorPlan.rooms).toHaveLength(8);expect(loaded.room.floorPlan.walls).toHaveLength(28);expect(loaded.items).toHaveLength(5);
 const download=page.waitForEvent('download');await page.getByTitle('导出JSON',{exact:true}).click();await (await download).saveAs(testInfo.outputPath('integrated-scene.json'));
 await page.screenshot({path:testInfo.outputPath('integrated-top.png'),fullPage:true});
 await page.getByRole('button',{name:'房间',exact:true}).click();await expect(page.getByLabel('房间宽度',{exact:true})).toBeDisabled();await page.getByLabel('房间净高',{exact:true}).fill('2.8');
 await expect(canvas(page)).toHaveAttribute('data-room-count','8');await expect(page.locator('.canvas-validation')).toContainText('当前空间检查通过');
 await page.setViewportSize({width:390,height:844});await page.screenshot({path:testInfo.outputPath('integrated-mobile.png'),fullPage:true});expect(await page.locator('body').evaluate(body=>body.scrollWidth<=innerWidth+1)).toBe(true);expect(errors).toEqual([]);
});

test('legacy single-room imports still use the same furniture editor',async({page})=>{
 await page.goto('/');const legacy={id:'legacy',name:'原有卧室',version:0,room:{width:5,depth:4,height:2.7,polygon:null,door:null,windows:[]},items:[],preferences:[]};
 await page.locator('input[type=file][accept=".json"]').setInputFiles({name:'legacy.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(legacy))});
 await expect(page.locator('.canvas-header')).toContainText('原有卧室');await expect(canvas(page)).not.toHaveAttribute('data-floor-plan');await expect(page.locator('.scene-room-label')).toHaveCount(0);
});
