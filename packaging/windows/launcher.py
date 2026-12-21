"""同调 Windows 桌面入口。启动本机服务，用浏览器显示现有界面。"""
import os
import subprocess
import sys
import threading
from pathlib import Path

if __name__ == "__main__" and not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from attune.config import Config
from attune.i18n import read_language, t
from attune.server import _Server

MODEL = Path("models") / "siglip.onnx"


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
    data = Path(os.environ["LOCALAPPDATA"]) / "AttunePhoto"
    if not data.is_absolute():
        raise RuntimeError(desktop_text("无法确定本机用户数据目录。"))
    if getattr(sys, "frozen", False) and data.resolve().is_relative_to(Path(sys.executable).resolve().parent):
        raise RuntimeError(desktop_text("数据目录不能位于同调安装目录内。请将程序和数据分开放置。"))
    cfg = Config.load(data=data, cpu=not directml_enabled())
    cfg.accel = None
    default = data / MODEL
    if not cfg.model or not cfg.model.is_file():
        cfg.model = default if default.is_file() else None
    return cfg


def notify(message):
    import ctypes

    ctypes.windll.user32.MessageBoxW(None, message, desktop_text("同调 Attune Photo"), 0x40)


def explain_model(cfg):
    seen = cfg.data / "model-notice-seen"
    if cfg.model or seen.exists():
        return
    path = cfg.data / MODEL
    path.parent.mkdir(exist_ok=True)
    notify(desktop_text("未找到可选的 SigLIP 模型（约 817 MB）。仍可导入照片和调色。\n\n如需分析画面，请把模型文件放到以下位置，然后重启同调。\n{path}\n\n同调不会自动下载模型。", data=cfg.data, path=path))
    seen.touch()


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
        explain_model(cfg)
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
                    open_window(f"http://127.0.0.1:{srv.server_port}/", cfg.data)
                    srv.wait_for_close()
            finally:
                srv.shutdown()
                worker.join()
    finally:
        for job in app.jobs.values():
            job.thread.join()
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
    from attune.exportplan import _PICK

    if len(args) != 4 or args[:2] != ["-c", _PICK]:
        return 1
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    try:
        root.withdraw()
        root.attributes("-topmost", True)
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
