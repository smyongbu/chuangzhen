"use strict";

// 输入只接受十进制文本；实际几何始终使用整数物理像素。
const UnitMath = (() => {
  const coordinateMin = -2147483648;
  const coordinateMax = 2147483647;
  const dimensionMax = 65535;
  const integerPattern = /^[+-]?\d+$/;
  const decimalPattern = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/;

  function isDimension(key) {
    return key === "width" || key === "height";
  }

  function isKey(key) {
    return isDimension(key) || key === "x" || key === "y";
  }

  function normalizeZero(value) {
    return value === 0 ? 0 : value;
  }

  function inPixelRange(pixels, key) {
    return Number.isInteger(pixels) && (isDimension(key)
      ? pixels >= 1 && pixels <= dimensionMax
      : pixels >= coordinateMin && pixels <= coordinateMax);
  }

  function screenBase(key, screen) {
    const base = screen?.[key === "x" || key === "width" ? "width" : "height"];
    return Number.isSafeInteger(base) && base > 0 ? base : null;
  }

  function invalid(error) {
    return {valid: false, pixels: null, value: null, error};
  }

  function parse(raw, key, unit, screen) {
    if (!isKey(key)) return invalid("字段无效");
    if (unit !== "px" && unit !== "percent") return invalid("单位无效");
    if (typeof raw !== "string" && typeof raw !== "number") {
      return invalid(unit === "px" ? "请输入整数像素" : "请输入百分比，可带小数");
    }
    const text = String(raw).trim();
    const pattern = unit === "px" ? integerPattern : decimalPattern;
    if (!pattern.test(text)) {
      return invalid(unit === "px" ? "请输入整数像素" : "请输入百分比，可带小数");
    }
    const value = normalizeZero(Number(text));
    if (!Number.isFinite(value)) return invalid("数值超出可用范围");

    let pixels = value;
    if (unit === "percent") {
      const base = screenBase(key, screen);
      if (base === null) return invalid("屏幕尺寸无效");
      if (isDimension(key) && value <= 0) return invalid("宽高须大于 0");
      pixels = normalizeZero(Math.round(value * base / 100));
    }
    if (!inPixelRange(pixels, key)) {
      return invalid(isDimension(key)
        ? (unit === "px" ? "请输入 1～65535 的整数" : "换算尺寸须为 1～65535 像素")
        : "坐标须在 -2147483648～2147483647 像素内");
    }
    return {valid: true, pixels, value, error: ""};
  }

  function format(pixels, key, unit, screen) {
    if (!isKey(key) || !inPixelRange(pixels, key)) return "";
    if (unit === "px") return String(normalizeZero(pixels));
    if (unit !== "percent") return "";
    const base = screenBase(key, screen);
    if (base === null) return "";

    const value = normalizeZero(pixels / base * 100);
    const text = value.toFixed(6).replace(/(\.\d*?)0+$/, "$1").replace(/\.$/, "");
    const normalized = text === "-0" ? "0" : text;
    const restored = parse(normalized, key, unit, screen);
    // 六位小数足够覆盖常见显示器；异常超大屏幕也不能静默损失像素。
    return restored.valid && restored.pixels === pixels ? normalized : "";
  }

  // 展示与换算分离：两位小数仅用于界面，不回写原值。
  function display(raw) {
    const text = String(raw);
    if (!decimalPattern.test(text.trim()) || !Number.isFinite(Number(text))) return text;
    return String(normalizeZero(Number(Number(text).toFixed(2))));
  }

  return Object.freeze({parse, format, display});
})();

if (typeof module !== "undefined" && module.exports) module.exports = UnitMath;
