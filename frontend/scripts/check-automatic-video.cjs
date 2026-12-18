const fs=require('fs'),http=require('http'),path=require('path');
const {chromium,expect}=require('@playwright/test');
(async()=>{
 const root=path.resolve(__dirname,'../dist');
 const server=http.createServer((req,res)=>{const p=path.join(root,req.url==='/'?'index.html':req.url.split('?')[0]);const file=fs.existsSync(p)&&fs.statSync(p).isFile()?p:path.join(root,'index.html');res.setHeader('Content-Type',file.endsWith('.js')?'application/javascript':file.endsWith('.css')?'text/css':'text/html');res.end(fs.readFileSync(file))});
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 const browser=await chromium.launch({channel:'msedge',headless:true,args:['--use-angle=swiftshader']});
 try{
 const page=await browser.newPage();let posts=0;
 await page.route('**/api/**',r=>r.fulfill({json:{valid:true,issues:[],metrics:{},items:[],scene:null}}));
 await page.route('**/api/video/automatic/status',r=>r.fulfill({json:{ready:true,message:'CPU ready'}}));
 await page.route('**/api/video/automatic',r=>{posts++;return r.fulfill({json:{jobId:'a'.repeat(32)}})});
 await page.route('**/api/video/automatic/'+ 'a'.repeat(32),r=>r.fulfill({json:{id:'a'.repeat(32),status:'complete',stage:'完成 1/1 件',progress:1,items:[{label:'椅子',status:'complete',draftId:'b'.repeat(32),views:Array.from({length:6},(_,i)=>'/view-'+i+'.png')}]}}));
 await page.goto('http://127.0.0.1:'+server.address().port);
 await page.locator('.tabs button').nth(2).click();
 await page.getByText('Zero123++ CPU 实验',{exact:true}).click();
 const panel=page.getByRole('region',{name:'全自动视频建模'});
 await expect(panel.getByRole('button',{name:'上传视频并自动建模'})).toBeEnabled();
 await panel.locator('input[type=file]').setInputFiles({name:'room.mp4',mimeType:'video/mp4',buffer:Buffer.from('mock')});
 await expect(panel.getByText('完成 1/1 件')).toBeVisible();
 await expect(panel.getByRole('img')).toHaveCount(6);
 await expect(panel.locator('select')).toHaveCount(0);
 await page.reload();await page.locator('.tabs button').nth(2).click();await page.getByText('Zero123++ CPU 实验',{exact:true}).click();
 await expect(panel.getByText('完成 1/1 件')).toBeVisible();
 expect(posts).toBe(1);
 console.log('PASS: automatic upload, six generated views, no view selection, refresh without duplicate submission');
 }finally{await browser.close();await new Promise(r=>server.close(r))}
})().catch(e=>{console.error(e);process.exitCode=1});
