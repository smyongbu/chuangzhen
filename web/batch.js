"use strict";
let workingRules=[],selectedBatch="",batchSaving=false,workingOrder=[],sidebarMode=0;
const sayBatch=(message,error)=>operationFeedback("batch-feedback",message,error);
const activeFeedback=()=>sidebarMode===1?sayBatch:sayCurrent;
function matchRule(rule,item){return rule.id===item.id||sameMatcher(rule.matcher,item.matcher);}
function ruleSnapshot(item,value){return {id:item.id,matcher:copy(item.matcher),value:copy(value),...(item.launchTarget?{launchTarget:copy(item.launchTarget)}:{})};}
function initializeWorkingRules(rules){workingRules=copy(rules||[]);workingOrder=copy(state.activeOrder||[]);selectedBatch="";}
function syncBatchActions(){
 const locked=!ready||busy||batchSaving||Boolean(storageError);
 for(const id of ["auto-layout","startup-layout","close-other-windows"])$(id).disabled=locked;
 $("run-layout").disabled=locked||!(workingRules.length||workingOrder.length);
 $("open-apps").disabled=locked||!workingRules.length;
 $("layout-select").disabled=locked||!state.batchLayouts.length;
 const active=state.batchLayouts.find(layout=>layout.id && layout.id===state.activeLayoutId);
 $("startup-layout").checked=Boolean(state.startupLayoutEnabled);
 $("startup-layout").title=active?"启动时使用生效布局："+active.name:"点击「启动应用并布局」后，该布局将用于开机自动布局";
}
async function persistRules(rules,order=workingOrder){
 await persist({activeRules:rules,activeOrder:order});workingRules=copy(state.activeRules);workingOrder=copy(state.activeOrder||[]);
}
async function batchAction(fn,report=sayBatch){
 if(busy||batchSaving||!ready)return;
 batchSaving=true;syncBatchActions();
 report("");
 try{await fn();}catch(error){report(error.message,true);}
 finally{batchSaving=false;renderBatch();}
}
async function saveNamedLayout(name,rules,order){
 if(!name.trim()||name.trim().length>30)throw Error("请输入 1—30 个字的布局名称。");
 if(state.batchLayouts.length>=40)throw Error("最多保存 40 套布局。");
 if(state.batchLayouts.some(l=>l.name===name.trim()))throw Error("此名称已经存在，请使用另一个名称。");
 const taskbarItems=window.captureLayoutTaskbar(new Set(rules.map(rule=>rule.id)));
 const layout={id:crypto.randomUUID(),name:name.trim(),windows:copy(rules),windowOrder:copy(order),showTaskbar:$("show-taskbar").checked,taskbarItems};
 await persist({batchLayouts:[...state.batchLayouts,layout]});workingRules=copy(rules);workingOrder=copy(order);selectedBatch=String(state.batchLayouts.length-1);renderBatch();
}
async function saveAllLayout(name){
 const members=windows.filter(participatesInLayout);
 if(!members.length)throw Error("请至少加入一个参与布局的窗口。");
 const rules=members.map(w=>{const parsed=parseDraft(w.draft);if(!parsed.valid)throw Error("请先修正窗口参数："+w.title);return ruleSnapshot(w,constrainWindowGeometry(w,parsed.data));});
 const memberIds=new Set(members.map(item=>item.id));
 await saveNamedLayout(name,rules,orderSnapshot().filter(rule=>memberIds.has(rule.id)));
}
async function refreshAfterOperation(result,report,rules=[]){
 const messages=[];
 const failures=(result.results||[]).filter(entry=>!entry.ok);
 if(result.success)messages.push("已应用 "+result.success+" 个窗口的布局。");
 for(const entry of failures){
  const title=rules.find(rule=>rule.id===entry.id)?.matcher?.title;
  messages.push((title?"“"+title+"”：":"")+(entry.error||"窗口操作失败。"));
 }
 if(result.orderError)messages.push(result.orderError);
 if(result.closeSkipped)messages.push("没有成功应用的窗口，已跳过关闭其他窗口。");
 else if(Array.isArray(result.closeResults)){
  const labels={closed:"已关闭",hidden:"已隐藏",pending:"已请求关闭，窗口仍在桌面",owned:"已跳过附属窗口",failed:"关闭请求失败"};
  for(const [status,label] of Object.entries(labels)){
   const titles=result.closeResults.filter(entry=>entry.state===status).map(entry=>entry.title);
   if(titles.length)messages.push(label+"："+titles.join("、")+"。");
  }
  if(!result.closeResults.length)messages.push("没有可关闭的布局外窗口。");
 }else if(result.closeRequested!==undefined){
  if(result.closeRequested)messages.push("已向 "+result.closeRequested+" 个窗口发送关闭请求。");
  if(result.closeFailed)messages.push(result.closeFailed+" 个窗口未能接收关闭请求。");
  if(!result.closeRequested&&!result.closeFailed)messages.push("没有可关闭的布局外窗口。");
 }
 if(!messages.length)messages.push("没有可应用布局的窗口。");
 let failed=Boolean(result.failed||failures.length||result.closeFailed||result.closeSkipped||result.orderError||result.closeResults?.some(e=>e.state==="pending"));
 try{
  const data=await api("list_windows");mergeInventory(data);renderAll();
 }catch(error){
  messages.push("窗口列表刷新失败："+error.message);
  failed=true;
 }
 report(messages.join(" "),failed);
}
function confirmClosingOtherWindows(explicit=false){
 const dialog=$("close-other-windows-dialog");
 dialog.querySelector("p").textContent=explicit
  ?"窗阵会尝试应用布局，并请求关闭你已标记的窗口。应用可能会提示你保存更改。"
  :"至少一个窗口就位后，将关闭明确在布局外的窗口。若布局只需一个浏览器窗口且原窗口身份已失效，优先保留该浏览器最靠前的非最小化窗口，其他同类窗口也会收到关闭请求。应用可能提示保存更改。";
 dialog.returnValue="";
 return new Promise(resolve=>{
  dialog.addEventListener("close",()=>resolve(dialog.returnValue==="apply"),{once:true});
  dialog.showModal();
 });
}
function getArrangementPreview(){return null;}
async function saveLayoutState(patch){
 if(window.appBridge?.capabilities?.startupLayout===false)applyState(patch);
 else await persist(patch);
}
async function activateSavedLayout(index){
 const layout=state.batchLayouts[index];
 if(!layout?.windows.length)throw Error("请先选择包含窗口的已存布局。");
 if(layout.id && layout.id===state.activeLayoutId)return;
 const patch={activeLayoutId:layout.id,activeRules:layout.windows,activeOrder:layout.windowOrder||[]};
 if(!layout.id || state.batchLayouts.filter(item=>item.id===layout.id).length>1){
  patch.activeLayoutId=crypto.randomUUID();
  patch.batchLayouts=state.batchLayouts.map((item,i)=>i===index?{...item,id:patch.activeLayoutId}:item);
 }
 await saveLayoutState(patch);
 renderSavedLayouts();
}
async function applyBatch(openMissing){
 const preview=openMissing?null:getArrangementPreview();
 if(preview===false)return;
 const index=selectedBatch==="" ? -1 : Number(selectedBatch);
 const layout=openMissing ? state.batchLayouts[index] : null;
 const rules=copy(layout?.windows??preview?.rules??workingRules);
 const order=copy(layout ? layout.windowOrder||[] : preview?.order??workingOrder);
 if(!openMissing)for(const rule of rules)rule.showState??="normal";
 let result;
 const closeOthers=$("close-other-windows").checked&&index>=0;
 if(closeOthers&&!await confirmClosingOtherWindows())return;
 if(layout)await activateSavedLayout(index);
 if(document.body.classList.contains("browser-dev") && (openMissing || closeOthers)){
  sayBatch(closeOthers?"已确认预览。请在桌面版应用布局并关闭其他窗口。":"已选为当前布局。请在桌面版启动应用并布局。");
  return;
 }
 if(closeOthers){
  result=await api("apply_layout_and_close",rules,order,openMissing);
 }else if(openMissing){
  result=await api("open_windows",rules,true,order);
 }else{
  result=rules.length?await api("arrange",rules):{success:0,results:[]};
  const bound=new Map((result.results||[]).filter(r=>r.ok).map(r=>[r.id,r.windowId||r.id]));
  const liveOrder=order.filter(r=>bound.has(r.id)).map(r=>({...r,id:bound.get(r.id)}));
  if(liveOrder.length>1)await api("reorder",liveOrder);
 }
 await refreshAfterOperation(result,sayBatch,rules);
}
$("run-layout").addEventListener("click",()=>batchAction(()=>applyBatch(false)));
$("auto-layout").addEventListener("change",()=>batchAction(async()=>{
 const active=state.batchLayouts.find(layout=>layout.id && layout.id===state.activeLayoutId);
 try{applyState(await api("set_auto",$("auto-layout").checked,active?.windows||[]));}
 finally{$("auto-layout").checked=state.autoEnabled;}
},activeFeedback()));
function startupError(message=""){$("startup-error").textContent=message;$("startup-error").hidden=!message;}
$("startup-enabled").addEventListener("change",async()=>{const desired=$("startup-enabled").checked;$("startup-enabled").disabled=true;try{$("startup-enabled").checked=await api("set_startup",desired);startupError();}catch(error){$("startup-enabled").checked=!desired;startupError(error.message);}finally{$("startup-enabled").disabled=false;}});
$("startup-layout").addEventListener("change",()=>{
 const enabled=$("startup-layout").checked;
 return batchAction(()=>saveLayoutState({startupLayoutEnabled:enabled}),activeFeedback());
});
let startupInitialized=false;
window.addEventListener("window-geometry-change",()=>{if(!ready||startupInitialized)return;startupInitialized=true;(async()=>{try{$("startup-enabled").checked=await api("startup_status");}catch(error){startupError(error.message);}if(window.appBridge?.capabilities?.startupLayout===false)return;try{const result=await api("run_startup_layout");if(result)await refreshAfterOperation(result,(message,error)=>sayCurrent("启动布局："+message,error));}catch(error){startupError(error.message);}})();});
$("open-apps").removeAttribute("aria-haspopup");
$("open-apps").addEventListener("click",()=>batchAction(()=>applyBatch(true)));

function renderBatch(){
 const select=$("layout-select");select.replaceChildren(new Option("当前布局",""));state.batchLayouts.forEach((l,i)=>select.append(new Option(l.name,String(i))));select.value=selectedBatch;
 $("auto-layout").checked=Boolean(state.autoEnabled);renderSavedLayouts();syncBatchActions();
}
