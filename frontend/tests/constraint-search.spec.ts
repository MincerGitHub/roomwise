import {test,expect,type Page} from '@playwright/test';
import {readFileSync} from 'node:fs';

const validation={valid:true,issues:[],metrics:{collisions:0,outOfBounds:0,doorConflicts:0,reachable:true}};
const fixture=()=>({id:'constraint-ui',name:'约束搜索试用',version:0,
 room:{width:5,depth:4,height:2.7,door:{wall:'south',offset:.4,width:.9,clearance:.9},windows:[]},
 items:[
  {id:'bed',label:'试用床',category:'double_bed',width:1.5,depth:2,height:.62,x:3,z:2,rotation:0,locked:false,keep:false,source:'brought'},
  {id:'desk',label:'试用桌',category:'desk',width:1.2,depth:.6,height:.75,x:1,z:3,rotation:180,locked:false,keep:false,source:'brought'},
  {id:'chair',label:'试用椅',category:'chair',width:.46,depth:.46,height:.88,x:1,z:2.2,rotation:0,locked:false,keep:false,source:'brought'},
 ],preferences:[],roomGoals:[]});

async function setup(page:Page,scene:unknown=fixture()){
 await page.route('**/api/startup-scene',route=>route.fulfill({json:{scene}}));
 await page.route('**/api/health',route=>route.fulfill({json:{status:'ok',modelLoaded:false}}));
 await page.route('**/api/validate',route=>route.fulfill({json:validation}));
 await page.goto('/');
 await expect(page.locator('.canvas-header')).toContainText((scene as {name:string}).name);
 await expect(page.locator('.scene-canvas canvas')).toBeVisible();
}

test('constraint entry leaves the default and user requirements unchanged and calls its own availability check',async({page})=>{
 const source=fixture();let checkBody:any=null,generateBody:any=null,instructChecks=0;
 await page.route('**/api/layout-engines/instructscene/check',route=>{instructChecks++;return route.fulfill({json:{available:false,supported:false,reasons:[],message:'model unavailable'}})});
 await page.route('**/api/layout-engines/constraints/check',route=>{checkBody=route.request().postDataJSON();return route.fulfill({json:{available:true,supported:true,reasons:[],message:'ready'}})});
 await page.route('**/api/generate',route=>{generateBody=route.request().postDataJSON();return route.fulfill({json:{candidates:[],diagnostics:{message:'本轮未找到合格方案。'}}})});
 await setup(page,source);
 await expect(page.getByLabel('布局方法')).toHaveValue('hybrid');
 await expect(page.getByRole('option',{name:'约束搜索（实验）',exact:true})).toHaveAttribute('value','constraints');
 await page.getByLabel('布局方法').selectOption('constraints');
 await expect(page.getByRole('region',{name:'约束搜索说明'})).toContainText('不调用布局模型');
 const button=page.getByRole('button',{name:'生成布局',exact:true});
 await expect(button).toBeEnabled();await button.click();
 await expect(page.locator('.generation-result')).toHaveText('本轮未找到合格方案。');
 expect(checkBody.scope).toBe('room');expect(generateBody.scope).toBe('room');expect(generateBody.mode).toBe('constraints');
 expect(generateBody.scene.items).toEqual(source.items);
 expect(generateBody.scene.preferences).toEqual(source.preferences);
 expect(generateBody.scene.items.every((item:any)=>item.functionalProfile===undefined)).toBe(true);
 expect(instructChecks).toBe(0);
});

test('declared use space survives generation and is shown in preview before applying a candidate',async({page})=>{
 let generated:any=null;
 await page.route('**/api/layout-engines/constraints/check',route=>route.fulfill({json:{available:true,supported:true,reasons:[],message:'ready'}}));
 await page.route('**/api/generate',route=>{
  generated=route.request().postDataJSON();
  const functionalSpaces={satisfied:true,passed:1,total:1,checks:[{kind:'chair_pullout',itemId:'chair',itemIds:['chair','desk'],required:true,blocking:true,source:'declared',satisfied:true,message:'试用椅后方留出 0.65 米后撤空间。',metrics:{depthMeters:.65}}],unsatisfied:[],warnings:[],note:'已声明参数用于验收。'};
  return route.fulfill({json:{candidates:[{id:'constraint-proposal',scene:generated.scene,scope:'room',mode:'constraints',score:95,summary:'约束搜索方案',validation:{...validation,functionalSpaces},functionalSpaces,provenance:{layoutNetwork:false,constraintSolver:'cp_sat'}}],diagnostics:{message:'找到 1 套方案。'}}});
 });
 await setup(page);
 await page.locator('.item-card').filter({hasText:'试用椅'}).click();
 const sidebar=page.locator('.sidebar-content');
 await sidebar.locator('.functional-profile-fields summary').click();
 await expect(sidebar.getByLabel('椅后撤深度',{exact:true})).toHaveValue('');
 await sidebar.getByLabel('椅后撤深度',{exact:true}).fill('0.65');
 await sidebar.getByLabel('使用空间来源说明',{exact:true}).fill('用户确认的试用要求');
 await page.getByLabel('布局方法').selectOption('constraints');
 await expect(page.getByRole('button',{name:'生成布局',exact:true})).toBeEnabled();
 await page.getByRole('button',{name:'生成布局',exact:true}).click();
 await expect(page.locator('.preview-candidates')).toBeVisible();
 await page.locator('.preview-inspection > summary').click();
 await expect(page.getByLabel('预览检查详情')).toContainText('通过 · 已声明参数');
 await expect(page.getByLabel('预览检查详情')).toContainText('0.65 米');
 const chair=generated.scene.items.find((item:any)=>item.id==='chair');
 expect(chair.functionalProfile).toEqual({rearUseDepth:.65,note:'用户确认的试用要求'});
 expect(chair.width).toBe(.46);expect(chair.depth).toBe(.46);expect(chair.locked).toBe(false);
 await expect(page.getByRole('button',{name:'应用当前房间方案',exact:true})).toBeEnabled();
});

test('an unavailable solver disables only the experiment and explains how to continue',async({page})=>{
 const message='本机约束搜索尚未配置，请检查求解环境。';
 await page.route('**/api/layout-engines/constraints/check',route=>route.fulfill({json:{available:false,supported:true,reasons:[],message}}));
 await setup(page);
 await page.getByLabel('布局方法').selectOption('constraints');
 await expect(page.locator('.layout-engine-note')).toHaveText(message);
 await expect(page.getByRole('button',{name:'生成布局',exact:true})).toBeDisabled();
 await page.getByLabel('布局方法').selectOption('hybrid');
 await expect(page.getByRole('button',{name:'生成布局',exact:true})).toBeEnabled();
 await expect(page.getByRole('region',{name:'约束搜索说明'})).toHaveCount(0);
});

test('no candidate preserves the current room and never provides an apply action',async({page})=>{
 const message='已尝试当前候选位置，本轮未找到满足后撤空间和通路要求的方案。';
 await page.route('**/api/layout-engines/constraints/check',route=>route.fulfill({json:{available:true,supported:true,reasons:[],message:'ready'}}));
 await page.route('**/api/generate',route=>route.fulfill({json:{candidates:[],diagnostics:{message}}}));
 await setup(page);const before=await page.locator('.scene-canvas').getAttribute('data-layout');
 await page.getByLabel('布局方法').selectOption('constraints');
 await expect(page.getByRole('button',{name:'生成布局',exact:true})).toBeEnabled();await page.getByRole('button',{name:'生成布局',exact:true}).click();
 await expect(page.locator('.generation-result')).toHaveText(message);
 await expect(page.locator('.scene-canvas')).toHaveAttribute('data-layout',before!);
 await expect(page.locator('.preview-candidates')).toHaveCount(0);
 await expect(page.getByRole('button',{name:/应用.*方案/})).toHaveCount(0);
});

test('house overview blocks the single-room experiment and selecting a room uses room scope',async({page})=>{
 const house=JSON.parse(readFileSync(new URL('../../backend/tests/fixtures/whole-house-two-rooms.json',import.meta.url),'utf8'));
 let generated:any=null;
 await page.route('**/api/layout-engines/constraints/check',route=>{const input=route.request().postDataJSON();return route.fulfill({json:{available:true,supported:input.scope==='room',reasons:input.scope==='room'?[]:['仅支持单房间'],message:'ready'}})});
 await page.route('**/api/generate',route=>{generated=route.request().postDataJSON();return route.fulfill({json:{candidates:[],diagnostics:{message:'本轮未找到合格方案。'}}})});
 await setup(page,house);
 await page.locator('.house-room-selector').getByRole('button',{name:'总览',exact:true}).click();
 await page.getByLabel('布局方法').selectOption('constraints');
 await expect(page.getByRole('region',{name:'约束搜索说明'})).toContainText('请先选择一个房间');
 await expect(page.getByRole('button',{name:'生成全屋布局',exact:true})).toBeDisabled();
 expect(generated).toBeNull();
 const target=house.house.rooms.find((room:any)=>room.id===house.activeRoomId);
 await page.locator('.house-room-selector').getByRole('button',{name:target.name,exact:true}).click();
 const button=page.getByRole('button',{name:'生成当前房间布局',exact:true});
 await expect(button).toBeEnabled();await button.click();
 await expect(page.locator('.generation-result')).toHaveText('本轮未找到合格方案。');
 expect(generated.mode).toBe('constraints');expect(generated.scope).toBe('room');
 expect(generated.scene.activeRoomId).toBe(house.activeRoomId);
 // The existing editor normalizes the active room's absent goals to [].
 expect(generated.scene.house.rooms).toEqual(house.house.rooms.map((room:any)=>
  room.id===house.activeRoomId?{...room,roomGoals:room.roomGoals??[]}:room));
});
