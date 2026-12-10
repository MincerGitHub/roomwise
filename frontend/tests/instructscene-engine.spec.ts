import {test,expect} from '@playwright/test';

const validation={valid:true,issues:[],metrics:{}};

test('failed generation shows the affected furniture and keeps the current scene',async({page})=>{
 const message='双人床、两个床头柜没有找到合格位置，候选主要受衣柜的柜门前使用区限制。可检查锁定家具的位置，或调整相关布局要求。';
 await page.route('**/api/startup-scene',route=>route.fulfill({json:{scene:null}}));
 await page.route('**/api/layout-engines/instructscene/check',route=>route.fulfill({json:{available:true,supported:true,reasons:[],message:'ready'}}));
 await page.route('**/api/validate',route=>route.fulfill({json:validation}));
 await page.route('**/api/generate',route=>route.fulfill({json:{candidates:[],diagnostics:{message,
  failure:{reason:'empty_candidate_group',itemIds:['bed','left','right','wardrobe'],provenGloballyInfeasible:false}}}}));
 await page.goto('/');
 const original=await page.locator('.scene-canvas').getAttribute('data-layout');
 await page.getByLabel('布局方法').selectOption('instructscene');
 await page.getByRole('button',{name:'生成布局',exact:true}).click();
 await expect(page.locator('.generation-result')).toHaveText(message);
 await expect(page.locator('.scene-canvas')).toHaveAttribute('data-layout',original!);
 await expect(page.getByRole('group',{name:'切换方案',exact:true})).toHaveCount(0);
});

test('optional engine goes through the formal generation and preview switcher',async({page})=>{
 let requestedMode='';
 await page.route('**/api/startup-scene',route=>route.fulfill({json:{scene:null}}));
 await page.route('**/api/layout-engines/instructscene/check',route=>route.fulfill({json:{available:true,supported:true,reasons:[],message:'ready'}}));
 await page.route('**/api/validate',route=>route.fulfill({json:validation}));
 await page.route('**/api/generate',route=>{
  const input=route.request().postDataJSON();requestedMode=input.mode;
  return route.fulfill({json:{candidates:[0,1].map(index=>({id:`instructscene-${index}`,scene:input.scene,validation,mode:'instructscene',score:90-index,summary:'InstructScene + CP-SAT'})),diagnostics:{}}});
 });
 await page.goto('/');
 await page.getByLabel('布局方法').selectOption('instructscene');
 await expect(page.locator('.layout-engine-note')).toHaveCount(0);
 const generate=page.getByRole('button',{name:'生成布局',exact:true});
 await expect(generate).toBeEnabled();await generate.click();
 expect(requestedMode).toBe('instructscene');
 const switcher=page.getByRole('group',{name:'切换方案',exact:true});
 await expect(switcher).toBeVisible();
 await expect(switcher.getByRole('button',{name:'方案 2',exact:true})).toBeVisible();
 await switcher.getByRole('button',{name:'方案 2',exact:true}).click();
 await expect(switcher.getByRole('button',{name:'方案 2',exact:true})).toHaveAttribute('aria-pressed','true');
});

test('unsupported scenes explain why and switching back restores ordinary generation',async({page})=>{
 await page.route('**/api/startup-scene',route=>route.fulfill({json:{scene:null}}));
 await page.route('**/api/layout-engines/instructscene/check',route=>route.fulfill({json:{available:true,supported:false,reasons:['当前房间暂不支持自动布局，请检查承托关系。'],message:'ready'}}));
 await page.goto('/');
 await page.getByLabel('布局方法').selectOption('instructscene');
 await expect(page.locator('.layout-engine-note')).toContainText('暂不支持');
 await expect(page.getByRole('button',{name:'生成布局',exact:true})).toBeDisabled();
 await page.getByLabel('布局方法').selectOption('hybrid');
 await expect(page.locator('.layout-engine-note')).toHaveCount(0);
 await expect(page.getByRole('button',{name:'生成布局',exact:true})).toBeEnabled();
});

test('live pretrained engine returns accepted candidates and opens the formal preview',async({page})=>{
 test.skip(!process.env.ROOMWISE_E2E_INSTRUCTSCENE_LIVE,'Requires configured optional model environments and weights');
 test.setTimeout(100000);
 const demo=await (await page.request.get('/api/demo')).json();
 await page.route('**/api/startup-scene',route=>route.fulfill({json:{scene:demo}}));
 await page.goto('/');
 await page.getByLabel('布局方法').selectOption('instructscene');
 const generate=page.getByRole('button',{name:'生成布局',exact:true});
 await expect(generate).toBeEnabled();
 const response=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/generate');
 await generate.click();
 const result=await (await response).json();
 expect(result.candidates.length,JSON.stringify(result.diagnostics)).toBeGreaterThan(0);
 for(const candidate of result.candidates){
  expect(['constraint_only_room','pretrained_instructscene']).toContain(candidate.provenance.initialization);
  expect(candidate.provenance.layoutNetwork).toBe(candidate.provenance.initialization==='pretrained_instructscene');
  expect(candidate.provenance.constraintSolver).toBe('cp_sat');
  expect(candidate.validation.valid).toBe(true);
  const locked=candidate.scene.items.find((item:{id:string})=>item.id==='wardrobe-1');
  const original=demo.items.find((item:{id:string})=>item.id==='wardrobe-1');
  expect(locked).toEqual(original);
 }
 await expect(page.getByRole('group',{name:'切换方案',exact:true})).toBeVisible();
 if(result.candidates.length>1){
  const second=page.getByRole('group',{name:'切换方案',exact:true}).getByRole('button',{name:'方案 2',exact:true});
  await second.click();await expect(second).toHaveAttribute('aria-pressed','true');
 }
 await page.screenshot({path:'test-results/instructscene-live.png',fullPage:true});
});

test('the supported sample is an explicit reversible scene change',async({page})=>{
 const demo=await (await page.request.get('/api/demo')).json();
 let opened=false;
 await page.route('**/api/startup-scene',route=>route.fulfill({json:{scene:null}}));
 await page.route('**/api/demo',route=>{opened=true;return route.fulfill({json:demo})});
 await page.route('**/api/layout-engines/instructscene/check',route=>route.fulfill({json:{available:true,supported:opened,reasons:opened?[]:['本版暂不支持此场景。'],message:'ready'}}));
 await page.goto('/');
 const title=page.locator('.workspace-title h1'),original=await title.textContent();
 await page.getByLabel('布局方法').selectOption('instructscene');
 await page.getByRole('button',{name:'打开卧室示例',exact:true}).click();
 await expect(title).toHaveText(demo.name);
 await expect(page.getByRole('button',{name:'生成布局',exact:true})).toBeEnabled();
 await page.keyboard.press('Control+z');
 await expect(title).toHaveText(original!);
});

test('live extended engine supports the default GLBs in an L shaped room',async({page})=>{
 test.skip(!process.env.ROOMWISE_E2E_INSTRUCTSCENE_EXTENDED_LIVE,'Requires shared startup assets and configured optional weights');
 test.setTimeout(110000);
 const response=await page.request.get('/api/startup-scene');
 const {scene}=await response.json();
 expect(scene?.items?.length).toBe(6);
 scene.room.polygon=[[0,0],[5.2,0],[5.2,3.3],[4.2,3.3],[4.2,4.2],[0,4.2]];
 await page.route('**/api/startup-scene',route=>route.fulfill({json:{scene}}));
 await page.goto('/');
 await page.getByLabel('布局方法').selectOption('instructscene');
 await expect(page.locator('.layout-engine-note')).toHaveCount(0);
 const generate=page.getByRole('button',{name:'生成布局',exact:true});
 await expect(generate).toBeEnabled();
 const generated=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/generate');
 await generate.click();
 const result=await (await generated).json();
 expect(result.candidates.length,JSON.stringify(result.diagnostics)).toBeGreaterThan(0);
 const coverage=result.candidates[0].provenance.coverage;
 expect(coverage.modelItemIds).not.toContain('lamp-1');
 expect(coverage.solverOnlyItemIds).toContain('lamp-1');
 expect(coverage.fixedItemIds).toContain('ac-1');
 for(const candidate of result.candidates){
  expect(candidate.scene.room.polygon).toEqual(scene.room.polygon);
  expect(candidate.scene.items).toHaveLength(6);
  for(const id of ['cabinet-1','ac-1']){
   expect(candidate.scene.items.find((i:{id:string})=>i.id===id)).toEqual(scene.items.find((i:{id:string})=>i.id===id));
  }
  const checked=await (await page.request.post('/api/validate',{data:{scene:candidate.scene}})).json();
  expect(checked.valid,JSON.stringify(checked)).toBe(true);
 }
 await expect(page.getByRole('group',{name:'切换方案',exact:true})).toBeVisible();
 await page.screenshot({path:'test-results/instructscene-extended-live.png',fullPage:true});
});

test('live whole-house InstructScene supports preview apply undo save and then a single room',async({page})=>{
 test.skip(!process.env.ROOMWISE_E2E_INSTRUCTSCENE_HOUSE_LIVE,'Requires local model/solver environments and house assets');
 test.setTimeout(300000);
 const {scene}=await(await page.request.get('/api/house-example')).json();
 await page.route('**/api/startup-scene',route=>route.fulfill({json:{scene}}));
 await page.goto('/');
 const selector=page.locator('.house-room-selector');
 await selector.getByRole('button',{name:'总览',exact:true}).click();
 await page.getByLabel('布局方法').selectOption('instructscene');
 await expect(page.locator('.layout-engine-note')).toHaveCount(0);
 const generate=page.getByRole('button',{name:'生成全屋布局',exact:true});
 await expect(generate).toBeEnabled();
 const pending=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/generate',{timeout:200000});
 await generate.click();
 const response=await pending;
 expect(response.request().postDataJSON().scope).toBe('house');
 const result=await response.json();
 expect(result.candidates.length,JSON.stringify(result.diagnostics)).toBeGreaterThan(0);
 expect(result.diagnostics.augmentation.modelBatches[0].modelLoads).toBe(1);
 const initialIds=scene.house.rooms.flatMap((r:{items:{id:string}[]})=>r.items.map(i=>i.id)).sort();
 for(const candidate of result.candidates){
  expect(candidate.scope).toBe('house');
  expect(candidate.mode).toBe('house_instructscene');
  expect(candidate.provenance.layoutNetwork).toBe(candidate.provenance.rooms.some((r:{layoutNetwork?:boolean})=>r.layoutNetwork));
  expect(candidate.houseValidation.valid).toBe(true);
  expect(candidate.scene.house.structure).toEqual(scene.house.structure);
  const items=candidate.scene.house.rooms.flatMap((r:{items:{id:string;locked:boolean}[]})=>r.items);
  expect(items.map((i:{id:string})=>i.id).sort()).toEqual(initialIds);
  for(const room of scene.house.rooms)for(const item of room.items){
   if(item.locked||['air_conditioner','wall_tv'].includes(item.category)){
    expect(candidate.scene.house.rooms.find((r:{id:string})=>r.id===room.id).items.find((i:{id:string})=>i.id===item.id)).toEqual(item);
   }
  }
  const checked=await(await page.request.post('/api/validate',{data:{scene:candidate.scene,scope:'house',baseline:scene}})).json();
  expect(checked.valid,JSON.stringify(checked)).toBe(true);
 }
 await expect(page.getByRole('group',{name:'切换方案',exact:true})).toBeVisible();
 await page.screenshot({path:'test-results/instructscene-house-live.png',fullPage:true});
 await page.getByRole('button',{name:'应用全屋方案',exact:true}).click();
 const savedResponse=page.waitForResponse('**/api/scenes/save');
 await page.getByRole('button',{name:'保存方案',exact:true}).click();
 const saved=await(await savedResponse).json();
 const reopened=await(await page.request.get('/api/scenes/'+saved.id)).json();
 expect(reopened.house).toEqual(result.candidates[0].scene.house);
 await page.getByRole('button',{name:'撤销',exact:true}).click();
 const bedroom=scene.house.rooms.find((r:{name:string})=>r.name==='卧室');
 await selector.getByRole('button',{name:bedroom.name,exact:true}).click();
 const localRequest=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/generate',{timeout:85000});
 const localButton=page.getByRole('button',{name:'生成当前房间布局',exact:true});
 await expect(localButton).toBeEnabled();await localButton.click();
 const local=await(await localRequest).json();
 expect(local.candidates.length,JSON.stringify(local.diagnostics)).toBeGreaterThan(0);
 for(const candidate of local.candidates){
  expect(candidate.scope).toBe('room');
  for(const original of scene.house.rooms){
   if(original.id!==bedroom.id)expect(candidate.scene.house.rooms.find((r:{id:string})=>r.id===original.id)).toEqual(original);
  }
 }
 await expect(page.getByRole('button',{name:'应用当前房间方案',exact:true})).toBeVisible();
});
