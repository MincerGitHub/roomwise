import {chromium} from 'playwright';
import assert from 'node:assert/strict';
import {mkdir,readFile,writeFile} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import setup from '../tests/support/e2e-setup.mjs';
import {frontendUrl} from '../tests/support/e2e-environment.mjs';

const output=fileURLToPath(new URL('../../artifacts/apartment-workbench/',import.meta.url));await mkdir(output,{recursive:true});
const cleanup=await setup();let browser;
try{
 browser=await chromium.launch({channel:'msedge',args:['--use-angle=swiftshader','--enable-unsafe-swiftshader']});
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];page.on('pageerror',error=>errors.push(error.message));
 await page.goto(frontendUrl);const canvas=page.getByTestId('scene-canvas');await canvas.locator('canvas').waitFor();
 await page.waitForFunction(()=>document.querySelector('.canvas-validation')?.textContent?.includes('当前空间检查通过'));
 assert.equal(await page.locator('canvas').count(),1);assert.equal(await page.locator('.item-card').count(),5);assert.equal(await canvas.getAttribute('data-room-count'),'8');assert.equal(await page.locator('.apartment-workspace').count(),0);
 await page.screenshot({path:output+'integrated-3d.png',fullPage:true});
 await page.getByRole('button',{name:'俯视',exact:true}).click();
 const layout=()=>canvas.getAttribute('data-layout').then(JSON.parse),before=await layout();
 async function point(x,z){const b=await canvas.boundingBox(),width=(900-198)/(701/7.9),depth=(1090-180)/(701/7.9),half=Math.max(width,depth)*.6/Math.min(1,b.width/b.height),scale=b.height/(2*half);return {x:b.x+b.width/2+(x-width/2)*scale,y:b.y+b.height/2+(z-depth/2)*scale}}
 async function drag(from,to){await page.mouse.move(from.x,from.y);await page.mouse.down();await page.mouse.move(to.x,to.y,{steps:14});await page.mouse.up();await page.waitForTimeout(400)}
 await drag(await point(7.43,5.9),await point(1.8,6.6));const moved=await layout(),desk=moved.find(i=>i[0]==='desk-1');assert.ok(Math.abs(desk[1]-1.8)<.05&&Math.abs(desk[2]-6.6)<.05,JSON.stringify(desk));assert.deepEqual(moved.find(i=>i[0]==='wardrobe-1'),before.find(i=>i[0]==='wardrobe-1'));
 await page.waitForFunction(()=>document.querySelector('.canvas-validation')?.textContent?.includes('当前空间检查通过'));
 await page.getByRole('button',{name:'撤销',exact:true}).click();assert.deepEqual(await layout(),before);
 await drag(await point(7.43,5.9),await point(3.3245,8.1));await page.waitForFunction(()=>document.querySelector('.canvas-validation')?.textContent?.includes('冲突'));
 await page.getByRole('button',{name:'撤销',exact:true}).click();await page.waitForFunction(()=>document.querySelector('.canvas-validation')?.textContent?.includes('当前空间检查通过'));
 const saving=page.waitForResponse('**/api/scenes/save');await page.getByRole('button',{name:'另存',exact:true}).click();const savedResponse=await saving;assert.ok(savedResponse.ok(),await savedResponse.text());const saved=await savedResponse.json();
 const loaded=await (await page.request.get(`${frontendUrl}/api/scenes/${saved.id}`)).json();assert.equal(loaded.room.floorPlan.rooms.length,8);assert.equal(loaded.room.floorPlan.walls.length,28);assert.equal(loaded.items.length,5);
 const downloading=page.waitForEvent('download');await page.getByTitle('导出JSON',{exact:true}).click();await (await downloading).saveAs(output+'scene.json');const exported=JSON.parse(await readFile(output+'scene.json','utf8'));const normalized=plan=>({...plan,walls:plan.walls.map(wall=>({height:null,...wall}))});assert.deepEqual(normalized(exported.room.floorPlan),normalized(loaded.room.floorPlan));
 await page.screenshot({path:output+'integrated-top.png',fullPage:true});
 await page.getByRole('button',{name:'房间',exact:true}).click();assert.ok(await page.getByLabel('房间宽度',{exact:true}).isDisabled());await page.getByLabel('房间净高',{exact:true}).fill('2.8');await page.waitForFunction(()=>document.querySelector('.canvas-validation')?.textContent?.includes('当前空间检查通过'));assert.equal(await canvas.getAttribute('data-room-count'),'8');
 await page.setViewportSize({width:390,height:844});await page.waitForTimeout(300);await page.screenshot({path:output+'integrated-mobile.png',fullPage:true});assert.ok(await page.locator('body').evaluate(body=>body.scrollWidth<=innerWidth+1));
 await page.setViewportSize({width:1440,height:1000});const legacy={id:'legacy',name:'原有卧室',version:0,room:{width:5,depth:4,height:2.7,polygon:null,door:null,windows:[]},items:[],preferences:[]};
 await page.locator('input[type=file][accept=".json"]').setInputFiles({name:'legacy.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(legacy))});await page.waitForFunction(()=>document.querySelector('.canvas-header')?.textContent?.includes('原有卧室'));assert.equal(await canvas.getAttribute('data-floor-plan'),null);
 await page.getByTitle('打开已保存方案',{exact:true}).click();await page.locator('.saved-row').filter({hasText:'三房两厅家具布局'}).click();await page.waitForFunction(()=>document.querySelector('.scene-canvas')?.getAttribute('data-room-count')==='8');await page.getByRole('button',{name:'家具',exact:true}).click();assert.equal(await page.locator('.item-card').count(),5);assert.deepEqual(errors,[]);
 const report={passed:true,checks:['one furniture workbench','drag between rooms','locked furniture','undo','wall collision warning','save/export/reopen floorplan','height editing','legacy import','mobile layout'],errors};await writeFile(output+'checks.json',JSON.stringify(report,null,2));console.log(JSON.stringify(report));
}finally{await browser?.close();await cleanup()}
