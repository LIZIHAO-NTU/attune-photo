"""同调 macOS 桌面入口。启动本机服务，用桌面窗口（pywebview，系统自带的 WebKit）显示界面，
用不了时退回 Chrome / Edge 的应用窗口或默认浏览器。

和 Windows 版共用本机服务、窗口长连接和退出逻辑（packaging/windows/launcher.py），这里只放 macOS 自己的部分：
数据目录、系统语言、单实例锁、提示框、打开窗口、证书和自检。
"""
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

if not getattr(sys, "frozen", False):
    root = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(root), str(root / "packaging" / "windows")]

import launcher as common                      # packaging/windows/launcher.py

from attune.config import Config, default_data_dir
from attune.i18n import read_language, t
from attune.models import path as model_path

TITLE = "同调 Attune Photo"
BROWSERS = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
            "/Applications/Chromium.app/Contents/MacOS/Chromium"]


def system_language():
    try:
        out = subprocess.run(["defaults", "read", "-g", "AppleLanguages"], capture_output=True, timeout=5).stdout
        first = out.decode("utf-8", "replace").replace("(", "").strip().split(",")[0].strip().strip('"')
        return "zh" if first.lower().startswith("zh") else "en"
    except (OSError, subprocess.SubprocessError):
        return "en"


def desktop_text(key, *, data=None, **values):
    data = data or default_data_dir()
    lang = read_language(data) if data.is_absolute() else None
    return t(key, lang=lang or system_language(), **values)


def desktop_config():
    data = default_data_dir()
    data.mkdir(parents=True, exist_ok=True)
    # Apple 芯片上 CoreML 对量化模型支持不稳定，测试版先用 CPU（M 系列的 CPU 本身就很快）
    cfg = Config.load(data=data, cpu=True)
    cfg.accel = None
    default = model_path(data, "cull")
    if not cfg.model or not cfg.model.is_file():
        cfg.model = default if default.is_file() else None
    return cfg


def _osa(text):
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"') + '"'


def notify(message, title=None, icon="note"):
    script = (f"display dialog {_osa(message)} with title {_osa(title or desktop_text(TITLE))} "
              f'buttons {{"OK"}} default button "OK" with icon {icon}')
    try:
        subprocess.run(["osascript", "-e", script], capture_output=True, timeout=600)
    except (OSError, subprocess.SubprocessError):
        print(message, file=sys.stderr)


def use_bundled_certificates():
    """打包后的 Python 找不到系统证书，下载模型时会报证书错误；改用随附的 certifi 证书。"""
    if os.environ.get("SSL_CERT_FILE"):
        return
    try:
        import certifi
        os.environ["SSL_CERT_FILE"] = certifi.where()
    except ImportError:
        pass


def launch():
    import fcntl

    cfg = desktop_config()
    with (cfg.data / "launcher.lock").open("a+b") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            notify(desktop_text("同调已在运行，请切回已打开的窗口。如果刚刚关窗，请等后台任务结束后再试。", data=cfg.data))
            return
        run(cfg)


def open_window(url, data):
    for exe in BROWSERS:
        if os.path.isfile(exe):
            try:
                subprocess.Popen([exe, "--app=" + url, "--no-first-run", "--no-default-browser-check",
                                  "--user-data-dir=" + str(data / "Browser")],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
            except OSError:
                continue
    if subprocess.run(["open", url]).returncode:
        raise RuntimeError(desktop_text("无法打开 Edge 或默认浏览器。请检查浏览器设置。"))


def page_key(char, command, shift, control, option):
    """要转给页面的 Command 组合键，返回 (键, 是否按着 Shift)；其他键照常交给系统。"""
    key = (char or "").lower()
    if not command or control or option:
        return None
    if key in ("z", "[", "]") or key in ("a", "y") and not shift or key in ("c", "v") and shift:
        return key, bool(shift)
    return None


def command_keys(window):
    """窗口组件和系统菜单会先拿走 ⌘Z、⌘A 等键，页面收不到。在它们之前接住，交给页面。接不上时按钮照样能用。"""
    try:
        import AppKit

        def on_key(event):
            try:
                flags = event.modifierFlags()
                hit = page_key(event.charactersIgnoringModifiers(), flags & (1 << 20), flags & (1 << 17),
                               flags & (1 << 18), flags & (1 << 19))
            except Exception:
                return event
            if not hit:
                return event
            # 在界面线程里等页面回话会卡死，另开一个线程
            script = f"window.attuneCmd && window.attuneCmd({json.dumps(hit[0])}, {json.dumps(hit[1])})"
            threading.Thread(target=_tell, args=(window, script), daemon=True).start()
            return None

        window.attune_keys = on_key, AppKit.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(1 << 10, on_key)
    except Exception:
        return None
    return on_key


def _tell(window, script):
    try:
        window.evaluate_js(script)
    except Exception:
        pass                                    # 窗口正在关


def check_command_keys():
    """在真正的 macOS 上确认能接住 ⌘Z，普通按键不受影响。"""
    import AppKit
    from types import SimpleNamespace

    got, done = [], threading.Event()
    window = SimpleNamespace(evaluate_js=lambda script: (got.append(script), done.set()))
    on_key = command_keys(window)
    if not on_key or window.attune_keys[1] is None:
        raise RuntimeError("cannot watch Command keys")

    def press(char, flags):
        return AppKit.NSEvent.keyEventWithType_location_modifierFlags_timestamp_windowNumber_context_characters_charactersIgnoringModifiers_isARepeat_keyCode_(
            10, (0, 0), flags, 0, 0, None, char, char, False, 6)
    plain = press("z", 0)
    if on_key(plain) is not plain or on_key(press("z", 1 << 20)) is not None or not done.wait(5) or '"z"' not in got[0]:
        raise RuntimeError("Command keys are not passed to the page")
    AppKit.NSEvent.removeMonitor_(window.attune_keys[1])


def run(cfg, self_test=False):
    from attune.server import App

    app = App(cfg)
    try:
        with common.DesktopServer(app, 0 if self_test else 8765) as srv:
            worker = threading.Thread(target=srv.serve_forever)
            worker.start()
            try:
                if self_test:
                    check_runtime(srv.server_port)
                    check_command_keys()
                else:
                    url = f"http://127.0.0.1:{srv.server_port}/"
                    if not common.native_window(url, cfg.data, "cocoa", app, command_keys):
                        open_window(url, cfg.data)
                        srv.wait_for_close()
            finally:
                srv.shutdown()
                worker.join()
    finally:
        common.wait_jobs(app)
        app.cat.close()


def check_runtime(port):
    """在成品里实际加载原生库，并读取界面。"""
    from http.client import HTTPConnection
    import ssl
    import cv2
    import onnxruntime
    import rawpy

    if not cv2.__version__ or not rawpy.libraw_version:
        raise RuntimeError("cannot load image libraries")
    if "CPUExecutionProvider" not in onnxruntime.get_available_providers():
        raise RuntimeError("onnxruntime has no CPU provider")
    if not ssl.create_default_context().get_ca_certs() and not os.path.isfile(os.environ.get("SSL_CERT_FILE", "")):
        raise RuntimeError("no CA certificates: model downloads would fail")
    try:
        from pillow_heif import register_heif_opener  # noqa: F401
    except ImportError:
        raise RuntimeError("pillow-heif missing") from None
    for path in ("/", "/web/app.js", "/web/masks.js", "/web/heal.js", "/web/app.css", "/web/icon.svg", "/api/language", "/api/projects"):
        conn = HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            conn.request("GET", path)
            response = conn.getresponse()
            body = response.read()
            if response.status != 200 or not body:
                raise RuntimeError(f"cannot read {path}")
            if path == "/" and b'EventSource("/_window")' not in body:
                raise RuntimeError("home page lacks the window connection")
        finally:
            conn.close()


def main():
    common.desktop_text = desktop_text          # 共用部分的报错也按 macOS 的语言设置显示
    use_bundled_certificates()
    if sys.argv[1:] == ["--self-test"]:
        import tempfile
        import traceback

        try:
            with tempfile.TemporaryDirectory() as tmp:
                run(Config(Path(tmp), cpu=True), self_test=True)
        except Exception:
            traceback.print_exc()
            return 1
        print("self-test ok")
        return 0
    try:
        launch()
    except Exception as exc:
        notify(str(exc), desktop_text("同调启动失败"), icon="stop")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
