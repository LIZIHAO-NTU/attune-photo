"""0.2.1 发布检查。模拟 Cocoa 消息和发布环境，不启动桌面程序。"""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from fnmatch import fnmatchcase
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from attune import __version__

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github/workflows"


def _mac():
    with patch.object(sys, "path", [str(ROOT / "packaging/macos"), *sys.path]):
        import attune_mac
    return attune_mac


def test_release_tag_routes():
    def pattern(name):
        workflow = (WORKFLOWS / name).read_text("utf-8")
        return json.loads(re.search(r"^\s*tags: (\[.*\])", workflow, re.M)[1])[0]

    # 这里只换算当前两个过滤器用到的语法，点号必须按字面匹配。
    windows = pattern("windows.yml").replace(".", r"\.")
    mac = pattern("macos.yml")
    for tag in ("v0.2.1", "v" + __version__, "v10.23.104"):
        assert re.fullmatch(windows, tag) and not fnmatchcase(tag, mac)
        assert not re.fullmatch(windows, tag + "-mac1") and fnmatchcase(tag + "-mac1", mac)
    assert not re.fullmatch(windows, "v0.2.1-beta")


def test_release_checkout_includes_upgrade_history():
    """两项升级测试要用旧标签和无标签的提交，不能只检出当前提交。"""
    missing = []
    for name in ("windows.yml", "macos.yml"):
        workflow = (WORKFLOWS / name).read_text("utf-8")
        steps = workflow.split("actions/checkout@", 1)[1].split("python tests/run.py", 1)[0]
        if not re.search(r"(?m)^\s*fetch-depth:\s*0\s*$", steps) and "git fetch --unshallow" not in steps:
            missing.append(name)
    assert not missing, f"{missing} 默认浅检出没有 v0.1.0 和 64fc7f6"


def test_mac_build_target_and_resources():
    from test_windows_package import bundle
    spec = (ROOT / "packaging/macos/AttunePhoto.spec").read_text("utf-8")
    build = (ROOT / "packaging/macos/build.sh").read_text("utf-8")
    workflow = (WORKFLOWS / "macos.yml").read_text("utf-8")
    major = re.search(r'"LSMinimumSystemVersion": "(\d+)\.0"', spec)[1]
    assert f'"${{NEED%%.*}}" -le {major} ]' in build
    assert f"macOS {major} or later" in workflow
    assert 'target_arch="arm64"' in spec and '"webview.platforms.cocoa"' in spec
    assert 'AttunePhoto-$VERSION-mac-arm64.dmg' in build
    web = ROOT / "attune/web"
    assert {p.name for p in web.iterdir() if p.is_file()} <= set(bundle.WEB)
    assert (web / "i18n/en.json").is_file()
    assert not bundle.excluded("attune/web/i18n/en.json")


def test_mac_command_self_test():
    """走完构建时的自检，包括安装和移除同一个监听器。"""
    mac = _mac()
    token = object()
    events = Mock()
    events.addLocalMonitorForEventsMatchingMask_handler_.return_value = token

    def press(kind, point, flags, stamp, number, context, chars, key, repeat, code):
        assert kind == 10 and chars == key == "z" and code == 6
        return SimpleNamespace(modifierFlags=lambda: flags, charactersIgnoringModifiers=lambda: key)

    events.keyEventWithType_location_modifierFlags_timestamp_windowNumber_context_characters_charactersIgnoringModifiers_isARepeat_keyCode_.side_effect = press
    with patch.dict(sys.modules, AppKit=SimpleNamespace(NSEvent=events)):
        mac.check_command_keys()
    assert events.addLocalMonitorForEventsMatchingMask_handler_.call_args.args[0] == 1 << 10
    events.removeMonitor_.assert_called_once_with(token)


def test_mac_command_does_not_wait_for_webkit():
    mac = _mac()
    cmd, shift, option = 1 << 20, 1 << 17, 1 << 19
    started, release, finished = threading.Event(), threading.Event(), threading.Event()
    seen = []

    def evaluate(script):
        seen.append((threading.current_thread(), script))
        started.set()
        release.wait(5)
        finished.set()

    def key(char, flags):
        return SimpleNamespace(modifierFlags=lambda: flags, charactersIgnoringModifiers=lambda: char)

    window = SimpleNamespace(evaluate_js=evaluate)
    with patch.dict(sys.modules, AppKit=SimpleNamespace(NSEvent=Mock())):
        callback = mac.command_keys(window)
    for char, flags in [("中", 0), ("Z", shift), ("", 0), ("a", option | cmd),
                        *[(c, cmd) for c in "cvxqwhm"]]:
        event = key(char, flags)
        assert callback(event) is event
    assert not seen
    try:
        assert callback(key("V", cmd | shift)) is None
        assert started.wait(3) and not finished.is_set()
        assert seen[0][0] is not threading.current_thread()
        assert 'attuneCmd("v", true)' in seen[0][1]
    finally:
        release.set()
    assert finished.wait(3)


def _mac_page(scenario):
    """复用已有的页面环境和操作函数，只在内存里替换场景列表。"""
    node = shutil.which("node")
    if not node:
        print("SKIP 需要本机已有的 Node.js 执行网页脚本")
        return
    source = Path(__file__).with_name("retest5.js").read_text("utf-8")
    start = source.index("\n  return {\n", source.index("function cases()"))
    script = source[:start] + """
  return (async () => {
""" + scenario + """
  })()
}
page("MacIntel").then(() => console.log("OK"), err => {console.error(err); process.exitCode = 1})
"""
    result = subprocess.run([node, "-"], input=script, encoding="utf-8", cwd=ROOT / "tests",
                            capture_output=True, timeout=15)
    assert result.returncode == 0 and result.stdout.strip() == "OK", result.stderr


def test_mac_edit_reloads_after_replug():
    _mac_page("""
    await edit()
    imageLoaded(900, 600)
    $('#hist').getContext = () => ({clearRect(){}})
    edMissing('原片不在', true)
    const count = images.length
    const pending = relink()
    if (has('/api/relink')) take('/api/relink').reply({fixed:0, still:0})
    await pending
    await tick()
    assert.ok(images.slice(count).some(i => i.src?.startsWith('/look/1?')),
              '硬盘已接回原路径，修图页没有重新请求这张照片')
    """)


def test_mac_menu_quit_with_old_minimize_preference(tmp):
    """Cocoa 的菜单退出也触发 closing，旧的最小化选择不应拦住它。"""
    choice = _mac().common.CloseChoice(tmp)
    (tmp / "window.json").write_text('{"close":"min"}', "utf-8")
    done = threading.Event()
    calls = []

    def record(action):
        calls.append(action)
        done.set()
        return True

    choice.window = SimpleNamespace(minimize=lambda: record("min"),
                                    evaluate_js=lambda code: record(code))
    with patch.object(sys, "platform", "darwin"):
        assert choice.on_closing() is False
        assert done.wait(3)
    assert "attuneClose" in calls[0] or "attuneSave" in calls[0], calls


def test_mac_window_uses_system_frame_and_exposes_controls(tmp):
    mac = _mac()
    window, web = Mock(), Mock()
    window.events = SimpleNamespace(**{name: Mock() for name in
                                      ("loaded", "closing", "minimized", "restored", "maximized")})
    callbacks = {}
    for name, hook in vars(window.events).items():
        hook.__iadd__ = lambda self, fn, name=name: callbacks.setdefault(name, fn)
    web.create_window.return_value = window
    dom = SimpleNamespace(DOMEventHandler=lambda fn, **kw: fn)
    drop = Mock()
    drop.__iadd__ = lambda self, fn: callbacks.setdefault("drop", fn)
    window.dom.document.events.drop = drop
    url = "http://127.0.0.1:8765/"
    with patch.dict(sys.modules, {"webview": web, "webview.dom": dom, "AppKit": Mock()}), \
            patch.object(sys, "platform", "darwin"), patch.object(mac.common, "desktop_text", return_value="同调"):
        assert mac.common.native_window(url, tmp, "cocoa", setup=mac.command_keys)
        assert web.create_window.call_args.args[1] == url
        assert web.start.call_args.kwargs["gui"] == "cocoa"
        assert callable(window.attune_keys[0])
        callbacks["loaded"]()
        path = "/Volumes/移动 盘/假照片/"
        callbacks["drop"]({"dataTransfer": {"files": [{"pywebviewFullPath": path}]}})
        assert json.dumps([path]) in window.evaluate_js.call_args.args[0]
        api = {fn.__name__: fn for call in window.expose.call_args_list for fn in call.args}
        assert api["win"]("state") is None
        api["title_color"]("#111111", "#eeeeee")
        assert api["close_mode"]("") == "ask"
        api["close_choice"]("min", False)
        window.minimize.assert_called_once()
        assert api["close_mode"]("") == "ask"
        api["close_choice"]("quit")
        window.destroy.assert_called_once()
        assert callbacks["closing"]()


def test_mac_single_instance_and_restart(tmp):
    mac = _mac()
    lock = SimpleNamespace(LOCK_EX=2, LOCK_NB=4, flock=Mock(side_effect=[None, BlockingIOError(), None]))
    with patch.dict(sys.modules, fcntl=lock), patch.object(mac, "desktop_config", return_value=mac.Config(tmp)), \
            patch.object(mac, "desktop_text", return_value="同调已在运行"), patch.object(mac, "notify") as notify, \
            patch.object(mac, "run") as run:
        run.side_effect = lambda cfg: mac.launch() if run.call_count == 1 else None
        mac.launch()
        assert run.call_count == 1
        notify.assert_called_once_with("同调已在运行")
        mac.launch()
        assert run.call_count == 2
        assert [call.args[1] for call in lock.flock.call_args_list] == [6, 6, 6]


def test_mac_upgrade_data_and_picker(tmp):
    from attune import exportplan, i18n
    mac = _mac()
    data = tmp / "Library/Application Support/AttunePhoto"
    model = data / "models" / "siglip.onnx"
    model.parent.mkdir(parents=True)
    model.touch()
    i18n.save_language(data, "en")
    env = dict(PHOTOASSIST_DATA="", PHOTOASSIST_MODEL="", PHOTOASSIST_ACCEL="")
    with patch.dict(os.environ, env), patch.object(sys, "platform", "darwin"), patch.object(Path, "home", return_value=tmp):
        cfg = mac.desktop_config()
        assert cfg.data == data and cfg.model == model and cfg.cpu and cfg.accel is None
        assert i18n.read_language(cfg.data) == "en"
        assert exportplan.downloads_dir() == tmp / "Downloads"
        path = "/Volumes/移动 盘/样片.xmp"
        with patch.object(subprocess, "run", return_value=SimpleNamespace(
                returncode=0, stdout=(path + "\n").encode())) as run:
            assert exportplan.pick_folder("", '选择"风格"', "*.xmp") == path
            args = run.call_args.args[0]
            assert args[:2] == ["osascript", "-e"] and "choose file " in args[2]
            assert r'选择\"风格\"' in args[2]


def test_mac_finder_and_project_restore():
    from test_retest import _album, _api, _join
    with _album() as (app, pid, ids, photo):
        before = photo.read_bytes()
        body = dict(project=pid, id=ids[0])
        _api(app, "/api/shot/remove", body)
        assert ids[0] not in app.projects.get(pid)["shots"]
        _api(app, "/api/shot/restore", body)
        _api(app, "/api/project/delete", dict(id=pid))
        assert photo.read_bytes() == before
        _api(app, "/api/project/restore", dict(id=pid))
        assert app.projects.get(pid)["shots"] == ids
        app.profile.update_settings(learning=False)
        jid = app.start_export(pid, str(app._dl), False, ids=ids[:1], fmt="none", originals="all")
        assert _join(app.get_job(jid))["copied"] == 1
        assert (app._dl / photo.name).read_bytes() == before == photo.read_bytes()
        with patch.object(sys, "platform", "darwin"), patch.object(subprocess, "Popen") as start:
            _api(app, "/api/shot/reveal", body)
            start.assert_called_once_with(["open", "-R", str(photo)])
            start.reset_mock()
            _api(app, "/api/reveal", dict(job=jid))
            start.assert_called_once_with(["open", str(app._dl)])


def test_mac_reconnected_drive_needs_no_path_change():
    """同一位置重新挂载时，fixed 是改路径的数量，不能用来判断原片能否读取。"""
    import string
    from test_retest import _album, _api
    with _album() as (app, pid, ids, photo), patch.object(sys, "platform", "darwin"), \
            patch.object(string, "ascii_uppercase", ""):
        away = photo.parent.with_name("断开")
        photo.parent.rename(away)
        try:
            assert _api(app, "/api/project?id=" + pid)["missing"] == 3
            assert _api(app, f"/look/{ids[0]}?w=440", status=404)["missing"]
        finally:
            away.rename(photo.parent)
        assert _api(app, "/api/relink", dict(project=pid)) == dict(fixed=0, still=0)
        assert _api(app, "/api/project?id=" + pid)["missing"] == 0
        assert _api(app, f"/look/{ids[0]}?w=440").startswith(b"\xff\xd8")


def test_windows_self_test_without_gpu(tmp):
    """模拟包含 DirectML、没有可用显卡的成品，自检只问提供程序，不要求建立推理会话。"""
    if sys.platform != "win32":
        return
    import onnxruntime as ort
    from test_windows_package import launcher
    providers = ["DmlExecutionProvider", "CPUExecutionProvider"]
    modules = {name: Mock() for name in ("webview", "webview.platforms", "webview.platforms.edgechromium")}
    with patch.dict(sys.modules, modules), patch.object(sys, "frozen", True, create=True), \
            patch.object(launcher, "directml_enabled", return_value=True), \
            patch.object(ort, "get_available_providers", return_value=providers), \
            patch.object(ort, "InferenceSession", side_effect=RuntimeError("没有可用显卡")) as session:
        launcher.run(launcher.Config(tmp), self_test=True)
        session.assert_not_called()
