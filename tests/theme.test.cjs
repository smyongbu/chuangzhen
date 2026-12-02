"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");
const entry = pathToFileURL(path.resolve(__dirname, "../web/index.html")).href;
(async () => {
 const browser = await chromium.launch({channel:"msedge",headless:true});
 try {
  const context = await browser.newContext({colorScheme:"light",viewport:{width:1240,height:730}});
  await context.addInitScript(() => {
   const windows=[{id:"theme-fixture",title:"主题验收窗口",app:"测试程序",process:"fixture.exe",matcher:{exe:"C:\\fixture.exe",class_name:"fixture",title:"主题验收窗口"},value:{x:80,y:80,width:900,height:650},canUndo:false}];
   const screens=[{id:"main",name:"主屏",x:0,y:0,width:1920,height:1080,primary:true,work:{x:0,y:0,width:1920,height:1040}}];
   const state={presets:[],displayUnit:"px",batchLayouts:[],activeRules:[],autoEnabled:false};
   window.themeBusinessCalls=[];
   window.appBridge=new Proxy({}, {get:(_,method)=>async()=>{
    if(method==="bootstrap"||method==="list_windows")return {ok:true,data:{windows,screens,state}};
    if(method==="status")return {ok:true,data:{state}};
    if(method==="startup_status")return {ok:true,data:false};
    if(method==="run_startup_layout")return {ok:true,data:null};
    window.themeBusinessCalls.push(method);return {ok:false,error:"测试未开放系统操作"};
   }});
  });
  let page=await context.newPage();
  const errors=[];page.on("pageerror",e=>errors.push(e.message));
  await page.goto(entry);
  await page.waitForFunction(()=>document.body.dataset.ready==="true");
  const theme=()=>page.locator("html").getAttribute("data-theme");
  assert.equal(await theme(),"light");
  await page.getByRole("switch",{name:"深色模式"}).click();
  assert.equal(await theme(),"dark");
  assert.equal(await page.locator("#theme-toggle").getAttribute("aria-checked"),"true");
  assert.deepEqual(await page.evaluate(()=>window.themeBusinessCalls),[]);
  assert.equal(await page.locator(".all-window").count(),1);
  await page.waitForFunction(()=>getComputedStyle(document.querySelector(".all-list-button")).backgroundColor==="rgb(41, 55, 82)");
  const contrast=await page.evaluate(()=>{
   const luminance=color=>{const channels=color.match(/[\d.]+/g).slice(0,3).map(Number).map(v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4;});return channels[0]*.2126+channels[1]*.7152+channels[2]*.0722;};
   return [".software-window",".all-window",".all-window-head",".all-list-button","#dev-canvas-help"].map(selector=>{
    const node=document.querySelector(selector),style=getComputedStyle(node);
    let parent=node,bg=style.backgroundColor;
    while(bg==="rgba(0, 0, 0, 0)"&&parent.parentElement){parent=parent.parentElement;bg=getComputedStyle(parent).backgroundColor;}
    const a=luminance(style.color),b=luminance(bg);return [selector,(Math.max(a,b)+.05)/(Math.min(a,b)+.05)];
   });
  });
  for(const [selector,ratio] of contrast)assert.ok(ratio>=4.5,`${selector} 对比度 ${ratio}`);
  await page.screenshot({path:".test-data/theme-dark.png"});
  await page.reload();assert.equal(await theme(),"dark");
  await page.close();page=await context.newPage();await page.goto(entry);assert.equal(await theme(),"dark");
  await page.locator("#theme-toggle").press("Space");assert.equal(await theme(),"light");
  await page.reload();assert.equal(await theme(),"light");
  await page.locator("#theme-toggle").click();
  await page.locator("#all-batch-tab").click();
  assert.equal(await page.locator("#all-batch-panel").isVisible(),true);
  await page.locator("#all-list-tab").click();
  await page.locator("#all-save").click();
  assert.equal(await page.locator("#save-dialog").isVisible(),true);
  assert.equal(await page.locator("#save-dialog").evaluate(el=>getComputedStyle(el).backgroundColor),"rgb(28, 29, 33)");
  await page.locator("#save-cancel").click();
  for(const width of [1240,1100,1080,1001,800,540,390]){
   await page.setViewportSize({width,height:730});
   if(width>760)assert.ok(await page.locator('.all-sidebar').evaluate(n=>n.getBoundingClientRect().bottom>=document.querySelector('.window-body').getBoundingClientRect().bottom-1),`${width}: 侧栏分隔线必须延伸到内容区底部`);
   assert.equal(await page.locator('.window-caption span').evaluate(n=>n.scrollWidth>n.clientWidth),false,`${width}: 软件标题不能被挤成省略号`);
   const order=await page.locator('#window-titlebar').evaluate(n=>{const caption=n.querySelector('.window-caption').getBoundingClientRect(),controls=n.querySelector('.window-controls').getBoundingClientRect(),bar=n.getBoundingClientRect();return {caption:caption.width,right:controls.right,edge:bar.right};});
   assert.ok(Math.abs(order.right-order.edge)<=1,`${width}: 窗口控制按钮必须贴右`);
   assert.ok(await page.locator('#window-titlebar').evaluate(n=>{const theme=n.querySelector('#theme-toggle').getBoundingClientRect(),options=n.querySelector('.dev-startup-options').getBoundingClientRect(),caption=n.querySelector('.window-caption').getBoundingClientRect();return Math.abs((theme.top+theme.bottom-options.top-options.bottom)/2)<=1&&Math.abs((theme.top+theme.bottom-caption.top-caption.bottom)/2)<=1;}),`${width}: 标题、启动选项与深色模式必须同一行`);
   const footer=await page.locator('.all-action-row').evaluate(n=>{const r=n.getBoundingClientRect();return [...n.children].every(child=>{const c=child.getBoundingClientRect();return c.left>=r.left-1&&c.right<=r.right+1;});});
   assert.ok(footer,`${width}: 底部控件不能溢出操作区`);
   assert.deepEqual(await page.locator('.all-actions button').evaluateAll(buttons=>buttons.map(n=>getComputedStyle(n).borderRadius)),['8px','8px']);
   if(width===1080)await page.screenshot({path:'.test-data/标题栏和底部修复.png'});
   const rects=await page.locator("#window-titlebar").evaluate(el=>[...el.children].filter(n=>n.getBoundingClientRect().width).map(n=>{const r=n.getBoundingClientRect();return {id:n.id||n.className,x:r.x,right:r.right,bottom:r.bottom,y:r.y};}));
   for(const rect of rects)assert.ok(rect.x>=0&&rect.right<=width+1,`${width}: ${rect.id} 溢出`);
   for(let i=0;i<rects.length;i++)for(let j=i+1;j<rects.length;j++){
    const a=rects[i],b=rects[j];assert.ok(a.right<=b.x+1||b.right<=a.x+1||a.bottom<=b.y+1||b.bottom<=a.y+1,`${width}: ${a.id} 与 ${b.id} 重叠`);
   }
  }
  const systemPage=await browser.newPage({colorScheme:"dark"});
  await systemPage.goto(entry);assert.equal(await systemPage.locator("html").getAttribute("data-theme"),"dark");
  await systemPage.emulateMedia({colorScheme:"light"});
  await systemPage.waitForFunction(()=>document.documentElement.dataset.theme==="light");
  const blocked=await browser.newPage({colorScheme:"light"});
  await blocked.addInitScript(()=>Object.defineProperty(window,"localStorage",{get(){throw new Error("测试存储受限");}}));
  await blocked.goto(entry);await blocked.locator("#theme-toggle").click();
  assert.equal(await blocked.locator("html").getAttribute("data-theme"),"dark");
  assert.match(await blocked.locator("#theme-toggle").getAttribute("title"),/无法保存/);
  assert.deepEqual(errors,[]);
  console.log("深浅切换、系统初始主题、键盘、刷新/重开保留、存储受限、无业务调用、对比度、弹窗和标题栏响应式通过。",contrast);
 } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
