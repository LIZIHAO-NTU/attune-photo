"""0.2.0 发布回归。只向自己启动的 127.0.0.1 发 HTTP 请求。"""
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
TMP = ROOT / "tmp-retest" / "round5"
with socket.socket() as _s:                    # 几份测试同时跑也不会抢同一个端口
    _s.bind(("127.0.0.1", 0))
    PORT = int(os.environ.setdefault("ATTUNE_TEST_PORT", str(_s.getsockname()[1])))      # 测试另开的程序用同一个


@contextmanager
def _space():
    TMP.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=TMP) as d:
        yield Path(d)


def _photos(root, n=6, long=False, size=800):
    src = root / "旅行 杭州" / "相机 卡"
    if long:
        while len(str(src)) < 265:
            src /= "西湖 十二月 日落和夜景"
    src.mkdir(parents=True)
    y, x = np.indices((size * 2 // 3, size))
    for i in range(n):
        a = np.stack((x + 19*i, y + i, (x+y)//2 + 7*i), axis=-1).astype("uint8")
        im = Image.fromarray(a if i % 2 == 0 else np.rot90(a))
        ex = Image.Exif()
        ex[272] = "R5 Test"
        ex[0x8769] = {36867: f"2026:12:12 18:{i//60:02d}:{i%60:02d}", 34855: 200,
                      37386: 35, 33437: 4, 33434: .01}
        im.save(src / f"日落 {i:04d}.jpg", exif=ex, quality=92)
    return src


def _request(path, body=None, status=200):
    conn = HTTPConnection("127.0.0.1", PORT, timeout=30)
    try:
        payload = None if body is None else json.dumps(body).encode()
        conn.request("GET" if body is None else "POST", path, payload, {"Content-Type": "application/json"})
        resp = conn.getresponse()
        buf = resp.read()
        data = json.loads(buf) if resp.getheader("Content-Type", "").startswith("application/json") else buf
        if status is None:
            return resp.status, data
        assert resp.status == status, (path, resp.status, buf[:280])
        return data
    finally:
        conn.close()


@contextmanager
def _server(root, features=False):
    from attune.config import Config
    from attune.server import App, _Server
    data = root / "数据"
    data.mkdir(exist_ok=True)
    cfg = Config(data, cpu=True)
    if features:
        cfg.model = data / "测试.onnx"
        cfg.model.touch()
    app = App(cfg)
    app._dl = root / "导出"
    try:
        with _Server(("127.0.0.1", PORT), app) as server:
            worker = threading.Thread(target=server.serve_forever, args=(.025,))
            worker.start()
            try:
                yield app
            finally:
                server.shutdown()
                worker.join(10)
                for job in list(app.jobs.values()):
                    job.thread.join(60)
                    assert not job.thread.is_alive()
    finally:
        app.cat.close()


def _status(jid):
    return _request("/api/import/status?job=" + jid)


def _wait(jid, want="done", timeout=100):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        st = _status(jid)
        if st["status"] != "running":
            assert st["status"] == want, (jid, str(st)[:500])
            return st
        time.sleep(.03)
    raise AssertionError(("等待超时", jid, str(st)[:300]))


def _job(path, **kw):
    return _wait(_request("/api/" + path, kw)["job"])


def _view(pid):
    return _request("/api/project?id=" + pid)


def _open(src):
    pid = _job("import", folder=str(src), name="旅拍 第一组")["project"]
    return pid, [item["id"] for item in _view(pid)["items"]]


def _select(pid, ids):
    for sid in ids:
        _request("/api/toggle", dict(project=pid, id=sid, on=True))


def _edit(pid, sid):
    masks = [dict(id="m1", ops={"exposure": -.8},
                  parts=[dict(id="p", kind="linear", x0=.1, y0=.2, x1=.7, y1=.8)])]
    token = _request("/api/mask/draft", dict(shot=sid, masks=masks))["token"]
    assert _request("/api/mask/check", dict(shot=sid, token=token))["parts"][0]["area"] > 0
    _request("/api/look/choose", dict(project=pid, shot=sid, style="本色", version="v1",
                                      tweak={"contrast": .3, "exposure": .25}, masks=masks,
                                      crop=dict(x=.1, y=.1, w=.7, h=.8, angle=0)))
    return _view(pid)["edits"][str(sid)]


def _export(pid, ids, folder, fmt="jpeg", size=0, originals="none", xmp=False):
    st = _job("export", project=pid, folder=str(folder), ids=ids, fmt=fmt, size=size,
              originals=originals, xmp=xmp, version="v1")
    assert st["saved"] == len(ids), st
    if st.get("learn"):
        _wait(st["learn"])
    return st


def test_new_offline_full_session():
    from attune.outfmt import FORMATS
    with _space() as root, _server(root):
        src = _photos(root, long=True)
        sources = {p.name: p.read_bytes() for p in src.iterdir()}
        assert _request("/api/language")["first"]
        assert _request("/api/language", {"language": "zh"})["language"] == "zh"
        _request("/api/settings", {"experience": "beginner"})
        assert not _request("/api/vision")["ready"]
        pid, ids = _open(src)
        assert len(ids) == 6 and not _view(pid)["selected"]
        assert "ISO200" in _view(pid)["items"][0]["exif"]
        _select(pid, ids[:2])
        _request("/api/stars", dict(project=pid, id=ids[2], n=5))
        assert _request(f"/thumb/{ids[0]}?s=440")[:2] == b"\xff\xd8"
        saved = _edit(pid, ids[0])
        _job("sync", project=pid, version="v1", src=ids[0], targets=ids[1:3], masks=True)
        view = _view(pid)
        assert view["selected"] == ids[:3] and view["items"][2]["stars"] == 5
        assert saved["masks"] and saved["crop"]
        for sid in ids[1:3]:
            edit = view["edits"][str(sid)]
            assert edit["masks"] == saved["masks"] and edit["tweak"] == saved["tweak"] and not edit.get("crop")
        assert _request(f"/look/{ids[0]}?p={pid}&ver=v1&w=full")[:2] == b"\xff\xd8"
        plans = _request("/api/export/plans")
        assert plans["formats"]
        dest = root / "成片 交付"
        for fmt, (_, ext, _) in FORMATS.items():
            for size in (0, 480):
                folder = dest / fmt / str(size)
                _export(pid, ids[:3], folder, fmt, size)
                files = sorted(folder.glob("*" + ext))
                assert len(files) == 3
                for i, f in enumerate(files):
                    with Image.open(f) as im:
                        im.load()
                        assert max(im.size) == (size or (560 if i == 0 else 800)), (f, im.size)
                        assert (im.width < im.height) == (i == 1)
        for run in (1, 2):
            folder = root / "原片 副本"
            st = _export(pid, ids[:3], folder, "none", originals="all", xmp=True)
            assert st["copied"] == 3
            assert len(list(folder.glob("*.xmp"))) == run * 3
            copies = list(folder.glob("*.jpg"))
            assert len(copies) == run * 3
            for name in sorted(sources)[:3]:
                assert sum(f.read_bytes() == sources[name] for f in copies) == run
        assert {p.name: p.read_bytes() for p in src.iterdir()} == sources


def _git():
    git = os.environ.get("R5_GIT") or shutil.which("git")
    if not git:
        git = next(iter((Path(os.environ["LOCALAPPDATA"]) / "GitHubDesktop").glob(
            "app-*/resources/app/git/cmd/git.exe")), None)
    assert git, "需要本地 Git 读取旧版代码"
    return str(git)


def _old_data(root, rev, version):
    # 历史版本只从共享 Git 对象读取，不切换工作区。旧版也只监听本机。
    def show(name):
        return subprocess.check_output([_git(), "show", rev + ":attune" + name], cwd=ROOT)

    lib = root / "旧版" / "attune"
    lib.mkdir(parents=True)
    for name in show("").decode().splitlines():
        if name.endswith(".py") and Path(name).name == name:
            (lib / name).write_bytes(show("/" + name))
    lang = lib / "web" / "i18n" / "en.json"
    lang.parent.mkdir(parents=True)
    lang.write_bytes(show("/web/i18n/en.json"))
    script = """
import sys, json
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import attune
assert attune.__version__ == sys.argv[2]
sys.path.insert(0, sys.argv[3])
import test_retest5 as t
root = Path.cwd()
with t._server(root) as app:
    t._request('/api/language',dict(language='zh'))
    user=t._request('/api/profile/create',dict(name='老用户'))['current']
    pid,ids=t._open(root/'旅行 杭州'/'相机 卡')
    t._select(pid,ids[:2])
    t._request('/api/stars',dict(project=pid,id=ids[0],n=5))
    saved=t._edit(pid,ids[0])
    t._request('/api/version/create',dict(project=pid,name='初稿',copy_from='v1'))
    rec=t._view(pid)
    (root/'旧状态.json').write_text(json.dumps([user,pid,rec,saved,str(app.profile.events)]),'utf8')
"""
    subprocess.run([sys.executable, "-B", "-c", script, str(lib.parent), version, str(ROOT / "tests")],
                   cwd=root, check=True, timeout=80)
    return json.loads((root / "旧状态.json").read_text("utf8"))


def _upgrade(rev, version):
    with _space() as root:
        _photos(root, 4)
        user, pid, old, saved, events = _old_data(root, rev, version)
        log = Path(events)
        assert log.resolve().is_relative_to(root)
        before = log.read_bytes()
        assert b"style_choice" in before and b"stars" in before
        for _ in range(2):
            with _server(root) as app:
                assert _request("/api/profile")["current"] == user
                assert pid in [p["id"] for p in _request("/api/projects")["projects"]]
                view = _view(pid)
                assert sorted(view["selected"]) == sorted(old["selected"])          # 现在按拍摄时间排
                for k in ("name", "active_version", "vedits", "versions"):
                    assert view[k] == old[k], (k, view[k], old[k])
                assert not view["missing"]
                sid, = (x["id"] for x in view["items"] if x["stars"] == 5)
                assert view["edits"][str(sid)] == saved
                assert _request(f"/look/{sid}?p={pid}&ver=v1&w=440")[:2] == b"\xff\xd8"
                assert log.read_bytes().startswith(before)
                assert {"style_choice", "stars"} <= {e["kind"] for e in app.profile.read_events()}


def test_upgrade_010():
    _upgrade("v0.1.0", "0.1.0")


def test_upgrade_001():
    _upgrade("64fc7f6", "0.0.1")


def test_media_removed_and_returned():
    with _space() as root, _server(root):
        src = _photos(root, 4)
        pid, ids = _open(src)
        _select(pid, ids)
        shot = sorted(src.glob("*.jpg"))[0]
        saved = _edit(pid, ids[0])
        thumb = _request(f"/thumb/{ids[0]}?s=440")
        away = src.with_name("暂时离线")
        src.rename(away)
        assert _view(pid)["missing"] == 4
        assert _request(f"/thumb/{ids[0]}?s=440") == thumb
        _request(f"/look/{ids[0]}?w=600", status=404)
        away.rename(src)
        assert _view(pid)["missing"] == 0
        assert _request(f"/look/{ids[0]}?w=600")[:2] == b"\xff\xd8"
        # 发布版只查同路径换盘符。限制枚举范围，绝不读其他盘。
        import string
        for other in (shot.with_name("改了名字.jpg"), root / shot.name):
            shot.rename(other)
            assert _view(pid)["missing"] == 1
            with patch.object(string, "ascii_uppercase", ROOT.drive[:1]):
                result = _request("/api/relink", {"project": pid})
            assert result == {"fixed": 0, "still": 1}, result
            assert other.exists()
            other.rename(shot)
        assert _view(pid)["edits"][str(ids[0])] == saved
        _export(pid, ids, root / "恢复交付", "png")


def test_upgrade_keeps_users_whose_names_have_spaces(tmp):
    """0.1 的用户名带空格：升级不能多出一个空用户，导出过的照片要认得出来。"""
    from types import SimpleNamespace
    from attune.color_learn import before_new_tone
    from attune.prefs import Profile, list_profiles
    root = tmp / "profiles"
    prof = Profile(root, "林 小雨")
    prof.events.write_text(json.dumps(dict(kind="export", project="p", shots=[7])) + "\n", "utf-8")
    projects = SimpleNamespace(all=lambda: [], dir=tmp / "projects")
    assert before_new_tone(tmp, root, projects) == {7}
    assert list_profiles(root) == ["林 小雨"]


def test_quit_waits_for_job_started_by_another_job():
    """导出收尾时关窗：它接着开始的学习任务也要等完，不能报错。"""
    import sys, threading, time
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packaging" / "windows"))
    from types import SimpleNamespace
    from launcher import wait_jobs
    jobs, done = {}, []

    def job(name, run):
        jobs[name] = SimpleNamespace(thread=threading.Thread(target=run))
        jobs[name].thread.start()

    def export():
        time.sleep(.1)
        job("learn", lambda: (time.sleep(.1), done.append(1)))
    job("export", export)
    wait_jobs(SimpleNamespace(jobs=jobs))
    assert done
