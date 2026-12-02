"use strict";
// 仅开发入口：工具栏、屏幕场景及已知只读提醒过滤。
(() => {
  // 开发桥仍拒绝系统写入；只静默这条已知提示，其他连接与数据错误正常显示。
  const readonlyNotice = "浏览器开发模式不执行系统操作或保存，请使用桌面版。";
  const notices = [...document.querySelectorAll('[role="status"],[role="alert"]')];
  const filterNotice = node => node.classList.toggle("dev-suppressed-notice", node.textContent.trim() === readonlyNotice);
  const noticeObserver = new MutationObserver(records => {
    const changed = new Set(records.map(record => (record.target.nodeType === Node.ELEMENT_NODE ? record.target : record.target.parentElement)?.closest('[role="status"],[role="alert"]')).filter(Boolean));
    changed.forEach(filterNotice);
  });
  notices.forEach(filterNotice);
  noticeObserver.observe(document.body, {childList:true, characterData:true, subtree:true});
  const noticeStyle = document.createElement("style"); noticeStyle.textContent = ".dev-suppressed-notice{display:none!important}"; document.head.append(noticeStyle);
  document.body.classList.add("browser-dev");
  const devBar = document.querySelector("body > aside");
  const devNoticeText = document.createElement("span"); devNoticeText.textContent = devBar.textContent;
  const simulationLabel = document.createElement("label"); simulationLabel.htmlFor = "dev-screen-simulation"; simulationLabel.textContent = "屏幕场景";
  const simulation = document.createElement("select"); simulation.id = "dev-screen-simulation";
  for (const [value, name] of [["real", "真实屏幕"], ["2", "双屏"], ["3", "三屏（含竖屏）"]]) simulation.append(new Option(name, value));
  simulationLabel.append(simulation); devBar.replaceChildren(devNoticeText, simulationLabel); devBar.classList.add("dev-toolbar"); devBar.setAttribute("aria-live", "off");
  const settingsStyle = document.createElement("style"); document.head.append(settingsStyle);
  settingsStyle.textContent = '.dev-toolbar{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:4px 16px;padding:4px 12px;background:var(--bg);color:var(--muted);font-size:11px}.dev-toolbar label{display:flex;align-items:center;gap:8px;white-space:nowrap}.dev-toolbar select{padding:3px 8px;font-size:11px;background:var(--surface);color:var(--ink);border-color:var(--line)}';
  let simulationMode = "real", realView = null;
  const previewLimits = new Map();
  const originalMerge = mergeInventory;
  mergeInventory = function (data) {
    if (simulationMode !== "real") return;
    const inventory = data.windows || [];
    const ids = new Set(inventory.map(item => item.id));
    for (const id of previewLimits.keys()) if (!ids.has(id)) previewLimits.delete(id);
    originalMerge({...data, windows:inventory.map(item => ({...item, ...previewLimits.get(item.id)}))});
  };
  const originalApi = api;
  let previewAutoEnabled = null;
  api = async function (method, ...args) {
    if (method === "set_auto") {
      previewAutoEnabled = args[0];
      return {...state, autoEnabled:previewAutoEnabled};
    }
    if (method === "set_boundary" || method === "set_taskbar_avoidance") {
      const [id, screenId] = args, item = windows.find(window => window.id === id);
      if (!item || (screenId !== null && !screens.some(screen => screen.id === screenId))) {
        throw Error("窗口或显示器已不可用，请刷新后重试。");
      }
      const limits = {boundaryScreenId:item.boundaryScreenId ?? null, avoidTaskbarScreenId:item.avoidTaskbarScreenId ?? null};
      if (method === "set_boundary") {
        limits.boundaryScreenId = screenId;
        if (screenId && limits.avoidTaskbarScreenId) limits.avoidTaskbarScreenId = screenId;
      } else {
        limits.avoidTaskbarScreenId = screenId ? limits.boundaryScreenId || screenId : null;
      }
      if (simulationMode === "real") previewLimits.set(id, limits);
      return {...item, ...limits};
    }
    if (simulationMode !== "real" && method === "list_windows") return {screens:copy(screens), windows:windows.map(({draft, ...item}) => copy(item))};
    if (simulationMode !== "real" && method === "read_window") {
      const item = windows.find(item => item.id === args[0]);
      if (!item) throw Error("窗口已不存在，请重新选择。");
      const {draft, ...value} = item; return copy(value);
    }
    const data = await originalApi(method, ...args);
    if (method === "status" && previewAutoEnabled !== null) {
      return {...data, state:{...data.state, autoEnabled:previewAutoEnabled}};
    }
    return method === "read_window" ? {...data, ...previewLimits.get(data.id)} : data;
  };
  simulation.addEventListener("change", () => {
    if (!ready || busy) return;
    const next = simulation.value;
    if (simulationMode === "real") realView = {screens:copy(screens),windows:copy(windows),preview:previewScreen?.id,selected:selectedId,order:copy(windowOrder),excluded:[...excludedLayoutWindows],unit:displayUnit};
    simulationMode = next;
    if (next === "real") {
      screens = realView.screens; windows = realView.windows; selectedId = realView.selected; windowOrder = realView.order; displayUnit = realView.unit;
      primaryScreen = screens.find(screen => screen.primary) || screens[0]; previewScreen = screens.find(screen => screen.id === realView.preview) || primaryScreen;
      excludedLayoutWindows.clear(); realView.excluded.forEach(id => excludedLayoutWindows.add(id)); realView = null;
    } else {
      screens = [
        {id:"dev-primary",name:"主屏",x:0,y:0,width:1920,height:1080,primary:true},
        {id:"dev-secondary",name:"副屏",x:1920,y:0,width:2560,height:1440,primary:false},
        ...(next === "3" ? [{id:"dev-portrait",name:"竖屏",x:-1080,y:0,width:1080,height:1920,primary:false}] : [])
      ].map(screen => ({...screen,work:{x:screen.x,y:screen.y,width:screen.width,height:screen.height-48}}));
      primaryScreen = previewScreen = screens[0]; excludedLayoutWindows.clear();
      windows = screens.flatMap((screen,index) => ["浏览器", "编辑器"].map((name,number) => {
        const title = screen.name + " · " + name, value = {x:screen.x+60+number*120,y:80+number*140,width:Math.round(screen.width*.65),height:Math.round(screen.height*.55)};
        return {id:`dev-sim-${next}-${index}-${number}`,title,app:name,process:"simulation",icon:number?"note":"globe",matcher:{exe:"simulation",class_name:"DevSimulation",title},value,draft:draftOf(value),canUndo:false};
      }));
      const value = {x:1720,y:220,width:620,height:500}, title = "跨屏窗口";
      windows.push({id:"dev-sim-cross",title,app:"文件管理器",process:"simulation",icon:"folder",matcher:{exe:"simulation",class_name:"DevSimulation",title},value,draft:draftOf(value),canUndo:false});
      windowOrder = windows.map(item => item.id).reverse(); selectedId = windows[0].id;
    }
    renderScreenSwitch(); renderAll(); window.dispatchEvent(new Event("window-geometry-change"));
  });
  const originalSync = syncBatchActions;
  syncBatchActions = function () { originalSync(); simulation.disabled = !ready || busy || batchSaving; };
})();
