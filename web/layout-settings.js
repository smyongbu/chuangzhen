"use strict";
// 桌面与浏览器共用的单页窗口布局界面。
(() => {
  document.getElementById("all-list-tab").textContent = "当前窗口";
  document.getElementById("all-batch-tab").textContent = "已存布局";
  const titlebar = document.getElementById("window-titlebar");
  const startupGroup = document.createElement("div"); startupGroup.className = "dev-startup-options";
  startupGroup.setAttribute("role", "group"); startupGroup.setAttribute("aria-label", "启动与自动布局");
  for (const id of ["startup-enabled", "startup-layout", "auto-layout"]) {
    const label = document.getElementById(id).closest("label"); label.classList.add("window-startup"); startupGroup.append(label);
  }
  const closeOthers = document.createElement("label");
  closeOthers.className = "window-startup";
  closeOthers.innerHTML = '<input id="close-other-windows" type="checkbox">关闭其他窗口';
  closeOthers.title = "手动应用已存布局时，关闭布局外的窗口";
  startupGroup.append(closeOthers);
  closeOthers.querySelector("input").addEventListener("change",()=>{
   const checked=$("close-other-windows").checked;
   return batchAction(async()=>{
    try{await saveLayoutState({closeOtherWindows:checked});}
    finally{$("close-other-windows").checked=Boolean(state.closeOtherWindows);}
   },activeFeedback());
  });
  titlebar.insertBefore(startupGroup, document.getElementById("theme-toggle"));
  const controls = document.querySelector(".batch-controls"); controls.classList.add("dev-layout-controls");
  // 旧宿主脚本仍引用这些控件，留作隐藏兼容节点，不再作为页面或导航入口。
  document.getElementById("batch-page").hidden = true;
  document.getElementById("batch-page").inert = true;
  const notices = document.createElement("div");
  notices.className = "layout-notices";
  for (const id of ["startup-error", "theme-feedback", "storage-error", "all-unit-feedback",
    "connection-status", "auto-feedback"]) {
    notices.append(document.getElementById(id));
  }
  document.querySelector(".all-bottom").append(notices);
  const originalAutoStatus = showAutoStatus;
  showAutoStatus = function (status) {
    originalAutoStatus(status);
    const notice = document.getElementById("auto-feedback");
    if (!notice.classList.contains("error")) notice.hidden = true;
  };
  const canvasTools = document.createElement("div"); canvasTools.className = "dev-canvas-tools";
  document.getElementById("all-desktop").dataset.fixedGroupOrder = "true";
  document.querySelector(".all-canvas-heading").append(canvasTools);
  canvasTools.append(document.getElementById("all-screens"), document.getElementById("all-unit-toggle"));
  const canvasTitle = document.createElement("div"); canvasTitle.className = "dev-canvas-title";
  const heading = document.querySelector(".all-canvas-heading strong"); heading.before(canvasTitle); canvasTitle.append(heading);
  const helpButton = document.createElement("button"); helpButton.id = "dev-canvas-help-button"; helpButton.type = "button";
  helpButton.setAttribute("aria-label", "位置预览操作说明"); helpButton.setAttribute("aria-describedby", "dev-canvas-help");
  helpButton.innerHTML = '<span aria-hidden="true">?</span>'; canvasTitle.append(helpButton);
  const hintRow = document.querySelector(".all-hint-row"), help = hintRow.querySelector(".all-hint");
  help.id = "dev-canvas-help"; help.className = "preset-tooltip dev-canvas-help"; help.setAttribute("role", "tooltip");
  help.textContent = help.textContent.split(" · ").join("\n"); help.hidden = true;
  document.body.append(help); hintRow.remove();
  let helpTimer = null;
  function hideHelp() { clearTimeout(helpTimer); help.hidden = true; }
  function showHelp() {
    clearTimeout(helpTimer); help.hidden = false;
    const anchor = helpButton.getBoundingClientRect(), box = help.getBoundingClientRect();
    help.style.left = Math.max(12, Math.min(anchor.left, innerWidth - box.width - 12)) + "px";
    help.style.top = Math.max(12, anchor.bottom + box.height + 8 <= innerHeight - 12 ? anchor.bottom + 8 : anchor.top - box.height - 8) + "px";
  }
  function leaveHelp() {
    clearTimeout(helpTimer);
    helpTimer = setTimeout(() => { if (document.activeElement !== helpButton && !helpButton.matches(":hover") && !help.matches(":hover")) hideHelp(); }, 120);
  }
  helpButton.addEventListener("mouseenter", showHelp); helpButton.addEventListener("focus", showHelp);
  helpButton.addEventListener("click", showHelp); helpButton.addEventListener("mouseleave", leaveHelp); helpButton.addEventListener("blur", leaveHelp);
  help.addEventListener("mouseenter", () => clearTimeout(helpTimer)); help.addEventListener("mouseleave", leaveHelp);
  document.addEventListener("keydown", event => { if (event.key === "Escape" && !help.hidden) { event.preventDefault(); hideHelp(); } });
  document.addEventListener("pointerdown", event => { if (!helpButton.contains(event.target) && !help.contains(event.target)) hideHelp(); });
  document.addEventListener("scroll", event => { if (event.target !== help) hideHelp(); }, true);
  window.addEventListener("resize", hideHelp);
  const settingsStyle = document.createElement("style");
  settingsStyle.textContent = `
#window-titlebar{display:grid;grid-template-columns:max-content minmax(8px,1fr) minmax(0,max-content) max-content max-content;align-items:center}
#window-titlebar .window-caption{grid-column:1;grid-row:1;flex-shrink:0}
#window-titlebar .window-caption span{display:block;overflow:visible;text-overflow:clip}
#window-titlebar .window-controls{grid-column:5;grid-row:1;margin-left:0}
.dev-startup-options{grid-column:3;grid-row:1;display:flex;flex-wrap:nowrap;align-items:center;gap:14px;min-width:0;margin:0;padding:4px 8px;overflow-x:auto;scrollbar-width:thin}
.dev-startup-options .window-startup{margin:0;padding:0;min-height:32px;font-size:12px}
#window-titlebar .theme-toggle{grid-column:4;grid-row:1;margin-left:0}#window-titlebar>.page-nav{order:0;width:auto}
.window-body{display:flex;flex-direction:column}
#all-page{display:flex;flex-direction:column;flex:1 0 auto;padding:0}
#all-page{--dev-canvas-edge:#697c94;--dev-action-bg:#f4f6f9;--dev-action-border:#dce2eb;--dev-primary:#315fc3;--dev-primary-hover:#2853b3;--dev-disabled-bg:#f0f2f5;--dev-disabled-ink:#8993a1}
:root[data-theme=dark] #all-page{--dev-canvas-edge:#7d8ea8;--dev-action-bg:#272b33;--dev-action-border:#424957;--dev-primary:#476fd0;--dev-primary-hover:#557cda;--dev-disabled-bg:#242830;--dev-disabled-ink:#818c9e}
#all-page #all-desktop::after{content:"";position:absolute;left:0;right:0;bottom:0;height:2px;background:var(--dev-canvas-edge);z-index:1000;pointer-events:none}
#all-page .all-layout{flex:1;gap:0;grid-template-columns:minmax(0,1fr) 278px}
#all-page .all-canvas-card{border:0;border-radius:0;box-shadow:none;background:transparent}
#all-page .all-canvas-heading{padding:12px 20px;background:var(--surface)}
.dev-canvas-tools{display:flex;align-items:center;justify-content:flex-end;flex-wrap:wrap;gap:8px;min-width:0;margin-left:auto}
.dev-canvas-tools #all-screens,.dev-canvas-tools #all-unit-toggle{margin-left:0}
.dev-canvas-title{display:flex;align-items:center;gap:4px;flex:none}
#dev-canvas-help-button{display:grid;place-items:center;width:26px;height:26px;padding:4px;border:0;border-radius:50%;background:transparent;color:var(--muted)}
#dev-canvas-help-button span{display:block;width:16px;height:16px;border:1px solid currentColor;border-radius:50%;font-size:12px;line-height:14px;text-align:center}
#dev-canvas-help-button:hover{color:var(--ink);background:var(--accent-soft)}
#dev-canvas-help{width:260px;max-width:calc(100vw - 24px);margin:0;white-space:pre-line;background:var(--surface);border-color:var(--line);color:var(--ink);line-height:1.9}
#all-page .all-sidebar{padding:24px 20px;border-left:1px solid var(--line)}
#all-page .all-bottom{margin:8px 20px;min-block-size:88px;padding-top:0;border-top:0}
#all-page .all-action-row{flex-wrap:wrap;overflow:visible;gap:12px}
#all-page .all-restrictions{flex-wrap:wrap;gap:12px 18px;min-width:0;max-width:100%}
#all-page .all-actions button{min-height:40px;min-width:64px;padding:8px 16px;border:1px solid var(--dev-action-border);border-radius:8px;font-size:13px;font-weight:500;background:var(--dev-action-bg);color:var(--ink)}
#all-page .all-actions #all-save{background:var(--dev-primary);border-color:var(--dev-primary);color:#fff}
#all-page .all-actions button:hover:not(:disabled){background:var(--accent-soft);border-color:var(--muted)}
#all-page .all-actions #all-save:hover:not(:disabled){background:var(--dev-primary-hover);border-color:var(--dev-primary-hover)}
#all-page .all-actions button:disabled{opacity:1;background:var(--dev-disabled-bg);border-color:var(--line);color:var(--dev-disabled-ink);box-shadow:none;cursor:default}
@media(max-width:760px){#all-page .all-layout{grid-template-columns:minmax(0,1fr)}#all-page .all-sidebar{border-left:0;border-top:1px solid var(--line);padding:20px}}
@media(min-width:761px){
  .window-body:has(#all-page:not([hidden])){overflow:hidden;scrollbar-gutter:auto}
  #all-page{flex:1 1 0;min-height:0}
  #all-page .all-layout{min-height:0;grid-template-rows:minmax(0,1fr)}
  #all-page :is(.all-main,.saved-layout-preview){min-height:0;overflow:auto;overscroll-behavior:contain}
  #all-page .saved-layout-preview{display:flex;flex-direction:column}
  .saved-layout-preview > :not(.saved-canvas-space){flex-shrink:0}
  .saved-canvas-space{flex:1 0 120px;min-height:120px;container-type:size}
  .saved-canvas-space > .all-desktop-frame{width:min(100%,calc((100cqh - var(--taskbar-target-height)) * var(--saved-screen-ratio,1.7778)));margin-inline:auto}
  #all-page .all-sidebar{display:flex;flex-direction:column;min-height:0;padding-bottom:0}
  #all-page .all-sidebar-tabs{flex:none}
  #all-page .all-sidebar [role=tabpanel]{min-height:0;overflow:auto;overscroll-behavior:contain;padding-bottom:20px;scrollbar-width:thin}
}
.saved-layout-preview .dev-layout-controls{display:flex;flex-wrap:wrap;gap:8px;margin:0;padding:14px 20px;border:0}
.saved-layout-preview .adjust-layout-actions{display:flex;gap:8px;margin-inline-start:auto}
.saved-layout-preview .adjust-layout-actions button{min-inline-size:68px}
.saved-layout-preview .all-restrictions[inert]{visibility:hidden;order:1}
.saved-layout-preview .adjust-layout-actions button[inert]{visibility:hidden}
.layout-notices{overflow-wrap:anywhere}
.saved-layout-preview > .layout-notices{margin:0 20px 8px;min-block-size:40px}
.layout-notices :is(#batch-feedback,#auto-feedback,#all-saved-error){margin-inline:0}
.dev-layout-controls button{display:flex;align-items:center;justify-content:center;gap:6px;min-width:0;min-height:40px;padding:8px;border:1px solid var(--dev-action-border);border-radius:8px;font-size:12px;font-weight:500;line-height:1.4;white-space:nowrap;background:var(--dev-action-bg);color:var(--ink)}
.dev-layout-controls button svg{width:14px;height:14px;stroke-width:1.7}
.dev-layout-controls button:hover:not(:disabled){border-color:var(--muted);background:var(--accent-soft)}
.dev-layout-controls #open-apps{background:var(--dev-primary);color:#fff;border-color:var(--dev-primary)}
.dev-layout-controls #open-apps:hover:not(:disabled){background:var(--dev-primary-hover);border-color:var(--dev-primary-hover)}
.dev-layout-controls #run-layout{background:var(--accent-soft);color:var(--accent);border-color:var(--dev-action-border)}
.dev-layout-controls #run-layout:hover:not(:disabled){border-color:var(--accent)}
.dev-layout-controls #dev-delete-layout:hover:not(:disabled){color:var(--danger);border-color:var(--danger);background:var(--surface)}
.dev-layout-controls button:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
.dev-layout-controls button:disabled,.dev-layout-controls #run-layout:disabled,.dev-layout-controls #open-apps:disabled{opacity:1;cursor:default;background:var(--dev-disabled-bg);border-color:var(--line);color:var(--dev-disabled-ink);box-shadow:none}
.dev-layout-controls button:disabled svg{opacity:.65}
@media(forced-colors:active){#all-page #all-desktop::after{background:CanvasText}.dev-layout-controls button:disabled{color:GrayText;border-color:GrayText}}
#all-saved-layouts .saved-layout-row{padding:0;overflow:hidden}
#all-saved-layouts .saved-layout-name{position:relative;width:100%;min-height:54px;padding:14px 12px;padding-inline-end:32px;white-space:normal;overflow-wrap:anywhere;text-align:left}
.saved-layout-name[aria-current=true]::after{
  content:"";position:absolute;inset-inline-end:12px;top:50%;transform:translateY(-50%);
  width:0;height:0;border:4px solid var(--accent);border-radius:50%;pointer-events:none;
}
#all-saved-layouts .saved-layout-row:has([aria-pressed=true]){border-color:var(--accent);background:var(--accent-soft)}
.saved-layout-name[aria-pressed=true]{color:var(--accent);font-weight:500}
#saved-adjust-status{margin:0 0 10px;padding:8px 12px;border-inline-start:3px solid var(--accent);border-radius:6px;background:var(--accent-soft);color:var(--accent);font-size:14px;font-weight:700}
:is(#dev-delete-dialog,#close-other-windows-dialog,#close-window-dialog){width:min(420px,calc(100vw - 32px));padding:24px;border:1px solid var(--line);border-radius:12px;overflow-wrap:anywhere}
#close-window-dialog label{display:flex;gap:8px;align-items:center;min-height:32px}
#close-window-dialog .rename-actions{margin-top:16px}
#all-saved-layouts .saved-layout-row.is-renaming{display:block;overflow:visible;border-color:var(--accent);background:var(--accent-soft)}
#dev-rename-form{position:relative;display:flex;align-items:center;min-width:0}
#dev-rename-name{box-sizing:border-box;width:calc(100% - 12px);height:32px;min-width:0;margin:0 6px;padding:4px 5px;border:1px solid var(--line);border-radius:4px;background:var(--surface);color:var(--ink);font:inherit;font-size:13px}
#dev-rename-name:focus-visible{outline:none;border-color:var(--muted)}
#dev-rename-error{margin:4px 0;font-size:12px;color:var(--danger)}#dev-rename-error:empty{display:none}
@media(forced-colors:active){#dev-rename-name:focus-visible{border-color:Highlight}}
.rename-note{font-size:12px;color:var(--muted)}.rename-actions{display:flex;justify-content:flex-end;gap:8px}
.rename-actions button{min-height:38px;padding:6px 16px;border-radius:7px;background:var(--accent-soft);color:var(--ink)}
@media(max-width:900px){.dev-startup-options{gap:8px;padding-inline:4px}.dev-startup-options .window-startup{font-size:11px;gap:5px}#window-titlebar .window-caption{padding-inline:8px}#window-titlebar .theme-toggle{font-size:12px;gap:5px;margin-right:4px;padding-inline:4px}#window-titlebar .window-controls button{width:36px}}
#window-titlebar .theme-toggle>span:not(.theme-track){display:inline}#window-titlebar .theme-toggle svg{display:block}
`;
  document.head.append(settingsStyle);
  const renameButton = document.createElement("button");
  const adjustButton = document.createElement("button");
  adjustButton.type = "button"; adjustButton.id = "adjust-saved-layout"; adjustButton.textContent = "调整";
  renameButton.type = "button"; renameButton.id = "dev-rename-layout"; renameButton.textContent = "重命名";
  const deleteButton = document.createElement("button");
  deleteButton.type = "button"; deleteButton.id = "dev-delete-layout"; deleteButton.textContent = "删除";
  deleteButton.setAttribute("aria-haspopup", "dialog");
  const runButton = document.getElementById("run-layout"), openButton = document.getElementById("open-apps");
  runButton.textContent = "排列已打开窗口";
  openButton.textContent = "启动应用并布局";
  const compatibility = document.createElement("div"); compatibility.hidden = true;
  compatibility.append(document.querySelector('label[for="layout-select"]'), document.getElementById("layout-select"));
  document.getElementById("batch-page").append(compatibility);
  controls.replaceChildren(openButton, runButton, renameButton, deleteButton, adjustButton);
  for (const [button, shape] of [
    [runButton, '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>'],
    [openButton, '<path d="M14 3h7v7M21 3 10 14M10 5H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-5"/>'],
    [renameButton, '<path d="m15 5 4 4M4 20l4-1L20 7a2.8 2.8 0 0 0-4-4L4 15l-1 6Z"/>'],
    [deleteButton, '<path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7"/>']
  ]) {
    const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg"), label = document.createElement("span");
    icon.setAttribute("viewBox", "0 0 24 24"); icon.setAttribute("aria-hidden", "true"); icon.innerHTML = shape;
    label.textContent = button.textContent; button.replaceChildren(icon, label);
  }
  const readOnly = window.appBridge?.capabilities?.startupLayout === false;
  async function saveLayoutList(layouts) {
    const patch = {batchLayouts:layouts};
    if (state.activeLayoutId) {
      const active = layouts.find(layout => layout.id === state.activeLayoutId);
      if (!active) patch.activeLayoutId = null;
      patch.activeRules = active?.windows || [];
      patch.activeOrder = active?.windowOrder || [];
    }
    await saveLayoutState(patch);
  }
  let renameEdit = null, renameSaving = false;
  const hasSelection = () => selectedBatch !== "" && Boolean(state.batchLayouts[Number(selectedBatch)]);
  let adjustDraft = null;
  const minimizedAdjustments = new Set();
  const maximizedAdjustments = new Map();
  getArrangementPreview = () => {
    if (!adjustDraft) return null;
    if (!savedGeometryEditor.finishEditing(false,true)) return false;
    return {
      rules:adjustDraft.windows.map(rule => {
        const restore = maximizedAdjustments.get(rule.id);
        const minimized = minimizedAdjustments.has(rule.id);
        const showState = minimized ? (restore ? "minimizedMaximized" : "minimized") : (restore ? "maximized" : "normal");
        return {...rule, value:restore || rule.value, showState};
      }),
      order:adjustDraft.windowOrder || []
    };
  };
  const adjustOptions = document.querySelector(".all-restrictions").cloneNode(true);
  const restoredWindows = document.createElement("div");
  restoredWindows.className = "adjust-restores";
  restoredWindows.setAttribute("role", "group");
  restoredWindows.setAttribute("aria-label", "已最小化的示意窗口");
  const savedList = document.getElementById("all-saved-layouts");
  const adjustStatus = document.createElement("p");
  adjustStatus.id = "saved-adjust-status";
  adjustStatus.setAttribute("role", "status");
  adjustStatus.hidden = true;
  savedList.before(adjustStatus);
  savedList.after(restoredWindows);
  for (const input of adjustOptions.querySelectorAll("input")) input.id = input.id.replace("all-", "adjust-");
  const cancelAdjust = document.createElement("button");
  cancelAdjust.type = "button"; cancelAdjust.textContent = "取消调整"; cancelAdjust.inert = true;
  const adjustActions = document.createElement("div");
  adjustActions.className = "adjust-layout-actions";
  adjustButton.replaceWith(adjustActions);
  adjustActions.append(cancelAdjust, adjustButton);
  const savedGeometryEditor = createWindowGeometryEditor({
    prefix:"saved-label", errorId:"all-saved-error", keepInvalid:true,
    canEdit:()=>Boolean(adjustDraft)&&!batchSaving,
    readDraft:item=>draftOf(item.rect),
    onSelect:item=>item.select(),
    onCommit(item,draft,parsed){
      const next = parsed.data;
      const resized = next.width !== item.rect.width || next.height !== item.rect.height;
      if (keys.some(key => next[key] !== item.rect[key])) item.update(item.bound(next, resized ? "se" : "move"));
    },
    onRender(){
      const errors = savedGeometryEditor.editing ? savedGeometryEditor.editorValidation().errors : {};
      $("all-saved-error").textContent = Object.entries(errors).map(([key,error])=>fieldNames[key]+"："+error).join("；");
    },
    onFinish(cancel,item){item.refresh();}
  });
  function finishAdjust() {
    savedGeometryEditor.finishEditing(true);
    adjustDraft = null;
    minimizedAdjustments.clear();
    maximizedAdjustments.clear();
    adjustButton.textContent = "调整";
    cancelAdjust.inert = true;
  }
  cancelAdjust.addEventListener("click", () => {
    finishAdjust();
    renderBatch();
    adjustButton.focus();
  });
  adjustButton.addEventListener("click", async () => {
    if (!adjustDraft) {
      adjustDraft = copy(state.batchLayouts[Number(selectedBatch)]);
      for (const input of adjustOptions.querySelectorAll("input")) {
        input.checked = input.id === "adjust-show-taskbar" ? Boolean(adjustDraft.showTaskbar) :
          $(input.id.replace("adjust-", "all-")).checked;
      }
      adjustButton.textContent = "保存调整";
      cancelAdjust.inert = false;
      sayBatch("");
      renderBatch();
      return;
    }
    if (!savedGeometryEditor.finishEditing(false,true)) return;
    const index = Number(selectedBatch);
    const layouts = copy(state.batchLayouts);
    layouts[index] = copy(adjustDraft);
    batchSaving = true; syncBatchActions();
    try {
      await saveLayoutList(layouts);
      finishAdjust();
      loadLayout(index);
    } catch (error) {
      sayBatch(error.message,true);
    } finally {
      batchSaving = false; syncBatchActions();
    }
  });
  const currentPreview = document.querySelector(".all-main");
  const currentCard = currentPreview.querySelector(".all-canvas-card");
  const sharedHeading = currentCard.querySelector(".all-canvas-heading");
  const savedPreview = document.createElement("section");
  savedPreview.className = "saved-layout-preview";
  const canvas = document.createElement("div");
  canvas.className = "saved-layout-canvas";
  controls.prepend(adjustOptions);
  const frame = document.createElement("div");
  frame.className = "all-desktop-frame";
  const taskbar = document.createElement("div");
  taskbar.className = "saved-layout-taskbar";
  taskbar.hidden = true;
  frame.append(canvas, taskbar);
  const canvasSpace = document.createElement("div");
  canvasSpace.className = "saved-canvas-space";
  canvasSpace.append(frame);
  const savedNotices = document.createElement("div");
  savedNotices.className = "layout-notices";
  const renameError = document.createElement("p");
  renameError.id = "dev-rename-error";
  renameError.setAttribute("role","alert");
  savedNotices.append($("all-saved-error"), renameError, $("batch-feedback"));
  savedPreview.append(canvasSpace, controls, savedNotices);
  adjustOptions.addEventListener("change", () => {
    adjustDraft.showTaskbar = $("adjust-show-taskbar").checked;
    renderSavedTaskbar(adjustDraft.showTaskbar);
  });
  currentPreview.after(savedPreview);
  const singleWindowMenu = document.createElement("div");
  singleWindowMenu.className = "saved-window-menu";
  singleWindowMenu.setAttribute("popover", "auto");
  const singleWindowMenuAction = document.createElement("button");
  singleWindowMenuAction.type = "button";
  singleWindowMenu.append(singleWindowMenuAction);
  document.body.append(singleWindowMenu);
  let singleWindowMenuTarget;
  singleWindowMenuAction.addEventListener("click", () => {
    singleWindowMenu.hidePopover();
    singleWindowMenuTarget?.click();
  });
  function openSingleWindowMenu(event, button) {
    event.preventDefault();
    if (button.disabled) return;
    singleWindowMenuTarget = button;
    singleWindowMenuAction.textContent = button.textContent;
    singleWindowMenuAction.setAttribute("aria-label", button.getAttribute("aria-label"));
    singleWindowMenu.showPopover();
    const {width, height} = singleWindowMenu.getBoundingClientRect();
    singleWindowMenu.style.left = Math.max(8, Math.min(event.clientX, innerWidth - width - 8)) + "px";
    singleWindowMenu.style.top = Math.max(8, Math.min(event.clientY, innerHeight - height - 8)) + "px";
    singleWindowMenuAction.focus({preventScroll:true});
  }
  let savedTaskbarSelect;
  const selectFromSavedTaskbar = id => savedTaskbarSelect?.(id);
  function savedWindowCandidates(rule) {
    const exact = windows.find(item => item.id === rule.id);
    const tabs = rule.launchTarget?.tabs;
    if (exact && (tabs || !rule.matcher.folder || sameMatcher(rule.matcher, exact.matcher))) return [exact];
    const matches = windows.filter(item => sameMatcher(rule.matcher, item.matcher));
    if (matches.length || !tabs) return matches;
    const normalize = path => path.replaceAll("/", "\\").toLowerCase();
    const folder = normalize(rule.launchTarget.path);
    return windows.filter(item => item.matcher.class_name === rule.matcher.class_name
      && normalize(item.matcher.exe) === normalize(rule.matcher.exe)
      && item.launchTarget?.tabs?.some(path => normalize(path) === folder));
  }
  function renderSavedTaskbar(show) {
    const layout = adjustDraft || (hasSelection() ? state.batchLayouts[Number(selectedBatch)] : null);
    const screen = previewScreen;
    if (!screen || !show) {
      renderTaskbar(taskbar, screen, undefined, false);
      syncTaskbarExtension(frame, screen, false);
      return;
    }
    const rules = new Map(layout.windows.map(rule => [rule.id, rule]));
    const entries = layout.taskbarItems?.filter(item => item.screenId === screen.id) ??
      layout.windows.filter(({value}) =>
        value.x < screen.x + screen.width && value.x + value.width > screen.x &&
        value.y < screen.y + screen.height && value.y + value.height > screen.y)
        .map(rule => ({id:rule.id, title:rule.matcher.title || "窗口"}));
    const items = new Map(entries.map(entry => {
      const rule = rules.get(entry.id);
      const matches = savedWindowCandidates(rule);
      const live = matches.length === 1 ? matches[0] : null;
      const fallback = rule.matcher.folder ? "folder" : "window";
      return [entry.id, {...live, id:entry.id, title:entry.title, icon:live?.iconUrl ? live.icon : fallback}];
    }));
    const height = Math.min(48, screen.height * .04);
    const bar = screen.taskbarPreview || {x:screen.x, y:screen.y + screen.height - height, width:screen.width, height};
    const vertical = bar.height > bar.width;
    const length = vertical ? bar.height : bar.width;
    const offset = length * .047;
    const slot = Math.min(vertical ? bar.width : length * .073, (length - offset) / Math.max(1, entries.length));
    const buttons = entries.map(({id,title},index) => ({
      name:title, windowId:id,
      x:bar.x + (vertical ? 0 : offset + index * slot),
      y:bar.y + (vertical ? offset + index * slot : 0),
      width:vertical ? bar.width : slot, height:vertical ? slot : bar.height
    }));
    const savedScreen = {...screen, taskbarPreview:{...bar, buttons}};
    renderTaskbar(taskbar, savedScreen, adjustDraft ? selectFromSavedTaskbar : undefined,
      true, true, undefined, items);
    const selected = canvas.querySelector('[data-selected="true"]');
    syncTaskbarSelection(taskbar, selected?.dataset.savedWindowId);
    syncTaskbarExtension(frame, savedScreen, true);
  }
  function renderSavedPreview() {
    singleWindowMenu.hidePopover();
    singleWindowMenuTarget = null;
    currentPreview.hidden = sidebarMode === 1;
    savedPreview.hidden = sidebarMode !== 1;
    const noticeParent = savedPreview.hidden ? currentPreview.querySelector(".all-bottom") : savedNotices;
    if (notices.parentElement !== noticeParent) noticeParent.append(notices);
    adjustOptions.inert = !adjustDraft;
    restoredWindows.hidden = !adjustDraft;
    const headingParent = savedPreview.hidden ? currentCard : savedPreview;
    if (sharedHeading.parentElement !== headingParent) headingParent.prepend(sharedHeading);
    if (savedPreview.hidden) { finishAdjust(); return; }
    if (adjustDraft && canvas.dataset.editing === previewScreen?.id) {
      for (const node of canvas.querySelectorAll(".is-adjusting:not(.is-editing)")) node.refreshGeometryLabels();
      renderSavedTaskbar(adjustDraft.showTaskbar);
      return;
    }
    if (!savedGeometryEditor.finishEditing()) savedGeometryEditor.finishEditing(true);
    canvas.dataset.editing = adjustDraft ? previewScreen?.id || "" : "";
    const layout = adjustDraft || (hasSelection() ? state.batchLayouts[Number(selectedBatch)] : null);
    const rules = layout?.windows || [];
    canvas.replaceChildren();
    renderSavedTaskbar(false);
    restoredWindows.replaceChildren();
    if (!previewScreen) return;
    const {x, y, width, height} = previewScreen;
    canvas.style.aspectRatio = width + "/" + height;
    frame.style.setProperty("--saved-screen-ratio", width / height);
    function place(node, rect) {
      node.style.left = (rect.x - x) / width * 100 + "%";
      node.style.top = (rect.y - y) / height * 100 + "%";
      node.style.width = rect.width / width * 100 + "%";
      node.style.height = rect.height / height * 100 + "%";
    }
    const layers = new Map((layout?.windowOrder || []).map((entry, index) => [entry.id, index + 1]));
    const taskbarTargets = new Map();
    let selectedNode = null;
    function selectPreview(node, raise = true) {
      if (selectedNode) selectedNode.dataset.selected = "false";
      selectedNode = node;
      node.dataset.selected = "true";
      if (raise) {
        for (const peer of canvas.children) peer.style.zIndex = peer.dataset.layer;
        node.style.zIndex = layers.size + 1;
      }
      syncTaskbarSelection(taskbar, node.dataset.savedWindowId);
    }
    savedTaskbarSelect = adjustDraft ? id => taskbarTargets.get(id)?.() : undefined;
    for (const rule of rules) {
      const rect = rule.value;
      const matches = savedWindowCandidates(rule);
      const live = matches.length === 1 ? matches[0] : null;
      const canResize = live?.canResize !== false;
      if (rect.x >= x + width || rect.y >= y + height || rect.x + rect.width <= x || rect.y + rect.height <= y) continue;
      const node = document.createElement("div");
      node.className = "all-window";
      node.dataset.savedWindowId = rule.id;
      if (live) node.dataset.liveWindow = live.id;
      place(node, rect);
      node.style.zIndex = node.dataset.layer = String(layers.get(rule.id) || 0);
      const head = document.createElement("div");
      head.className = "all-window-head";
      const title = document.createElement("span");
      title.className = "all-window-name";
      title.textContent = rule.matcher.title || "窗口";
      node.title = title.textContent;
      const dots = document.createElement("span");
      dots.className = "all-window-dots";
      dots.setAttribute("aria-hidden", "true");
      for (let index = 0; index < 3; index++) dots.append(document.createElement("i"));
      head.append(dots, title);
      const parameters = document.createElement("dl");
      parameters.className = "all-window-parameters";
      function bound(next, mode) {
        const screen = {x,y,width,height};
        const area = ($("adjust-avoid-taskbar").checked && previewScreen.work) ||
          ($("adjust-prevent-overflow").checked && screen);
        const bounded = area ? WindowDrag.containOnScreen(next, area, mode) : WindowDrag.keepOnScreen(next, screen);
        return canResize ? bounded : {...bounded, width:rect.width, height:rect.height};
      }
      for (const [key, label] of [["x","X"],["y","Y"],["width","宽度"],["height","高度"]]) {
        const pair = document.createElement("div"), term = document.createElement("dt"), value = document.createElement("dd");
        term.textContent = label;
        value.textContent = displayNumber(rect[key], key) + (displayUnit === "px" ? " px" : "");
        value.dataset.parameter = key;
        pair.append(term, value); parameters.append(pair);
      }
      node.append(head, parameters);
      const actions = document.createElement("div");
      actions.className = "all-window-controls";
      const minimize = document.createElement("button"), fullscreen = document.createElement("button");
      minimize.type = fullscreen.type = "button";
      minimize.className = "all-minimize-preview";
      fullscreen.className = "all-fullscreen-preview";
      minimize.textContent = "−";
      minimize.setAttribute("aria-label", "最小化示意窗口");
      fullscreen.textContent = "□";
      fullscreen.title = canResize ? "全屏预览" : "此窗口大小固定";
      fullscreen.setAttribute("aria-label", fullscreen.title);
      fullscreen.disabled = !canResize;
      if (!adjustDraft) {
        const single = document.createElement("button");
        const openMissing = matches.length === 0;
        const label = openMissing ? "启动并布局" : "单窗布局";
        single.type = "button";
        single.className = "saved-window-apply";
        single.textContent = label;
        single.setAttribute("aria-label", label + "：" + title.textContent);
        single.title = (openMissing ? "打开并恢复" : "恢复") + "「" + title.textContent + "」的位置和大小";
        single.addEventListener("click", () => batchAction(async () => {
          if (readOnly) {
            sayBatch("桌面版将" + (openMissing ? "打开并排列" : "排列") + "「" + title.textContent + "」这一个窗口。");
            return;
          }
          const result = openMissing
            ? await api("open_windows", [rule], true, [])
            : await api("arrange", [{...rule, showState:"normal"}]);
          await refreshAfterOperation(result, sayBatch, [rule]);
        }));
        actions.append(single);
        node.addEventListener("contextmenu", event => openSingleWindowMenu(event, single));
      }
      actions.append(minimize, fullscreen);
      head.append(actions);
      if (!adjustDraft) for (const button of [minimize, fullscreen]) {
        button.addEventListener("click", () => {
          if (adjustButton.disabled) return;
          adjustButton.click();
          if (!adjustDraft) return;
          const edited = [...canvas.children].find(window => window.dataset.savedWindowId === rule.id);
          edited?.focus({preventScroll:true});
          edited?.querySelector("." + button.className)?.click();
        });
      }
      if (adjustDraft) {
        node.classList.add("is-adjusting");
        node.tabIndex = 0;
        node.addEventListener("focusin", () => selectPreview(node));
        if (canResize) for (const mode of ["n","s","e","w","nw","ne","sw","se"]) {
          const handle = document.createElement("span");
          handle.className = "all-handle"; handle.dataset.mode = mode;
          handle.setAttribute("aria-hidden", "true"); node.append(handle);
        }
        const geometryItem = {
          id:rule.id, rect, canResize, bound,
          select:()=>selectPreview(node),
          update:updateRect,
          refresh:()=>node.refreshGeometryLabels()
        };
        node.refreshGeometryLabels = () => savedGeometryEditor.renderFields(geometryItem,node,rect);
        function updateRect(next, keepMaximized = false) {
          if (!keepMaximized && maximizedAdjustments.delete(rule.id)) {
            restore = null;
            labelFullscreen();
          }
          Object.assign(rect, next);
          place(node, rect);
          node.refreshGeometryLabels();
        }
        savedGeometryEditor.bind(geometryItem,node);
        node.refreshGeometryLabels();
        const restoreWindow = document.createElement("button");
        restoreWindow.type = "button";
        restoreWindow.className = "all-list-button";
        restoreWindow.title = title.textContent;
        const icon = document.createElement("span"), name = document.createElement("span");
        const status = document.createElement("small");
        icon.className = "program-icon";
        renderProgramIcon(icon, live);
        name.textContent = title.textContent;
        status.className = "all-excluded-status";
        status.textContent = "已最小化 · 点击恢复";
        restoreWindow.append(icon, name, status);
        function showMinimized(minimized) {
          node.hidden = minimized; restoreWindow.hidden = !minimized;
        }
        showMinimized(minimizedAdjustments.has(rule.id));
        restoredWindows.append(restoreWindow);
        minimize.addEventListener("click", () => {
          if (!savedGeometryEditor.finishEditing()) return;
          minimizedAdjustments.add(rule.id); showMinimized(true); restoreWindow.focus();
        });
        restoreWindow.addEventListener("click", () => {
          minimizedAdjustments.delete(rule.id); showMinimized(false); minimize.focus();
        });
        taskbarTargets.set(rule.id, () => {
          minimizedAdjustments.delete(rule.id);
          showMinimized(false);
          selectPreview(node);
          node.focus({preventScroll:true});
        });
        let restore = maximizedAdjustments.get(rule.id) || null;
        function labelFullscreen() {
          fullscreen.textContent = restore ? "❐" : "□";
          fullscreen.title = !canResize ? "此窗口大小固定" : restore ? "还原示意窗口" : "全屏预览";
          fullscreen.setAttribute("aria-label", fullscreen.title);
        }
        labelFullscreen();
        fullscreen.addEventListener("click", () => {
          if (batchSaving || !savedGeometryEditor.finishEditing()) return;
          const next = restore || ($("adjust-avoid-taskbar").checked && previewScreen.work) || previewScreen;
          const previous = {...rect};
          updateRect(Object.fromEntries(keys.map(key => [key, next[key]])), true);
          restore = restore ? null : previous;
          if (restore) maximizedAdjustments.set(rule.id,restore);
          else maximizedAdjustments.delete(rule.id);
          labelFullscreen();
        });
        node.addEventListener("keydown", event => {
          if (event.target !== node || batchSaving) return;
          const delta = {ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[event.key];
          if (!delta || event.ctrlKey || event.metaKey || (event.altKey && !canResize) || node.querySelector("input:invalid")) return;
          event.preventDefault();
          const step = event.shiftKey ? 10 : 1;
          const next = WindowDrag.geometry(rect, event.altKey ? "se" : "move", delta[0]*step, delta[1]*step);
          updateRect(bound(next, event.altKey ? "se" : "move"));
        });
        let drag = null;
        node.addEventListener("pointerdown", event => {
          if (batchSaving || drag || event.button !== 0 || event.target.closest("input,button,[data-parameter]")) return;
          if (!savedGeometryEditor.finishEditing()) return;
          event.preventDefault();
          node.focus({preventScroll:true});
          drag = {pointer: event.pointerId, x:event.clientX, y:event.clientY, start:{...rect},
            mode:event.target.dataset.mode || "move", area:canvas.getBoundingClientRect()};
          node.setPointerCapture(event.pointerId);
        });
        node.addEventListener("pointermove", event => {
          if (drag?.pointer !== event.pointerId) return;
          let next = WindowDrag.geometry(drag.start, drag.mode,
            (event.clientX - drag.x) * width / drag.area.width,
            (event.clientY - drag.y) * height / drag.area.height);
          if (drag.mode === "move" && $("adjust-snap").checked) {
            const peers = rules.filter(other => other !== rule && !minimizedAdjustments.has(other.id)).map(other => other.value);
            next = WindowDrag.snapToWindows(next, previewScreen, peers, 8*width/drag.area.width, 8*height/drag.area.height);
          }
          updateRect(bound(next, drag.mode));
        });
        node.addEventListener("lostpointercapture", () => { drag = null; });
      }
      canvas.append(node);
      if (adjustDraft && !selectedNode && !node.hidden) selectPreview(node, false);
    }
    taskbar.style.zIndex = layers.size + 2;
    renderSavedTaskbar(Boolean(layout?.showTaskbar));
  }
  window.addEventListener("window-geometry-change", () => {
    if (sidebarMode === 1) renderSavedPreview();
  });
  const originalSync = syncBatchActions;
  syncBatchActions = function () {
    originalSync();
    const locked = !ready || busy || batchSaving || Boolean(storageError) || !hasSelection() || Boolean(renameEdit);
    for (const button of canvas.querySelectorAll(".saved-window-apply")) button.disabled = locked;
    if (locked) singleWindowMenu.hidePopover();
    runButton.disabled = locked || !(adjustDraft?.windows.length || workingRules.length || workingOrder.length);
    for (const button of [openButton, renameButton, deleteButton]) button.disabled = locked || Boolean(adjustDraft);
    cancelAdjust.disabled = batchSaving;
    adjustButton.disabled = locked || !state.batchLayouts[Number(selectedBatch)]?.windows.length;
  };
  window.renderSavedLayouts = function () {
    renderSavedPreview();
    // 刷新窗口等共享渲染不能销毁正在输入的文本、选区或输入法组合。
    if (renameEdit) return;
    adjustStatus.hidden = !adjustDraft;
    adjustStatus.textContent = adjustDraft ? "正在调整布局" : "";
    const list = savedList; list.replaceChildren();
    state.batchLayouts.forEach((layout, index) => {
      const row = document.createElement("div"), button = document.createElement("button");
      row.className = "saved-layout-row"; button.className = "saved-layout-name"; button.type = "button";
      button.textContent = layout.name; button.title = layout.name;
      button.setAttribute("aria-label", "选择布局：" + layout.name);
      const selected = selectedBatch === String(index);
      if (layout.id && layout.id === state.activeLayoutId) {
        button.setAttribute("aria-current", "true");
        button.title = layout.name + "（当前生效的布局）";
      }
      row.hidden = Boolean(adjustDraft) && !selected;
      button.setAttribute("aria-pressed", String(selected));
      button.disabled = Boolean(adjustDraft) || !ready || busy || batchSaving || Boolean(storageError);
      button.addEventListener("click", () => { loadLayout(index); list.children[index]?.firstElementChild.focus(); });
      row.append(button); list.append(row);
    });
    document.getElementById("all-saved-empty").hidden = state.batchLayouts.length > 0;
  };
  async function finishRename(save, focus = true) {
    if (!renameEdit || renameSaving) return;
    const {index, input, errorNode} = renameEdit, name = input.value.trim();
    if (save) {
      const error = !name || name.length > 30 ? "请输入 1—30 个字的布局名称。" : state.batchLayouts.some((layout, other) => other !== index && layout.name === name) ? "此名称已经存在，请换一个名称。" : "";
      errorNode.textContent = error; input.setAttribute("aria-invalid", String(Boolean(error)));
      if (error) return;
      if (!state.batchLayouts[index]) return;
      renameSaving = true; batchSaving = true; input.disabled = true; syncBatchActions();
      try {
        const layouts = copy(state.batchLayouts); layouts[index].name = name;
        await saveLayoutList(layouts);
      } catch (error) {
        errorNode.textContent = error.message; input.setAttribute("aria-invalid", "true");
        return;
      } finally { renameSaving = false; batchSaving = false; input.disabled = false; syncBatchActions(); }
    }
    renameError.textContent = ""; renameEdit = null; renderBatch();
    if (focus) document.querySelectorAll("#all-saved-layouts .saved-layout-name")[index]?.focus();
  }
  renameButton.addEventListener("click", () => {
    const layout = state.batchLayouts[Number(selectedBatch)];
    if (selectedBatch === "" || !layout || renameEdit) return;
    const index = Number(selectedBatch), row = document.getElementById("all-saved-layouts").children[index];
    sayBatch("");
    const form = document.createElement("form"); form.id = "dev-rename-form"; form.noValidate = true;
    form.style.height = row.firstElementChild.getBoundingClientRect().height + "px";
    form.innerHTML = '<input id="dev-rename-name" maxlength="30" autocomplete="off" aria-label="布局名称" aria-describedby="dev-rename-error">';
    row.classList.add("is-renaming"); row.replaceChildren(form);
    const input = form.querySelector("input"); input.value = layout.name;
    renameEdit = {index, input, errorNode: renameError};
    form.addEventListener("submit", event => event.preventDefault());
    input.addEventListener("keydown", event => {
      if (event.isComposing || event.keyCode === 229) return;
      if (event.key === "Enter" || event.key === "Escape") { event.preventDefault(); finishRename(event.key === "Enter"); }
    });
    input.addEventListener("blur", () => finishRename(true, false));
    syncBatchActions(); input.focus(); input.select();
  });
  const deleteDialog = document.createElement("dialog");
  deleteDialog.id = "dev-delete-dialog"; deleteDialog.setAttribute("aria-labelledby", "dev-delete-title");
  deleteDialog.innerHTML = '<form method="dialog"><h2 id="dev-delete-title">删除布局</h2><p id="dev-delete-name"></p><p class="rename-note">删除已保存的布局，不会关闭应用窗口。</p><div class="rename-actions"><button value="cancel" autofocus>取消</button><button value="delete">删除</button></div></form>';
  if (readOnly) deleteDialog.querySelector(".rename-note").textContent = "仅从本次开发页移除，刷新后恢复。";
  document.body.append(deleteDialog);
  let deleteIndex = null;
  deleteButton.addEventListener("click", () => {
    if (!hasSelection()) return;
    deleteIndex = Number(selectedBatch);
    document.getElementById("dev-delete-name").textContent = "删除“" + state.batchLayouts[deleteIndex].name + "”？";
    deleteDialog.returnValue = ""; deleteDialog.showModal();
  });
  deleteDialog.addEventListener("close", () => {
    if (deleteDialog.returnValue !== "delete" || !state.batchLayouts[deleteIndex]) return;
    const index = deleteIndex;
    batchAction(async () => {
      await saveLayoutList(state.batchLayouts.filter((_, i) => i !== index));
      selectedBatch = ""; workingRules = copy(state.activeRules || []); workingOrder = copy(state.activeOrder || []);
      sayBatch(""); document.getElementById("all-saved-error").textContent = "";
    });
  });
  window.loadLayout = function (index) {
    const layout = state.batchLayouts[index]; if (!layout) return;
    finishAdjust();
    renameError.textContent = ""; renameEdit = null;
    selectedBatch = String(index); workingRules = copy(layout.windows); workingOrder = copy(layout.windowOrder || []);
    sayBatch(""); document.getElementById("all-saved-error").textContent = "";
    renderBatch();
  };
  document.getElementById("layout-select").addEventListener("change", event => {
    event.stopImmediatePropagation();
    if (event.target.value !== "") loadLayout(Number(event.target.value));
    else { selectedBatch = ""; workingRules = copy(state.activeRules || []); workingOrder = copy(state.activeOrder || []); renderBatch(); }
  }, true);
  window.navigate = function () {
    if (location.hash !== "#all") history.replaceState(null, "", "#all");
    document.getElementById("all-page").hidden = false;
    document.getElementById("batch-page").hidden = true;
    document.getElementById("single-page").hidden = true;
    document.getElementById("all-list-panel").hidden = sidebarMode !== 0;
    document.getElementById("all-batch-panel").hidden = sidebarMode !== 1;
    [document.getElementById("all-list-tab"), document.getElementById("all-batch-tab")].forEach((tab, index) => { tab.setAttribute("aria-selected", String(index === sidebarMode)); tab.tabIndex = index === sidebarMode ? 0 : -1; });
    renderBatch();
  };
  [$("all-list-tab"),$("all-batch-tab")].forEach((tab,i)=>{
    tab.addEventListener("click",()=>{sidebarMode=i;navigate();});
    tab.addEventListener("keydown",e=>{if(!["ArrowLeft","ArrowRight","Home","End"].includes(e.key))return;e.preventDefault();sidebarMode=e.key==="Home"?0:e.key==="End"?1:1-i;navigate();$(sidebarMode?"all-batch-tab":"all-list-tab").focus();});
  });
  window.addEventListener("hashchange", navigate); window.addEventListener("DOMContentLoaded", navigate);
})();
