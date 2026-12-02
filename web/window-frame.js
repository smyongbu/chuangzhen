"use strict";
(()=>{
  function update(maximized){
    document.body.classList.toggle("host-maximized",maximized);
    const button=$("window-maximize");
    button.setAttribute("aria-label",maximized?"还原":"最大化");button.title=maximized?"还原":"最大化";
    button.querySelector(".maximize-icon").hidden=maximized;
    button.querySelector(".restore-icon").hidden=!maximized;
  }
  async function control(action){
    try{
      const data=await api("window_action",action);
      if(action==="maximize"&&typeof data?.maximized==="boolean")update(data.maximized);
    }catch(error){showConnection(error.message,true);}
  }
  $("window-minimize").addEventListener("click",()=>control("minimize"));
  $("window-maximize").addEventListener("click",()=>control("maximize"));
  const closeDialog=$("close-window-dialog"),hide=$("close-window-hide"),remember=$("close-window-remember");
  let choosingClose=false;
  $("window-close").addEventListener("click",async()=>{
    if(choosingClose||closeDialog.open)return;
    choosingClose=true;
    try{
      const {closeBehavior,trayAvailable}=await api("window_action","close");
      if(closeBehavior==="hide"||closeBehavior==="exit"){
        await control("close-"+closeBehavior);
        return;
      }
      hide.disabled=!trayAvailable;
      hide.checked=trayAvailable;
      $("close-window-exit").checked=!trayAvailable;
      remember.checked=false;
      closeDialog.showModal();
    }catch(error){showConnection(error.message,true);}
    finally{choosingClose=false;}
  });
  closeDialog.querySelector("form").addEventListener("submit",async event=>{
    if(event.submitter?.value!=="confirm")return;
    choosingClose=true;
    try{await control("close-"+(hide.checked?"hide":"exit")+(remember.checked?"-remember":""));}
    finally{choosingClose=false;}
  });
  // WebView2 覆盖原生无边框客户区；边缘只转交固定方向的系统缩放。
  for(const direction of ["n","s","e","w","ne","nw","se","sw"]){
    const edge=document.createElement("div");
    edge.className="host-resize host-resize-"+direction;
    edge.setAttribute("aria-hidden","true");
    edge.addEventListener("pointerdown",event=>{
      if(event.button!==0||!event.isPrimary||document.body.classList.contains("host-maximized")||document.querySelector("dialog[open]"))return;
      event.preventDefault();event.stopPropagation();
      control("resize-"+direction);
    });
    document.body.append(edge);
  }
  const titlebar=$("window-titlebar");
  let pendingDrag=null;
  function cancelDrag(){
    const pending=pendingDrag;pendingDrag=null;
    if(pending&&titlebar.hasPointerCapture(pending.id))titlebar.releasePointerCapture(pending.id);
  }
  titlebar.addEventListener("dblclick",event=>{
    if(!event.target.closest("a,button,input,select,label")){
      cancelDrag();
      control("maximize");
    }
  });
  titlebar.addEventListener("pointerdown",event=>{
    if(event.button!==0||!event.isPrimary||event.target.closest("a,button,input,select,label"))return;
    pendingDrag={id:event.pointerId,x:event.clientX,y:event.clientY};
    titlebar.setPointerCapture(event.pointerId);
  });
  titlebar.addEventListener("pointermove",event=>{
    if(!pendingDrag||event.pointerId!==pendingDrag.id)return;
    if(!(event.buttons&1)){cancelDrag();return;}
    // 按下不立刻进入系统拖动循环，让单击、双击正常完成。
    if(Math.hypot(event.clientX-pendingDrag.x,event.clientY-pendingDrag.y)<4)return;
    cancelDrag();
    event.preventDefault();
    control("drag");
  });
  titlebar.addEventListener("pointerup",cancelDrag);
  titlebar.addEventListener("pointercancel",cancelDrag);
  titlebar.addEventListener("lostpointercapture",cancelDrag);
  window.addEventListener("blur",cancelDrag);
  window.addEventListener("host-window-state",event=>update(Boolean(event.detail?.maximized)));
})();
