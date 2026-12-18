const fs=require('fs'),http=require('http'),path=require('path');
const {chromium,expect}=require('@playwright/test');
(async()=>{
 const root=path.resolve(__dirname,'../dist');
 const server=http.createServer((req,res)=>{const p=path.join(root,req.url.split('?')[0]);const file=fs.existsSync(p)&&fs.statSync(p).isFile()?p:path.join(root,'index.html');res.setHeader('Content-Type',file.endsWith('.js')?'application/javascript':file.endsWith('.css')?'text/css':'text/html');res.end(fs.readFileSync(file))});
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
 const page=await browser.newPage();let posts=0;
 await page.route('**/api/**',r=>r.fulfill({json:{valid:true,issues:[],metrics:{},items:[],scene:null}}));
 await page.route('**/api/video/doubao/status',r=>r.fulfill({json:{ready:true,hunyuanReady:true,message:'configured'}}));
 await page.route('**/api/video/analyze',r=>r.fulfill({json:{jobId:'video'}}));
 await page.route('**/api/video/jobs/video',r=>r.fulfill({json:{status:'complete',progress:1,frames:Array.from({length:6},(_,i)=>({id:'frame-'+i,url:'/frame.jpg',timestamp:i}))}}));
 await page.route('**/api/video/doubao',r=>{posts++;const data=r.request().postDataJSON();expect(data.frameIds).toHaveLength(5);expect(data.target).toBe('棕色木椅');return r.fulfill({json:{jobId:'a'.repeat(32)}})});
 await page.route('**/api/video/doubao/'+ 'a'.repeat(32),r=>r.fulfill({json:{id:'a'.repeat(32),status:'complete',stage:'模型已生成',progress:1,references:[],selection:{target:'棕色木椅'},triptychUrl:'/triptych.jpg',views:['front','right','back'],draftId:'b'.repeat(32)}}));
 await page.goto('http://127.0.0.1:'+server.address().port);
 await page.locator('.tabs button').nth(2).click();
 const panel=page.getByRole('region',{name:'豆包视频建模'});
 await panel.locator('input[type=file]').setInputFiles({name:'room.mp4',mimeType:'video/mp4',buffer:Buffer.from('mock')});
 await expect(panel.getByText('选择参考照片 · 0/5')).toBeVisible();
 for(let i=0;i<5;i++)await panel.getByRole('button',{name:'选择 '+i+'.0 秒照片'}).click();
 await expect(panel.getByRole('button',{name:'选择 5.0 秒照片'})).toBeDisabled();
 await panel.getByPlaceholder('例如：画面中的棕色木椅').fill('棕色木椅');
 await panel.getByRole('button',{name:'生成三视图并建模'}).click();
 await expect(panel.getByText('模型已生成',{exact:true})).toBeVisible();
 await expect(panel.locator('select')).toHaveCount(0);
 await page.reload();await page.locator('.tabs button').nth(2).click();
 await expect(panel.getByText('模型已生成',{exact:true})).toBeVisible();
 expect(posts).toBe(1);
 console.log('PASS: select up to five references, submit once, resume after refresh');
 }finally{await browser.close();await new Promise(r=>server.close(r))}
})().catch(e=>{console.error(e);process.exitCode=1});
