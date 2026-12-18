import {test,expect,type Page} from '@playwright/test';
async function prepare(page:Page,empty=false){
 await page.goto('/');
 const image=await page.evaluate(()=>{const canvas=document.createElement('canvas');canvas.width=200;canvas.height=160;const context=canvas.getContext('2d')!;context.fillStyle='white';context.fillRect(0,0,200,160);context.fillStyle='brown';context.fillRect(50,20,100,120);return canvas.toDataURL('image/jpeg')});
 await page.route('**/api/video/analyze',route=>route.fulfill({json:{jobId:'test-video'}}));
 await page.route('**/api/video/jobs/test-video',route=>route.fulfill({json:{status:'complete',progress:1,frames:[{id:'first',url:'/test-frame-1.svg',timestamp:0,sharpness:100},{id:'second',url:'/test-frame-2.svg',timestamp:2,sharpness:100}],candidates:[{trackId:'chair',label:'椅子',category:'chair',confidence:.9,frameUrl:'/test-frame-1.svg',bbox:[.25,.25,.75,.75]}]}}));
 await page.route('**/test-frame-*.svg',route=>route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="400" height="300"><rect width="400" height="300" fill="red"/></svg>'}));
 await page.route('**/api/furniture/segment',route=>route.fulfill({json:{objects:empty?[]:[{id:'0',label:'椅子',confidence:.9,bbox:[.25,.25,.75,.75],image}]}}));
 await page.locator('.tabs button').nth(2).click();
 await page.locator('input[type=file]').last().setInputFiles({name:'room.mp4',mimeType:'video/mp4',buffer:Buffer.from('mock video')});
 await expect(page.locator('.video-frames img')).toHaveCount(2);
 return image;
}
async function chooseTwo(page:Page){
 await page.getByRole('button',{name:'选择此家具图片'}).click();
 const dialog=page.getByRole('dialog');
 await expect(dialog.getByAltText('自动分割结果')).toBeVisible();
 await dialog.getByLabel('家具名称').fill('餐椅');
 await dialog.getByRole('button',{name:'保存此视角'}).click();
 await dialog.getByLabel('选择关键帧').getByRole('button').nth(1).click();
 await expect(dialog.getByAltText('自动分割结果')).toBeVisible();
 await dialog.getByLabel('图片视角').selectOption('left');
 await dialog.getByRole('button',{name:'保存此视角'}).click();
 await dialog.getByRole('button',{name:'添加另一件家具'}).click();
 await dialog.getByLabel('家具名称').fill('书桌');
 await expect(dialog.getByAltText('已选分割图片')).toHaveCount(0);
 await dialog.getByRole('checkbox',{name:'每组图片属于同一件家具，各组主图、分割结果和视角正确。'}).check();
 await expect(dialog.getByRole('button',{name:'继续到家具建模'})).toBeDisabled();
 await dialog.getByRole('button',{name:'保存此视角'}).click();
 await dialog.getByRole('checkbox',{name:'每组图片属于同一件家具，各组主图、分割结果和视角正确。'}).check();
 await dialog.getByLabel('家具分组').getByRole('button',{name:'餐椅 · 2 张'}).click();
 await expect(dialog.getByAltText('已选分割图片')).toHaveCount(2);
 await dialog.getByRole('button',{name:'继续到家具建模'}).click();
}
test('multiple furniture keep separate images and submit only after explicit modeling action',async({page})=>{
 const payloads:Buffer[]=[];
 await page.route('**/api/furniture/analyze',route=>{payloads.push(route.request().postDataBuffer()!);return route.fulfill({status:503,json:{detail:'模拟服务暂不可用'}})});
 const image=await prepare(page);await chooseTwo(page);
 expect(payloads).toHaveLength(0);
 await page.getByRole('button',{name:'开始混元建模（2 件）'}).click();
 await expect(page.getByRole('alert')).toHaveCount(2);
 expect(payloads).toHaveLength(2);
 expect(payloads[0].toString('latin1')).toContain('["front","left"]');
 expect(payloads[1].toString('latin1')).toContain('["front"]');
 expect(payloads.every(payload=>payload.includes(Buffer.from(image.split(',')[1],'base64')))).toBe(true);
 await expect(page.getByRole('button',{name:'开始混元建模（2 件）'})).toHaveCount(0);
});
test('one failed reconstruction preserves both drafts and does not block successful furniture',async({page})=>{
 let uploads=0;const names:string[]=[];const reconstructions:string[]=[];
 await page.route('**/api/furniture/analyze',route=>route.fulfill({json:{draftId:`draft-${++uploads}`,jobId:null}}));
 await page.route('**/api/furniture/drafts/*',route=>route.fulfill({json:{id:route.request().url().split('/').pop(),version:1,properties:{label:'识别家具'}}}));
 await page.route('**/api/furniture/drafts/*/save',route=>{names.push(route.request().postDataJSON().properties.label);return route.fulfill({json:{}})});
 await page.route('**/api/furniture/drafts/*/reconstruct',route=>{const id=route.request().url().split('/').at(-2)!;reconstructions.push(id);return route.fulfill({json:{jobId:id}})});
 await page.route('**/api/furniture/reconstruction-jobs/*',route=>{const id=route.request().url().split('/').pop();return route.fulfill({json:{id,draftId:id,status:id==='draft-1'?'complete':'failed',error:id==='draft-1'?null:'模拟混元失败'}})});
 await prepare(page);await chooseTwo(page);
 await page.getByRole('button',{name:'开始混元建模（2 件）'}).click();
 await expect(page.getByRole('button',{name:'核对模型并加入家具库'})).toBeEnabled();
 await expect(page.getByRole('button',{name:'打开草稿处理'})).toBeEnabled();
 await expect(page.getByRole('alert')).toHaveText('模拟混元失败');
 expect(names.sort()).toEqual(['书桌','餐椅'].sort());expect(reconstructions.sort()).toEqual(['draft-1','draft-2']);
});
test('empty detection and service errors never submit original frames',async({page})=>{
 await prepare(page,true);await page.locator('.video-frames button').first().click();
 const dialog=page.getByRole('dialog');
 await expect(dialog.getByRole('alert')).toContainText('没有找到');
 await expect(dialog.getByRole('button',{name:'保存此视角'})).toBeDisabled();
 await expect(dialog.getByRole('button',{name:'继续到家具建模'})).toBeDisabled();
 await page.route('**/api/furniture/segment',route=>route.fulfill({status:503,json:{detail:'自动分割暂不可用'}}));
 await dialog.getByRole('button',{name:'重新加载此画面'}).click();
 await expect(dialog.getByRole('alert')).toContainText('自动分割暂不可用');
 await page.keyboard.press('Escape');await expect(page.getByRole('dialog')).toHaveCount(0);
});

test('quality warning gates saving and click corrections can be applied and undone',async({page})=>{
 const image=await prepare(page);let received:any;
 await page.route('**/api/furniture/segment',route=>route.fulfill({json:{objects:[{id:'0',label:'椅子',confidence:.9,bbox:[.25,.25,.75,.75],image,mask:image,cleanImage:image,cleanMask:image,warnings:['清理后面积明显减少，请检查细腿。']}]}}));
 await page.route('**/api/furniture/segment/correct',route=>{received=route.request().postData();return route.fulfill({json:{image,mask:image,warnings:[]}})});
 await page.getByRole('button',{name:'选择此家具图片'}).click();
 const dialog=page.getByRole('dialog');
 await expect(dialog.getByRole('button',{name:'保存此视角'})).toBeDisabled();
 await dialog.getByText('点击纠错：保留家具 / 去除背景',{exact:true}).click();
 await dialog.getByRole('button',{name:'保留家具',exact:true}).click();
 await dialog.getByAltText('点击原图纠错').click({position:{x:40,y:40}});
 await dialog.getByRole('button',{name:'应用 1 个标记'}).click();
 await expect(dialog.getByRole('button',{name:'撤销全部纠错'})).toBeVisible();
 expect(received).toContain('"mode":"keep"');
 await dialog.getByLabel('我已对照原图检查完整性，仍使用此图').check();
 await expect(dialog.getByRole('button',{name:'保存此视角'})).toBeEnabled();
 await dialog.getByRole('button',{name:'撤销全部纠错'}).click();
 await expect(dialog.getByRole('button',{name:'保存此视角'})).toBeDisabled();
});


test('candidate reuses its cached instance without redetecting the frame',async({page})=>{
 const image=await prepare(page);
 let redetections=0;let requested='';
 await page.route('**/api/furniture/segment',route=>{redetections++;return route.fulfill({status:500})});
 await page.route('**/api/video/jobs/test-video',route=>route.fulfill({json:{status:'complete',progress:1,frames:[{id:'frame-0',url:'/test-frame-1.svg',timestamp:0,sharpness:100,segmentUrl:'/api/video/jobs/test-video/frames/frame-0/segment'}],candidates:[{trackId:'chair',label:'椅子',category:'chair',confidence:.9,frameUrl:'/test-frame-1.svg',bbox:[.25,.25,.75,.75],objectId:'7',segmentUrl:'/api/video/jobs/test-video/frames/frame-0/segment'}]}}));
 await page.route('**/api/video/jobs/test-video/frames/frame-0/segment*',route=>{
  requested=route.request().url();
  return route.fulfill({json:{objects:[{id:'7',label:'椅子',confidence:.9,bbox:[.25,.25,.75,.75],image}],cached:true}});
 });
 await page.locator('input[type=file]').last().setInputFiles({name:'room.mp4',mimeType:'video/mp4',buffer:Buffer.from('mock video')});
 await expect(page.locator('.video-frames img')).toHaveCount(1);
 await page.getByRole('button',{name:'选择此家具图片'}).click();
 const dialog=page.getByRole('dialog');
 await expect(dialog.getByAltText('自动分割结果')).toBeVisible();
 expect(requested).toContain('objectId=7');expect(redetections).toBe(0);
 await expect(dialog.getByRole('button',{name:'保存此视角'})).toBeEnabled();
 await page.route('**/api/video/jobs/test-video/frames/frame-0/segment*',route=>route.fulfill({status:404,json:{detail:'候选目标已失效，请重新分析视频。'}}));
 await dialog.getByRole('button',{name:'重新加载此画面'}).click();
 await expect(dialog.getByRole('alert')).toContainText('候选目标已失效');
 await expect(dialog.getByRole('button',{name:'保存此视角'})).toBeDisabled();
 expect(redetections).toBe(0);
});
