"use strict";
// 所有方法固定定义为消息调用；只接受宿主确认，不进行动态脚本求值。
(()=>{
 const methods=["startup_status","set_startup","reorder","apply_taskbar_order","open_windows","apply_layout_and_close","apply_preview_and_close","run_startup_layout","bootstrap","list_windows","status","read_window","apply_window","set_boundary","set_taskbar_avoidance","undo_window","save_state","arrange","set_auto","window_action","log_client_error"];
 const channel="window-settings-v1", pending=new Map();let sequence=0;
 if(!window.chrome?.webview)return;
 const bridge=Object.fromEntries(methods.map(method=>[method,(...args)=>new Promise((resolve,reject)=>{
   const id=String(++sequence);
   const layoutRequest=["open_windows","arrange","apply_layout_and_close","apply_preview_and_close","run_startup_layout"].includes(method);
   const timer=setTimeout(()=>{pending.delete(id);reject(Error("Windows 服务响应超时，请读取当前值后重试。"));},layoutRequest ? 360000 : 120000);
   pending.set(id,{resolve,reject,timer});
   window.chrome.webview.postMessage({channel,id,method,args});
 })]));
 window.chrome.webview.addEventListener("message",event=>{
   const message=event.data;
   if(message?.channel!==channel)return;
   if(message.ready&&!window.appBridge){
     window.appBridge=Object.freeze(bridge);window.dispatchEvent(new Event("host-ready"));return;
   }
   if(message.event==="host-window-state"){
     window.dispatchEvent(new CustomEvent("host-window-state",{detail:message.detail}));return;
   }
   const request=pending.get(message.id);
   if(request){clearTimeout(request.timer);pending.delete(message.id);request.resolve(message.result);}
 });
})();
