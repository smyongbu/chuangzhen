"use strict";
const WindowDrag = (() => {
  const clamp=(value,min,max)=>Math.min(max,Math.max(min,value));
  function geometry(start,mode,dx,dy){
    dx=Math.round(dx);dy=Math.round(dy);
    const value={...start},min=-2147483648,max=2147483647;
    if(mode==="move"){
      value.x=clamp(start.x+dx,min,max);
      value.y=clamp(start.y+dy,min,max);
    }else{
      if(mode.includes("e"))value.width=clamp(start.width+dx,1,65535);
      if(mode.includes("s"))value.height=clamp(start.height+dy,1,65535);
      if(mode.includes("w")){
        const right=start.x+start.width;
        value.x=clamp(start.x+dx,Math.max(min,right-65535),Math.min(max,right-1));
        value.width=right-value.x;
      }
      if(mode.includes("n")){
        const bottom=start.y+start.height;
        value.y=clamp(start.y+dy,Math.max(min,bottom-65535),Math.min(max,bottom-1));
        value.height=bottom-value.y;
      }
    }
    return value;
  }
  // 阈值按画布上的可见距离换算，不受显示器分辨率或缩放比例影响。
  function snapToScreen(value,screen,thresholdX,thresholdY){
    const nearest=(position,first,last,threshold)=>{
      const a=Math.abs(position-first),b=Math.abs(position-last);
      if(Math.min(a,b)>threshold)return position;
      return a<=b?first:last;
    };
    return {...value,
      x:nearest(value.x,screen.x,screen.x+screen.width-value.width,thresholdX),
      y:nearest(value.y,screen.y,screen.y+screen.height-value.height,thresholdY)};
  }
  function keepOnScreen(value,screen,visibleX=64,visibleY=64){
    // 左右和底部允许部分越界；顶部保留标题栏，小窗口最多要求自身尺寸。
    const width=Math.min(value.width,screen.width,visibleX);
    const height=Math.min(value.height,screen.height,visibleY);
    return {...value,
      x:clamp(value.x,Math.ceil(screen.x-value.width+width),Math.floor(screen.x+screen.width-width)),
      y:clamp(value.y,Math.ceil(screen.y),Math.floor(screen.y+screen.height-height))};
  }
  function containOnScreen(value,screen,mode="move"){
    // 尺寸包括标题栏与边框，所有边界使用显示器的真实像素原点。
    const left=Math.ceil(screen.x),top=Math.ceil(screen.y);
    const right=Math.floor(screen.x+screen.width),bottom=Math.floor(screen.y+screen.height);
    if(mode!=="move"){
      const x=clamp(Math.round(value.x),left,right-1);
      const y=clamp(Math.round(value.y),top,bottom-1);
      return {x,y,width:clamp(Math.round(value.x+value.width),x+1,right)-x,
        height:clamp(Math.round(value.y+value.height),y+1,bottom)-y};
    }
    const width=clamp(Math.round(value.width),1,right-left);
    const height=clamp(Math.round(value.height),1,bottom-top);
    return {x:clamp(Math.round(value.x),left,right-width),
      y:clamp(Math.round(value.y),top,bottom-height),width,height};
  }
  function snapToWindows(value,screen,windows,thresholdX,thresholdY){
    const xs=[screen.x,screen.x+screen.width-value.width];
    const ys=[screen.y,screen.y+screen.height-value.height];
    for(const peer of windows){
      // 只对齐相邻窗口；垂直方向相隔很远时，不吸附其左右边缘，反之亦然。
      if(value.y<=peer.y+peer.height+thresholdY&&value.y+value.height>=peer.y-thresholdY)
        xs.push(peer.x-value.width,peer.x,peer.x+peer.width-value.width,peer.x+peer.width);
      if(value.x<=peer.x+peer.width+thresholdX&&value.x+value.width>=peer.x-thresholdX)
        ys.push(peer.y-value.height,peer.y,peer.y+peer.height-value.height,peer.y+peer.height);
    }
    const nearest=(position,targets,threshold)=>{
      let best=position,distance=Infinity;
      for(const target of targets){const gap=Math.abs(target-position);if(gap<=threshold&&gap<distance){best=target;distance=gap;}}
      return best;
    };
    return {...value,x:nearest(value.x,xs,thresholdX),y:nearest(value.y,ys,thresholdY)};
  }
  function init(){
    const desktop=document.getElementById("desktop"),ghost=document.getElementById("window-ghost");
    let drag=null;
    function write(item,startDraft,start,value){
      value=avoidTaskbarGeometry(item,value);
      // 未改变的字段保留原始百分比精度，拖动不写已应用值。
      keys.forEach(key=>{
        item.draft[key]=value[key]===start[key]?startDraft[key]:UnitMath.format(value[key],key,displayUnit,primaryScreen);
        $(key).value=displayDraftValue(item.draft[key],key);
      });
      update();
    }
    function finish(cancel=false){
      if(!drag)return;
      const saved=drag;drag=null;
      desktop.classList.remove("is-dragging");desktop.style.removeProperty("--drag-cursor");
      if(desktop.hasPointerCapture(saved.pointerId))desktop.releasePointerCapture(saved.pointerId);
      if(cancel){
        saved.item.draft={...saved.draft};
        renderTarget();
        announce("已撤回本次拖动。");
      }else if(saved.moved)announce("位置与大小已调整，点击应用后生效。");
    }
    function move(event){
      if(!drag||event.pointerId!==drag.pointerId)return;
      if(!available()||current()!==drag.item||displayUnit!==drag.unit||previewScreen!==drag.screen){
        finish(true);return;
      }
      const dx=event.clientX-drag.x,dy=event.clientY-drag.y;
      if(!drag.moved&&Math.hypot(dx,dy)<3)return;
      drag.moved=true;
      let value=geometry(drag.start,drag.mode,
        dx*drag.screen.width/drag.rect.width,dy*drag.screen.height/drag.rect.height);
      if(drag.mode==="move"){
        value=snapToScreen(value,drag.screen,
          8*drag.screen.width/drag.rect.width,8*drag.screen.height/drag.rect.height);
      }
      value=drag.item.boundaryScreenId&&boundaryScreen(drag.item)
        ?containOnScreen(value,boundaryScreen(drag.item),drag.mode)
        :keepOnScreen(value,drag.screen,24*drag.screen.width/drag.rect.width,24*drag.screen.height/drag.rect.height);
      write(drag.item,drag.draft,drag.start,value);
    }
    ghost.addEventListener("pointerdown",event=>{
      if(event.button!==0||!event.isPrimary||drag||!available())return;
      const result=validate(false);if(!result.valid)return;
      const rect=desktop.getBoundingClientRect();if(!rect.width||!rect.height)return;
      event.preventDefault();
      const mode=event.target.closest("[data-resize]")?.dataset.resize||"move";
      ghost.focus({preventScroll:true});
      drag={pointerId:event.pointerId,item:current(),draft:{...current().draft},start:result.data,
        x:event.clientX,y:event.clientY,rect,mode,screen:previewScreen,unit:displayUnit,moved:false};
      desktop.setPointerCapture(event.pointerId);
      desktop.style.setProperty("--drag-cursor",mode==="move"?"grabbing":getComputedStyle(event.target).cursor);
      desktop.classList.add("is-dragging");
    });
    desktop.addEventListener("pointermove",move);
    desktop.addEventListener("pointerup",event=>{
      if(drag&&event.pointerId===drag.pointerId){move(event);finish();}
    });
    desktop.addEventListener("pointercancel",()=>finish(true));
    desktop.addEventListener("lostpointercapture",()=>finish(true));
    window.addEventListener("blur",()=>finish(true));
    window.addEventListener("resize",()=>finish(true));
    document.addEventListener("scroll",()=>finish(true),true);
    // 控件切换和键盘离开前取消手势，避免更新到另一个窗口或单位。
    document.addEventListener("change",()=>finish(true),true);
    document.addEventListener("pointerdown",event=>{
      if(drag&&event.pointerId!==drag.pointerId&&!desktop.contains(event.target))finish(true);
    },true);
    document.addEventListener("keydown",event=>{
      if(!drag)return;
      if(event.key==="Escape"){event.preventDefault();event.stopImmediatePropagation();finish(true);}
      else if(event.key==="Tab")finish(true);
    },true);
    ghost.addEventListener("keydown",event=>{
      const delta={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[event.key];
      if(!delta||event.ctrlKey||event.metaKey||!available()||drag)return;
      const result=validate(false);if(!result.valid)return;
      event.preventDefault();
      const step=event.shiftKey?10:1;
      const rect=desktop.getBoundingClientRect();
      const mode=event.altKey?"se":"move";
      const raw=geometry(result.data,mode,delta[0]*step,delta[1]*step);
      const value=current().boundaryScreenId&&boundaryScreen(current())?containOnScreen(raw,boundaryScreen(current()),mode)
        :keepOnScreen(raw,previewScreen,24*previewScreen.width/rect.width,24*previewScreen.height/rect.height);
      write(current(),{...current().draft},result.data,value);
      announce("位置与大小已调整，点击应用后生效。");
    });
  }
  return {geometry,snapToWindows,snapToScreen,keepOnScreen,containOnScreen,init};
})();
if(typeof module!=="undefined"&&module.exports)module.exports=WindowDrag;
if(typeof document!=="undefined")WindowDrag.init();
