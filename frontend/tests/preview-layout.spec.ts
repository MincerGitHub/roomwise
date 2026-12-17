import {test,expect} from '@playwright/test';

test('room controls are compact and fullscreen can show the plan editor or just the model',async({page})=>{
 const click=(name:string)=>page.getByRole('button',{name,exact:true}).click();
 await page.goto('/');
 // Test the supplied floor plan without downloading the furniture library.
 await page.route('**/api/house-example',async route=>{
  const response=await route.fetch();
  const data=await response.json();
  data.scene.items=[];
  for(const room of data.scene.house.rooms)room.items=[];
  await route.fulfill({response,json:data});
 });
 await click('体验全屋布局');
 await expect(page.locator('.canvas-header')).toContainText('全屋示例');
 await click('房间');
 const row=page.locator('.floorplan-import-card');
 await expect(row).toContainText('更换户型图');
 const upload=await row.locator('.floorplan-import-action').boundingBox();
 const adjust=await row.getByRole('button',{name:'校对户型'}).boundingBox();
 expect(adjust!.x).toBeGreaterThan(upload!.x+upload!.width);
 expect(adjust!.y).toBeCloseTo(upload!.y);
 expect((await page.getByLabel('房间宽度').boundingBox())!.height).toBeLessThanOrEqual(34);
 await expect(page.locator('.room-preview .canvas-validation')).toHaveCount(0);
 await expect(page.getByText('查看检查',{exact:true})).toHaveCount(0);
 await click('全屏预览');
 await click('校对户型');
 await expect(page.locator('main:fullscreen .floorplan-workspace')).toBeVisible();
 await page.locator('.floorplan-header button[aria-label="关闭"]').click();
 await click('收起编辑面板');
 await expect(page.locator('.editor-tools')).toBeHidden();
 await expect.poll(async()=>Math.round((await page.locator('.scene-canvas').boundingBox())!.width)).toEqual(page.viewportSize()!.width);
 await click('展开编辑面板');
 await click('检查');
 await expect(page.locator('.sidebar').getByRole('heading',{name:'空间检查'})).toBeVisible();
 await click('退出全屏');
 await expect(page.locator('.editor-tools')).toBeVisible();
});
