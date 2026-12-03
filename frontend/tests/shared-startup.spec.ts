import {test,expect} from '@playwright/test';
import {readFileSync} from 'node:fs';

test('a fresh runtime opens all six shared furniture models and keeps the same layout after reload',async({page})=>{
 test.skip(process.env.ROOMWISE_E2E_STARTUP_PRESET!=='shared','Run this fresh-runtime test with ROOMWISE_E2E_STARTUP_PRESET=shared.');
 const expected=JSON.parse(readFileSync(new URL('../../demo/startup-bedroom/scene.json',import.meta.url),'utf8'));
 const listing=await(await page.request.get('/api/scenes')).json();
 expect(listing.scenes).toEqual([]);
 const library=await(await page.request.get('/api/furniture')).json();
 expect(library.assets).toEqual([]);
 const initial=await(await page.request.get('/api/startup-scene')).json();
 expect(initial.scene).toEqual({...expected,house:null,activeRoomId:null,room:{source:null,referenceImageBounds:null,topology:null,wallSegments:[],openings:[],spaces:[],measurements:null,...expected.room}});
 for(const item of initial.scene.items){
  const asset=await page.request.get(item.assetUrl);
  expect(asset.ok()).toBe(true);
  expect((await asset.body()).subarray(0,4).toString()).toBe('glTF');
 }
 await page.goto('/');
 const canvas=page.locator('.scene-canvas');
 await expect(page.locator('.canvas-header')).toContainText(expected.name);
 await expect(page.locator('.item-card')).toHaveCount(6);
 await expect.poll(async()=>{
  const states=JSON.parse(await canvas.getAttribute('data-models')||'[]');
  return states.filter((state:{status:string})=>state.status==='loaded').length;
 },{timeout:60000}).toBe(6);
 const layout=await canvas.getAttribute('data-layout');
 await page.reload();
 await expect(page.locator('.canvas-header')).toContainText(expected.name);
 await expect.poll(()=>canvas.getAttribute('data-layout')).toBe(layout);
 expect((await(await page.request.get('/api/scenes')).json()).scenes).toEqual([]);
});
