const fs=require('fs'),path=require('path');
const {chromium,expect}=require('@playwright/test');
(async()=>{
 const task=JSON.parse(fs.readFileSync(path.resolve(__dirname,'../../runtime/doubao-live-check/model-task.json'),'utf8'));
 const browser=await chromium.launch({channel:'msedge',headless:true,args:['--use-angle=swiftshader']});
 try{
 const page=await browser.newPage({viewport:{width:1440,height:1000}});
 await page.goto('http://127.0.0.1:8765/?doubaoVideo='+task.doubaoJobId);
 const panel=page.getByRole('region',{name:'豆包视频建模'});
 await expect(panel.getByText('模型已生成',{exact:true})).toBeVisible({timeout:20000});
 const canvas=panel.locator('canvas');
 await expect(canvas).toBeVisible({timeout:30000});
 await expect(panel.getByRole('link',{name:'下载 GLB'})).toBeVisible();
 await canvas.scrollIntoViewIfNeeded();
 await page.waitForTimeout(5000);
 await canvas.screenshot({path:'runtime/doubao-video-model.png'});
 await panel.screenshot({path:'runtime/doubao-video-live.png'});
 console.log('PASS: real Doubao/Hunyuan result and model preview visible');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
