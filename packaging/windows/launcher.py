"""同调 Windows 桌面入口。启动本机服务，用桌面窗口（pywebview，内核是系统自带的 Edge WebView2）显示界面；
用不了时退回 Edge 的应用窗口或默认浏览器。macOS 入口（packaging/macos）也共用这里的服务和窗口代码。"""
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

if __name__ == "__main__" and not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from attune.config import Config
from attune.i18n import read_language, t
from attune.models import path as model_path
from attune.server import _Server


def system_language():
    import ctypes

    # Windows 语言标识的低十位是主语言，简体和繁体中文共用 4。
    if sys.platform == "win32" and ctypes.windll.kernel32.GetUserDefaultUILanguage() & 1023 == 4:
        return "zh"
    return "en"


def desktop_text(key, *, data=None, **values):
    data = data or Path(os.environ.get("LOCALAPPDATA", "")) / "AttunePhoto"
    lang = read_language(data) if data.is_absolute() else None
    return t(key, lang=lang or system_language(), **values)


def directml_enabled():
    return getattr(sys, "frozen", False) and Path(__file__).with_name("directml.enabled").is_file()


def desktop_config():
    # 安装版不看 PHOTOASSIST_DATA；ATTUNE_DEV_DATA 只在直接运行源码时生效，让开发用的窗口用另一份数据
    dev = not getattr(sys, "frozen", False) and os.environ.get("ATTUNE_DEV_DATA")
    data = Path(dev) if dev else Path(os.environ["LOCALAPPDATA"]) / "AttunePhoto"
    if not data.is_absolute():
        raise RuntimeError(desktop_text("无法确定本机用户数据目录。"))
    if getattr(sys, "frozen", False) and data.resolve().is_relative_to(Path(sys.executable).resolve().parent):
        raise RuntimeError(desktop_text("数据目录不能位于同调安装目录内。请将程序和数据分开放置。"))
    cfg = Config.load(data=data, cpu=not directml_enabled())
    cfg.accel = None
    default = model_path(data, "cull")
    if not cfg.model or not cfg.model.is_file():
        cfg.model = default if default.is_file() else None
    return cfg


def notify(message):
    import ctypes

    ctypes.windll.user32.MessageBoxW(None, message, desktop_text("同调 Attune Photo"), 0x40)


def launch():
    import msvcrt

    cfg = desktop_config()
    # 文件可以保留。进程退出时系统释放字节锁，即使上次异常退出也能重启。
    with (cfg.data / "launcher.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except PermissionError:
            notify(desktop_text("同调已在运行，请切回已打开的窗口。如果刚刚关窗，请等后台任务结束后再试。", data=cfg.data))
            return
        run(cfg)


def open_window(url, data):
    import webbrowser

    for key in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        if not os.environ.get(key):
            continue
        edge = Path(os.environ[key]) / "Microsoft/Edge/Application/msedge.exe"
        if edge.is_file():
            try:
                subprocess.Popen([str(edge), "--app=" + url, "--no-first-run", "--disable-background-mode",
                                  "--user-data-dir=" + str(data / "Edge")])
                return
            except OSError:
                continue
    if not webbrowser.open(url):
        raise RuntimeError(desktop_text("无法打开 Edge 或默认浏览器。请检查浏览器设置。"))


def _shutting_down():
    """Windows 正在关机或注销：这时不能拦着窗口不让关。"""
    if sys.platform != "win32":
        return False
    import ctypes
    return bool(ctypes.windll.user32.GetSystemMetrics(0x2000))


class CloseChoice:
    """点关闭时：最小化还是退出。第一次问，可以记住；有任务在做时选过「退出」也会再问。"""

    def __init__(self, data, app=None):
        self.path, self.app, self.window = Path(data) / "window.json", app, None
        self.quitting = self.asking = self.minimized = False

    def close_mode(self, value=""):
        """读取（value 为空）或改成 ask / min / quit。"""
        if value in ("ask", "min", "quit"):
            try:
                self.path.write_text(json.dumps({"close": value}), "utf-8")
            except OSError:
                pass                       # 记不住就下次再问
            return value
        try:
            mode = json.loads(self.path.read_text("utf-8"))["close"]
        except (OSError, ValueError, KeyError, TypeError):
            mode = ""
        if mode == "min" and sys.platform == "darwin":      # Mac 上 ⌘Q 也走这里，记住最小化就永远退不出去
            return "ask"
        return mode if mode in ("ask", "min", "quit") else "ask"

    def busy(self):
        return any(j.finished_at is None for j in list(self.app.jobs.values())) if self.app else False

    def close_choice(self, how, remember=False):
        if remember:
            self.close_mode(how)
        if how == "min":
            self.window.minimize()
        elif how == "quit":
            self.quit()

    def quit(self):
        self.quitting = True
        for job in list(self.app.jobs.values()) if self.app else ():
            if job.finished_at is None:
                job.cancel()
        self.window.destroy()

    def on_closing(self):
        """返回 False 就先不关。这里在窗口线程上，不能直接跑页面脚本，要另开线程。"""
        if self.quitting or self.asking or _shutting_down():      # 上一次还没问出来（页面卡住了）：直接关
            return True
        mode = self.close_mode()
        if mode == "quit" and not self.busy():
            threading.Thread(target=self._save_quit, daemon=True).start()
            return False
        # 已经最小化了还点关闭（任务栏右键），是真的想退出，要问一下
        threading.Thread(target=self.window.minimize if mode == "min" and not self.minimized else self._ask,
                         daemon=True).start()
        return False

    def _save_quit(self):
        """直接退出之前，让页面先把刚改的存上；存好以后页面自己会来退出。"""
        self.asking = True
        try:
            saving = self.window.evaluate_js("!!(window.attuneSave && window.attuneSave())")
        except Exception:
            saving = False
        self.asking = False
        if not saving:
            self.quit()

    def _ask(self):
        self.asking = True
        try:
            if self.minimized:
                self.window.restore()
            shown = self.window.evaluate_js(f"!!(window.attuneClose && window.attuneClose({json.dumps(self.busy())}))")
        except Exception:
            shown = False
        self.asking = False
        if not shown:                      # 页面没加载出来，问不了
            self.quit()

    def attach(self, window):
        self.window = window
        window.events.closing += self.on_closing
        window.events.minimized += lambda: setattr(self, "minimized", True)
        window.events.restored += lambda: setattr(self, "minimized", False)
        window.events.maximized += lambda: setattr(self, "minimized", False)
        window.expose(self.close_choice, self.close_mode)


def paint_title(window, back, text):
    """把系统标题栏和窗口边框换成界面的颜色（#rrggbb）。Windows 11 才能指定颜色，Windows 10 只跟着深浅变。"""
    if sys.platform != "win32":
        return
    import ctypes

    try:
        (r, g, b), (r2, g2, b2) = (bytes.fromhex(c[1:7]) for c in (back, text))
        hwnd = ctypes.c_void_p(window.native.Handle.ToInt64())
        dark = r * 0.3 + g * 0.6 + b * 0.1 < 128
        # 20 深色标题栏，38 背景材质（1 = 不用），35 标题栏，34 边框，36 文字；颜色是 0x00BBGGRR
        for key, value in ((20, int(dark)), (38, 1), (35, r | g << 8 | b << 16), (34, r | g << 8 | b << 16),
                           (36, r2 | g2 << 8 | b2 << 16)):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, key, ctypes.byref(ctypes.c_int(value)), 4)
    except (AttributeError, OSError, TypeError, ValueError):
        pass                               # 只是颜色，换不了就用系统的


class Frame:
    """去掉系统标题栏，由页面的顶栏代替。窗口样式不变，所以阴影、动画、贴边分屏、左右和下边拖动改大小都还是系统的；
    只在系统计算「内容区从哪里开始」时，把上面那一条也算进内容区。"""
    CAPTION, THICK = 33, 92                # 边框厚度的系统参数编号
    GRAB_TOP = 0x8000 + 77
    SIZE_AT = 24                           # WINDOWPOS 里宽和高的位置（64 位）

    def __init__(self):
        self.hwnd = self.keep = None
        self.away = False

    def install(self):
        """窗口还没建之前调用。返回 False 就用系统标题栏。"""
        if sys.platform != "win32":
            return False
        try:
            from webview.platforms.edgechromium import EdgeChrome
        except Exception:
            return False
        old_init, old_ready, frame = EdgeChrome.__init__, EdgeChrome.on_webview_ready, self

        def init(view, form, window, cache):
            old_init(view, form, window, cache)
            try:
                frame.hook(form.Handle.ToInt64())
            except Exception:
                frame.hwnd = None

        def ready(view, sender, args):
            try:                           # 页面里标成可拖动的地方，由系统当标题栏处理：拖动、双击最大化、右键菜单
                sender.CoreWebView2.Settings.IsNonClientRegionSupportEnabled = True
            except Exception:              # WebView2 太旧：恢复系统标题栏，不然窗口拖不动
                frame.unhook()
            old_ready(view, sender, args)

        EdgeChrome.__init__, EdgeChrome.on_webview_ready = init, ready
        return True

    def hook(self, hwnd):
        import ctypes
        from ctypes import wintypes as w

        self.user, self.shell = ctypes.WinDLL("user32"), ctypes.WinDLL("comctl32")
        proc = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM, ctypes.c_size_t, ctypes.c_size_t)
        base = self.shell.DefSubclassProc
        base.argtypes, base.restype = [w.HWND, w.UINT, w.WPARAM, w.LPARAM], ctypes.c_ssize_t
        self.shell.SetWindowSubclass.argtypes = [w.HWND, proc, ctypes.c_size_t, ctypes.c_size_t]
        self.shell.RemoveWindowSubclass.argtypes = [w.HWND, proc, ctypes.c_size_t]
        self.user.SetWindowPos.argtypes = [w.HWND, w.HWND, *[ctypes.c_int] * 4, w.UINT]
        self.user.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
        self.user.GetWindowRect.argtypes = [w.HWND, ctypes.c_void_p]
        self.user.IsIconic.argtypes = self.user.IsZoomed.argtypes = self.user.GetDpiForWindow.argtypes = [w.HWND]

        def on_message(h, msg, wp, lp, _id, _data):
            if msg == 0x0083 and wp:       # WM_NCCALCSIZE
                rect = w.RECT.from_address(lp)
                top = rect.top
                out = base(h, msg, wp, lp)
                # 最大化时窗口比屏幕大一圈边框，上面要让出来，不然顶栏会被切掉一点
                rect.top = top + (self._border(h) if self.user.IsZoomed(h) else 0)
                return out
            if msg == self.GRAB_TOP:       # 按住了最上沿：交给系统改大小，要在窗口自己的线程上做
                self.user.ReleaseCapture()
                return base(h, 0x0112, 0xF003, 0)
            if msg == 0x0046 and self.keep:                  # WM_WINDOWPOSCHANGING
                ctypes.memmove(lp + self.SIZE_AT, (ctypes.c_int * 2)(*self.keep), 8)
            if msg == 0x0047:              # WM_WINDOWPOSCHANGED
                away = bool(self.user.IsIconic(h) or self.user.IsZoomed(h))
                back, self.away = self.away and not away, away
                if back:                   # 窗口框架还原时会按「有标题栏」重设一次大小，每次都高出一截：大小保持不变
                    r = w.RECT()
                    self.user.GetWindowRect(h, ctypes.byref(r))
                    self.keep = r.right - r.left, r.bottom - r.top
                    try:
                        return base(h, msg, wp, lp)
                    finally:
                        self.keep = None
            return base(h, msg, wp, lp)

        self.proc = proc(on_message)       # 要一直留着引用
        if self.shell.SetWindowSubclass(hwnd, self.proc, 1, 0):
            self.hwnd = hwnd
            self._refresh()

    def _border(self, hwnd):
        dpi = self.user.GetDpiForWindow(hwnd)
        return sum(self.user.GetSystemMetricsForDpi(k, dpi) for k in (self.CAPTION, self.THICK))

    def _refresh(self):
        self.user.SetWindowPos(self.hwnd, None, 0, 0, 0, 0, 0x0037)      # 位置大小不变，只重新计算边框

    def unhook(self):
        if self.hwnd:
            self.shell.RemoveWindowSubclass(self.hwnd, self.proc, 1)
            self._refresh()
            self.hwnd = None

    def win(self, act):
        """页面上的按钮。返回 max / normal；没有去掉系统标题栏时返回 None。"""
        if not self.hwnd:
            return None
        zoomed = bool(self.user.IsZoomed(self.hwnd))
        # 发给系统的命令和点系统按钮一样；关闭仍然会先问最小化还是退出
        message = {"min": (0x0112, 0xF020), "max": (0x0112, 0xF120 if zoomed else 0xF030), "close": (0x0010, 0),
                   "top": (self.GRAB_TOP, 0)}.get(act)
        if message:
            self.user.PostMessageW(self.hwnd, *message, 0)
        return "max" if zoomed else "normal"


def native_window(url, data, gui=None, app=None, setup=None):
    """真正的桌面窗口：能拿到拖进来的照片和文件夹的完整路径。窗口关掉后返回 True；组件用不了返回 False。
    setup：窗口建好、显示之前要做的事（macOS 接快捷键）。"""
    try:
        import webview
        from webview.dom import DOMEventHandler
    except Exception:
        return False

    def on_drop(event):
        files = (event.get("dataTransfer") or {}).get("files") or []
        paths = [f["pywebviewFullPath"] for f in files if f.get("pywebviewFullPath")]
        if paths:
            window.evaluate_js(f"window.attuneDrop && window.attuneDrop({json.dumps(paths)})")

    frame = Frame()
    if frame.install():
        url += "?frame=1"

    def win(act):
        return frame.win(act)

    def title_color(back, text):
        paint_title(window, back, text)

    def on_loaded():
        # 每次页面加载（包括刷新）都要重新挂上
        try:
            window.dom.document.events.drop += DOMEventHandler(on_drop, prevent_default=True)
        except Exception:
            pass

    try:
        window = webview.create_window(desktop_text("同调 Attune Photo"), url, width=1440, height=900,
                                       min_size=(960, 640), background_color="#17130f", text_select=True)
        window.events.loaded += on_loaded
        window.expose(title_color, win)
        CloseChoice(data, app).attach(window)
        if setup:
            setup(window)
        storage = Path(data) / "WebView"
        storage.mkdir(parents=True, exist_ok=True)
        # 不用无痕模式：界面要记住配色、第一次的提示等
        webview.start(gui=gui, private_mode=False, storage_path=str(storage))
        return True
    except Exception:
        return False


def desktop_handler(app):
    from attune.server import make_handler

    class Handler(make_handler(app)):
        # Edge 可能复用已有进程。用页面的长连接判断窗口是否还在，刷新时留出重连时间。
        def _send(self, code, body, ctype="application/json; charset=utf-8", **options):
            if code == 200 and ctype.startswith("text/html"):
                script = b'<script>window.attuneWindow = new EventSource("/_window")</script>'
                body = body.replace(b"</body>", script + b"</body>")
            super()._send(code, body, ctype, **options)

        def do_GET(self):
            if self.path != "/_window":
                return super().do_GET()
            if not self._local_only():
                return
            srv = self.server
            with srv.condition:
                srv.windows += 1
                srv.connected = True
                srv.condition.notify_all()
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                while not srv.stopping.is_set():
                    self.wfile.write(b": ok\n\n")
                    srv.stopping.wait(1)
            except OSError:
                pass
            finally:
                with srv.condition:
                    srv.windows -= 1
                    srv.condition.notify_all()

    return Handler


class DesktopServer(_Server):
    # 等正在处理的请求写完，避免关闭窗口时中断保存。
    daemon_threads = False
    allow_reuse_address = False

    def __init__(self, app, port):
        self.condition = threading.Condition()
        self.stopping = threading.Event()
        self.windows = 0
        self.connected = False
        handler = desktop_handler(app)
        try:
            super().__init__(("127.0.0.1", port), app, handler)
        except OSError:
            if not port:
                raise
            super().__init__(("127.0.0.1", 0), app, handler)

    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(10)
        return sock, address

    def wait_for_close(self, grace=5):
        with self.condition:
            if not self.condition.wait_for(lambda: self.connected, timeout=60):
                raise RuntimeError(desktop_text("浏览器没有连上同调。请检查本机浏览器设置后重试。"))
            while True:
                self.condition.wait_for(lambda: not self.windows)
                if not self.condition.wait_for(lambda: self.windows, timeout=grace):
                    return

    def shutdown(self):
        self.stopping.set()
        super().shutdown()


def wait_jobs(app):
    """等后台任务做完。导出做完会自动开始学习，所以等到没有新任务为止。"""
    while busy := [job for job in list(app.jobs.values()) if job.thread.is_alive()]:
        for job in busy:
            job.thread.join()


def run(cfg, self_test=False):
    from attune.server import App

    app = App(cfg)
    try:
        with DesktopServer(app, 0 if self_test else 8765) as srv:
            worker = threading.Thread(target=srv.serve_forever)
            worker.start()
            try:
                if self_test:
                    check_runtime(srv.server_port)
                else:
                    url = f"http://127.0.0.1:{srv.server_port}/"
                    if not native_window(url, cfg.data, "edgechromium", app):
                        open_window(url, cfg.data)
                        srv.wait_for_close()
            finally:
                srv.shutdown()
                worker.join()
    finally:
        wait_jobs(app)
        app.cat.close()


def check_runtime(port):
    """在成品里实际加载原生库，并从临时空目录读取界面。"""
    from http.client import HTTPConnection
    import tkinter
    import cv2
    import onnxruntime
    import rawpy

    if not cv2.__version__ or not rawpy.libraw_version or not tkinter.TclVersion:
        raise RuntimeError(desktop_text("无法加载图像库或文件夹选择器。"))
    if getattr(sys, "frozen", False):       # 少了它软件也能开，但会悄悄退回浏览器窗口，打包时必须发现
        import webview.platforms.edgechromium  # noqa: F401
    providers = onnxruntime.get_available_providers()
    if "CPUExecutionProvider" not in providers:
        raise RuntimeError(desktop_text("无法使用 CPU 推理。"))
    if getattr(sys, "frozen", False) and directml_enabled() != ("DmlExecutionProvider" in providers):
        raise RuntimeError(desktop_text("DirectML 构建选项和实际打包的推理库不一致。"))
    for path in ("/", "/web/app.js", "/web/masks.js", "/web/heal.js", "/web/app.css", "/web/icon.svg", "/api/language", "/api/projects"):
        conn = HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            conn.request("GET", path)
            response = conn.getresponse()
            body = response.read()
            if response.status != 200 or not body:
                raise RuntimeError(desktop_text("无法读取 {path}", path=path))
            if path == "/" and b'EventSource("/_window")' not in body:
                raise RuntimeError(desktop_text("首页缺少窗口连接，无法判断何时退出。"))
        finally:
            conn.close()


def pick_folder(args):
    # 冻结后 exportplan 用本程序启动选择器。只接受内置指令，不执行命令行传来的代码。
    from attune.exportplan import _PICK, _SHARP

    if len(args) not in (4, 5) or args[:2] != ["-c", _PICK]:
        return 1
    import tkinter as tk
    from tkinter import filedialog

    exec(_SHARP, {})
    root = tk.Tk()
    try:
        root.withdraw()
        root.attributes("-topmost", True)
        if args[4:]:
            path = filedialog.askopenfilename(parent=root, initialdir=args[2] or None, title=args[3],
                                              filetypes=[(args[4], args[4].split())])
        else:
            path = filedialog.askdirectory(parent=root, initialdir=args[2] or None,
                                           title=args[3], mustexist=False)
    finally:
        root.destroy()
    # 无控制台程序的 sys.stdout 可能为空，直接写父进程传来的管道。
    if path:
        import ctypes
        import msvcrt

        handle = ctypes.windll.kernel32.GetStdHandle
        handle.restype = ctypes.c_void_p
        fd = msvcrt.open_osfhandle(handle(-11), os.O_BINARY | os.O_WRONLY)
        with os.fdopen(fd, "wb") as pipe:
            pipe.write(path.encode("utf-8"))
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["-c"]:
        sys.exit(pick_folder(sys.argv[1:]))
    if sys.argv[1:] == ["--self-test"]:
        import tempfile

        try:
            with tempfile.TemporaryDirectory() as tmp:
                run(Config(Path(tmp), cpu=True), self_test=True)
        except Exception:
            # 自动构建时不弹出需要人工关闭的错误窗口。
            if sys.stderr is not None:
                import traceback
                traceback.print_exc()
            sys.exit(1)
        sys.exit(0)
    try:
        launch()
    except Exception as exc:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, str(exc), desktop_text("同调启动失败"), 0x10)
        sys.exit(1)
