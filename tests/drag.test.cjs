"use strict";
const test=require("node:test"),assert=require("node:assert/strict");
const {geometry,snapToScreen,keepOnScreen}=require("../web/drag.js");
const start={x:-1700,y:120,width:1440,height:820};
test("移动只更新坐标，副屏负坐标和整像素舍入正确",()=>{
 assert.deepEqual(geometry(start,"move",10.4,-20.6),{...start,x:-1690,y:99});
 assert.deepEqual(start,{x:-1700,y:120,width:1440,height:820});
});
test("八个方向缩放保持未拖动的对边固定",()=>{
 for(const mode of ["n","s","e","w","ne","nw","se","sw"]){
  const value=geometry(start,mode,100,50);
  assert.equal(value.x,mode.includes("w")?start.x+100:start.x);
  assert.equal(value.y,mode.includes("n")?start.y+50:start.y);
  assert.equal(value.width,start.width+(mode.includes("w")?-100:mode.includes("e")?100:0));
  assert.equal(value.height,start.height+(mode.includes("n")?-50:mode.includes("s")?50:0));
 }
});
test("反向拖过对边及极端拖动保持合法尺寸与坐标",()=>{
 for(const mode of ["move","n","s","e","w","ne","nw","se","sw"]){
  for(const delta of [-1e12,1e12]){
   const value=geometry(start,mode,delta,delta);
   assert(value.width>=1&&value.width<=65535&&value.height>=1&&value.height<=65535);
   assert(value.x>=-2147483648&&value.x<=2147483647);
   assert(value.y>=-2147483648&&value.y<=2147483647);
   if(mode.includes("w")&&mode!=="move")assert.equal(value.x+value.width,start.x+start.width);
   if(mode.includes("n"))assert.equal(value.y+value.height,start.y+start.height);
  }
 }
 assert.equal(geometry(start,"nw",1e12,1e12).width,1);
});

test("屏幕四边、角落吸附且尺寸不变",()=>{
 const screen={x:0,y:0,width:3840,height:2160};
 for(const [x,y,expectedX,expectedY] of [[20,400,0,400],[2538,400,2560,400],[500,20,500,0],[500,1460,500,1440],[-20,-20,0,0]]){
  assert.deepEqual(snapToScreen({x,y,width:1280,height:720},screen,40,40),{x:expectedX,y:expectedY,width:1280,height:720});
 }
});
test("超出吸附距离可脱离，副屏使用自己的原点",()=>{
 const value={x:50,y:100,width:900,height:600};
 assert.deepEqual(snapToScreen(value,{x:0,y:0,width:3840,height:2160},40,40),value);
 assert.deepEqual(snapToScreen({...value,x:-1900,y:20},{x:-1920,y:0,width:1920,height:1080},30,30),{...value,x:-1920,y:0});
});


test("允许部分越界，只阻止窗口完全离开屏幕",()=>{
 const screen={x:0,y:0,width:3840,height:2160};
 const partial={x:3000,y:2000,width:1280,height:720};
 assert.deepEqual(keepOnScreen(partial,screen,100,100),partial);
 for(const [x,y,ex,ey] of [[-9000,500,-1180,500],[9000,500,3740,500],[600,-9000,600,0],[816,9000,816,2060],[9000,9000,3740,2060]]){
  assert.deepEqual(keepOnScreen({x,y,width:1280,height:720},screen,100,100),{x:ex,y:ey,width:1280,height:720});
 }
});
test("副屏、超大和微小窗口始终保留可见区域",()=>{
 const screen={x:-1920,y:0,width:1920,height:1080};
 for(const size of [1,30,3840]){
  for(const delta of [-9000,9000]){
   const value=keepOnScreen({x:delta,y:delta,width:size,height:size},screen,64,64);
   const width=Math.min(value.x+size,0)-Math.max(value.x,-1920);
   const height=Math.min(value.y+size,1080)-Math.max(value.y,0);
   assert(width>=Math.min(size,64)&&height>=Math.min(size,64));
  }
 }
});

test("边缘缩小窗口的四边四角始终保留交集",()=>{
 const screen={x:0,y:0,width:3840,height:2160};
 const starts=[{x:3700,y:700,width:1400,height:880},{x:-1250,y:700,width:1400,height:880},
 {x:100,y:2040,width:1400,height:880},{x:100,y:-800,width:1400,height:880}];
 for(const start of starts)for(const mode of ["w","e","n","s","nw","ne","sw","se"]){
  for(const delta of [-2000,2000]){
   const resized=geometry(start,mode,delta,delta);
   const safe=keepOnScreen(resized,screen,140,140);
   assert(safe.x<3840&&safe.x+safe.width>0&&safe.y<2160&&safe.y+safe.height>0);
   assert.equal(safe.width,resized.width);assert.equal(safe.height,resized.height);
  }
 }
});

test("顶部保留标题栏，使用屏幕原点而非固定零坐标",()=>{
 for(const screen of [{x:0,y:0,width:3840,height:2160},{x:0,y:-1080,width:1920,height:1080}]){
  for(const mode of ["move","n","nw","ne"]){
   const value=keepOnScreen(geometry({x:200,y:screen.y+30,width:800,height:600},mode,0,-400),screen);
   assert.equal(value.y,screen.y);
  }
 }
});

const {containOnScreen}=require("../web/drag.js");
test("禁止出界严格包含四边、超大窗口及负坐标显示器",()=>{
 for(const screen of [{x:0,y:0,width:3840,height:2160},{x:-1920,y:-1080,width:1920,height:1080}]){
  for(const size of [1,800,65535])for(const delta of [-2147483648,-1,0,2147483647]){
   const safe=containOnScreen({x:delta,y:delta,width:size,height:size},screen);
   assert(safe.x>=screen.x&&safe.y>=screen.y);
   assert(safe.x+safe.width<=screen.x+screen.width&&safe.y+safe.height<=screen.y+screen.height);
   assert(safe.width>=1&&safe.height>=1);
   assert.deepEqual(containOnScreen(safe,screen),safe);
  }
 }
});
test("禁止出界八方向缩放在屏幕边缘停止并保持对边",()=>{
 const screen={x:-1920,y:0,width:1920,height:1080};
 const initial={x:-1600,y:200,width:800,height:500};
 for(const mode of ["n","s","e","w","ne","nw","se","sw"])for(const delta of [-9000,9000]){
  const safe=containOnScreen(geometry(initial,mode,delta,delta),screen,mode);
  assert(safe.x>=-1920&&safe.y>=0&&safe.x+safe.width<=0&&safe.y+safe.height<=1080);
  if(mode.includes("w"))assert.equal(safe.x+safe.width,initial.x+initial.width);
  if(mode.includes("n"))assert.equal(safe.y+safe.height,initial.y+initial.height);
  if(mode.includes("e"))assert.equal(safe.x,initial.x);
  if(mode.includes("s"))assert.equal(safe.y,initial.y);
 }
});
