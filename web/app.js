"use strict";
const $=id=>document.getElementById(id);
const keys=["x","y","width","height"];
const fieldNames={x:"X",y:"Y",width:"宽度",height:"高度"};
let windows=[],screens=[],primaryScreen=null,previewScreen=null,selectedId=null;
// 按窗口生命周期保留本次布局的排除状态，不影响单窗口编辑或既有布局。
const excludedLayoutWindows=new Set();
const participatesInLayout=item=>Boolean(item)&&!excludedLayoutWindows.has(item.id);
let displayUnit="px",ready=false,busy=false,storageError="",initializing=false;
let statusPolling=false,statusTimer=null,inventoryGesture=false;
let state={presets:[],displayUnit:"px",batchLayouts:[],activeRules:[],autoEnabled:false};

const current=()=>windows.find(item=>item.id===selectedId);
const browserWindowClasses={
  "msedge.exe":"chrome_widgetwin_1","chrome.exe":"chrome_widgetwin_1","brave.exe":"chrome_widgetwin_1",
  "vivaldi.exe":"chrome_widgetwin_1","opera.exe":"chrome_widgetwin_1",
  "firefox.exe":"mozillawindowclass","floorp.exe":"mozillawindowclass"
};
function browserWindow(matcher){
  const name=matcher.exe.split(/[\\/]/).pop().toLowerCase();
  return browserWindowClasses[name]===matcher.class_name.toLowerCase()?name:null;
}
const hostWindowTitles=new Set(["窗阵","窗位","窗口设置"]);
function isHostLauncher(item){
  return hostWindowTitles.has(item.title)&&item.matcher?.class_name==="ConsoleWindowClass"
    && /(?:^|[\\/])cmd\.exe$/i.test(item.matcher.exe);
}
function executableKey(path){
  const normalized=path.replace(/\//g,"\\").toLowerCase();
  const packaged=/^[a-z]:\\(?:program files\\)?windowsapps\\([a-z0-9.-]+)_(?:\d+\.){3}\d+_(?:x86|x64|arm|arm64|neutral)_[^\\_]*_([a-z0-9]{13})\\(.+\.exe)$/.exec(normalized);
  return packaged ? packaged[1]+"_"+packaged[2]+"|"+packaged[3] : normalized;
}
function sameMatcher(left,right){
  if(!left||!right||!["exe","class_name","title"].every(key=>typeof left[key]==="string"&&typeof right[key]==="string"))return false;
  const browser=browserWindow(left);
  if(browser||browserWindow(right))return browser!==null&&browser===browserWindow(right);
  const folder=value=>(value||"").replace(/\//g,"\\").toLowerCase();
  return executableKey(left.exe)===executableKey(right.exe)&&left.class_name.toLowerCase()===right.class_name.toLowerCase()&&(left.folder||right.folder?folder(left.folder)===folder(right.folder):left.title===right.title);
}
const available=()=>ready&&!busy&&Boolean(current())&&Boolean(primaryScreen)&&Boolean(previewScreen);
const copy=value=>JSON.parse(JSON.stringify(value));
async function api(method,...args){
  const bridge=window.appBridge;
  if(!bridge||typeof bridge[method]!=="function")throw Error("尚未连接 Windows 服务，请点击刷新重试。");
  let result;
  try{result=await bridge[method](...args);}
  catch(error){throw Error(error?.message||"Windows 服务未响应，请重试。");}
  if(!result||result.ok!==true)throw Error(result?.error||"操作未完成，请重试。");
  return result.data;
}
function operationFeedback(id,message="",error=false){
  const node=$(id);
  node.textContent=error&&message===storageError?"":message;
  node.classList.toggle("error",error);
}
const sayCurrent=(message,error)=>operationFeedback("all-feedback",message,error);
function showConnection(message="",error=false,source=""){
  $("connection-status").dataset.source=source;
  $("connection-status").textContent=message;
  $("connection-status").classList.toggle("error",error);
}
function applyState(next){
  state={...state,...next};
  if(typeof next.closeOtherWindows==="boolean")$("close-other-windows").checked=next.closeOtherWindows;
}
function showStorageError(message){
  storageError=message||"";
  $("storage-error").textContent=storageError;
  $("storage-error").hidden=!storageError;
}
async function persist(patch){
  if(storageError)throw Error(storageError);
  const next=await api("save_state",patch);
  applyState(next);
  return next;
}
function draftOf(value,unit=displayUnit,screen=primaryScreen){
  return Object.fromEntries(keys.map(key=>[key,UnitMath.format(value[key],key,unit,screen)]));
}
function displayDraftValue(raw,key){
  const valid=UnitMath.parse(raw,key,displayUnit,primaryScreen);
  return valid.valid?UnitMath.display(raw):String(raw??"");
}
function parseDraft(draft,unit=displayUnit,screen=primaryScreen){
  const data={},errors={};
  keys.forEach(key=>{const parsed=UnitMath.parse(draft?.[key],key,unit,screen);
    if(parsed.valid)data[key]=parsed.pixels;else errors[key]=parsed.error;});
  return {valid:!Object.keys(errors).length,data,errors};
}
const changed=item=>{
  if(!item)return false;
  const parsed=parseDraft(item.draft);
  return !parsed.valid||keys.some(key=>parsed.data[key]!==item.value[key]);
};
function displayNumber(value,key){return UnitMath.display(UnitMath.format(value,key,displayUnit,primaryScreen));}
function summary(value){const suffix=displayUnit==="percent"?"%":"";
  return "X:"+displayNumber(value.x,"x")+suffix+"  Y:"+displayNumber(value.y,"y")+suffix+" · "+displayNumber(value.width,"width")+suffix+" × "+displayNumber(value.height,"height")+suffix;}
function actionSummary(){
  if(busy)return "处理中";
  if(!available())return "不可用";
  if(!parseDraft(current().draft).valid)return "输入有误";
  return changed(current())?"待应用":"已同步";
}
function announce(message,label=actionSummary()){
  $("action-announcement").textContent=message;
}
function svg(icon="window"){
  const element=document.createElementNS("http://www.w3.org/2000/svg","svg");
  element.setAttribute("aria-hidden","true");
  const use=document.createElementNS(element.namespaceURI,"use");
  use.setAttribute("href","#i-"+(["window","note","folder","globe"].includes(icon)?icon:"window"));
  element.append(use);return element;
}
function renderProgramIcon(container,item){
  const fallback=svg(item?.icon||"window");
  container.replaceChildren(fallback);container.classList.remove("icon-on-dark");
  // 图标只辅助识别，窗口名称已由相邻文字和选择控件完整提供。
  container.setAttribute("aria-hidden","true");
  const source=item?.iconUrl;
  const prefix="data:image/png;base64,";
  if(typeof source!=="string"||source.length>100000||!source.startsWith(prefix))return;
  const encoded=source.slice(prefix.length);
  if(encoded.length%4!==0||!/^iVBORw0KGgo[A-Za-z0-9+/]*={0,2}$/.test(encoded))return;
  const image=document.createElement("img");
  image.className="native-program-icon";image.alt="";image.draggable=false;
  image.width=24;image.height=24;image.decoding="async";image.hidden=true;
  image.addEventListener("load",()=>{
    if(image.parentNode!==container)return;
    if(!image.naturalWidth||!image.naturalHeight){image.remove();return;}
    container.classList.toggle("icon-on-dark",item?.iconBackground==="dark");
    fallback.setAttribute("hidden","");image.hidden=false;
  },{once:true});
  image.addEventListener("error",()=>{
    if(image.parentNode!==container)return;
    image.remove();container.classList.remove("icon-on-dark");fallback.removeAttribute("hidden");
  },{once:true});
  container.append(image);image.src=source;
}
function syncUnitUI(){
  $("unit-px").checked=displayUnit==="px";
  $("unit-percent").checked=displayUnit==="percent";
  for(const input of document.querySelectorAll('[name="display-unit"]'))input.disabled=!ready||busy||!primaryScreen||Boolean(storageError);
  for(const span of document.querySelectorAll("[data-unit-suffix]"))span.textContent=displayUnit==="percent"?"%":"px";
  keys.forEach(key=>$(key).inputMode=displayUnit==="percent"?"decimal":"numeric");
}
function renderList(){
  const query=$("search").value.trim().toLocaleLowerCase();
  const visible=windows.filter(item=>(item.app+" "+item.title+" "+item.process).toLocaleLowerCase().includes(query));
  $("window-list").replaceChildren();
  $("window-count").textContent=visible.length+" 个窗口";
  visible.forEach(item=>{
    const label=document.createElement("label");label.className="window-option";label.title=item.title;
    const radio=document.createElement("input");radio.type="radio";radio.name="selected-window";radio.value=item.id;
    radio.checked=item.id===selectedId;radio.disabled=!ready||busy;
    radio.setAttribute("aria-label",item.title);
    radio.addEventListener("change",()=>{selectedId=item.id;renderTarget();announce("已选择窗口，其他窗口的未应用修改保持不变。");});
    const icon=document.createElement("span");icon.className="program-icon "+(["gold","green"].includes(item.color)?item.color:"blue");renderProgramIcon(icon,item);
    const info=document.createElement("span");info.className="window-info";
    const title=document.createElement("strong");title.textContent=item.title;info.append(title);
    const mark=document.createElement("span");mark.className="selection-mark";mark.setAttribute("aria-hidden","true");
    label.append(radio,icon,info,mark);$("window-list").append(label);
  });
  $("list-empty").hidden=Boolean(visible.length);
  $("clear-search").hidden=!query;
  $("empty-title").textContent=ready?(query?"没有匹配的窗口":"没有可选窗口"):"无法读取窗口";
  $("empty-desc").textContent=ready?(query?"换一个程序名或窗口标题试试。":"打开需要调整的软件后，点击刷新。"):"请点击刷新重新连接 Windows 服务。";
}
function validate(show=true){
  const result=available()?parseDraft(current().draft):{valid:false,data:{},errors:{}};
  if(show)keys.forEach(key=>{
    const error=result.errors[key]||"";
    $(key).setAttribute("aria-invalid",String(Boolean(error)));
    $(key+"-error").textContent=error;
  });
  return result;
}
function renderTarget(){
  const item=current();
  $("target-title").textContent=item?.title||"尚未选择窗口";
  $("target-title").title=$("target-title").textContent;
  renderProgramIcon($("target-icon"),item);
  keys.forEach(key=>$(key).value=item?displayDraftValue(item.draft[key],key):"");
  update();
}
function boundaryScreen(item){return screens.find(screen=>screen.id===item?.boundaryScreenId)||null;}
function insideScreen(value,screen){
  return Boolean(screen&&value.x>=screen.x&&value.y>=screen.y&&
    value.x+value.width<=screen.x+screen.width&&value.y+value.height<=screen.y+screen.height);
}
function constrainWindowGeometry(item,value){
  const fixed=item?.canResize===false;
  const proposed=fixed?{...value,width:item.value.width,height:item.value.height}:{...value};
  const screen=boundaryScreen(item);
  const bounded=avoidTaskbarGeometry(item,screen?WindowDrag.containOnScreen(proposed,screen):proposed);
  return fixed?{...bounded,width:proposed.width,height:proposed.height}:bounded;
}

function avoidTaskbarGeometry(item,value){
  const screen=screens.find(s=>s.id===item?.avoidTaskbarScreenId);
  if(!screen)return {...value};
  const work=screen.work||screen,result={...value};
  for(const [pos,size] of [["x","width"],["y","height"]]){
    const start=Math.ceil(work[pos]),end=Math.floor(work[pos]+work[size]);
    const low=start>screen[pos],high=end<screen[pos]+screen[size];
    if(!low&&!high)continue;
    result[size]=Math.min(result[size],end-start);
    if(low)result[pos]=Math.max(start,result[pos]);
    if(high)result[pos]=Math.min(end-result[size],result[pos]);
  }
  return result;
}
const taskbarCells=new WeakMap();
function syncTaskbarSelection(layer, selectedWindowId){
  if(!layer)return;
  for(const cell of layer.querySelectorAll("[data-taskbar-window]")){
    const selected=cell.dataset.taskbarWindow===selectedWindowId;
    cell.dataset.active=String(selected);
    if(cell.tagName==="BUTTON")cell.setAttribute("aria-pressed",String(selected));
  }
}
function syncTaskbarExtension(frame, screen, visible){
  const bar=screen?.taskbarPreview;
  if(visible&&bar&&bar.width>=bar.height&&bar.y-screen.y>=screen.height/2){
    const remaining=(screen.y+screen.height-bar.y)/screen.width*100;
    frame.style.setProperty("--taskbar-extension",`max(0px, calc(var(--taskbar-target-height) - ${remaining}%))`);
  }else frame.style.removeProperty("--taskbar-extension");
}
const normalizeTaskbarName=name=>(name||"").replace(/[\u200b-\u200f]/g,"").trim().toLowerCase();
function taskbarWindow(name){
  const normalized=normalizeTaskbarName(name);
  const matches=value=>Boolean(value)&&(normalized===value||normalized.startsWith(value+" - "));
  return windows.find(window=>matches(normalizeTaskbarName(window.title)))||
    windows.find(window=>matches(normalizeTaskbarName(window.app)));
}
function renderTaskbar(layer=$("preview-taskbar"),s=previewScreen,onSelect,show=$("show-taskbar").checked,readableSize=Boolean(onSelect),includeItem=()=>true,savedItems){
  if(!(layer instanceof HTMLElement))layer=$("preview-taskbar");
  layer.hidden=!show||!s;
  if(layer.hidden)return;
  const w=s.work||s;
  const strips=[
    [0,0,s.width,w.y-s.y],
    [0,w.y+w.height-s.y,s.width,s.y+s.height-w.y-w.height],
    [0,w.y-s.y,w.x-s.x,w.height],
    [w.x+w.width-s.x,w.y-s.y,s.x+s.width-w.x-w.width,w.height]
  ];
  const preview=s.taskbarPreview;
  if(preview){
    let bar=layer.firstElementChild;
    if(!bar?.classList.contains("taskbar-layout")){
      bar=document.createElement("div");
      bar.className="preview-taskbar taskbar-layout";
      layer.replaceChildren(bar);
    }
    const oldCells=taskbarCells.get(bar)||new Map(),nextCells=new Map();
    bar.style.minWidth="";
    bar.style.minHeight="";
    bar.style.right="";
    bar.style.left=(preview.x-s.x)/s.width*100+"%";bar.style.top=(preview.y-s.y)/s.height*100+"%";
    bar.style.width=preview.width/s.width*100+"%";bar.style.height=preview.height/s.height*100+"%";
    const vertical=preview.height>preview.width;
    bar.classList.toggle("is-vertical",vertical);
    if(readableSize){
      if(vertical){
        bar.style.minWidth="28px";
        if(preview.x-s.x>=s.width/2){
          bar.style.left="auto";
          bar.style.right=(s.x+s.width-preview.x-preview.width)/s.width*100+"%";
        }
      }else{
        bar.style.minHeight="var(--taskbar-target-height, 28px)";
      }
    }
    let hiddenExtent=0;
    for(const button of preview.buttons){
      const name=normalizeTaskbarName(button.name);
      const matches=value=>Boolean(value)&&(name===value||name.startsWith(value+" - "));
      const item=savedItems ? savedItems.get(button.windowId) : taskbarWindow(button.name);
      const ownButton=!savedItems&&(!item||isHostLauncher(item))&&[...hostWindowTitles].some(matches);
      if(ownButton||(item&&!includeItem(item))){
        hiddenExtent+=vertical?button.height:button.width;
        continue;
      }
      // 用名称和重复序号复用按钮，窗口活动或其他图标变化时保留已解码的图片。
      const identity=button.name;
      let bucket=nextCells.get(identity);
      if(!bucket){bucket=[];nextCells.set(identity,bucket);}
      const previous=oldCells.get(identity)?.[bucket.length];
      const appearance=[item?.id,item?.title,item?.icon,item?.iconBackground,item?.iconUrl,
        Boolean(onSelect),!vertical&&button.width>button.height*1.5];
      // Close the filtered slots while preserving the live taskbar's leading offset.
      const position=[(button.x-preview.x-(vertical?0:hiddenExtent))/preview.width,
        (button.y-preview.y-(vertical?hiddenExtent:0))/preview.height,
        button.width/preview.width,button.height/preview.height];
      function positionCell(cell){
        [cell.style.left,cell.style.top,cell.style.width,cell.style.height]=position.map(value=>value*100+"%");
      }
      if(previous&&appearance.every((value,i)=>value===previous.appearance[i])){
        positionCell(previous.cell);
        bucket.push(previous);
        continue;
      }
      const interactive=Boolean(onSelect&&item);
      const cell=document.createElement(interactive?"button":"span");
      cell.className="taskbar-button";cell.title=button.name;
      if(item)cell.dataset.taskbarWindow=item.id;
      positionCell(cell);
      cell.classList.toggle("is-labeled",!vertical&&button.width>button.height*1.5);
      renderProgramIcon(cell,item);
      if(cell.classList.contains("is-labeled")){
        const label=document.createElement("span");
        label.className="taskbar-button-label";
        label.textContent=(item?.title||button.name.replace(/ - \d+ (?:个运行窗口|running windows?)$/i,"")).trim();
        cell.append(label);
      }
      if(interactive){
        cell.type="button";
        cell.removeAttribute("aria-hidden");
        cell.setAttribute("aria-label","在示意图中显示 "+item.title);
        cell.addEventListener("click",()=>onSelect(item.id));
      }
      if(onSelect&&layer.id==="all-taskbar"){
        cell.dataset.taskbarName=button.name;
        cell.title=button.name+" · 拖到另一图标上互换位置";
        for(const image of cell.querySelectorAll("img"))image.draggable=false;
      }
      bucket.push({cell,appearance});
    }
    let index=0;
    const counts=new Map();
    for(const button of preview.buttons){
      const n=counts.get(button.name)||0;
      const entry=nextCells.get(button.name)?.[n];
      if(!entry)continue;
      const {cell}=entry;
      counts.set(button.name,n+1);
      if(bar.children[index]!==cell)bar.insertBefore(cell,bar.children[index]||null);
      index++;
    }
    while(bar.children.length>index)bar.lastElementChild.remove();
    taskbarCells.set(bar,nextCells);
    return;
  }
  layer.replaceChildren();
  for(const [x,y,width,height] of strips){
    if(width<=0||height<=0)continue;
    const strip=document.createElement("div");strip.className="preview-taskbar";
    strip.textContent="任务栏";strip.style.left=x/s.width*100+"%";strip.style.top=y/s.height*100+"%";
    strip.style.width=width/s.width*100+"%";strip.style.height=height/s.height*100+"%";
    layer.append(strip);
  }
}

function constrainDraft(item,previous=null){
  if(!item?.boundaryScreenId&&!item?.avoidTaskbarScreenId)return false;
  const parsed=parseDraft(item.draft);if(!parsed.valid)return false;
  const screen=boundaryScreen(item);
  const safe=previous&&screen&&!insideScreen(previous,screen)?parsed.data:constrainWindowGeometry(item,parsed.data);
  let adjusted=false;
  keys.forEach(key=>{
    if(safe[key]===parsed.data[key])return;
    item.draft[key]=UnitMath.format(safe[key],key,displayUnit,primaryScreen);
    if(item===current())$(key).value=displayDraftValue(item.draft[key],key);
    adjusted=true;
  });
  return adjusted;
}
function update(){
  $('prevent-overflow').checked=Boolean(current()?.boundaryScreenId);
  $('prevent-overflow').disabled=!available();
  $('prevent-overflow').parentElement.title=current()?.boundaryScreenId?'限制在 '+(boundaryScreen(current())?.name||'已断开的显示器')+'；更换显示器请取消后重新勾选':'限制本软件的应用与恢复操作，勾选后点击应用生效';
  $('avoid-taskbar').checked=Boolean(current()?.avoidTaskbarScreenId);
  $('avoid-taskbar').disabled=!available();
  $('show-taskbar').disabled=!ready||busy||!previewScreen;
  renderTaskbar();
  syncUnitUI();
  $("geometry-fields").disabled=!available();
  for(const key of ["width","height"])$(key).readOnly=current()?.canResize===false;
  $("read-current").disabled=!available();
  $("undo").disabled=!available()||!current()?.canUndo;
  $("refresh").disabled=busy||initializing;
  $("refresh").textContent=initializing?"连接中":busy?"处理中":"刷新";
  $("window-list").setAttribute("aria-busy",String(busy||initializing));
  $("unavailable").hidden=Boolean(primaryScreen)||!ready;
  $("unavailable").textContent=ready&&!primaryScreen?"没有读到可用显示器，请刷新后重试。":"";
  const result=validate();
  $("apply").disabled=!result.valid||Boolean(storageError);
  $("apply-current").disabled=!result.valid||!changed(current());
  $("window-ghost").hidden=true;$("screen-empty").hidden=true;
  if(previewScreen){
    $("desktop").style.setProperty("--screen-ratio",previewScreen.width+"/"+previewScreen.height);
    $("desktop").setAttribute("aria-label",previewScreen.name+" "+previewScreen.width+" × "+previewScreen.height);
  }
  if(result.valid&&previewScreen){
    const v=result.data,s=previewScreen,ghost=$("window-ghost");
    const visible=v.x<s.x+s.width&&v.x+v.width>s.x&&v.y<s.y+s.height&&v.y+v.height>s.y;
    ghost.hidden=!visible;$("screen-empty").hidden=visible;
    ghost.style.left=((v.x-s.x)/s.width*100)+"%";ghost.style.top=((v.y-s.y)/s.height*100)+"%";
    ghost.style.width=v.width/s.width*100+"%";ghost.style.height=v.height/s.height*100+"%";
    const item=current(),suffix=" — "+item.app;
    const name=item.title.endsWith(suffix)?item.title.slice(0,-suffix.length):item.title;
    $("ghost-name").textContent=name;$("ghost-name").title=name;
  }
  if(typeof syncBatchActions==="function")syncBatchActions();
  window.dispatchEvent(new Event("window-geometry-change"));
}
function renderScreenSwitch(){
  const group=$("preview-screens");group.replaceChildren();
  const ordered=primaryScreen?[primaryScreen,...screens.filter(screen=>screen.id!==primaryScreen.id)]:screens;
  for(const screen of ordered){
    const button=document.createElement("button");button.type="button";button.dataset.screenId=screen.id;
    button.textContent=screen.name+" · "+screen.width+" × "+screen.height;
    button.setAttribute("aria-pressed",String(screen.id===previewScreen?.id));button.setAttribute("aria-controls","desktop");
    button.addEventListener("click",()=>{previewScreen=screen;renderScreenSwitch();update();});
    group.append(button);
  }
  group.hidden=screens.length<2;
  $("preview-screen-name").hidden=screens.length!==1;
  $("preview-screen-name").textContent=screens.length===1?ordered[0].name+" · "+ordered[0].width+" × "+ordered[0].height:"";
}
function mergeInventory(data){
  const old=new Map(windows.map(item=>[item.id,{item,pixels:parseDraft(item.draft),dirty:changed(item)}]));
  screens=Array.isArray(data.screens)?data.screens:[];
  const previousScreen=previewScreen?.id;
  primaryScreen=screens.find(screen=>screen.primary)||screens[0]||null;
  previewScreen=screens.find(screen=>screen.id===previousScreen)||primaryScreen;
  windows=(data.windows||[]).filter(item=>!isHostLauncher(item)).map(item=>{
    const before=old.get(item.id);
    const draft=before?.dirty?(before.pixels.valid?draftOf(before.pixels.data):{...before.item.draft}):draftOf(item.value);
    if(item.canResize===false){
      const {width,height}=draftOf(item.value);
      Object.assign(draft,{width,height});
    }
    const next={...item,draft};
    return before&&JSON.stringify(before.item)===JSON.stringify(next)?before.item:next;
  });
  for(const id of excludedLayoutWindows)if(!windows.some(item=>item.id===id))excludedLayoutWindows.delete(id);
  const liveOrder=windows.map(item=>item.id).reverse();
  previewRaisedWindows=previewRaisedWindows.filter(id=>liveOrder.includes(id));
  windowOrder=[...liveOrder.filter(id=>!previewRaisedWindows.includes(id)),...previewRaisedWindows];
  if(!windows.some(item=>item.id===selectedId))selectedId=windows[0]?.id??null;
  renderScreenSwitch();
}
function renderAll(){renderList();renderTarget();renderBatch();}
async function bootstrap(){
  if(initializing||busy)return;
  initializing=true;update();showConnection("正在读取 Windows 窗口…");
  try{
    const data=await api("bootstrap");
    if(data.version)$("software-title").textContent="窗阵 v"+data.version;
    if(!ready){applyState(data.state||{});displayUnit=state.displayUnit==="percent"?"percent":"px";}
    else applyState({...data.state,displayUnit});
    showStorageError(data.storageError);
    window.dispatchEvent(new CustomEvent("theme-settings-ready",{detail:{theme:data.state?.theme||"system",error:data.storageError||""}}));
    mergeInventory(data);ready=true;document.body.dataset.ready='true';
    initializeWorkingRules(state.activeRules||[]);
    renderAll();showAutoStatus(data.autoStatus);showConnection("");
  }catch(error){ready=false;delete document.body.dataset.ready;showConnection(error.message,true);renderList();renderTarget();}
  finally{initializing=false;update();}
}
async function refreshWindows(){
  if(!ready){await bootstrap();return;}
  await action(async()=>{
    const data=await api("list_windows");mergeInventory(data);renderAll();
    showConnection("");announce("窗口列表已刷新，未应用修改保持不变。","已刷新");
  });
}
async function action(operation,reportError){
  if(busy)return;
  busy=true;update();
  let failure=null;
  try{await operation();}
  catch(error){failure=error.message||"操作失败，请重试。";}
  finally{busy=false;renderList();update();}
  if(failure){
    if(reportError)reportError(failure,true);
    else{showConnection(failure,true);announce(failure,"操作失败");}
  }
}
function replaceWindow(data,resetDraft=true){
  const index=windows.findIndex(item=>item.id===data.id);
  if(index<0)return;
  const old=windows[index];
  windows[index]={...old,...data,draft:resetDraft?draftOf(data.value):old.draft};
}
async function switchDisplayUnit(next,report){
  if(next===displayUnit||!ready||busy)return;
  const conversions=windows.map(item=>({item,parsed:parseDraft(item.draft)}));
  const invalid=conversions.find(v=>!v.parsed.valid);
  if(invalid){
    $("unit-feedback").textContent="请先修正“"+invalid.item.title+"”的"+fieldNames[Object.keys(invalid.parsed.errors)[0]]+"，再切换单位。";
    $("unit-feedback").hidden=false;syncUnitUI();return;
  }
  await action(async()=>{
    await persist({displayUnit:next});
    displayUnit=next;
    for(const {item,parsed} of conversions)item.draft=draftOf(parsed.data);
    $("unit-feedback").hidden=true;
    renderAll();
    announce("已切换单位，实际窗口位置与大小保持不变。");
    report?.("已切换显示单位。");
  },report);
}
function showAutoStatus(status){
  if(!status){$("auto-feedback").hidden=true;return;}
  let text="",failed=false;
  if(typeof status==="string")text=status;
  else{
    const processed=Number(status.processed??status.success??0);
    const failureCount=Number(status.failed??0);
    const lastError=status.lastError||status.error||"";
    failed=Boolean(lastError||failureCount);
    if(processed||failureCount)text="自动安排："+processed+" 个成功，"+failureCount+" 个失败。";
    if(lastError)text+=(text?" ":"")+lastError;
    if(!text&&status.message)text=status.message;
    if(!text&&state.autoEnabled&&status.running===false){text="自动安排尚未运行，请重新打开软件后重试。";failed=true;}
    else if(!text&&state.autoEnabled&&status.running===true)text="自动安排已开启，正在等待符合规则的新窗口。";
  }
  $("auto-feedback").textContent=text;
  $("auto-feedback").hidden=!text;
  $("auto-feedback").classList.toggle("error",failed);
}
async function pollStatus(){
  if(!ready||busy||batchSaving||initializing||statusPolling||document.hidden)return;
  const previousAutoEnabled=state.autoEnabled;
  statusPolling=true;
  try{
    const data=await api("status");
    if(busy||batchSaving||initializing)return;
    if($("connection-status").dataset.source==="poll")showConnection("");
    showStorageError(data.storageError);
    if(typeof data.state?.autoEnabled==="boolean" && state.autoEnabled===previousAutoEnabled){
      state.autoEnabled=data.state.autoEnabled;
      $("auto-layout").checked=state.autoEnabled;
    }
    showAutoStatus(data.autoStatus);
    const editing=document.activeElement?.matches("input:not([type=checkbox]):not([type=radio]),textarea,[contenteditable=true]")||document.querySelector("dialog[open],.is-editing");
    if(Array.isArray(data.windows)&&Array.isArray(data.screens)&&!editing&&!inventoryGesture&&!document.querySelector(".saved-window-menu:popover-open")){
      const same=JSON.stringify(windows.map(({draft,...item})=>item))===JSON.stringify(data.windows.filter(item=>!isHostLauncher(item)))&&JSON.stringify(screens)===JSON.stringify(data.screens);
      if(!same){mergeInventory(data);renderAll();}
    }
    update();
  }catch(error){
    showConnection("状态刷新失败："+error.message,true,"poll");
  }finally{statusPolling=false;}
}
function startStatusPolling(){if(statusTimer===null)statusTimer=setInterval(pollStatus,3000);}
window.addEventListener("pagehide",()=>{clearInterval(statusTimer);statusTimer=null;});
window.addEventListener("pageshow",startStatusPolling);
document.addEventListener("visibilitychange",()=>{if(!document.hidden)pollStatus();});
document.addEventListener("pointerdown",event=>{if(event.target.closest("#all-desktop,#desktop"))inventoryGesture=true;},true);
for(const name of ["pointerup","pointercancel"])window.addEventListener(name,()=>{inventoryGesture=false;},true);
window.addEventListener("blur",()=>{inventoryGesture=false;});
keys.forEach(key=>{
  $(key).addEventListener("input",()=>{
    if(!available())return;
    const item=current(),previous=parseDraft(item.draft);
    item.draft[key]=$(key).value;$("unit-feedback").hidden=true;
    constrainDraft(item,previous.valid?previous.data:item.value);update();
    announce("数值已修改，点击应用后生效。");
  });
  $(key).addEventListener("blur",()=>{if(current())$(key).value=displayDraftValue(current().draft[key],key);});
});
$("prevent-overflow").addEventListener("change",()=>{
  const item=current();if(!item||busy)return;
  const screenId=$("prevent-overflow").checked?previewScreen.id:null;
  action(async()=>{
    const data=await api("set_boundary",item.id,screenId);
    replaceWindow(data,false);
    renderTarget();
    sayCurrent(screenId?"已启用禁止出界。已出界的示意窗口可手动移回。":"已关闭禁止出界。");
  },sayCurrent);
});
$("show-taskbar").addEventListener("change",renderTaskbar);
$("avoid-taskbar").addEventListener("change",()=>{
  const item=current();if(!item||busy)return;
  const screenId=$("avoid-taskbar").checked?(item.boundaryScreenId||previewScreen.id):null;
  action(async()=>{
    const data=await api("set_taskbar_avoidance",item.id,screenId);
    replaceWindow(data,false);
    const selected=windows.find(window=>window.id===item.id);
    if(screenId&&selected)constrainDraft(selected,parseDraft(selected.draft).data);
    renderTarget();
    sayCurrent(screenId?"已启用禁止触碰任务栏，点击应用后调整真实窗口。":"已关闭禁止触碰任务栏。");
  },sayCurrent);
});
$("search").addEventListener("input",renderList);
$("clear-search").addEventListener("click",()=>{$("search").value="";renderList();$("search").focus();});
$("refresh").addEventListener("click",refreshWindows);
$("read-current").addEventListener("click",()=>action(async()=>{
  const data=await api("read_window",selectedId);replaceWindow(data);renderTarget();
  showConnection("");announce(data.minimized?"已读取窗口还原后的位置与大小，窗口保持最小化。":"已读取真实窗口的当前位置与大小。","已读取");
}));
$("apply-current").addEventListener("click",()=>{
  const parsed=validate();if(!parsed.valid)return;
  const id=selectedId,requested=parsed.data;
  action(async()=>{
    let data;
    try{data=await api("apply_window",id,requested);}
    catch(error){
      // 原生调用失败前也可能已还原窗口状态；保留草稿，重新读取实际值和可恢复状态。
      try{
        const actual=await api("read_window",id);
        replaceWindow(actual,false);renderTarget();
      }catch{ /* 读取失败时保留原有界面数据，由原应用错误提供操作反馈。 */ }
      throw error;
    }
    replaceWindow(data);renderTarget();
    const constrained=keys.some(key=>data.value[key]!==requested[key]);
    const message=constrained?"设置已执行，已按窗口及边界限制读取实际结果。":"已应用到真实窗口。";
    showConnection(constrained?"窗口按实际可用尺寸与边界限制调整，已显示实际结果。":"");
    announce(message,"已应用");
  });
});
$("undo").addEventListener("click",()=>action(async()=>{
  const data=await api("undo_window",selectedId);replaceWindow(data);renderTarget();
  showConnection("");announce(data.boundaryScreenId||data.avoidTaskbarScreenId?"已按当前边界限制恢复上次的位置与大小。":"已恢复上次应用前的位置与大小。","已恢复");
}));
document.querySelectorAll('[name="display-unit"]').forEach(input=>input.addEventListener("change",()=>switchDisplayUnit(input.value)));
window.addEventListener("host-ready",bootstrap);
document.addEventListener("DOMContentLoaded",()=>{
  renderScreenSwitch();renderAll();
  if(window.appBridge)bootstrap();
  else setTimeout(()=>{if(!ready&&!initializing)showConnection("尚未连接 Windows 服务，请点击刷新重试。",true);},5000);
  startStatusPolling();
});

let windowOrder=[],previewRaisedWindows=[];
function captureWindowOrder(){return [...windowOrder.filter(id=>windows.some(w=>w.id===id)),...windows.map(w=>w.id).reverse().filter(id=>!windowOrder.includes(id))];}
function restoreWindowOrder(order){const ids=(order||[]).map(entry=>typeof entry==="string"?entry:(windows.find(w=>w.id===entry.id)||windows.find(w=>sameMatcher(w.matcher,entry.matcher)))?.id).filter(Boolean);windowOrder=[...captureWindowOrder().filter(id=>!ids.includes(id)),...new Set(ids)];window.dispatchEvent(new Event("window-stack-change"));}
function bringWindowForward(id){
  previewRaisedWindows=[...previewRaisedWindows.filter(other=>other!==id),id];
  restoreWindowOrder([...captureWindowOrder().filter(other=>other!==id),id]);
}
function orderSnapshot(){return captureWindowOrder().map(id=>windows.find(w=>w.id===id)).filter(Boolean).map(w=>({id:w.id,matcher:copy(w.matcher)}));}
