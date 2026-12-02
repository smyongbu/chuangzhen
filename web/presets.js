"use strict";
// 整套布局保存；旧逐窗口预设数据由后端兼容读取，不再生成旧编辑界面。
let presetSaving=false;
$("save-cancel").addEventListener("click",()=>$("save-dialog").close());
$("save-form").addEventListener("submit",async event=>{
 event.preventDefault();if(presetSaving)return;
 const name=$("save-name").value.trim();
 if(!name||name.length>30){$("save-error").textContent="请输入 1—30 个字的名称。";return;}
 presetSaving=true;const button=$("save-form").querySelector('button[type="submit"]');button.disabled=true;
 try{await saveAllLayout(name);$("save-dialog").close();sayCurrent("已保存布局“"+name+"”。");}catch(error){$("save-error").textContent=error.message;}
 finally{presetSaving=false;button.disabled=false;}
});
$("save-dialog").addEventListener("close",()=>$("all-save").focus());
window.addEventListener("save-all-layout",()=>{
 if(!available()||storageError)return;
 $("save-title").textContent="保存到批量布局";$("save-scope").textContent="保存参与布局的 "+windows.filter(participatesInLayout).length+" 个窗口的位置、尺寸、打开目标及前后顺序。";
 $("save-name").value="";$("save-error").textContent="";$("save-dialog").showModal();$("save-name").focus();
});
