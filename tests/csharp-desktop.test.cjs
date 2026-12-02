"use strict";
// 正式成品 + 独立配置与 WebView2 配置文件。桌面操作仅针对本轮创建的窗口。
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const net = require("node:net");
const {spawn, execFileSync} = require("node:child_process");
const {chromium} = require("playwright");
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(fn, timeout = 20000) {
    const end = Date.now() + timeout;
    do { const value = await fn(); if (value) return value; await delay(180); } while (Date.now() < end);
    throw Error("等待桌面状态超时");
}
async function main() {
    const exe = path.resolve(process.argv[2]);
    assert.ok(fs.existsSync(exe));
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "窗阵迁移验收-"));
    const data = path.join(root,"配置"), fixture = path.join(root,"窗阵测试窗口.exe");
    const folder = path.join(root,"剪辑 & 中文"), fixtureTitle = path.basename(fixture,".exe");
    const secondTitle = "窗阵测试窗口乙";
    const slowFixture = path.join(root,"SlowLayoutFixture.exe");
    fs.mkdirSync(folder); fs.mkdirSync(data);
    const compiler = path.join(process.env.WINDIR,"Microsoft.NET","Framework64","v4.0.30319","csc.exe");
    execFileSync(compiler,["/nologo","/target:winexe","/out:"+fixture,path.join(__dirname,"desktop_fixture.cs")],{windowsHide:true});
    const port = await new Promise(resolve => {
        const s = net.createServer(); s.listen(0,"127.0.0.1",()=>{const p=s.address().port;s.close(()=>resolve(p));});
    });
    const hosts=[],fixtures=[];
    let browser,page;
    const launch=async()=>{
        const host=spawn(exe,["--data-dir",data],{env:{...process.env,WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS:"--remote-debugging-port="+port},stdio:"ignore"});
        hosts.push(host);
        const endpoint=await until(async()=>{try{return (await (await fetch("http://127.0.0.1:"+port+"/json/version")).json()).webSocketDebuggerUrl;}catch{return false;}});
        browser=await chromium.connectOverCDP(endpoint);
        page=await until(()=>browser.contexts().flatMap(c=>c.pages()).find(p=>p.url().startsWith("https://window-settings.example/")));
        await page.waitForFunction(()=>document.body.dataset.ready==="true");
    };
    const checkStartupTheme=async(theme)=>{
        await page.emulateMedia({colorScheme:theme==="light"?"dark":"light"});
        await page.addInitScript(()=>{
            const observer=new MutationObserver(()=>{
                const theme=document.documentElement?.dataset.theme;
                if(theme){window.firstRenderedTheme=theme;observer.disconnect();}
            });
            observer.observe(document,{subtree:true,attributes:true,attributeFilter:["data-theme"]});
        });
        await page.reload();
        await page.waitForFunction(()=>document.body.dataset.ready==="true");
        assert.deepEqual(await page.evaluate(()=>[window.firstRenderedTheme,document.documentElement.dataset.theme]),[theme,theme]);
    };
    const call=async(method,...args)=>{
        const resp=await page.evaluate(([m,a])=>window.appBridge[m](...a),[method,args]);
        assert.equal(resp.ok,true,method+": "+resp.error);return resp.data;
    };
    const live=async()=>(await call("list_windows")).windows;
    const find=async title=>(await live()).find(w=>w.matcher.exe.toLowerCase()===fixture.toLowerCase() && w.title===title);
    const openFixture=title=>fixtures.push(spawn(fixture,[title],{stdio:"ignore"}));
    const rule=w=>({id:w.id,matcher:w.matcher,value:w.value,launchTarget:w.launchTarget});
    const order=w=>({id:w.id,matcher:w.matcher});
    const closeOne=async w=>{const res=await call("apply_preview_and_close",[],[],[w.id]);assert.equal(res.closeRequested,1);};
    const quit=async()=>{
        const host=hosts.at(-1);await call("window_action","close-exit");
        await until(()=>host.exitCode!==null); assert.equal(host.exitCode,0);
        await browser.close();browser=null;
    };
    try {
        const privateTest=path.join(root,"独立桌面验收.exe");
        execFileSync(compiler,["/nologo","/r:System.Web.Extensions.dll","/out:"+privateTest,path.join(__dirname,"isolated-close.cs")],{windowsHide:true});
        execFileSync(privateTest,[exe,fixture,path.join(root,"独立桌面配置")],{stdio:"inherit",windowsHide:true,timeout:100000});
        await launch();
        const screen=await until(async()=> (await call("status")).screens.find(s=>s.taskbarPreview?.buttons?.length));
        const names=screen.taskbarPreview.buttons.map(b=>b.name);
        if(names.every(n=>n) && new Set(names).size===names.length){
            const bar=await call("apply_taskbar_order",screen.id,names,names);
            assert.deepEqual(bar.buttons.map(b=>b.name),names);
        }
        openFixture(fixtureTitle);openFixture(secondTitle);
        let first=await until(()=>find(fixtureTitle)),second=await until(()=>find(secondTitle));
        assert.ok(first.canResize);
        fs.copyFileSync(fixture,slowFixture);
        const slowRule={id:"old-slow",matcher:{...first.matcher,exe:slowFixture},value:{x:210,y:140,width:520,height:350},
            launchTarget:{kind:"app",path:slowFixture}};
        const slowResult=await call("open_windows",[slowRule],true,[]);
        assert.equal(slowResult.success,1,JSON.stringify(slowResult));
        const slowWindows=(await live()).filter(w=>w.matcher.exe.toLowerCase()===slowFixture.toLowerCase());
        assert.equal(slowWindows.length,1);
        assert.deepEqual(slowWindows[0].value,slowRule.value);
        await closeOne(slowWindows[0]);
        console.log("慢启动验收通过：14 秒后建窗、8 秒后响应，同一次操作恢复指定位置和尺寸。");
        const geometry={x:210,y:140,width:520,height:350};
        const applied=await call("apply_window",first.id,geometry);assert.deepEqual(applied.value,geometry);
        const undone=await call("undo_window",first.id);assert.deepEqual(undone.value,first.value);
        const m=await call("apply_window",first.id,{...geometry,showState:"minimized"});assert.equal(m.minimized,true);
        const arranged=await call("arrange",[{...rule(first),value:geometry,showState:"normal"}]);
        assert.equal(arranged.success,1,JSON.stringify(arranged));assert.equal((await find(fixtureTitle)).minimized,false);
        await call("set_boundary",first.id,null);await call("set_taskbar_avoidance",first.id,null);
        assert.equal((await call("read_window",first.id)).avoidTaskbarScreenId,null);
        await call("reorder",[order(second),order(first)]);
        const stack=await live();assert.ok(stack.findIndex(w=>w.id===first.id)<stack.findIndex(w=>w.id===second.id));
        const r={...rule(first),value:geometry};
        const layout={id:"fixture",name:"迁移测试",windows:[r],windowOrder:[order(first)],showTaskbar:true,taskbarItems:[]};
        await call("save_state",{batchLayouts:[layout],activeLayoutId:"fixture",theme:"dark"});
        await closeOne(second);await until(async()=>!(await find(secondTitle)));
        await closeOne(first);await until(async()=>!(await find(fixtureTitle)));
        const reopened=await call("open_windows",[r],true,[order(first)]);assert.equal(reopened.success,1,JSON.stringify(reopened));
        first=await find(fixtureTitle);assert.deepEqual(first.value,geometry);
        await closeOne(first);await until(async()=>!(await find(fixtureTitle)));
        await call("set_auto",true,[r]);openFixture(fixtureTitle);
        await until(async()=>{const w=await find(fixtureTitle);return w && w.value.x===geometry.x && w.value.width===geometry.width;});
        await call("set_auto",false,[r]);await closeOne(await find(fixtureTitle));
        const fr={id:"old-folder",matcher:{exe:path.join(process.env.WINDIR,"explorer.exe"),class_name:"CabinetWClass",title:path.basename(folder),folder},
            value:{x:220,y:160,width:800,height:550},launchTarget:{kind:"folder",path:folder}};
        const getFolder=async()=>(await live()).find(w=>w.matcher.folder?.toLowerCase()===folder.toLowerCase());
        for(let i=0;i<2;i++) {
            const opened=await call("open_windows",[fr],true,[]);assert.equal(opened.success,1,JSON.stringify(opened));
            const w=await until(getFolder);assert.deepEqual(w.value,fr.value);
            if(i===0){const f={id:"folder",name:"文件夹验收",windows:[rule(w)],windowOrder:[order(w)]};
                await call("save_state",{batchLayouts:[layout,f]});}
            await closeOne(w);await until(async()=>!(await getFolder()));
        }
        await quit();await launch();
        const state=(await call("bootstrap")).state;assert.equal(state.theme,"dark");assert.equal(state.activeLayoutId,"fixture");
        assert.equal(state.batchLayouts[1].windows[0].launchTarget.path,folder);
        await checkStartupTheme("dark");
        await quit();
        const configPath=path.join(data,"settings.json");
        // 旧配置的开机快照与蓝点指向不同窗口；全退出后通过正常启动入口核对。
        const legacy=JSON.parse(fs.readFileSync(configPath,"utf8"));
        legacy.version=4;
        delete legacy.state.startupLayoutEnabled;
        legacy.state.startupLayout={name:"旧目标",windows:[fr],windowOrder:[]};
        fs.writeFileSync(configPath,JSON.stringify(legacy));
        await launch();
        await until(async()=>{const w=await find(fixtureTitle);return w && w.value.x===geometry.x;});
        assert.equal(await getFolder(),undefined);
        assert.equal(await page.locator("#startup-layout").isChecked(),true);
        await page.locator("#all-batch-tab").click();
        await page.getByRole("button",{name:"选择布局：文件夹验收"}).click();
        assert.match(await page.locator("#startup-layout").getAttribute("title"),/迁移测试/);
        await page.locator("#open-apps").click();
        await page.waitForFunction(()=>!batchSaving&&state.activeLayoutId==="folder");
        await closeOne(await until(getFolder));
        await closeOne(await find(fixtureTitle));
        await until(async()=>!(await getFolder())&&!(await find(fixtureTitle)));
        await quit();await launch();
        const restoredFolder=await until(getFolder);
        assert.deepEqual(restoredFolder.value,fr.value);
        assert.equal(await find(fixtureTitle),undefined);
        assert.equal(await page.locator("#startup-layout").isChecked(),true);
        await closeOne(restoredFolder);
        await quit();
        const existing=process.argv[3];
        if(existing){
            const copy=JSON.parse(fs.readFileSync(existing,"utf8").replace(/^\uFEFF/,""));
            copy.state.autoEnabled=false;
            if(copy.version<5)copy.state.startupLayout=null;
            else copy.state.startupLayoutEnabled=false;
            fs.writeFileSync(configPath,JSON.stringify(copy));
            await launch();
            const status=await call("bootstrap");assert.equal(status.storageError,"");
            assert.deepEqual(status.state.batchLayouts.map(l=>l.name),copy.state.batchLayouts.map(l=>l.name));
            const updated=await call("save_state",{theme:"light"});
            assert.deepEqual(updated.batchLayouts,status.state.batchLayouts);
            await quit();await launch();
            await checkStartupTheme("light");
            await quit();
        }
        const invalid='{"version":99,"state":{}}';
        fs.writeFileSync(configPath,invalid);
        await launch();assert.ok((await call("bootstrap")).storageError);
        const rejected=await page.evaluate(()=>window.appBridge.save_state({theme:"light"}));
        assert.equal(rejected.ok,false);assert.equal(fs.readFileSync(configPath,"utf8"),invalid);
        await quit();
        console.log("已通过真实 C# WebView2 桥接、移动、撤销、最小化还原、窗口顺序、排除关闭、程序重开、自动布局、中文文件夹关闭重开及跨进程配置验证。");
    } finally {
        if(page && browser)try{
            const own=(await live()).filter(w=>[fixture.toLowerCase(),slowFixture.toLowerCase()].includes(w.matcher.exe.toLowerCase()) || w.matcher.folder?.toLowerCase()===folder.toLowerCase());
            for(const w of own)await closeOne(w);
            await quit();
        }catch{}
        for(const p of [...fixtures,...hosts]) if(p.exitCode===null && !p.killed)p.kill();
        if(browser)await browser.close().catch(()=>{});
        if(path.dirname(root)===path.resolve(os.tmpdir()) && path.basename(root).startsWith("窗阵迁移验收-")){
            await fs.promises.rm(root,{recursive:true,force:true,maxRetries:10,retryDelay:300});
        }
    }
}
main().catch(err=>{console.error(err);process.exitCode=1;});
