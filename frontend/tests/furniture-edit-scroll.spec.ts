import {test,expect} from '@playwright/test';

test('editing an owned furniture card scrolls its editor into view',async({page})=>{
 const properties={label:'自有柜子',category:'cabinet',subtype:null,width:.8,depth:.4,height:1.2,
  dimensionSources:{width:'user',depth:'user',height:'user'},evidence:{width:'',depth:'',height:''},
  parameters:{primaryColor:null,secondaryColor:null,material:'wood',hasBack:null,hasArms:null,hasLegs:true,
   drawerCount:2,doorCount:null,shelfCount:null,seatCount:null,seatHeightRatio:null},styleTags:[],frontDirection:'positive_z'};
 const photo='/mock-owned.png';
 const assets=Array.from({length:18},(_,i)=>({id:`asset-${i}`,version:1,properties:{...properties,label:`自有柜子 ${i+1}`},
  photoUrls:[photo],assetUrl:'/uploads/not-loaded.glb',snapshot:{...properties,label:`自有柜子 ${i+1}`,version:1,
   dimensionsConfirmed:true,photoUrls:[photo]},updatedAt:'2026-12-05'}));
 let opened='';
 await page.route('**/api/startup-scene',r=>r.fulfill({json:{scene:null}}));
 await page.route('**/api/catalog',r=>r.fulfill({json:{items:[]}}));
 await page.route('**/api/furniture/status',r=>r.fulfill({json:{enabled:true,message:'ready',reconstruction:{enabled:true,message:'ready'}}}));
 await page.route('**/api/furniture',r=>r.fulfill({json:{assets,drafts:[]}}));
 await page.route('**/api/furniture/asset-17/edit',async r=>{
  opened='asset-17';
  return r.fulfill({json:{id:'revision-17',version:1,properties:{...properties,label:'自有柜子 18'},
   photoUrls:[photo],recognition:null,jobId:null,modelUrl:null,editingAssetId:'asset-17',updatedAt:'2026-12-05'}});
 });
 await page.route('**/mock-owned.png',r=>r.fulfill({body:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=','base64'),contentType:'image/png'}));
 await page.goto('/');await page.getByRole('button',{name:'自有家具库',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'自有家具库 · 从图片添加'});
 const body=dialog.locator('.workspace-modal-body'),card=dialog.locator('.owned-furniture-card').filter({hasText:'自有柜子 18'});
 await card.scrollIntoViewIfNeeded();await expect(card).toBeInViewport();
 const response=page.waitForResponse(r=>r.request().method()==='POST'&&r.url().endsWith('/api/furniture/asset-17/edit'));
 await card.getByRole('button',{name:'修改',exact:true}).click();
 expect((await response).ok()).toBe(true);expect(opened).toBe('asset-17');
 const editor=dialog.locator('.furniture-editor');
 await expect(editor).toBeAttached();
 await expect(editor.locator('legend')).toBeInViewport();
 await expect(dialog.getByLabel('家具名称',{exact:true})).toHaveValue('自有柜子 18');
 await expect(dialog.getByLabel('家具名称',{exact:true})).toBeInViewport();
 const bodyBounds=await body.boundingBox(),editorBounds=await editor.boundingBox();
 expect(editorBounds!.y).toBeGreaterThanOrEqual(bodyBounds!.y-2);
 expect(editorBounds!.y).toBeLessThan(bodyBounds!.y+bodyBounds!.height);
 await page.screenshot({path:'test-results/furniture-edit-visible.png',fullPage:true});
});
