"""macOS 分支：在 Windows / Linux 上模拟 sys.platform == 'darwin' 检查。"""
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


def test_data_dir_on_mac():
    from attune import config
    with patch.object(sys, "platform", "darwin"), patch.dict("os.environ", {}, clear=False) as env:
        env.pop("PHOTOASSIST_DATA", None)
        d = config.default_data_dir()
    assert d == Path.home() / "Library" / "Application Support" / "AttunePhoto"


def test_pick_folder_mac(tmp):
    from attune import exportplan
    calls = []

    def run(args, **kw):
        calls.append(args)
        return SimpleNamespace(returncode=0, stdout=b"/Users/me/Pictures/Trip/\n", stderr=b"")

    with patch.object(sys, "platform", "darwin"), patch.object(subprocess, "run", run):
        assert exportplan.pick_folder(str(tmp)) == "/Users/me/Pictures/Trip"
    assert calls[0][0] == "osascript" and "choose folder" in calls[0][2] and str(tmp).replace("\\", "\\\\") in calls[0][2]

    cancel = lambda args, **kw: SimpleNamespace(returncode=1, stdout=b"", stderr=b"execution error: User canceled. (-128)")
    with patch.object(sys, "platform", "darwin"), patch.object(subprocess, "run", cancel):
        assert exportplan.pick_folder("") == ""

    broken = lambda args, **kw: SimpleNamespace(returncode=1, stdout=b"", stderr=b"boom")
    with patch.object(sys, "platform", "darwin"), patch.object(subprocess, "run", broken):
        try:
            exportplan.pick_folder("")
            raise AssertionError("should raise")
        except RuntimeError:
            pass


def test_mac_launcher_language_and_window(tmp):
    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(root / "packaging" / "macos"), str(root / "packaging" / "windows")]
    try:
        import attune_mac
    finally:
        del sys.path[:2]
    zh = lambda *a, **k: SimpleNamespace(stdout=b'(\n    "zh-Hans-CN",\n    "en-CN"\n)\n')
    en = lambda *a, **k: SimpleNamespace(stdout=b'(\n    "en-US"\n)\n')
    with patch.object(subprocess, "run", zh):
        assert attune_mac.system_language() == "zh"
    with patch.object(subprocess, "run", en):
        assert attune_mac.system_language() == "en"
    opened = []
    with patch.object(attune_mac, "BROWSERS", []), \
            patch.object(subprocess, "run", lambda args, **k: opened.append(args) or SimpleNamespace(returncode=0)):
        attune_mac.open_window("http://127.0.0.1:8765/", tmp)
    assert opened == [["open", "http://127.0.0.1:8765/"]]


def test_command_keys_go_to_page():
    """⌘Z、⌘A 等转给页面；复制粘贴文字、退出、隐藏仍由系统处理。"""
    import threading
    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(root / "packaging" / "macos"), str(root / "packaging" / "windows")]
    try:
        import attune_mac
    finally:
        del sys.path[:2]
    want = lambda c, shift=False, **k: attune_mac.page_key(c, k.get("command", True), shift, k.get("control", False), k.get("option", False))
    assert want("z") == ("z", False) and want("Z", True) == ("z", True) and want("a") == ("a", False)
    assert want("c", True) == ("c", True) and want("[") == ("[", False) and want("y") == ("y", False)
    assert not any(want(c) for c in "cvxqwhm") and not want("z", command=False) and not want("z", control=True)
    assert not want("", False) and not want(None)

    seen, done = [], threading.Event()
    kit = SimpleNamespace(NSEvent=SimpleNamespace(addLocalMonitorForEventsMatchingMask_handler_=lambda mask, f: "monitor"))
    window = SimpleNamespace(evaluate_js=lambda script: (seen.append(script), done.set()))
    event = lambda flags: SimpleNamespace(modifierFlags=lambda: flags, charactersIgnoringModifiers=lambda: "z")
    with patch.dict(sys.modules, AppKit=kit):
        on_key = attune_mac.command_keys(window)
        plain = event(0)
        assert on_key(plain) is plain and on_key(event(1 << 20 | 1 << 17)) is None and done.wait(5)
    assert 'attuneCmd("z", true)' in seen[0]
    with patch.dict(sys.modules, AppKit=None):          # 接不上也不能影响打开窗口
        assert attune_mac.command_keys(window) is None
