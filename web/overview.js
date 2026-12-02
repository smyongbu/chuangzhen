"use strict";
function createWindowGeometryEditor({prefix, errorId, canEdit, readDraft, onSelect, onCommit, onRender, onFinish, keepInvalid=false}){
 let editing=null;
 function editorDraft(){
  return Object.fromEntries(keys.map(key=>{const input=editing.inputs[key];return [key,input.value===editing.initial[key]?editing.original[key]:input.value];}));
 }
 function editorValidation(){
  const result=parseDraft(editorDraft(),editing.unit);
  for(const key of keys){const input=editing.inputs[key],error=result.errors[key]||"";input.setAttribute("aria-invalid",String(Boolean(error)));input.setCustomValidity(error);input.title=error||"Enter 确认，Esc 取消";}
  return result;
 }
 function finishEditing(cancel=false,focus=false){
  if(!editing)return true;
  const saved=editing,draft=editorDraft(),parsed=editorValidation();
  if(!cancel&&!parsed.valid&&(focus||keepInvalid)){
   if(focus){const input=saved.inputs[Object.keys(parsed.errors)[0]];input.focus();input.reportValidity();}
   onRender();
   return false;
  }
  editing=null;saved.node.classList.remove("is-editing");
  if(!cancel)onCommit(saved.item,draft,parsed,saved.original,saved.unit);
  onRender();
  onFinish(cancel,saved.item);
  if(focus)saved.node.focus({preventScroll:true});
  return true;
 }
 function beginEditing(item,node,key="x"){
  if(!canEdit(item))return;
  if(item.canResize===false&&(key==="width"||key==="height"))return;
  if(editing?.item===item){editing.inputs[key].focus();editing.inputs[key].select();return;}
  if(!finishEditing())return;
  onSelect(item);
  const draft=readDraft(item);
  editing={item,node,original:{...draft},initial:{},inputs:{},unit:displayUnit};
  node.classList.add("is-editing");node.removeAttribute("title");
  for(const field of node.querySelectorAll("[data-parameter]")){
   const key=field.dataset.parameter,input=document.createElement("input"),unit=document.createElement("span");
   input.readOnly=item.canResize===false&&(key==="width"||key==="height");
   input.type="text";input.className="all-inline-input";input.dataset.key=key;input.inputMode=displayUnit==="percent"?"decimal":"numeric";input.autocomplete="off";input.spellcheck=false;
   input.value=displayDraftValue(draft[key],key);editing.initial[key]=input.value;editing.inputs[key]=input;
   const label=field.previousElementSibling;label.id=prefix+"-"+item.id+"-"+key;
   unit.id=label.id+"-unit";input.setAttribute("aria-labelledby",label.id+" "+unit.id);input.setAttribute("aria-describedby","all-edit-help "+errorId);
   unit.className="all-inline-unit";unit.textContent=displayUnit==="percent"?"%":"px";
   field.replaceChildren(input,unit);
   input.addEventListener("input",()=>{editorValidation();onRender();});
   input.addEventListener("keydown",event=>{
    event.stopPropagation();if(event.isComposing)return;
    if(event.key==="Escape"){event.preventDefault();finishEditing(true,true);}
    else if(event.key==="Enter"){event.preventDefault();finishEditing(false,true);}
   });
  }
  editing.inputs[key].focus({preventScroll:true});editing.inputs[key].select();onRender();
 }
 function bind(item,node){
  node.querySelector(".all-window-parameters").addEventListener("click",event=>{
   const field=event.target.closest("[data-parameter]");
   if(field&&!event.target.closest("input")){event.stopPropagation();beginEditing(item,node,field.dataset.parameter);}
  });
  node.addEventListener("dblclick",event=>{
   if(event.target.closest("input,button")||!canEdit(item))return;
   event.preventDefault();
   beginEditing(item,node,event.target.closest("[data-parameter]")?.dataset.parameter||"x");
  });
  node.addEventListener("keydown",event=>{
   if(event.target.closest("input,button")||event.ctrlKey||event.metaKey||!canEdit(item))return;
   const field=event.target.closest("[data-parameter]");
   if(event.key==="Enter"||event.key==="F2"||(event.key===" "&&field)){
    event.preventDefault();beginEditing(item,node,field?.dataset.parameter||"x");
   }
  });
  node.addEventListener("focusout",event=>{
   if(editing?.node===node&&!node.contains(event.relatedTarget))finishEditing();
  });
 }
 function renderFields(item,node,value,errors={}){
  if(editing?.node===node)return;
  for(const field of node.querySelectorAll("[data-parameter]")){
   const key=field.dataset.parameter;
   field.textContent=errors[key]?"—":displayNumber(value[key],key)+(displayUnit==="px"?" px":"");
   const editable=canEdit(item)&&(item.canResize!==false||key==="x"||key==="y");
   if(editable){
    field.tabIndex=0;field.setAttribute("role","button");
    field.setAttribute("aria-label","编辑"+field.previousElementSibling.textContent+"："+field.textContent);
   }else{
    field.removeAttribute("tabindex");field.removeAttribute("role");field.removeAttribute("aria-label");
   }
  }
 }
 return {bind,renderFields,finishEditing,editorValidation,get editing(){return editing;}};
}
window.addEventListener("DOMContentLoaded",()=>{
 const el=id=>document.getElementById(id),board=el("all-desktop"),nodes=new Map(),buttons=new Map();
 const minimizedPreviews=new Map(),fullscreenPreviews=new Map();
 const isMinimized=item=>minimizedPreviews.get(item.id)??Boolean(item.minimized);
 function setMinimized(item,value){
  if(value===Boolean(item.minimized))minimizedPreviews.delete(item.id);
  else minimizedPreviews.set(item.id,value);
 }
 const taskbarLayer=el("all-taskbar");
 const draftOrders=new Map(),appliedOrders=new Map();
 let draggedIcon=null,applyingOrder=false,suppressTaskbarClick=false;
 function validOrder(orders,screen){
  const bar=screen.taskbarPreview,order=orders.get(screen.id);
  if(!order||!bar)return null;
  if(bar.buttons.some((btn,i)=>btn.name!==order.original[i])||bar.buttons.length!==order.original.length){
   orders.delete(screen.id);
   return null;
  }
  return order;
 }
 function displayedBar(screen){
  const bar=screen.taskbarPreview;
  const order=validOrder(draftOrders,screen)||validOrder(appliedOrders,screen);
  return order?{...bar,buttons:bar.buttons.map((slot,i)=>({...slot,name:order.names[i]}))}:bar;
 }
 window.captureLayoutTaskbar=memberIds=>{
  if(!screens.some(screen=>screen.taskbarPreview))return undefined;
  return screens.flatMap(screen=>{
   const bar=displayedBar(screen);
   const seen=new Set();
   return (bar?.buttons||[]).flatMap(button=>{
    const item=taskbarWindow(button.name);
    if(!item||!memberIds.has(item.id)||seen.has(item.id))return [];
    seen.add(item.id);
    const title=Array.from(item.title.replace(/[\x00-\x1f]/g," ").trim()).slice(0,512).join("")||"窗口";
    return [{id:item.id,screenId:screen.id,title}];
   });
  });
 };
 function endIconDrag(){
  if(!draggedIcon)return;
  const {source,target,pointer,moved}=draggedIcon;
  draggedIcon=null;
  suppressTaskbarClick=moved;
  source.classList.remove("taskbar-drag-source");
  source.style.removeProperty("transform");
  target?.cell.classList.remove("taskbar-drop-target");
  target?.cell.style.removeProperty("transform");
  taskbarLayer.classList.remove("is-reordering");
  if(source.hasPointerCapture(pointer))source.releasePointerCapture(pointer);
 }
 taskbarLayer.addEventListener("pointerdown",event=>{
  if(!event.isPrimary||event.button!==0||draggedIcon||applyingOrder)return;
  suppressTaskbarClick=false;
  const cell=event.target.closest("[data-taskbar-name]");
  if(!cell)return;
  const slots=[...taskbarLayer.querySelectorAll("[data-taskbar-name]")].map(icon=>({cell:icon,box:icon.getBoundingClientRect()}));
  const order=previewScreen.taskbarPreview.buttons.map(button=>button.name);
  draggedIcon={source:cell,box:cell.getBoundingClientRect(),screen:previewScreen.id,pointer:event.pointerId,
   x:event.clientX,y:event.clientY,slots,order,moved:false,target:null};
  cell.setPointerCapture(event.pointerId);
 });
 function positionTaskbarDrag(event){
  const drag=draggedIcon;
  if(!drag||drag.pointer!==event.pointerId)return;
  const dx=event.clientX-drag.x,dy=event.clientY-drag.y;
  if(!drag.moved&&Math.hypot(dx,dy)<4)return;
  if(!drag.moved){
   drag.moved=true;
   drag.source.classList.add("taskbar-drag-source");
   taskbarLayer.classList.add("is-reordering");
  }
  drag.source.style.transform=`translate(${dx}px,${dy}px)`;
  // Hit-test the original slots so an icon moving out of the way cannot steal the target.
  const hit=drag.slots.find(({box})=>event.clientX>=box.left&&event.clientX<box.right
   &&event.clientY>=box.top&&event.clientY<box.bottom);
  const target=hit&&hit.cell!==drag.source?hit:null;
  if(drag.target===target)return drag;
  drag.target?.cell.classList.remove("taskbar-drop-target");
  drag.target?.cell.style.removeProperty("transform");
  drag.target=target;
  if(target){
   target.cell.classList.add("taskbar-drop-target");
   target.cell.style.transform=`translate(${drag.box.left-target.box.left}px,${drag.box.top-target.box.top}px)`;
  }
  return drag;
 }
 taskbarLayer.addEventListener("pointermove",positionTaskbarDrag);
 taskbarLayer.addEventListener("click",event=>{
  if(suppressTaskbarClick&&event.detail){suppressTaskbarClick=false;event.stopImmediatePropagation();}
 },true);
 function cancelTaskbarDrag(event){
  if(draggedIcon?.pointer===event.pointerId){endIconDrag();render();}
 }
 taskbarLayer.addEventListener("pointercancel",cancelTaskbarDrag);
 taskbarLayer.addEventListener("lostpointercapture",cancelTaskbarDrag);
 function resetTaskbarDrag(){if(draggedIcon){endIconDrag();render();}}
 window.addEventListener("blur",resetTaskbarDrag);
 window.addEventListener("resize",resetTaskbarDrag);
 document.addEventListener("scroll",resetTaskbarDrag,true);
 document.addEventListener("keydown",event=>{
  if(event.key==="Escape"&&draggedIcon){event.preventDefault();endIconDrag();render();}
 });
 taskbarLayer.addEventListener("pointerup",event=>{
  if(draggedIcon?.pointer!==event.pointerId)return;
  const drag=positionTaskbarDrag(event),screen=previewScreen;
  endIconDrag();
  if(!drag?.target||drag.screen!==screen.id){render();return;}
  const source=drag.source.dataset.taskbarName,target=drag.target.cell.dataset.taskbarName;
  const bar=displayedBar(screen),names=bar.buttons.map(button=>button.name);
  if([source,target].some(name=>names.filter(value=>value===name).length!==1)){
   render();
   return;
  }
  const a=names.indexOf(source),b=names.indexOf(target);
  [names[a],names[b]]=[names[b],names[a]];
  const original=screen.taskbarPreview.buttons.map(button=>button.name);
  const applied=validOrder(appliedOrders,screen)?.names||original;
  if(names.every((name,i)=>name===applied[i]))draftOrders.delete(screen.id);
  else draftOrders.set(screen.id,{original,names});

  render();
 });
 const world={}; const itemRefs=new Map();
 let orderedScreens=[],screenSignature=""; const listGroups=new Map();
 let gesture=null,snapEnabled=true;
 const geometryEditor=createWindowGeometryEditor({
  prefix:"all-label",errorId:"all-error",
  canEdit:item=>available()&&participatesInLayout(item),readDraft:item=>item.draft,
  onSelect:item=>{finish(true);select(item);},
  onCommit(item,draft,parsed,original,unit){
   item.draft=unit===displayUnit?draft:parsed.valid?draftOf(parsed.data):original;
   const previous=parseDraft(original,unit);
   constrainDraft(item,previous.valid?previous.data:item.value);
  },
  onRender(){renderList();renderTarget();render();},
  onFinish(cancel){sayCurrent(cancel?"已取消数值编辑。":"已更新数值草稿。");}
 });
 const {finishEditing,editorValidation}=geometryEditor;
 document.addEventListener("pointerdown",event=>{
  if(geometryEditor.editing&&!geometryEditor.editing.node.contains(event.target))finishEditing();
 },true);

 const labels={x:"X",y:"Y",width:"宽度",height:"高度"};
 const place=(node,v)=>{node.style.left=(v.x-world.x)/world.width*100+"%";node.style.top=(v.y-world.y)/world.height*100+"%";node.style.width=v.width/world.width*100+"%";node.style.height=v.height/world.height*100+"%";};
 function toggleParticipation(item){
  if(!ready||busy)return;
  finish(true);finishEditing(true);
  const excluded=participatesInLayout(item);
  if(excluded)excludedLayoutWindows.add(item.id);else excludedLayoutWindows.delete(item.id);
  render();
  if(excluded)buttons.get(item.id)?.focus({preventScroll:true});
 }

 function select(item){if(geometryEditor.editing&&geometryEditor.editing.item!==item)finishEditing();selectedId=item.id;bringWindowForward(item.id);
  const value=parseDraft(item.draft);const v=value.valid?value.data:item.value;
  const best=screenMembership(v).screen;
  if(best&&intersection(previewScreen,v)===0)previewScreen=best;renderScreenSwitch();renderList();renderTarget();sayCurrent("");render();}
 function intersection(s,v){return Math.max(0,Math.min(s.x+s.width,v.x+v.width)-Math.max(s.x,v.x))*Math.max(0,Math.min(s.y+s.height,v.y+v.height)-Math.max(s.y,v.y));}
 function fullscreenRestore(item){
  const preview=fullscreenPreviews.get(item.id);
  if(preview){
   if(!preview.full){
    if(!item.maximized&&!item.restoreMaximized)fullscreenPreviews.delete(item.id);
    return null;
   }
   const {valid,data}=parseDraft(item.draft);
   if(valid&&keys.every(key=>data[key]===preview.full[key]))return preview.restore;
   fullscreenPreviews.set(item.id,{full:null});
   return null;
  }
  return (item.maximized||item.restoreMaximized)&&!changed(item)?item.normalValue:null;
 }
 function toggleFullscreen(item){
  if(!available()||!participatesInLayout(item)||item.canResize===false)return;
  finish(true);finishEditing();
  const previous=parseDraft(item.draft);
  if(!previous.valid)return;
  const restore=fullscreenRestore(item);
  if(restore){
   item.draft=draftOf(constrainWindowGeometry(item,restore));
   fullscreenPreviews.set(item.id,{full:null});
  }else{
   const area=previewScreen.work||previewScreen;
   const full=constrainWindowGeometry(item,area);
   item.draft=draftOf(full);
   fullscreenPreviews.set(item.id,{restore:previous.data,full});
  }
  select(item);
  sayCurrent(restore?"已预览还原，点击应用后生效。":"已预览全屏，点击应用后生效。");
 }
 function screenMembership(value){
  const intersecting=orderedScreens.map(screen=>({screen,area:intersection(screen,value)})).filter(entry=>entry.area>0);
  intersecting.sort((a,b)=>b.area-a.area);
  return {screen:intersecting[0]?.screen||null,crossing:intersecting.length>1,names:intersecting.map(entry=>entry.screen.name)};
 }

 function renderGroups(empty){
  const members=new Map([...listGroups.keys()].map(id=>[id,[]]));
  for(const item of windows){
   const parsed=parseDraft(item.draft),membership=screenMembership(parsed.valid?parsed.data:item.value),button=buttons.get(item.id);
   members.get(membership.screen?.id||"outside").push(button);
   button.querySelector(".all-cross-screen").hidden=!membership.crossing;
   button.title=item.title+(membership.crossing?"\n跨屏："+membership.names.join("、"):"");
  }
  for(const [id,group] of listGroups){
   const desired=members.get(id),focused=document.activeElement;
   // 仅在归属或顺序变化时移动原按钮，保留选择状态和键盘焦点。
   desired.forEach((button,index)=>{if(group.list.children[index]!==button)group.list.insertBefore(button,group.list.children[index]||null);});
   if(focused?.classList.contains("all-list-button")&&document.activeElement!==focused)focused.focus({preventScroll:true});
   group.empty.hidden=desired.length>0&&!empty;
   group.empty.textContent=!ready?"无法读取窗口列表":"暂无窗口";
   group.section.hidden=id==="outside"&&(empty||desired.length===0);
   group.section.dataset.current=String(id===previewScreen.id);
  }
  const container=el("all-window-list"),focused=document.activeElement;
  const order=board.dataset.fixedGroupOrder==="true"
   ? [...orderedScreens.map(screen=>screen.id),"outside"]
   : [previewScreen.id,...orderedScreens.filter(screen=>screen.id!==previewScreen.id).map(screen=>screen.id),"outside"];
  order.forEach((id,index)=>{const section=listGroups.get(id).section;if(container.children[index]!==section)container.insertBefore(section,container.children[index]||null);});
  // DOM 与视觉顺序一致；开发页固定分组，避免选中其他屏幕时移动操作目标。
  if(focused?.classList.contains("all-list-button")&&document.activeElement!==focused)focused.focus({preventScroll:true});
 }
 for(const [target,source] of [["all-show-taskbar","show-taskbar"],["all-avoid-taskbar","avoid-taskbar"],["all-prevent-overflow","prevent-overflow"]]){
  el(target).addEventListener("change",()=>{el(source).checked=el(target).checked;el(source).dispatchEvent(new Event("change",{bubbles:true}));render();});
 }
 el("all-unit-toggle").addEventListener("click",async()=>{
  finish(true);finishEditing();await switchDisplayUnit(displayUnit==="px"?"percent":"px",activeFeedback());
  render();
 });
 el("all-snap").addEventListener("change",()=>{snapEnabled=el("all-snap").checked;});
 el("all-save").addEventListener("click",()=>{finish(true);finishEditing();window.dispatchEvent(new Event("save-all-layout"));render();});
 el("save-dialog").addEventListener("close",()=>{if(location.hash==="#all"){render();}});
 const zonePopup=document.createElement("div");
 zonePopup.className="layout-zone-popup";
 zonePopup.setAttribute("popover","auto");
 zonePopup.setAttribute("role","group");
 zonePopup.setAttribute("aria-label","预制布局");
 const popupTitle=document.createElement("strong");
 popupTitle.textContent="预制布局";
 const popupGroups=document.createElement("div");
 popupGroups.className="layout-zone-groups";
 zonePopup.append(popupTitle,popupGroups);
 document.body.append(zonePopup);
 function canUseZones(item){
  return available()&&participatesInLayout(item)&&previewScreen&&
   ![item.boundaryScreenId,item.avoidTaskbarScreenId].some(id=>id&&id!==previewScreen.id);
 }
 // 分区坐标依次为名称、起始列、起始行、跨列数、跨行数；示意图与窗口草稿共用。
 const templates = [
  {name:"左右分屏", columns:2, rows:1, zones:[["左半屏",0,0],["右半屏",1,0]]},
  {name:"左窄右宽", columns:3, rows:1, zones:[["左侧辅区",0,0],["右侧主区",1,0,2]]},
  {name:"左宽右窄", columns:3, rows:1, zones:[["左侧主区",0,0,2],["右侧辅区",2,0]]},
  {name:"三列均分", columns:3, rows:1, zones:[["左列",0,0],["中列",1,0],["右列",2,0]]},
  {name:"上下分屏", columns:1, rows:2, zones:[["上半屏",0,0],["下半屏",0,1]]},
  {name:"三行均分", columns:1, rows:3, zones:[["上行",0,0],["中行",0,1],["下行",0,2]]},
  {name:"四分屏", columns:2, rows:2, zones:[["左上",0,0],["右上",1,0],["左下",0,1],["右下",1,1]]},
  {name:"左一右二", columns:2, rows:2, zones:[["左侧",0,0,1,2],["右上",1,0],["右下",1,1]]},
  {name:"左二右一", columns:2, rows:2, zones:[["左上",0,0],["左下",0,1],["右侧",1,0,1,2]]},
 ];
 for(const {name, columns, rows, zones} of templates){
  const group=document.createElement("div");
  group.className="layout-zone-group";
  const diagram=document.createElement("div");
  diagram.className="layout-zone-diagram";
  diagram.style.gridTemplateColumns="repeat("+columns+", 1fr)";
  diagram.style.gridTemplateRows="repeat("+rows+", 1fr)";
  const label=document.createElement("span");
  label.textContent=name;
  group.append(diagram,label);
  popupGroups.append(group);
  zones.forEach(([zone,col,row,colSpan=1,rowSpan=1])=>{
   const button=document.createElement("button");
   button.type="button";
   button.title="将选中窗口放到"+name+"的"+zone;
   button.setAttribute("aria-label",button.title);
   button.style.gridColumn=(col+1)+" / span "+colSpan;
   button.style.gridRow=(row+1)+" / span "+rowSpan;
   diagram.append(button);
   button.addEventListener("click",()=>{
    const item=current();
    zonePopup.hidePopover();
    if(!canUseZones(item))return;
    setMinimized(item,false);
    finish(true);finishEditing();
    const area=(item.avoidTaskbarScreenId && previewScreen.work)||previewScreen;
    const x=Math.round(col*area.width/columns),y=Math.round(row*area.height/rows);
    item.draft=draftOf({x:area.x+x,y:area.y+y,width:Math.round((col+colSpan)*area.width/columns)-x,height:Math.round((row+rowSpan)*area.height/rows)-y});
    constrainDraft(item);
    renderList();renderTarget();render();
    sayCurrent("已预览"+zone+"，点击应用后生效。");
   });
  });
 }
 function openZonePopup(event,item){
  if(event.target.closest("input,button")||!available()||!participatesInLayout(item))return;
  event.preventDefault();
  finish(true);finishEditing();select(item);
  if(!canUseZones(item)){el("all-error").textContent="请切换到选中窗口所限制的显示器。";return;}
  zonePopup.showPopover();
  const rect=zonePopup.getBoundingClientRect();
  zonePopup.style.left=Math.max(8,Math.min(event.clientX,innerWidth-rect.width-8))+"px";
  zonePopup.style.top=Math.max(8,Math.min(event.clientY,innerHeight-rect.height-8))+"px";
  zonePopup.querySelector("button").focus({preventScroll:true});
 }
 function syncInventory(){
  const signature=JSON.stringify(screens.map(({taskbarPreview,...screen})=>screen));
  if(signature!==screenSignature){
   screenSignature=signature;orderedScreens=[...screens].sort((a,b)=>Number(b.primary)-Number(a.primary));
   el("all-screens").replaceChildren();el("all-window-list").replaceChildren();listGroups.clear();
 for(const screen of orderedScreens){
  const button=document.createElement("button");button.type="button";button.dataset.screenId=screen.id;button.textContent=screen.name+" · "+screen.width+" × "+screen.height;button.setAttribute("aria-controls","all-desktop");
  button.addEventListener("click",()=>{finish(true);previewScreen=screens.find(item=>item.id===screen.id)||screen;renderScreenSwitch();renderTarget();render();});el("all-screens").append(button);
 } for(const screen of [...orderedScreens,{id:"outside",name:"屏幕外"}]){
  const section=document.createElement("section");section.className="all-screen-group";section.dataset.screenGroup=screen.id;
  const heading=document.createElement("h3");heading.id="all-group-"+screen.id;heading.textContent=screen.name;section.setAttribute("aria-labelledby",heading.id);
  const list=document.createElement("div");list.className="all-screen-window-list";
  const empty=document.createElement("p");empty.className="all-group-empty";empty.textContent="暂无窗口";
  section.append(heading,list,empty);el("all-window-list").append(section);listGroups.set(screen.id,{section,list,empty});
 }
  }
  for(const [id,node] of nodes){if(!windows.some(w=>w.id===id)){node.remove();minimizedPreviews.delete(id);fullscreenPreviews.delete(id);buttons.get(id)?.remove();nodes.delete(id);buttons.delete(id);}}
 windows.forEach(item=>{
  if(nodes.has(item.id)&&itemRefs.get(item.id)===item)return;
  nodes.get(item.id)?.remove();buttons.get(item.id)?.remove();itemRefs.set(item.id,item);
  const node=document.createElement("div");node.className="all-window";node.dataset.id=item.id;node.tabIndex=0;node.setAttribute("role","group");node.setAttribute("aria-label",item.title+"，双击或按 Enter 编辑数值，方向键移动，Alt 加方向键缩放");node.setAttribute("aria-keyshortcuts","Enter F2");node.title=item.title;
  const head=document.createElement("div");head.className="all-window-head";
  const dots=document.createElement("span");dots.className="all-window-dots";dots.setAttribute("aria-hidden","true");for(let i=0;i<3;i++)dots.append(document.createElement("i"));head.append(dots);
  const name=document.createElement("span");name.className="all-window-name";const suffix=" — "+item.app;name.textContent=item.title.endsWith(suffix)?item.title.slice(0,-suffix.length):item.title;name.title=item.title;head.append(name);
  const minimize=document.createElement("button");
  minimize.type="button";minimize.className="all-minimize-preview";
  minimize.textContent="−";minimize.title="最小化示意窗口";minimize.setAttribute("aria-label",minimize.title);
  minimize.addEventListener("click",event=>{
   event.stopPropagation();
   finish(true);finishEditing();
   setMinimized(item,true);
   render();buttons.get(item.id).focus({preventScroll:true});
  });
  const fullscreen=document.createElement("button");
  fullscreen.type="button";fullscreen.className="all-fullscreen-preview";
  fullscreen.addEventListener("click",event=>{event.stopPropagation();toggleFullscreen(item);});
  const participation=document.createElement("button");participation.type="button";participation.className="all-participation";
  participation.addEventListener("pointerdown",event=>event.stopPropagation());
  participation.addEventListener("dblclick",event=>event.stopPropagation());
  participation.addEventListener("click",event=>{event.stopPropagation();toggleParticipation(item);});
  const controls=document.createElement("div");controls.className="all-window-controls";
  controls.append(minimize,fullscreen,participation);head.append(controls);
  const parameters=document.createElement("dl");parameters.className="all-window-parameters";parameters.setAttribute("aria-label","位置与尺寸");
  for(const [key,label] of [["x","X"],["y","Y"],["width","宽度"],["height","高度"]]){const pair=document.createElement("div"),term=document.createElement("dt"),value=document.createElement("dd");term.textContent=label;value.dataset.parameter=key;pair.append(term,value);parameters.append(pair);}
  node.append(head,parameters);
  geometryEditor.bind(item,node);
  node.addEventListener("contextmenu",event=>openZonePopup(event,item));
  if(item.canResize!==false)for(const mode of ["n","s","e","w","nw","ne","sw","se"]){const handle=document.createElement("span");handle.className="all-handle";handle.dataset.mode=mode;handle.setAttribute("aria-hidden","true");node.append(handle);}
  board.append(node);nodes.set(item.id,node);
  const button=document.createElement("button");button.type="button";button.className="all-list-button";button.title=item.title;const icon=document.createElement("span");icon.className="program-icon";renderProgramIcon(icon,item);button.append(icon);const title=document.createElement("span");title.textContent=item.title;button.append(title);button.dataset.windowId=item.id;const badge=document.createElement("small");badge.className="all-cross-screen";badge.textContent="跨屏";badge.hidden=true;button.append(badge);button.addEventListener("click",()=>{
   if(isMinimized(item)){
    const restore=fullscreenRestore(item);
    setMinimized(item,false);
    if(restore&&!fullscreenPreviews.has(item.id)){
     const screen=screenMembership(restore).screen||previewScreen;
     const full=screen.work||screen;
     fullscreenPreviews.set(item.id,{restore,full});
     item.draft=draftOf(full);
    }
   }
   select(item);
  });buttons.set(item.id,button);
  button.addEventListener("click",()=>{if(!participatesInLayout(item))toggleParticipation(item);});
  const status=document.createElement("small");status.className="all-excluded-status";status.textContent="已排除 · 点击加入";status.hidden=true;button.append(status);
  node.addEventListener("focus",()=>{if(participatesInLayout(item)&&selectedId!==item.id)select(item);});
  node.addEventListener("pointerdown",event=>{
   if(event.target.closest("input,button,[data-parameter]")||!participatesInLayout(item)||(geometryEditor.editing?.item===item&&event.target.closest(".all-window-parameters")))return;
   if(geometryEditor.editing)finishEditing();
   if(event.button!==0||!event.isPrimary||!available()||gesture)return;
   select(item);const parsed=parseDraft(item.draft);if(!parsed.valid)return;
   event.preventDefault();node.focus({preventScroll:true});
   gesture={item,draft:{...item.draft},start:parsed.data,x:event.clientX,y:event.clientY,rect:board.getBoundingClientRect(),screen:{...world},mode:event.target.closest("[data-mode]")?.dataset.mode||"move",pointer:event.pointerId};
   node.setPointerCapture(event.pointerId);
  });
  node.addEventListener("keydown",event=>{
   if(event.target.closest("input,button")||!participatesInLayout(item))return;
   const delta={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[event.key];
   if(!delta||!available()||gesture||event.ctrlKey||event.metaKey||(event.altKey&&item.canResize===false))return;
   event.preventDefault();select(item);const parsed=parseDraft(item.draft);if(!parsed.valid)return;
   const step=event.shiftKey?10:1,mode=event.altKey?"se":"move";
   write(item,safe(item,WindowDrag.geometry(parsed.data,mode,delta[0]*step,delta[1]*step),mode),item.draft,parsed.data);
   sayCurrent("已调整草稿，应用后生效。");
  });
 });
 }

 function safe(item,value,mode){
  const screen=boundaryScreen(item),previous=parseDraft(item.draft);
  if(screen&&!insideScreen(previous.data,screen))return value;
  if(screen&&item.canResize===false)return constrainWindowGeometry(item,value);
  const bounded=screen?WindowDrag.containOnScreen(value,screen,mode):WindowDrag.keepOnScreen(value,world,24*world.width/Math.max(1,board.clientWidth),24*world.height/Math.max(1,board.clientHeight));
  return item.canResize===false?constrainWindowGeometry(item,bounded):avoidTaskbarGeometry(item,bounded);
 }
 function write(item,value,original,start){
  item.draft=Object.fromEntries(keys.map(k=>[k,value[k]===start[k]?original[k]:UnitMath.format(value[k],k,displayUnit,primaryScreen)]));renderTarget();render();
 }
 function finish(cancel=false){if(!gesture)return;const saved=gesture;gesture=null;if(nodes.get(saved.item.id).hasPointerCapture(saved.pointer))nodes.get(saved.item.id).releasePointerCapture(saved.pointer);if(cancel){saved.item.draft={...saved.draft};renderTarget();render();}sayCurrent(cancel?"已撤回本次拖动。":"已调整草稿，应用后生效。");}
 board.addEventListener("pointermove",event=>{
  if(!gesture||event.pointerId!==gesture.pointer)return;
  const g=gesture;if(!available()||g.screen.id!==previewScreen.id){finish(true);return;}
  const dx=event.clientX-g.x,dy=event.clientY-g.y;if(Math.hypot(dx,dy)<3)return;
  let value=WindowDrag.geometry(g.start,g.mode,dx*g.screen.width/g.rect.width,dy*g.screen.height/g.rect.height);
  if(snapEnabled&&g.mode==="move"){
   const peers=windows.filter(item=>item!==g.item&&participatesInLayout(item)).map(item=>parseDraft(item.draft)).filter(parsed=>parsed.valid&&intersection(g.screen,parsed.data)>0).map(parsed=>parsed.data);
   value=WindowDrag.snapToWindows(value,g.screen,peers,8*g.screen.width/g.rect.width,8*g.screen.height/g.rect.height);
  }
  write(g.item,safe(g.item,value,g.mode),g.draft,g.start);
 });
 board.addEventListener("pointerup",()=>finish());board.addEventListener("pointercancel",()=>finish(true));board.addEventListener("lostpointercapture",()=>finish(true));
 window.addEventListener("blur",()=>finish(true));window.addEventListener("resize",()=>finish(true));document.addEventListener("scroll",()=>finish(true),true);
 document.addEventListener("keydown",event=>{if(gesture&&(event.key==="Escape"||event.key==="Tab")){if(event.key==="Escape")event.preventDefault();finish(true);}},true);
 document.addEventListener("change",()=>finish(true),true);
 function previewChange(item,parsed,includeUnchanged=false){
  if(!parsed.valid)return null;
  const restore=fullscreenRestore(item);
  const minimized=isMinimized(item);
  const maximized=Boolean(restore);
  if(!includeUnchanged&&minimized===Boolean(item.minimized)&&maximized===Boolean(item.maximized||item.restoreMaximized)
     &&keys.every(key=>parsed.data[key]===item.value[key]))return null;
  const showState=minimized?(maximized?"minimizedMaximized":"minimized"):(maximized?"maximized":"normal");
  return {...(restore||parsed.data),showState};
 }
 function pendingWindowStack(){
  const members=windows.filter(item=>participatesInLayout(item)&&!isMinimized(item));
  const live=members.map(item=>item.id).reverse();
  const ids=captureWindowOrder().filter(id=>live.includes(id));
  return ids.some((id,index)=>id!==live[index]);
 }
 function shouldCloseExcluded(){
  return el("close-other-windows").checked&&excludedLayoutWindows.size>0;
 }
 el("close-other-windows").addEventListener("change",render);
 el("all-apply").addEventListener("click",async()=>{
  sayCurrent("");
  if(applyingOrder||busy){sayCurrent("正在应用，请稍候。");return;}
  if(!ready||!previewScreen||!primaryScreen){sayCurrent("尚未读取到可用的屏幕和窗口。",true);return;}
  const screenId=previewScreen.id;
  finishEditing();
  const members=windows.filter(participatesInLayout);
  const invalid=members.find(item=>!parseDraft(item.draft).valid);
  if(invalid){sayCurrent("请先修正“"+invalid.title+"”的窗口数值。",true);return;}
  const order=validOrder(draftOrders,previewScreen);
  const changes=members.map(item=>({item,request:previewChange(item,parseDraft(item.draft))})).filter(entry=>entry.request);
  const stack=orderSnapshot().filter(entry=>members.some(item=>item.id===entry.id&&!isMinimized(item)));
  const stackChanged=pendingWindowStack();
  if(!changes.length&&!stackChanged&&!order&&!shouldCloseExcluded()){
   showConnection("");
   sayCurrent(members.length?"没有待应用的更改。":"没有参与布局的窗口。");
   return;
  }
  if(shouldCloseExcluded()){
   const closeIds=[...excludedLayoutWindows];
   let completed=false;
   await action(async()=>{
    if(!await confirmClosingOtherWindows(true))return;
    if(document.body.classList.contains("browser-dev")){
     showConnection("");
     sayCurrent("已确认预览。请在桌面版应用布局并关闭其他窗口。");
     return;
    }
    const rules=members.map(item=>{
     const {showState,...value}=previewChange(item,parseDraft(item.draft),true);
     return {...ruleSnapshot(item,value),showState};
    });
    const result=await api("apply_preview_and_close",rules,stack,closeIds);
    for(const entry of result.results||[]){
     if(!entry.ok)continue;
     const item=windows.find(window=>window.id===entry.id);
     if(!item)continue;
     if(entry.value)item.draft=draftOf(entry.value);
     minimizedPreviews.delete(entry.id);
     fullscreenPreviews.delete(entry.id);
    }
    previewRaisedWindows=previewRaisedWindows.filter(id=>!stack.some(entry=>entry.id===id));
    await refreshAfterOperation(result,sayCurrent,rules);
    completed=!result.failed;
   },sayCurrent);
   if(!completed)return;
  }else if((changes.length||stackChanged)&&document.body.classList.contains("browser-dev")){
   showConnection("");
   sayCurrent("预览已保留。请在桌面版点击「应用」来调整真实窗口。");
  }else if(changes.length||stackChanged)await action(async()=>{
   const failures=[];
   for(const {item,request} of changes){
    try{
     const actual=await api("apply_window",item.id,request);
     replaceWindow(actual);
     minimizedPreviews.delete(item.id);
     fullscreenPreviews.delete(item.id);
    }catch(error){failures.push(item.title+"："+error.message);}
   }
   renderTarget();
   if(failures.length)throw Error(failures.join("；"));
   if(stack.length>1){
    await api("reorder",stack);
    const inventory=await api("list_windows");
    previewRaisedWindows=previewRaisedWindows.filter(id=>!stack.some(entry=>entry.id===id));
    mergeInventory(inventory);
    renderAll();
   }
   showConnection("");
   sayCurrent("已按位置预览应用窗口布局。");
  },sayCurrent);
  if(order){
   applyingOrder=true;
   render();
   try{
    if(document.body.classList.contains("browser-dev")){
     appliedOrders.set(screenId,order);
    }else{

     const actual=await api("apply_taskbar_order",screenId,order.original,order.names);
     const screen=screens.find(s=>s.id===screenId);
     if(screen)screen.taskbarPreview=actual;
     if(previewScreen.id===screenId)previewScreen.taskbarPreview=actual;
    }
    draftOrders.delete(screenId);
   }catch(error){console.warn("任务栏排序应用失败",error);}
   finally{applyingOrder=false;render();}
  }
 });

 function render(){
  if(!primaryScreen||!previewScreen){el("all-save").disabled=true;return;}
  syncInventory();
  const notice=el("all-unit-feedback");
  if(!el("unit-feedback").hidden&&windows.every(item=>parseDraft(item.draft).valid))el("unit-feedback").hidden=true;
  notice.textContent=[el("unit-feedback").hidden?"":el("unit-feedback").textContent,($("unit-storage-warning").hidden?"":$("unit-storage-warning").textContent)].filter(Boolean).join(" ");
  notice.hidden=!notice.textContent;
  const percent=displayUnit==="percent",unitButton=el("all-unit-toggle");
  unitButton.setAttribute("aria-pressed",String(percent));
  unitButton.title="当前："+(percent?"百分比，点击切换为像素":"像素，点击切换为百分比");
  unitButton.querySelectorAll("[data-unit]").forEach(label=>label.dataset.active=String(label.dataset.unit===displayUnit));
  Object.assign(world,previewScreen);board.style.aspectRatio=world.width+"/"+world.height;board.setAttribute("aria-label",previewScreen.name+"上的全部窗口");
  el("all-screens").querySelectorAll("button").forEach(button=>button.setAttribute("aria-pressed",String(button.dataset.screenId===previewScreen.id)));
  const active=available(),empty=!windows.length||!ready;
  for(const item of windows){const parsed=parseDraft(item.draft),node=nodes.get(item.id),button=buttons.get(item.id);const value=parsed.valid?parsed.data:item.value;node.hidden=empty||isMinimized(item)||intersection(previewScreen,value)===0;button.hidden=empty;node.setAttribute("aria-disabled",String(!active));button.disabled=!active;node.style.zIndex=String(windowOrder.indexOf(item.id)+1);node.dataset.selected=String(item.id===selectedId);button.setAttribute("aria-pressed",String(item.id===selectedId));place(node,value);
   geometryEditor.renderFields(item,node,value,parsed.errors);
   if(geometryEditor.editing?.item!==item){
    const summary=[...node.querySelectorAll("[data-parameter]")].map(field=>field.previousElementSibling.textContent+"："+field.textContent);
    node.title=item.title+"\n"+summary.join("；")+"\n双击修改数值";
   }
  }
  renderGroups(empty);
  for(const item of windows){
   const excluded=!participatesInLayout(item),node=nodes.get(item.id),button=buttons.get(item.id),toggle=node.querySelector(".all-participation");
   node.dataset.excluded=button.dataset.excluded=String(excluded);
   node.style.zIndex=String(excluded?0:windowOrder.indexOf(item.id)+1);
   node.setAttribute("aria-disabled",String(!active));
   node.setAttribute("aria-label",item.title+(excluded?"，已排除布局":item.canResize===false?
    "，固定大小，方向键移动":"，双击或按 Enter 编辑数值，方向键移动，Alt 加方向键缩放"));
   if(excluded){node.hidden=true;node.title=item.title+"\n已排除布局，点击右侧条目重新加入";}
   toggle.textContent="×";toggle.disabled=!active;
   toggle.title="排除布局（勾选关闭其他窗口后，应用时可关闭）";
   toggle.setAttribute("aria-label","排除布局："+item.title);
   const minimized=isMinimized(item);
   const status=button.querySelector(".all-excluded-status");
   status.textContent=excluded?"已排除 · 点击加入":"已最小化 · 点击恢复";
   status.hidden=!excluded&&!minimized;
   node.querySelector(".all-minimize-preview").disabled=!active;
   const fullscreen=node.querySelector(".all-fullscreen-preview"),canRestore=Boolean(fullscreenRestore(item));
   fullscreen.textContent=canRestore?"❐":"□";
   fullscreen.title=item.canResize===false?"此窗口大小固定":canRestore?"还原示意窗口":"全屏预览";
   fullscreen.setAttribute("aria-label",fullscreen.title+"："+item.title);
   fullscreen.disabled=!active||item.canResize===false||!parseDraft(item.draft).valid;
   button.setAttribute("aria-label",item.title+(excluded?"，已排除，点击重新加入布局":""));

  }
  const item=current();
  for(const [target,source] of [["all-show-taskbar","show-taskbar"],["all-avoid-taskbar","avoid-taskbar"],["all-prevent-overflow","prevent-overflow"]]){el(target).checked=el(source).checked;el(target).disabled=source==="show-taskbar"?false:!active;}
  const taskbar=el("all-taskbar");
  taskbar.style.zIndex=String(windowOrder.length+1);
  if(draggedIcon){
   const buttons=previewScreen.taskbarPreview?.buttons||[];
   if(draggedIcon.screen!==previewScreen.id||!el("all-show-taskbar").checked||
    buttons.length!==draggedIcon.order.length||buttons.some((button,i)=>button.name!==draggedIcon.order[i]))endIconDrag();
  }
  if(!draggedIcon)renderTaskbar(taskbar,{...previewScreen,taskbarPreview:displayedBar(previewScreen)},id=>{
   const button=buttons.get(id);
   if(button&&!button.disabled){button.click();button.focus({preventScroll:true});}
  },el("all-show-taskbar").checked,true,participatesInLayout);
  syncTaskbarSelection(taskbar, selectedId);
  syncTaskbarExtension(board.parentElement,previewScreen,!taskbar.hidden);
  const parsed=geometryEditor.editing?editorValidation():parseDraft(item?.draft);
  const members=windows.filter(participatesInLayout),invalidOther=members.find(other=>other!==item&&!parseDraft(other.draft).valid);
  const currentIncluded=participatesInLayout(item);
  el("all-save").disabled=!active||!members.length||(currentIncluded&&!parsed.valid)||Boolean(invalidOther);
  el("all-error").textContent=active?((currentIncluded?Object.entries(parsed.errors).map(([key,error])=>labels[key]+"："+error).join("；"):"")||(invalidOther?"请先修正“"+invalidOther.title+"”的数值，再保存批量布局。":"")):"";
  el("all-apply").setAttribute("aria-busy",String(busy||applyingOrder));
 }
 window.addEventListener("window-stack-change",()=>render());
 window.addEventListener("window-geometry-change",()=>render());
 window.addEventListener("hashchange",()=>{finish(true);finishEditing();render();});render();
});
