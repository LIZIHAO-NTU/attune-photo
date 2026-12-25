"""0.2.1 连续操作回归。只用程序生成的照片，服务只监听本机。"""
import json
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image
from test_retest5 import (PORT, ROOT, _edit, _export, _job, _open, _photos, _request, _select,
                          _server, _space, _status, _view, _wait)


@contextmanager
def _pause(obj, method, at=1):
    """第 at 次真实调用结束后暂停，让另一个 HTTP 请求赶得上操作。"""
    original = getattr(obj, method)
    reached, resume = threading.Event(), threading.Event()
    count = 0

    def run(*args, **kwargs):
        nonlocal count
        result = original(*args, **kwargs)
        count += 1
        if count == at:
            reached.set()
            assert resume.wait(30), "未收到继续信号"
        return result

    with patch.object(obj, method, run):
        try:
            yield reached
        finally:
            resume.set()


def _cancel(path, body, obj, method, at):
    with _pause(obj, method, at) as reached:
        jid = _request("/api/" + path, body)["job"]
        assert reached.wait(15), _status(jid)
        state = _status(jid)
        assert state["status"] == "running" and 0 < state["done"] < state["total"], state
        _request("/api/job/cancel", dict(job=jid))
    return _wait(jid, "cancelled")


def _jpgs(folder, n):
    files = list(folder.rglob("*.jpg"))
    assert len(files) == n, len(files)
    for f in files:
        with Image.open(f) as im:
            im.load()
    return {f: f.read_bytes() for f in files}


def test_cancel_import_sync_export_then_retry():
    from attune import outfmt
    from attune.importer import ImportJob
    from attune.intent import SyncJob
    with _space() as root, _server(root) as app:
        src = _photos(root, 40, size=240)
        original = _jpgs(src, 40)
        _cancel("import", dict(folder=str(src)), ImportJob, "tick", 12)
        assert not _request("/api/projects")["projects"]
        pid, ids = _open(src)
        assert len(set(ids)) == 40 and len(_request("/api/projects")["projects"]) == 1
        _select(pid, ids)
        _edit(pid, ids[0])
        _edit(pid, ids[4])
        edits = _view(pid)["edits"]
        sync = dict(project=pid, version="v1", src=ids[0], targets=ids[1:], masks=True, adapt=True)
        _cancel("sync", sync, SyncJob, "tick", 8)
        assert _view(pid)["edits"] == edits
        assert len(_job("sync", **sync)["wrote"]) == 39
        new = _view(pid)["edits"]
        assert new[str(ids[4])]["crop"] == edits[str(ids[4])]["crop"]
        assert all(new[str(i)]["masks"] for i in ids)
        folder = root / "初选 交付"
        opt = dict(project=pid, ids=ids, folder=str(folder), fmt="jpeg", xmp=True)
        st = _cancel("export", opt, outfmt, "save", 6)
        assert st["saved"] == 6
        saved = _jpgs(folder, 6)
        assert len(list(folder.rglob("*.xmp"))) == 6
        assert len([p for p in folder.rglob("*") if p.is_file()]) == 12
        _export(pid, ids, folder, xmp=True)
        assert saved.items() <= _jpgs(folder, 46).items()
        assert _jpgs(src, 40) == original
        partial = [e["shots"] for e in app.profile.read_events() if e["kind"] == "export_partial"]
        assert partial == [ids[:6]], partial


@contextmanager
def _interrupt(root, task):
    # 让独立子进程在指定进度直接退出，不走关闭流程。只持有本次启动的子进程句柄。
    child = """
import sys, os, time
from pathlib import Path
sys.path[:0] = sys.argv[1:3]
from test_retest6 import _server, _pause
from attune import outfmt
from attune.importer import ImportJob
from attune.intent import SyncJob
target = {"export": (outfmt, "save", 4), "import": (ImportJob, "tick", 10),
          "sync": (SyncJob, "tick", 8)}[sys.argv[3]]
root = Path.cwd()
with _server(root), _pause(*target) as reached:
    (root / sys.argv[3]).touch()
    if reached.wait(60):
        os._exit(71)
"""
    with subprocess.Popen([sys.executable, "-B", "-c", child, str(ROOT), str(ROOT / "tests"), task],
                          cwd=root) as proc:
        try:
            deadline = time.monotonic() + 25
            while not (root / task).exists():
                assert proc.poll() is None and time.monotonic() < deadline, ("子程序没启动好", proc.poll())
                time.sleep(.05)
            yield
            assert proc.wait(25) == 71
        finally:
            if proc.poll() is None:
                proc.kill()


def test_abrupt_exit_import_and_sync():
    with _space() as root:
        src = _photos(root, 32, size=240)
        original = _jpgs(src, 32)
        with _interrupt(root, "import"):
            _request("/api/import", dict(folder=str(src)))
        with _server(root):
            assert not _request("/api/projects")["projects"]
            pid, ids = _open(src)
            assert len(set(ids)) == 32
            _select(pid, ids[:10])
            _edit(pid, ids[0])
            _edit(pid, ids[2])
            before = _view(pid)
        sync = dict(project=pid, version="v1", src=ids[0], targets=ids[1:], masks=True, adapt=True)
        with _interrupt(root, "sync"):
            _request("/api/sync", sync)
        with _server(root):
            after = _view(pid)
            for key in ("selected", "vedits", "items"):
                assert before[key] == after[key], key
            assert len(_job("sync", **sync)["wrote"]) == 31
            assert _jpgs(src, 32) == original


def test_abrupt_exit_during_export():
    with _space() as root:
        src = _photos(root, 20, size=400)
        original = _jpgs(src, 20)
        target = root / "交付"
        with _interrupt(root, "export"):
            pid, ids = _open(src)
            _select(pid, ids)
            _request("/api/stars", dict(project=pid, id=ids[0], n=5))
            _edit(pid, ids[0])
            before = _view(pid)
            _request("/api/export", dict(project=pid, folder=str(target), ids=ids, fmt="jpeg"))
        kept = [f for f in target.rglob("*.jpg") if f.stat().st_size]
        assert len(kept) >= 3
        with _server(root):
            after = _view(pid)
            for key in ("selected", "vedits", "items"):
                assert after[key] == before[key], key
            for f in kept:
                with Image.open(f) as im:
                    im.load()
            _export(pid, ids, root / "重开后交付")
            _jpgs(root / "重开后交付", 20)
            assert _jpgs(src, 20) == original


def _user(action, name):
    result = _request("/api/profile/" + action, dict(name=name))
    assert result["current"] == name, result
    return result


def test_mix_remove_restore_rotate_profiles_cache():
    with _space() as root:
        src = _photos(root, long=True, size=480)
        original = _jpgs(src, 6)
        with _server(root):
            owner = _user("create", "小 林")["current"]
            pid, ids = _open(src)
            sid = ids[0]
            shot = dict(project=pid, id=sid)
            _request("/api/stars", dict(shot, n=5))
            saved = _edit(pid, sid)
            _export(pid, [sid], root / "初版")
            delivered = _jpgs(root / "初版", 1)
            thumb = f"/thumb/{sid}?s=440"
            first = _request(thumb)
            turned = _request("/api/rotate", dict(shot, q=1))["project"]
            rotated = turned["edits"][str(sid)]
            assert rotated["crop"]["w"] == saved["crop"]["h"]
            assert rotated["masks"] != saved["masks"]
            assert _request(thumb) != first
            _request("/api/shot/remove", shot)
            assert sid not in [i["id"] for i in _view(pid)["items"]]
            assert not _view(pid)["selected"]
            _user("create", "第二位")
            assert not _request("/api/projects")["projects"]
            _request("/api/shot/restore", shot, status=400)
            assert _request("/api/cache/clear", dict(kinds=["thumbs", "ai"]))["freed"] > 0
            _user("switch", owner)
            _request("/api/shot/restore", shot)
            restored = _view(pid)
            assert restored["selected"] == [sid] and restored["items"][0]["stars"] == 5
            assert restored["edits"][str(sid)] == rotated
            _request("/api/rotate", dict(shot, q=-1))
            assert _request(thumb) == first
            _request("/api/project/delete", dict(id=pid))
            assert not _request("/api/projects")["projects"]
            _request("/api/cache/clear", dict(kinds=["thumbs"]))
            _request("/api/project/restore", dict(id=pid))
        with _server(root):
            assert _request("/api/profile")["current"] == owner
            restored = _view(pid)
            assert restored["selected"] == [sid] and restored["items"][0]["stars"] == 5
            final = restored["edits"][str(sid)]
            assert final["crop"] == saved["crop"] and final["tweak"] == saved["tweak"]
            _export(pid, [sid], root / "复核")
            assert list(_jpgs(root / "复核", 1).values()) == list(delivered.values())
            assert delivered == _jpgs(root / "初版", 1)
            assert original == _jpgs(src, 6)


def test_upgrade_tone_across_users_and_trash():
    # 去掉本次空目录启动时创建的标记，模拟升级前尚未执行过本色迁移的目录。
    with _space() as root:
        with _server(root) as app:
            _user("create", "林 夏")
            pid, ids = _open(_photos(root, size=260))
            _select(pid, ids[:2])
            _export(pid, ids[:2], root / "甲")
            # 还原 0.1 仅记导出张数的日志，末尾再留一条未写完的记录。
            events = app.profile.read_events()
            assert events[-1]["kind"] == "export"
            del events[-1]["shots"]
            log = app.profile.events
            legacy = "".join(json.dumps(e) + "\n" for e in events) + '{"kind":"exp'
            log.write_text(legacy, "utf8")
            _request("/api/project/delete", dict(id=pid))
            users = _user("create", "林_夏")["profiles"]
            other, same = _open(root / "旅行 杭州" / "相机 卡")
            assert same == ids
            _edit(other, ids[2])
            _job("sync", project=other, src=ids[2], targets=[ids[3]], version="v1")
            _request("/api/project/delete", dict(id=other))
            marker = app.cfg.data / "old_tone.json"
            marker.unlink()
        for attempt in range(2):
            with _server(root) as app:
                assert _request("/api/profile")["profiles"] == users
                assert {i for i in ids if app.old_tone(i)} == set(ids[:4])
                assert log.read_text("utf8") == legacy
                if not attempt:
                    _request("/api/project/restore", dict(id=other))
                    _select(other, ids[-1:])
                    _export(other, ids[-1:], root / "乙")
                assert str(ids[3]) in _view(other)["edits"]


def _training_project(root, n=32, raw=False):
    import numpy as np
    from test_retest import _dng
    src = _photos(root, n, size=240)
    if raw:
        for path in src.glob("*.jpg"):
            _dng(path.with_suffix(".dng"))

    class Direction:
        # 一直只选横片，提供可重复的偏好信号。只替换模型推理。
        provider = "测试"

        def __call__(self, images):
            return np.array([[1, 0] if im.width > im.height else [0, 1] for im in images], dtype="float32")

    with patch("attune.importer._embedder", return_value=Direction()):
        pid, ids = _open(src)
    assert len(ids) == n and _view(pid)["auto_cull"]
    for i in _view(pid)["selected"]:
        _request("/api/toggle", dict(project=pid, id=i, on=False))
    _select(pid, ids)
    if not raw:
        for i in ids[1::2]:
            _request("/api/toggle", dict(project=pid, id=i, on=False))
    return pid, ids


def test_auto_learning_while_exporting_twice_and_switching():
    from attune import learn
    with _space() as root, _server(root, features=True) as app:
        owner = _user("create", "摄影师 甲")["current"]
        prof = app.profile
        pid, ids = _training_project(root)
        folder = root / "连导"
        opt = dict(project=pid, ids=ids[::2], folder=str(folder), xmp=False, fmt="jpeg")
        with _pause(learn, "export_labels") as reading:
            first = _job("export", **opt)
            jid = first["learn"]
            assert reading.wait(15), _status(jid)
            second = _job("export", **opt)
            assert second["learn"] is None and first["saved"] == second["saved"] == 16
            assert _status(jid)["status"] == "running"
            _user("create", "助理 乙")
            assert app.jobs[jid].app.profile is prof
        assert _wait(jid)["updated"] and prof.current_head() is not None
        assert not app.profile.current_head()
        assert not [e for e in app.profile.read_events() if e["kind"] == "export"]
        _user("switch", owner)
        assert [e["shots"] for e in prof.read_events() if e["kind"] == "export"] == [ids[::2]] * 2
        _jpgs(folder, 32)
        with _pause(learn, "export_labels") as reading:
            third = _job("export", **opt)
            assert reading.wait(15)
            _request("/api/job/cancel", dict(job=third["learn"]))
        obj = app.jobs[third["learn"]]
        obj.thread.join(30)
        final = _status(third["learn"])
        print("选片学习收到取消后的终态", final["status"], "更新偏好", final["updated"])
        assert final["status"] in ("done", "cancelled") and not final["error"]
        assert not final["updated"] and app.profile.current_head() is not None
        _jpgs(folder, 48)


def test_color_learning_cancel_resume_and_switch():
    from attune import color_learn as color
    with _space() as root, _server(root, features=True) as app:
        owner = _user("create", "调色 甲")["current"]
        pid, ids = _training_project(root, 20, raw=True)
        prof, slot = app.profile, app.active_slot()
        for i in ids:
            _request("/api/look/choose", dict(project=pid, shot=i, version="v1",
                                             style="本色", tweak={"exposure": .45}))
        first = _export(pid, ids, root / "输出")
        assert first["color"]["n"] == 20, first
        assert not color.read(prof, slot)["samples"]
        _cancel("learn/color", {}, color.ColorLearnJob, "tick", 5)
        data = color.read(prof, slot)
        assert len(data["samples"]) == 4 and len(data["pending"]) == 16
        assert not data["trained"]
        second = _export(pid, ids, root / "输出")
        assert second["color"]["n"] == 16
        with _pause(color.ColorLearnJob, "tick", 4) as reached:
            jid = _request("/api/learn/color", {})["job"]
            assert reached.wait(20), _status(jid)
            _user("create", "调色 乙")
        learned = _wait(jid)
        print("调色学习完成后是否更新偏好", learned["updated"])
        assert learned["done"] == 16 and learned["updated"]
        theirs = color.read(app.profile, app.active_slot())
        assert not theirs["samples"] and not theirs["pending"] and not theirs["trained"]
        _user("switch", owner)
        data = color.read(app.profile, slot)
        assert not data["pending"] and set(data["samples"]) == set(map(str, ids))
        _jpgs(root / "输出", 40)


def test_close_waits_for_real_export_and_learning():
    from concurrent.futures import ThreadPoolExecutor
    from attune import learn, outfmt
    sys.path.insert(0, str(ROOT / "packaging" / "windows"))
    try:
        from launcher import CloseChoice, wait_jobs
    finally:
        sys.path.pop(0)
    with _space() as root, _server(root, features=True) as app:
        pid, ids = _training_project(root)
        with ThreadPoolExecutor(1) as workers, _pause(learn, "export_labels") as learning:
            with _pause(outfmt, "save", 16) as exporting:
                job = _request("/api/export", dict(project=pid, ids=ids[::2],
                                                   folder=str(root / "关窗"), fmt="jpeg"))["job"]
                assert exporting.wait(20), _status(job)
                choice = CloseChoice(app.cfg.data, app)
                choice.window = Mock()
                assert choice.busy()
                choice.close_choice("quit")
                choice.window.destroy.assert_called_once()
                assert app.jobs[job].cancelled
                closing = workers.submit(wait_jobs, app)
                assert not closing.done()
            assert learning.wait(20), _status(job)
            jid = _wait(job)["learn"]
            app.jobs[job].thread.join(10)
            assert not app.jobs[job].thread.is_alive()
            assert _status(jid)["status"] == "running"
            time.sleep(.1)
            assert not closing.done(), "导出已结束，学习还在读选片记录，不能关闭数据库"
        closing.result()
        assert _wait(jid)["updated"] and app.profile.current_head() is not None
        assert all(not j.thread.is_alive() for j in app.jobs.values())
        _jpgs(root / "关窗", 16)


def _render_large(pid):
    # 沿用假页面的节点，用真实 app.js 和测试服务的 HTTP 响应。只计脚本耗时，不计浏览器排版。
    page = (ROOT / "tests" / "retest3.js").read_text("utf8").split("function cases()")[0]
    page = page.replace("ctx.boot = requests.shift();", """
    ctx.boot = requests.shift();
    ctx.projectID = process.argv[1];
    ctx.fetch = (url, opts) => fetch("http://127.0.0.1:PORT" + url, opts);
    """.replace("PORT", str(PORT)))
    page += """
function cases(){
  return (async () => {
    const ms = {};
    let start = Date.now();
    P = await api('/api/project?id='+projectID);
    assert.ok(P.items, P.error);
    ms.open = Date.now()-start;
    for (const f of ['all', 'star', 'sel', 'all']) {
      start = Date.now();
      setF(f);
      ms[f] = [Date.now()-start, ($('#app').innerHTML.match(/class="card /g)||[]).length];
    }
    const id=P.items[1].id;
    ms.clicks=[];
    for (let j=0;j<6;j++){
      start=Date.now();
      await tog(id);
      ms.clicks.push(Date.now()-start);
      assert.equal(P.selected.includes(id),j%2===0);
    }
    start=Date.now();
    await expPage();
    ms.grid=[Date.now()-start, ($('#xgrid').innerHTML.match(/class="xc on"/g)||[]).length];
    assert.deepEqual([...$('#xgrid').innerHTML.matchAll(/class="xc on" data-id="([0-9]+)"/g)].map(m=>+m[1]),
                     [...P.selected]);
    return ms;
  })()
}
page().then(m=>console.log(JSON.stringify(m)));
"""
    result = subprocess.run(["node", "-e", page, pid], cwd=ROOT / "tests", timeout=45,
                            capture_output=True, encoding="utf8")
    assert result.returncode == 0 and result.stdout.strip(), result.stderr[:1200]
    return json.loads(result.stdout)


def test_1500_open_filter_select_export_list():
    with _space() as root:
        src = _photos(root, 1500, size=144)
        with _server(root):
            start = time.perf_counter()
            pid, ids = _open(src)
            assert len(set(ids)) == 1500
            initial = time.perf_counter() - start
            durations = []
            for sid in ids[::5]:
                start = time.perf_counter()
                _select(pid, [sid])
                durations.append((time.perf_counter() - start) * 1000)
            for sid in ids[::100]:
                _request("/api/stars", dict(project=pid, id=sid, n=5))
        with _server(root):
            start = time.perf_counter()
            assert _request("/api/projects")["projects"][0]["id"] == pid
            listing = time.perf_counter() - start
            start = time.perf_counter()
            view = _view(pid)
            opened = time.perf_counter() - start
            assert set(view["selected"]) == set(ids[::5]) and not view["missing"]
            print("导入含首次打开 %.2f 秒，重启后主页 %.0f 毫秒，打开 %.0f 毫秒，勾选中位/95%%/最长 %.1f/%.1f/%.1f 毫秒" %
                  (initial, listing*1000, opened*1000, sorted(durations)[149],
                   sorted(durations)[284], max(durations)))
            ms = _render_large(pid)
            print("页面耗时（毫秒）及卡片数", ms)
            assert [ms[k][1] for k in ("all", "star", "sel", "grid")] == [1500, 15, 300, 300]
            assert _view(pid)["selected"] == view["selected"]
            for i in ids[:60:5]:
                assert _request(f"/thumb/{i}?s=440")[:2] == b"\xff\xd8"
                assert _request(f"/look/{i}?w=440")[:2] == b"\xff\xd8"
            _export(pid, ids[::150], root / "大项目抽取")
            _jpgs(root / "大项目抽取", 10)
