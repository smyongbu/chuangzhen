"use strict";
const assert=require('node:assert/strict'),http=require('node:http'),fs=require('node:fs/promises'),path=require('node:path');
const {chromium}=require('playwright');
(async()=>{
 const root=path.resolve(__dirname,'../web');
 const server=http.createServer(async(req,res)=>{try{const file=path.resolve(root,'.'+new URL(req.url,'http://local').pathname);if(!file.startsWith(root+path.sep))throw Error();const ext=path.extname(file);res.setHeader('Content-Type',({'.html':'text/html','.js':'text/javascript','.css':'text/css'})[ext]||'application/octet-stream');res.end(await fs.readFile(file));}catch{res.writeHead(404).end();}});
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
  const context=await browser.newContext(),errors=[],active=new Map();let overlap=false,delay=0;
  const screens=[{id:'main',name:'主屏',x:0,y:0,width:1920,height:1080,primary:true,work:{x:0,y:0,width:1920,height:1040}}];
  const make=id=>({id,title:'窗口'+id,app:'测试',process:'fixture.exe',matcher:{exe:'C:\\fixture.exe',class_name:'fixture',title:id},value:{x:100,y:80,width:640,height:480},canUndo:false});
  let inventory=[make('first'),make('second')];const state={presets:[],displayUnit:'px',batchLayouts:[],activeRules:[],autoEnabled:false};
  await context.exposeBinding('fixtureStatus',async({page})=>{const n=(active.get(page)||0)+1;active.set(page,n);if(n>1)overlap=true;try{await new Promise(r=>setTimeout(r,delay));return {ok:true,data:{windows:inventory,screens,state}};}finally{active.set(page,n-1);}});
  await context.addInitScript(({state,screens,inventory})=>{
   const result=data=>({ok:true,data});window.appBridge={bootstrap:async()=>result({windows:inventory,screens,state}),status:()=>window.fixtureStatus(),startup_status:async()=>result(false),run_startup_layout:async()=>result(null)};
  },{state,screens,inventory});
  const pages=await Promise.all(Array.from({length:10},async()=>{const p=await context.newPage();p.on('pageerror',e=>errors.push(e.message));await p.goto(`http://127.0.0.1:${server.address().port}/index.html`);await p.waitForFunction(()=>document.body.dataset.ready==='true');return p;}));
  await pages[0].evaluate(()=>{windows[1].draft.x='321';});
  inventory=[make('second'),make('new')];
  await Promise.all(pages.map(p=>p.evaluate(()=>pollStatus())));
  for(const p of pages)assert.deepEqual(await p.evaluate(()=>windows.map(w=>w.id)),['second','new']);
  assert.equal(await pages[0].evaluate(()=>windows[0].draft.x),'321');
  await pages[0].locator('.all-list-button[data-window-id="second"]').click();
  await pages[0].locator('.all-window[data-id="second"] [data-parameter="width"]').click();
  const editor=pages[0].locator('.all-window[data-id="second"] .all-inline-input[data-key="width"]');await editor.fill('777');
  inventory=[make('second'),make('another')];await pages[0].evaluate(()=>pollStatus());assert.equal(await editor.inputValue(),'777');
  await editor.press('Escape');await pages[0].evaluate(()=>pollStatus());assert.deepEqual(await pages[0].evaluate(()=>windows.map(w=>w.id)),['second','another']);
  delay=120;await pages[1].evaluate(()=>Promise.all([pollStatus(),pollStatus(),pollStatus()]));assert.equal(overlap,false);
  await pages[1].evaluate(()=>window.dispatchEvent(new PageTransitionEvent('pagehide')));assert.equal(await pages[1].evaluate(()=>statusTimer),null);
  await pages[1].evaluate(()=>window.dispatchEvent(new PageTransitionEvent('pageshow')));assert.notEqual(await pages[1].evaluate(()=>statusTimer),null);
  assert.deepEqual(errors,[]);console.log('10个同源页面通过：开关窗口同步、草稿与编辑保护、单页请求不重叠和计时器回收恢复。');
 }finally{await browser.close();await new Promise(r=>server.close(r));}
})().catch(e=>{console.error(e);process.exit(1);});
