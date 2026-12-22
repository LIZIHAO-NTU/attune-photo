import importlib.util
import os
import socket
import subprocess
import sys
import threading
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch


def _load(name):
    path = Path(__file__).resolve().parents[1] / "packaging/windows" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


launcher = _load("launcher")
bundle = _load("bundle")
launcher.system_language = lambda: "zh"        # 下面核对的是中文提示，不跟着这台电脑的系统语言变


def test_windows_model_path_and_data(tmp):
    env = dict(LOCALAPPDATA=str(tmp), PHOTOASSIST_DATA=str(tmp / "ignored"),
               PHOTOASSIST_MODEL="", PHOTOASSIST_ACCEL=str(tmp))
    with patch.dict(os.environ, env), patch.object(launcher, "notify") as notify:
        cfg = launcher.desktop_config()
        assert cfg.data == tmp / "AttunePhoto" and cfg.model is None
        assert cfg.cpu and cfg.accel is None
        path = cfg.data / "models/siglip.onnx"         # 模型不在安装包里：软件里点「下载」后放到这里
        assert notify.call_count == 0                 # 不再在桌面弹窗，改在软件里问
        assert not path.exists() and not (tmp / "ignored").exists()
        path.parent.mkdir(parents=True)
        path.touch()
        assert launcher.desktop_config().model == path
        with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", str(tmp / "app.exe")):
            try:
                launcher.desktop_config()
            except RuntimeError as exc:
                assert "安装目录" in str(exc)
            else:
                raise AssertionError("不能把数据写进安装目录")


def test_windows_single_instance_and_restart(tmp):
    if sys.platform != "win32":
        return
    cfg = launcher.Config(tmp, model=tmp / "test.onnx")
    with patch.object(launcher, "desktop_config", return_value=cfg), patch.object(launcher, "notify") as notify, \
            patch.object(launcher, "run") as run:
        # 第一次启动尚未返回时再启动一次，第二次不能进入服务。
        def relaunch(_cfg):
            if run.call_count == 1:
                launcher.launch()

        run.side_effect = relaunch
        launcher.launch()
        run.assert_called_once_with(cfg)
        assert "已在运行" in notify.call_args.args[0]
        launcher.launch()
        assert run.call_count == 2


def test_windows_browser_and_fallback(tmp):
    url = "http://127.0.0.1:12345/"
    edge = tmp / "Microsoft/Edge/Application/msedge.exe"
    edge.parent.mkdir(parents=True)
    edge.touch()
    with patch.dict(os.environ, {"ProgramFiles": str(tmp)}, clear=True), \
            patch("subprocess.Popen") as start, patch("webbrowser.open", return_value=True) as default:
        launcher.open_window(url, tmp)
        assert "--app=" + url in start.call_args.args[0] and not default.called
        start.side_effect = OSError
        launcher.open_window(url, tmp)
        default.assert_called_once_with(url)
    assert launcher.pick_folder(["-c", "raise AssertionError()", ""]) != 0


def test_windows_busy_port_and_window_close():
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        port = busy.getsockname()[1]
        with launcher.DesktopServer(None, port) as server:
            assert server.server_address[0] == "127.0.0.1" and server.server_port != port
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            try:
                conn.request("GET", "/_window", headers={"Host": "example.invalid"})
                assert conn.getresponse().status == 403
                conn.request("GET", "/_window")
                response = conn.getresponse()
                assert response.status == 200 and response.readline() == b": ok\n"
                assert server.windows == 1
                response.close()
                conn.close()
                with server.condition:
                    assert server.condition.wait_for(lambda: not server.windows, timeout=5)
                server.wait_for_close(grace=0.01)
            finally:
                conn.close()
                server.shutdown()
                thread.join(5)
            assert not thread.is_alive()


def test_windows_launcher_from_source(tmp):
    if sys.platform != "win32":
        return
    result = subprocess.run([sys.executable, launcher.__file__, "--self-test"], cwd=tmp, timeout=30,
                            env=dict(os.environ, LOCALAPPDATA=str(tmp)), capture_output=True)
    assert result.returncode == 0, result.stderr
    assert not (tmp / "AttunePhoto").exists()


def test_windows_frame_keeps_size_and_falls_back():
    """去掉标题栏后：内容区从窗口最上面开始，窗口位置大小不变；撤掉后恢复系统标题栏。"""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes as w

    user = ctypes.WinDLL("user32")
    user.CreateWindowExW.restype = w.HWND
    user.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, *[ctypes.c_int] * 4,
                                     w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
    user.GetWindowRect.argtypes = [w.HWND, ctypes.c_void_p]
    user.ClientToScreen.argtypes = [w.HWND, ctypes.c_void_p]
    user.DestroyWindow.argtypes = [w.HWND]
    hwnd = user.CreateWindowExW(0, "STATIC", "test", 0x00CF0000, 60, 60, 700, 500, None, None, None, None)
    frame = launcher.Frame()
    assert hwnd and frame.win("state") is None and frame.win("close") is None

    def rect():
        r = w.RECT()
        user.GetWindowRect(hwnd, ctypes.byref(r))
        return r.left, r.top, r.right, r.bottom

    def gap():
        p = w.POINT()
        user.ClientToScreen(hwnd, ctypes.byref(p))
        return p.y - rect()[1]

    try:
        before, caption = rect(), gap()
        assert caption > 20
        frame.hook(hwnd)
        assert gap() == 0 and rect() == before and frame.win("state") == "normal"
        frame.unhook()
        assert gap() == caption and rect() == before and frame.win("state") is None
    finally:
        user.DestroyWindow(hwnd)


def test_windows_package_filters_and_runtime():
    for enabled in (False, True):
        assert bundle.excluded("cv2/OpenCV_VideoIO_FFMPEG4140_64.DLL", enabled)
        assert bundle.excluded("models/siglip.onnx", enabled)
        assert not bundle.excluded("rawpy/raw_r.dll", enabled)
        assert bundle.excluded("DirectML.dll", enabled) != enabled
        package = "onnxruntime-directml" if enabled else "onnxruntime"
        providers = ["CPUExecutionProvider"] + (["DmlExecutionProvider"] if enabled else [])
        with patch.object(bundle.metadata, "distributions", side_effect=lambda name: [name == package]):
            assert bundle.runtime_package(enabled, providers) == package
            try:
                bundle.runtime_package(not enabled, providers)
            except RuntimeError as exc:
                assert "混装" in str(exc)
            else:
                raise AssertionError("构建开关与推理库不一致时应停止")
