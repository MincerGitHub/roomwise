const fs=require('fs'),http=require('http'),path=require('path');
const {chromium,expect}=require('@playwright/test');
(async()=>{
 const root=path.resolve(__dirname,'../dist');
 const server=http.createServer((req,res)=>{const p=path.join(root,req.url==='/'?'index.html':req.url.split('?')[0]);const file=fs.existsSync(p)&&fs.statSync(p).isFile()?p:path.join(root,'index.html');res.setHeader('Content-Type',file.endsWith('.js')?'application/javascript':file.endsWith('.css')?'text/css':'text/html');res.end(fs.readFileSync(file))});
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 const browser=await chromium.launch({channel:'msedge',headless:true,args:['--use-angle=swiftshader']});
 try{
 const ts=require('typescript');const cases=[];
 const source=fs.readFileSync(path.resolve(__dirname,'../tests/video-intake.spec.ts'),'utf8');
 const code=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 new Function('require','exports',code)(name=>name==='@playwright/test'?{test:(name,run)=>cases.push({name,run}),expect}:require(name),{});
 for(const entry of cases){
  const page=await browser.newPage({baseURL:'http://127.0.0.1:'+server.address().port});
  await page.route('**/api/**',r=>r.fulfill({json:{valid:true,issues:[],metrics:{},items:[],scene:null,assets:[],drafts:[]}}));
  await entry.run({page});await page.close();console.log('PASS: '+entry.name);
 }
 }finally{await browser.close();await new Promise(r=>server.close(r))}
})().catch(e=>{console.error(e);process.exitCode=1});
