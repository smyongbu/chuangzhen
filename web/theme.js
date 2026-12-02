"use strict";
// 在样式加载前恢复主题，避免深色启动时先显示浅色页面。
(() => {
  const key = "window-settings-theme";
  const desktop = Boolean(window.chrome?.webview);
  let hostReady = !desktop;
  let preference = desktop ? window.windowSettingsInitialTheme : null;
  try { if (!desktop) preference = localStorage.getItem(key); } catch (_) { /* 存储受限时仍可切换。 */ }
  const system = matchMedia("(prefers-color-scheme: dark)");
  const root = document.documentElement;
  function apply(theme) {
    root.dataset.theme = theme;
    const toggle = document.getElementById("theme-toggle");
    if (toggle) toggle.setAttribute("aria-checked", String(theme === "dark"));
  }
  apply(preference === "dark" || preference === "light" ? preference : system.matches ? "dark" : "light");
  system.addEventListener("change", event => {
    if (preference !== "dark" && preference !== "light") apply(event.matches ? "dark" : "light");
  });
  window.addEventListener("theme-settings-ready", event => {
    if (!desktop) return;
    preference = event.detail.theme;
    hostReady = !event.detail.error;
    apply(preference === "dark" || preference === "light" ? preference : system.matches ? "dark" : "light");
    const toggle = document.getElementById("theme-toggle");
    if (toggle) { toggle.disabled = !hostReady; toggle.title = event.detail.error || "切换深色模式"; }
  });
  document.addEventListener("DOMContentLoaded", () => {
    const toggle = document.getElementById("theme-toggle");
    apply(root.dataset.theme);
    toggle.disabled = !hostReady;
    toggle.addEventListener("click", async () => {
      const previous = preference;
      const next = root.dataset.theme === "dark" ? "light" : "dark";
      preference = next;
      apply(next);
      const feedback = document.getElementById("theme-feedback");
      feedback.hidden = true;
      try {
        if (desktop) {
          toggle.disabled = true;
          const result = await window.appBridge.save_state({theme:next});
          if (!result?.ok) throw Error(result?.error || "主题保存失败，请重试。");
        } else localStorage.setItem(key, next);
        toggle.title = "切换深色模式";
      } catch (error) {
        if (desktop) {
          preference = previous;
          apply(previous === "dark" || previous === "light" ? previous : system.matches ? "dark" : "light");
        }
        feedback.textContent = desktop ? error.message : "外观已切换，本次选择无法保存，重开后将跟随系统。";
        feedback.hidden = false;
        toggle.title = feedback.textContent;
      } finally { toggle.disabled = !hostReady; }
    });
  });
})();
