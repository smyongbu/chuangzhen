"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const base=process.env.WINDOW_SETTINGS_DEV_URL||"http://127.0.0.1:47836";
const {chromium} = require("playwright");
(async () => {
 const browser = await chromium.launch({channel:"msedge",headless:true});
 try {
  const page = await browser.newPage();
  const errors=[]; page.on("pageerror", e=>errors.push(e.message));
  await page.goto(base+"/");
  await page.waitForFunction(()=>document.body.dataset.ready==="true");
  assert.match(await page.locator('aside[role="status"]').textContent(), /浏览器开发模式/);
  assert.equal(await page.locator("#window-close").isDisabled(), true);
  assert.equal(await page.locator("#batch-page-link").count(),0);
  assert.equal(await page.evaluate(async()=>(await appBridge.apply_window()).ok),false);
  const desktopHtml=fs.readFileSync(path.join(__dirname,"../web/index.html"),"utf8");
  assert.match(desktopHtml,/connect-src 'none'/);
  assert.match(desktopHtml,/<script src="bridge.js" defer>/);
  assert.equal(desktopHtml.includes("dev-bridge"),false);
  assert.equal(await page.evaluate(()=>{
   const script=document.createElement("script");script.textContent="window.devUnsafeScriptRan=true";
   document.head.append(script);script.remove();return Boolean(window.devUnsafeScriptRan);
  }),false);
  assert.deepEqual(await page.evaluate(()=>{
   const node=document.createElement("div");node.id="dev-style-test";
   node.style.height="23px";
   const style=document.createElement("style");style.textContent="#dev-style-test{position:absolute;width:37px}";
   document.head.append(style);document.body.append(node);
   const value=[getComputedStyle(node).width,getComputedStyle(node).height];
   node.remove();style.remove();return value;
  }),["37px","23px"]);
  assert.equal((await page.request.get(base+"/",{headers:{Host:"evil.invalid"}})).status(),403);
  assert.equal((await page.request.get(base+"/app.py")).status(),404);
  assert.equal((await page.request.post(base+"/api/apply_window")).status(),501);
  assert.equal(await page.locator("#all-page-link").count(),0);
  assert.equal(await page.locator("#single-page-link").count(),0);
  assert.equal(await page.locator("#all-page").isVisible(),true);
  assert.equal(await page.locator(".all-canvas-heading .dev-canvas-tools > #all-unit-toggle:last-child").count(),1,"单位切换应位于位置示意标题栏最右侧");
  assert.equal(await page.locator(".all-hint-row #all-unit-toggle").count(),0);
  assert.equal(await page.locator(".all-hint-row").count(),0,"底部常驻操作提示应移除");
  assert.equal(await page.locator(".dev-canvas-title #dev-canvas-help-button").count(),1);
  const help=page.locator("#dev-canvas-help"),helpButton=page.locator("#dev-canvas-help-button");
  assert.equal(await help.isVisible(),false);
  await helpButton.hover();
  await help.waitFor({state:"visible"});
  assert.match(await help.textContent(),/点击数值编辑[\s\S]*方向键微调[\s\S]*Shift 加速[\s\S]*Alt 调整大小[\s\S]*Esc 撤回拖动/);
  await help.hover();
  assert.equal(await help.isVisible(),true,"鼠标移入说明浮层时应保持显示");
  await page.keyboard.press("Escape");
  assert.equal(await help.isVisible(),false);
  await page.mouse.move(1100,700);
  await helpButton.focus();
  assert.equal(await help.isVisible(),true,"键盘聚焦也能查看说明");
  await page.keyboard.press("Escape");
  assert.equal(await help.isVisible(),false);
  await helpButton.press("Tab");
  assert.equal(await page.locator("#dev-tile-windows").count(),0,"位置示意容器平铺，不提供重排窗口按钮");
  assert.deepEqual(await page.locator(".all-canvas-card").evaluate(el=>{const s=getComputedStyle(el);return [s.borderTopWidth,s.borderRadius,s.boxShadow];}),["0px","0px","none"]);
  await page.locator("#all-batch-tab").click();
  assert.equal(await page.locator("#batch-page").isVisible(),false);
  assert.equal(await page.locator("#all-batch-panel").isVisible(),true);
  assert.equal(await page.locator("#all-list-tab").textContent(),"当前窗口");
  assert.equal(await page.locator("#all-batch-tab").textContent(),"已存布局");
  assert.equal(await page.locator("#window-titlebar #startup-enabled,#window-titlebar #startup-layout,#window-titlebar #auto-layout").count(),3);
  assert.equal(await page.locator("#all-batch-panel select").count(),0);
  assert.equal(await page.locator("#layout-select").isVisible(),false);
  assert.deepEqual(await page.locator(".dev-layout-controls button:visible").allTextContents(),["启动应用并布局","排列已打开窗口","重命名","删除","调整"]);
  assert.equal(await page.locator(".saved-layout-preview .dev-layout-controls button:visible").count(),5);
  await page.locator("#all-list-tab").click();
  for(const width of [1242,1000,800,540,390]){
   await page.setViewportSize({width,height:713});
   const canvas=await page.locator(".all-canvas-card").evaluate(el=>{const r=el.getBoundingClientRect(),p=el.closest('.all-main').getBoundingClientRect(),page=el.closest('#all-page').getBoundingClientRect(),board=document.querySelector('#all-desktop').getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,parentWidth:p.width,pageX:page.x,pageY:page.y,ratio:board.width/board.height};});
   assert.ok(Math.abs(canvas.x-canvas.pageX)<1&&Math.abs(canvas.y-canvas.pageY)<1&&Math.abs(canvas.width-canvas.parentWidth)<1,`${width} 位置示意应铺满左侧且不留卡片外边距`);
   const ratio=await page.evaluate(()=>previewScreen.width/previewScreen.height);
   assert.ok(Math.abs(canvas.ratio-ratio)<.01,`${width} 示意屏幕应保留真实宽高比`);
   const unit=await page.locator("#all-unit-toggle").evaluate(el=>{const r=el.getBoundingClientRect(),h=el.closest('.all-canvas-heading'),b=h.getBoundingClientRect(),s=getComputedStyle(h);return {left:r.left,right:r.right,top:r.top,bottom:r.bottom,expectedRight:b.right-parseFloat(s.paddingRight),headingTop:b.top,headingBottom:b.bottom};});
   assert.ok(Math.abs(unit.right-unit.expectedRight)<1&&unit.left>=0&&unit.top>=unit.headingTop&&unit.bottom<=unit.headingBottom,`${width} 单位切换应靠标题栏右侧且不溢出`);
   await helpButton.hover();
   await help.waitFor({state:"visible"});
   const tip=await help.boundingBox();assert.ok(tip.x>=0&&tip.x+tip.width<=width+1&&tip.y>=0&&tip.y+tip.height<=713,`${width} 说明浮层不应溢出视口`);
   await page.mouse.move(width-1,712);
   await help.waitFor({state:"hidden"});
   const boxes=await page.locator(".dev-startup-options label").evaluateAll(nodes=>nodes.map(n=>{const r=n.getBoundingClientRect();return {left:r.left,right:r.right,top:r.top,bottom:r.bottom};}));
   for(const label of await page.locator(".dev-startup-options label").all()){
    await label.scrollIntoViewIfNeeded();
    const box=await label.boundingBox();
    assert.ok(box.x>=0&&box.x+box.width<=width+1,`${width} 标题栏选项应可滚动查看`);
   }
   for(let i=0;i<boxes.length;i++)for(let j=i+1;j<boxes.length;j++){
    const a=boxes[i],b=boxes[j];assert.ok(a.right<=b.left+1||b.right<=a.left+1||a.bottom<=b.top+1||b.bottom<=a.top+1,`${width} 标题栏选项重叠`);
   }
  }
  await page.setViewportSize({width:1242,height:713});
  await page.locator("#all-batch-tab").click();
  const savedView=await (await page.request.get(base+"/api/bootstrap")).json();
  const actions=page.locator(".dev-layout-controls button:visible");
  for(const button of await actions.all())assert.equal(await button.isDisabled(),true);
  assert.equal(await page.locator("#all-saved-layouts button:not(.saved-layout-name)").count(),0);
  if(savedView.data.state.batchLayouts.length){
   const draftsBefore=await page.evaluate(()=>JSON.stringify({drafts:windows.map(w=>[w.id,w.draft]),excluded:[...excludedLayoutWindows],order:captureWindowOrder()}));
   const calls=[];
   page.on("request",request=>{if(request.url().includes("/api/"))calls.push(request.url());});
   await page.locator("#all-saved-layouts .saved-layout-name").first().click();
   assert.equal(await page.locator("#all-saved-layouts .saved-layout-name").first().getAttribute("aria-pressed"),"true");
   assert.equal(await page.evaluate(()=>JSON.stringify({drafts:windows.map(w=>[w.id,w.draft]),excluded:[...excludedLayoutWindows],order:captureWindowOrder()})),draftsBefore,"选择布局不应预览、排除或重排窗口");
   assert.equal(calls.some(url=>/arrange|reorder|open_windows|save/.test(url)),false);
   for(const button of await actions.all())assert.equal(await button.isDisabled(),false);
   assert.equal(await page.locator("#batch-feedback").textContent(),"");
   await page.locator("#open-apps").click();
   await page.waitForFunction(()=>!batchSaving);
   assert.equal(await page.locator("dialog[open]").count(),0);
   await page.locator("#run-layout").click();
   await page.waitForFunction(()=>!batchSaving);
   assert.match(await page.locator("#batch-feedback").textContent(),/浏览器开发模式/);
   assert.equal(await page.locator("#batch-feedback").isVisible(),false,"已知开发模式限制不应重复显示");
   assert.equal(await page.locator("#all-saved-error").isVisible(),false);
   const cardBefore=await page.locator("#all-saved-layouts .saved-layout-row").first().boundingBox();
   await page.locator("#dev-rename-layout").click();
   const cardEditing=await page.locator("#all-saved-layouts .saved-layout-row").first().boundingBox();
   assert.ok(Math.abs(cardBefore.width-cardEditing.width)<1&&Math.abs(cardBefore.height-cardEditing.height)<1,"编辑时卡片应保持原尺寸");
   assert.equal(await page.locator("#dev-rename-hint").count(),0,"编辑时不显示额外说明");
   assert.deepEqual(await page.locator("#dev-rename-name").evaluate(el=>{const s=getComputedStyle(el);return [s.borderTopWidth,s.height,s.outlineStyle];}),["1px","32px","none"],"输入框保留细边框和紧凑高度，不增加外层光圈");
   assert.equal(await page.locator("#dev-rename-dialog").count(),0,"重命名直接在卡片内编辑，不应打开弹窗");
   assert.equal(await page.locator("#all-saved-layouts .saved-layout-row #dev-rename-name").count(),1);
   assert.deepEqual(await page.locator("#dev-rename-name").evaluate(el=>[document.activeElement===el,el.selectionStart,el.selectionEnd]),[true,0,savedView.data.state.batchLayouts[0].name.length]);
   await page.locator("#dev-rename-name").fill("   ");
   await page.locator("#dev-rename-name").press("Enter");
   assert.match(await page.locator("#dev-rename-error").textContent(),/请输入/);
   if(savedView.data.state.batchLayouts.length>1){
    await page.locator("#dev-rename-name").fill(savedView.data.state.batchLayouts[1].name);
    await page.locator("#dev-rename-name").press("Enter");
    assert.match(await page.locator("#dev-rename-error").textContent(),/已经存在/);
   }
   const draftName="这是一条用于验证侧栏完整展示与自动换行的很长布局名称";
   await page.locator("#dev-rename-name").fill(draftName);
   await page.evaluate(()=>renderBatch());
   assert.equal(await page.locator("#dev-rename-name").inputValue(),draftName,"共享重绘应保留编辑内容");
   await page.locator("#dev-rename-name").press("Enter");
   assert.equal(await page.locator("#all-saved-layouts .saved-layout-name[aria-pressed=true]").textContent(),draftName);
   for(const width of [1162,800,540]){
    await page.setViewportSize({width,height:713});
    const boxes=await actions.evaluateAll(nodes=>nodes.map(n=>{const r=n.getBoundingClientRect();return {left:r.left,right:r.right,width:r.width};}));
    for(const box of boxes)assert.ok(box.width>0&&box.left>=0&&box.right<=width+1,`${width} 布局按钮不应溢出`);
    assert.equal(await page.locator("#all-saved-layouts .saved-layout-name").first().evaluate(el=>el.scrollWidth<=el.clientWidth+1),true,"长名称应换行完整展示");
   }
   await page.setViewportSize({width:1162,height:713});
   const unchanged=await (await page.request.get(base+"/api/bootstrap")).json();
   assert.equal(unchanged.data.state.batchLayouts[0].name,savedView.data.state.batchLayouts[0].name);
   await page.locator("#dev-rename-layout").click();
   await page.locator("#dev-rename-name").fill("取消的名称");
   await page.locator("#dev-rename-name").press("Escape");
   assert.equal(await page.locator("#all-saved-layouts .saved-layout-name[aria-pressed=true]").textContent(),draftName);
   await page.locator("#dev-rename-layout").click();
   await page.locator("#dev-rename-name").fill("失焦确认名称");
   await page.locator("#dev-rename-name").press("Tab");
   assert.equal(await page.locator("#all-saved-layouts .saved-layout-name[aria-pressed=true]").textContent(),"失焦确认名称");
   await page.locator("#dev-delete-layout").click();
   await page.locator('#dev-delete-dialog button[value=cancel]').click();
   assert.equal(await page.locator("#all-saved-layouts .saved-layout-name").count(),savedView.data.state.batchLayouts.length);
   await page.locator("#dev-delete-layout").click();
   await page.locator('#dev-delete-dialog button[value=delete]').click();
   await page.waitForFunction(expected=>state.batchLayouts.length===expected,savedView.data.state.batchLayouts.length-1);
   assert.equal(await page.locator("#all-saved-layouts .saved-layout-name[aria-pressed=true]").count(),0);
   for(const button of await actions.all())assert.equal(await button.isDisabled(),true);
   const afterDelete=await (await page.request.get(base+"/api/bootstrap")).json();
   assert.deepEqual(afterDelete.data.state.batchLayouts,savedView.data.state.batchLayouts,"开发页重命名、删除不应写入桌面配置");
   await page.reload();
   await page.waitForFunction(()=>document.body.dataset.ready==="true");
   await page.locator("#all-batch-tab").click();
   await page.locator("#all-saved-layouts .saved-layout-name").first().focus();
   await page.keyboard.press("Enter");
   assert.equal(await page.locator("#all-saved-layouts .saved-layout-name[aria-pressed=true]").textContent(),savedView.data.state.batchLayouts[0].name);
  }
  assert.equal(await page.locator("#window-titlebar nav").count(),0);
  await page.locator("#all-page").waitFor({state:"visible"});
  assert.deepEqual(errors,[]);
  assert.equal(await page.locator("#startup-error").isVisible(),false,"开发页初始化不应产生桌面专用操作的常驻误报");
  assert.equal(await page.evaluate(()=>appBridge.capabilities.startupLayout),false);
  assert.equal(await page.evaluate(async()=>(await appBridge.run_startup_layout()).ok),false,"不支持的系统操作仍须明确拒绝");
  await page.locator("#all-batch-tab").click();
  await page.locator("#startup-enabled").click();
  await page.waitForFunction(()=>!document.getElementById("startup-enabled").disabled);
  assert.equal(await page.locator("#startup-error").isVisible(),false,"已知开发模式限制不应重复显示启动错误条");
  assert.match(await page.locator("#startup-error").textContent(),/浏览器开发模式/);
  for(let index=0;index<2;index++){
   await page.locator("#all-unit-toggle").click();
   await page.waitForFunction(()=>!busy);
   assert.match(await page.locator("#batch-feedback").textContent(),/浏览器开发模式/);
   assert.equal(await page.locator("#batch-feedback").isVisible(),false,"重复操作不应弹出已知开发模式提示");
  }
  await page.route("**/api/status",route=>route.fulfill({status:503,body:"开发服务暂不可用"}));
  await page.evaluate(()=>pollStatus());
  assert.equal(await page.locator("#connection-status").isVisible(),true,"真实连接失败仍应显示");
  assert.match(await page.locator("#connection-status").textContent(),/状态刷新失败.*开发服务连接失败/);
  await page.unroute("**/api/status");
  await page.evaluate(()=>pollStatus());
  assert.equal(await page.locator("#connection-status").isVisible(),false,"连接恢复后清除刷新失败提示");
  const realView=await page.evaluate(()=>JSON.stringify({screens,windows,selectedId,windowOrder,excluded:[...excludedLayoutWindows],unit:displayUnit}));
  for(const count of [2,3]){
   await page.locator('#dev-screen-simulation').selectOption(String(count));
   assert.equal(await page.locator('#all-screens button').count(),count);
   assert.equal(await page.evaluate(()=>screens.length),count);
   await page.locator('#all-list-tab').click();
   assert.equal(await page.locator('.all-screen-group:not([hidden])').count(),count);
   assert.equal(await page.locator('.all-cross-screen:not([hidden])').count(),1);
   const screenId=count===3?'dev-portrait':'dev-secondary';
   const groupOrder=await page.locator('#all-window-list > .all-screen-group').evaluateAll(groups=>groups.map(group=>group.dataset.screenGroup));
   await page.locator(`#all-screens [data-screen-id="${screenId}"]`).click();
   assert.equal(await page.locator(`#all-screens [data-screen-id="${screenId}"]`).getAttribute('aria-pressed'),'true');
   assert.deepEqual(await page.locator('#all-window-list > .all-screen-group').evaluateAll(groups=>groups.map(group=>group.dataset.screenGroup)),groupOrder,'切换屏幕不能重新排列右侧列表分组');
   if(count===3){
    const target=page.locator('.all-list-button[data-window-id="dev-sim-3-2-0"]');
    await target.scrollIntoViewIfNeeded();
    const beforeClick=await target.boundingBox();
    await target.click();
    await page.evaluate(()=>new Promise(requestAnimationFrame));
    assert.equal(await target.getAttribute('aria-pressed'),'true');
    assert.ok(Math.abs((await target.boundingBox()).y-beforeClick.y)<=1,'选中竖屏条目后，按钮应留在原位置');
    await page.evaluate(()=>pollStatus());
    assert.ok(Math.abs((await target.boundingBox()).y-beforeClick.y)<=1,'状态刷新不应移动当前条目');
   }
   const beforeRefresh=await page.evaluate(()=>JSON.stringify(windows.map(item=>item.draft)));
   await page.evaluate(()=>refreshWindows());
   assert.equal(await page.evaluate(()=>JSON.stringify(windows.map(item=>item.draft))),beforeRefresh,'刷新应保持模拟窗口');
   if(count===3)assert.equal(await page.evaluate(()=>previewScreen.width<previewScreen.height),true);
   assert.equal(await page.evaluate(async()=>(await appBridge.apply_window()).ok),false,'模拟选项不开放系统写入');
  }
  await page.locator('#dev-screen-simulation').selectOption('real');
  assert.equal(await page.evaluate(()=>JSON.stringify({screens,windows,selectedId,windowOrder,excluded:[...excludedLayoutWindows],unit:displayUnit})),realView,'退出模拟应完整恢复真实窗口草稿与视图');
  assert.deepEqual(errors,[]);
  const context=await browser.newContext();
  try {
   const pages=await Promise.all(Array.from({length:10},()=>context.newPage()));
   await Promise.all(pages.map(async tab=>{
    await tab.goto(base+"/#batch");
    await tab.waitForFunction(()=>document.body.dataset.ready==="true");
    const response=await tab.request.get(base+"/api/status");
    const result=await response.json();
    assert.equal(result.ok,true);
    await tab.waitForFunction(expected=>document.querySelector("#auto-layout").checked===expected,result.data.state.autoEnabled);
    assert.equal(await tab.locator("#startup-error").isVisible(),false);
    assert.equal(await tab.locator("#auto-feedback").isVisible(),false);
    assert.equal(await tab.locator("#auto-feedback").textContent(),"");
    assert.equal(await tab.locator("#batch-page").isVisible(),false);
    assert.equal(await tab.locator("#batch-page-link").count(),0);
    assert.equal(new URL(tab.url()).hash,"#all");
   }));
  } finally {await context.close();}
  await page.screenshot({path:".test-data/browser-dev.png"});
  console.log("正式前端加载、真实窗口读取、导航、临时样式和只读边界检查通过。");
 } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
