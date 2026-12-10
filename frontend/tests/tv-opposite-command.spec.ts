import {test,expect} from '@playwright/test';

test('TV opposite sofa instruction survives generation and every preview switch',async({page})=>{
 const sofa={id:'sofa',label:'灰色双人沙发',category:'sofa',width:1.9,depth:.8,height:.85,
  x:2,z:2,rotation:0,locked:false,keep:true,source:'brought'};
 const scene={id:'opposite-browser',name:'客厅',version:0,
  room:{width:5,depth:5,height:2.7,door:null,windows:[]},items:[sofa,
   {id:'tv',label:'壁挂电视',category:'wall_tv',width:1.1,depth:.042,height:.687,
    x:4.959,z:2.8,y:1.3,rotation:270,locked:false,keep:true,source:'brought'}],preferences:[]};
 await page.route('**/api/startup-scene',route=>route.fulfill({json:{scene}}));
 await page.goto('/');
 const command=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/command');
 const generated=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/generate');
 await page.getByLabel('输入修改要求',{exact:true}).fill('电视放在沙发对面');
 await page.getByRole('button',{name:'发送要求',exact:true}).click();
 const parsed=await(await command).json();
 expect(parsed.action).toBe('generate');
 expect(parsed.parser).toBe('offline_restricted_chinese');
 const result=await(await generated).json();
 expect(result.candidates.length,JSON.stringify(result.diagnostics)).toBeGreaterThan(0);
 for(const [index,candidate] of result.candidates.entries()){
  const tv=candidate.scene.items.find((i:{id:string})=>i.id==='tv');
  const target=candidate.scene.items.find((i:{id:string})=>i.id==='sofa');
  expect(target.x).toBe(sofa.x);expect(target.z).toBe(sofa.z);expect(target.rotation).toBe(sofa.rotation);
  // Check world geometry independently: sofa looks +z and the screen looks -z.
  const dx=tv.x-target.x,dz=tv.z-target.z,distance=Math.hypot(dx,dz);
  expect(dz/distance).toBeGreaterThanOrEqual(Math.cos(20*Math.PI/180)-1e-6);
  const yaw=tv.rotation*Math.PI/180;
  expect((-dx*Math.sin(yaw)-dz*Math.cos(yaw))/distance).toBeGreaterThanOrEqual(Math.cos(20*Math.PI/180)-1e-6);
  expect(candidate.requirements.satisfied).toBe(true);
  await page.getByRole('group',{name:'切换方案',exact:true}).getByRole('button',{name:`方案 ${index+1}`,exact:true}).click();
  await expect(page.locator('.preview-inspection summary')).toContainText('空间检查通过');
  await expect.poll(async()=>JSON.parse(await page.getByTestId('scene-canvas').getAttribute('data-layout')||'[]')
    .find((i:[string,number,number,number])=>i[0]==='tv')?.slice(1)).toEqual([tv.x,tv.z,tv.rotation]);
 }
 await page.screenshot({path:'test-results/tv-opposite-command.png',fullPage:true});
});
