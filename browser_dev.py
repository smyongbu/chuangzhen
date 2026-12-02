"""正式前端的本机只读开发服务器，不启动自动布局或开放写入接口。"""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import re
import webbrowser
from urllib.parse import urlsplit, parse_qs

from version import VERSION

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
PORT = 47836
NOTICE = "浏览器开发模式：读取真实窗口；应用、保存和系统操作请在桌面版验证。"


def saved_desktop_view(data_dir=None):
    from window_manager.logging_setup import default_data_dir
    from window_manager.storage import StateStore
    if data_dir is None:
        portable = ROOT.parent / "编译程序" / f"窗阵-{VERSION}-windows-x64"
        data_dir = portable if (portable / "settings.json").is_file() else default_data_dir()
    saved = StateStore(data_dir)
    # 仅读取已保存配置来对齐开发页状态，不推测桌面线程是否运行。
    return {"state": saved.state, "storageError": saved.error,
            "autoStatus": {"message": ""}}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass  # 不记录 URL 中可能出现的窗口身份。

    def reply(self, status, data, mime):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        expected = f"127.0.0.1:{self.server.server_port}"
        if self.headers.get("Host") != expected or self.headers.get("Sec-Fetch-Site") == "cross-site":
            self.reply(403, b"Forbidden", "text/plain")
            return
        if self.path.startswith("/api/"):
            parsed = urlsplit(self.path)
            methods = {"bootstrap": self.server.service.bootstrap,
                       "list_windows": self.server.service.list_windows,
                       "status": self.server.service.status,
                       "startup_status": self.server.service.startup_status,
                       "read_window": lambda: self.server.service.read_window(parse_qs(parsed.query).get("id", [""])[0])}
            method = methods.get(parsed.path[5:])
            result = method() if method else {"ok": False, "error": NOTICE}
            if parsed.path[5:] in ("bootstrap", "status") and result.get("ok"):
                result["data"].update(saved_desktop_view())
            self.reply(200, json.dumps(result, ensure_ascii=False).encode(), "application/json; charset=utf-8")
            return
        name = "index.html" if self.path == "/" else self.path.removeprefix("/")
        # 仅开放正式 web 根目录中的静态文件，不跟随目录、符号链接或查询参数。
        file = WEB / name
        if not (re.fullmatch(r"[a-zA-Z0-9_-]+\.(html|css|js)", name) or name in {"app-icon.png", "app-icon.ico"}) or not file.is_file() or file.resolve().parent != WEB.resolve():
            self.reply(404, b"Not found", "text/plain")
            return
        data = file.read_bytes()
        if name == "index.html":
            html = data.decode("utf-8")
            html = html.replace("connect-src 'none'", "connect-src 'self'")
            html = html.replace('<script src="bridge.js" defer></script>', '<script src="/dev-bridge.js" defer></script>')
            html = html.replace("</head>", '<script src="dev-layout-settings.js" defer></script></head>')
            html = html.replace("<body>", f'<body><aside role="status">{NOTICE}</aside>')
            data = html.encode("utf-8")
        if name == "dev-bridge.js":
            self.reply(404, b"Not found", "text/plain")
            return
        self.reply(200, data, (mimetypes.guess_type(name)[0] or "text/plain") + "; charset=utf-8")


class DevHandler(Handler):
    def do_GET(self):
        if self.path != "/dev-bridge.js":
            return super().do_GET()
        if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}" or self.headers.get("Sec-Fetch-Site") == "cross-site":
            return self.reply(403, b"Forbidden", "text/plain")
        script = '''"use strict";
window.appBridge = new Proxy({}, {get: (_, method) => method === "capabilities" ? Object.freeze({startupLayout:false}) : async (...args) => {
 if (!["bootstrap", "list_windows", "status", "startup_status", "read_window"].includes(method))
   return {ok:false,error:"浏览器开发模式不执行系统操作或保存，请使用桌面版。"};
 const query = method === "read_window" ? "?id=" + encodeURIComponent(args[0]) : "";
 const response = await fetch("/api/" + method + query, {cache:"no-store"});
 if (!response.ok) throw Error("开发服务连接失败，请重启开发入口。");
 return response.json();
}});
window.addEventListener("DOMContentLoaded", () => {
 for (const id of ["window-minimize", "window-maximize", "window-close"]) {
  const button = document.getElementById(id);
  if (button) { button.disabled=true; button.title="浏览器不支持桌面窗口控制"; }
 }
});
'''
        self.reply(200, script.encode(), "text/javascript; charset=utf-8")


class DevServer(ThreadingHTTPServer):
    # Windows 禁止多个开发进程占用同一端口，避免页面交替读取旧服务。
    allow_reuse_address = False


def main():
    parser = argparse.ArgumentParser(description="窗位浏览器开发入口")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--simulate-failure", action="store_true")
    parser.add_argument("--no-open", action="store_true")
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args()
    from window_manager.logging_setup import create_logger, close_logger
    logger = create_logger(ROOT / "logs" / "browser-dev")
    service = None
    try:
        logger.info("浏览器开发入口启动检查")
        if args.simulate_failure:
            raise RuntimeError("可控失败")
        from app import enable_dpi
        from window_manager.service import Service
        enable_dpi()
        service = Service(data_dir=ROOT / ".test-data" / "browser-dev", logger=logger)
        if not (WEB / "index.html").is_file():
            raise RuntimeError("正式前端缺失")
        if args.check:
            if not service.bootstrap()["ok"]:
                raise RuntimeError("真实窗口读取失败")
            print("浏览器开发入口检查通过。")
            return 0
        with DevServer(("127.0.0.1", args.port), DevHandler) as server:
            server.service = service
            url = f"http://127.0.0.1:{server.server_port}/"
            logger.info("正式前端只读开发服务已启动，端口 %s", server.server_port)
            if not args.no_open:
                webbrowser.open(url)
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except Exception:
        logger.exception("浏览器开发入口失败")
        print("浏览器开发入口失败，请查看 logs\\browser-dev\\logs\\错误.log。")
        return 1
    finally:
        if service:
            service.close()
        close_logger(logger)


if __name__ == "__main__":
    raise SystemExit(main())
