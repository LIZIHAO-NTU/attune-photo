"""导出以后自动学习：确实更好才换、以前调好的照片不变、关窗时的选择。"""
import json
import sys
import threading
import time
import types
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from attune import color_learn as C
from attune.benshe import Bias, Params
from attune.benshe_learn import SceneBias
from attune.catalog import Catalog
from attune.config import Config
from attune.learn import export_labels, learning_result, surely_better
from attune.server import App
from test_api import _import, _server


def _stats(**k):
    return dict(dict(L50=50.0, L5=5.0, L95=95.0, a=1.0, b=3.0, C=20.0, Lstd=20.0), **k)


def _samples(shift, n=40, noise=0.5, t=100.0):
    rng = np.random.default_rng(1)
    E = {i: v / np.linalg.norm(v) for i, v in enumerate(rng.normal(size=(n, 16)).astype(np.float32))}
    S = {str(i): dict(n=_stats(), f=_stats(L50=50.0 + shift(rng) + rng.normal(0, noise)), t=t) for i in range(n)}
    return S, E


def test_color_only_changes_when_clearly_better():
    S, E = _samples(lambda r: 6.0)
    model, _, _, ok = C.train(S, E, None, 0.0)
    assert ok and 0.3 < model.predict(E[0]).ev < 0.55                 # 每张都提亮，学得会
    S, E = _samples(lambda r: r.normal(0, 8))
    assert not C.train(S, E, None, 0.0)[3]                             # 乱调，没有规律
    S, E = _samples(lambda r: 6.0)
    assert not C.train(S, E, model, 0.0)[3]                            # 现在的已经够好，不换
    assert not C.train(S, E, SceneBias().fit(np.stack(list(E.values())), [Bias()] * len(E)), 200.0)[3]   # 没有新照片可以检验
    S, E = _samples(lambda r: 6.0, n=12)
    assert not C.train(S, E, None, 0.0)[3]                             # 太少


def test_learning_continues_from_what_it_knows():
    """旧偏好随画面变化很大；这次 26 张都比它再亮一点：接着学，不能把以前的忘掉。"""
    rng = np.random.default_rng(4)
    E = rng.normal(size=(300, 48)).astype(np.float32)
    E /= np.linalg.norm(E, axis=1, keepdims=True)
    scene = [Bias(ev=float(2 * e[0])) for e in E]
    old = SceneBias(lam=0.05).fit(E[:260], scene[:260])
    from attune.benshe_learn import _predict_stats
    S = {str(i): dict(n=_stats(), f=_predict_stats(_stats(), Bias(ev=old.predict(E[i]).ev + 0.3)), t=9.0) for i in range(260, 286)}
    model, _, _, ok = C.train(S, dict(enumerate(E)), old, 1.0)
    gain = np.array([model.predict(e).ev - old.predict(e).ev for e in E[286:]])
    assert ok and abs(gain.mean() - 0.3) < 0.08 and gain.std() < 0.1, (ok, gain)


def test_night_highlight_protection_survives_a_bias():
    p = Params(ev=0.0, temp=0.0, tint=0.0, compress=-0.4, contrast=1.0, sat=1.0)
    assert (p + Bias(ev=0.2)).compress == -0.4


def test_new_taste_leaves_finished_photos_alone():
    with _server() as (request, root):
        pid = _import(request, root)
        shots = request("/api/project?id=" + pid)["items"]
        done, fresh = shots[0]["id"], shots[1]["id"]
        request("/api/look/choose", {"project": pid, "shot": done, "style": "本色", "ops": {"exposure": 0.3}})
        app = App(Config(root, cpu=True), "测试")
        app._old_jpg = {done, fresh}                                  # 测试照片是 JPG：让它们像 RAW 一样用「本色」
        try:
            before = {i: app.base_render(i, 400).copy() for i in (done, fresh)}
            with app.cat.lock:
                E, _ = app.cat.features([done, fresh])

            def model(ev):
                return SceneBias().fit(E, [Bias(ev=ev)] * 2)
            for ev in (0.8, -0.8):                                    # 换两次也不能动它
                with closing(Catalog(app.cfg.catalog)) as cat:
                    C.activate(app.profile, app.active_slot(), model(ev), cat, app.projects)
                app.clear_base_cache()
                assert np.array_equal(app.base_render(done, 400), before[done])
                assert np.abs(app.base_render(fresh, 400) - before[fresh]).mean() > 0.01
        finally:
            app.cat.close()


def test_shot_ids_stay_out_of_shared_profile(tmp):
    import io
    import zipfile
    from attune.prefs import Profile
    from attune.sharing import export_profile
    p = Profile(tmp, "甲")
    C.update(p, "默认", lambda d: d["pins"].update({"7": None}))
    got = export_profile(p)
    names = zipfile.ZipFile(io.BytesIO(got if isinstance(got, bytes) else got[0])).namelist()
    assert not [n for n in names if "color" in n], names


def test_export_queues_only_faithful_raw_edits(tmp):
    app = App(Config(tmp, cpu=True), "甲")
    try:
        rows = [dict(id=i, raw=None if i == 3 else f"{i}.NEF") for i in range(1, 7)]
        edits = {"1": dict(style="本色", tweak=dict(exposure=0.3, denoise=0.5)), "2": dict(style="港风", tweak=dict(exposure=1)),
                 "3": dict(style="本色", tweak=dict(exposure=0.3)), "4": dict(style="本色", tweak=dict(bw=[1, 0, 0])),
                 "5": dict(style="本色", tweak={})}
        rec = dict(id="p", versions=[dict(id="v1", default=dict(style="本色", strength=1.0), edits=edits)], active_version="v1")
        with patch.object(app.cat, "shots", lambda where: rows):
            C.queue(app, rec, range(1, 7), "v1")
        slot = app.active_slot()
        assert C.read(app.profile, slot)["pending"] == {"1": {"exposure": 0.3}, "5": {}, "6": {}}
        assert C.offer(app) is None
        C.update(app.profile, slot, lambda d: d["pending"].update({str(i): {} for i in range(100, 125)}))
        assert C.offer(app) is None                                   # 几乎都没动过滑块：现在的就合适，不打扰
        C.update(app.profile, slot, lambda d: d["pending"].update({str(i): {"temp": 0.2} for i in range(100, 105)}))
        assert C.offer(app)["n"] == 28
    finally:
        app.cat.close()


def test_export_learns_quietly_and_respects_the_switch():
    with _server() as (request, root):
        pid = _import(request, root)

        def export(name):
            job = request("/api/export", {"project": pid, "folder": str(root / name), "xmp": False})["job"]
            for _ in range(300):
                s = request("/api/import/status?job=" + job)
                if s["status"] != "running":
                    return s
                time.sleep(0.03)
        s = export("一")
        assert s["status"] == "done" and s["learn"] and s["color"] is None
        for _ in range(300):
            r = request("/api/import/status?job=" + s["learn"])
            if r["status"] != "running":
                break
            time.sleep(0.03)
        assert r["status"] == "done" and r["updated"] is False
        request("/api/settings", {"learning": False})
        assert "learn" not in export("二")


def test_equal_scores_count_as_half_right():
    from attune.evaluate import auc
    y = np.array([1, 0, 1, 0])
    assert auc(np.zeros(4), y) == 0.5 and auc(np.array([1, 0, 1, 1.0]), y) == 0.75


def test_culling_needs_real_evidence():
    y = np.array([1, 0] * 10)
    good, bad = y + np.linspace(0, .1, 20), np.random.default_rng(0).normal(size=20)
    assert surely_better(good, bad, y)
    assert not surely_better(good, good, y) and not surely_better(bad, good, y)


def test_culling_learns_only_when_it_helps(tmp):
    """20 组照片，用户总选「特征偏向某个方向」的那张：能学会；标签打乱：不换。"""
    rng = np.random.default_rng(2)
    n = 120
    E = rng.normal(size=(n, 16)).astype(np.float32)
    E /= np.linalg.norm(E, axis=1, keepdims=True)
    from collections import defaultdict
    from attune import tech as T
    seen = defaultdict(lambda: 0.1)
    T.vector(seen)                                                    # 让它自己说要哪些指标
    tech = json.dumps(seen)
    rows = [dict(id=i, shot_time=f"2026-01-01 {8 + i // 6 // 6:02d}:{i // 6 % 6 * 10:02d}:{i % 6:02d}") for i in range(n)]
    for kind in ("habit", "noise"):
        app = App(Config(tmp / kind, cpu=True), "甲") if (tmp / kind).mkdir() is None else None
        try:
            want = E[:, 0] > 0 if kind == "habit" else rng.random(n) > 0.5
            for i in range(n):
                app.profile.log("add" if want[i] else "remove", shot=i)
            with patch("attune.learn.load_dataset", return_value=([], None, np.zeros(0, int), np.zeros(0, int))), \
                    patch.object(Catalog, "features", lambda self, ids: (E[ids], [tech] * len(ids))), \
                    patch.object(Catalog, "shots", lambda self, where: rows), \
                    patch("attune.learn.id_scope", lambda col, ids: ("1", ())), \
                    patch("attune.learn.scene_groups", lambda times, e: np.arange(len(times)) // 6):
                with app.cat.lock:
                    app.cat.db.execute("PRAGMA foreign_keys=OFF")
                    for i in range(n):
                        cols = [r[1] for r in app.cat.db.execute("PRAGMA table_info(features)")]
                        vals = {"id": i, "emb": b"xxxx", "tech": tech}
                        app.cat.db.execute(f"INSERT INTO features ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                                           [vals.get(c, "x") for c in cols])
                    app.cat.db.commit()
                r = learning_result(app)
                assert r["updated"] is (kind == "habit"), r
                assert (app.profile.current_head() is not None) is (kind == "habit")
                assert learning_result(app)["updated"] is False       # 没有新的操作，不会反复换
        finally:
            app.cat.close()


def test_export_labels_only_compare_inside_picked_groups():
    rec = dict(id="p", selected=[1], picks=[dict(id=1, group=0), dict(id=2, group=0), dict(id=3, group=1)])
    projects = SimpleNamespace(all=lambda: [rec])
    assert export_labels(projects, []) == {}
    assert export_labels(projects, [dict(kind="export", project="p")]) == {1: 1, 2: 0}


# ---------------------------------------------------------------- 关闭窗口

def _choice(tmp, answer=True, app=None):
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "packaging" / "windows"))
    try:
        import launcher
    finally:
        sys.path.pop(0)
    calls = []
    asked = threading.Event()

    def js(code):
        calls.append("ask")
        asked.set()
        return answer
    win = types.SimpleNamespace(evaluate_js=js, minimize=lambda: (calls.append("min"), asked.set()),
                                restore=lambda: calls.append("restore"), destroy=lambda: (calls.append("destroy"), asked.set()))
    c = launcher.CloseChoice(tmp, app)
    c.window = win

    def click():
        asked.clear()
        r = c.on_closing()
        if r is False:
            assert asked.wait(3)
            time.sleep(0.05)
        return r
    return c, calls, click


def test_close_asks_then_remembers(tmp):
    c, calls, click = _choice(tmp)
    assert click() is False and calls == ["ask"]
    c.close_choice("min", True)
    if sys.platform == "darwin":                                      # Mac 上 ⌘Q 也走这里，不能记住最小化
        assert calls == ["ask", "min"] and c.close_mode() == "ask"
        return
    assert calls == ["ask", "min"] and c.close_mode() == "min"
    assert click() is False and calls[-1] == "min"                    # 记住了，不再问
    c.minimized = True
    assert click() is False and calls[-2:] == ["restore", "ask"]      # 最小化以后还点关闭，是想退出
    c.close_mode("quit")
    assert click() is False and calls[-1] == "ask"                    # 页面有没存的：等它存好自己来退出
    c.close_choice("quit")
    assert calls[-1] == "destroy" and c.on_closing() is True
    c.path.write_text("{坏", "utf-8")
    assert c.close_mode() == "ask"


def test_quit_with_running_task_asks_and_cancels(tmp):
    job = SimpleNamespace(finished_at=None, cancelled=False)
    job.cancel = lambda: setattr(job, "cancelled", True)
    c, calls, click = _choice(tmp, app=SimpleNamespace(jobs={"a": job}))
    c.close_mode("quit")
    assert click() is False and calls == ["ask"]
    c.close_choice("quit")
    assert job.cancelled and calls[-1] == "destroy" and c.on_closing() is True


def test_close_still_works_when_page_is_dead(tmp):
    c, calls, click = _choice(tmp, answer=False)
    click()
    assert calls == ["ask", "destroy"] and c.on_closing() is True


def test_highlights_reach_white_and_midtones_stay():
    """新的高光处理：该白的地方亮起来，中灰以下不动；偏好压暗时亮部少压；老照片和 JPG 一点不变。"""
    from dataclasses import replace
    from attune.benshe import MID, analyze, render
    ramp = np.geomspace(MID / 64, MID * 16, 512, dtype=np.float32)
    x = np.repeat(np.tile(ramp, (64, 1))[..., None], 3, 2)
    p = Params(sat=1.0)
    new, old = render(x, p)[0, :, 0], render(x, replace(p, legacy=True))[0, :, 0]
    assert np.abs(new - old)[ramp < MID].max() < 1e-3
    assert np.all(np.diff(new) >= -1e-6)                              # 不会出现亮暗颠倒
    k = int(np.argmin(np.abs(ramp - 1.0)))                            # 线性值 1.0，本该接近白
    assert old[k] * 255 < 225 < 235 < new[k] * 255 < 254
    for ev in (-1.0, 1.0):
        bent = render(x, p + Bias(ev=ev))[0, :, 0]
        assert np.all(np.diff(bent) >= -1e-6)
        plain = render(x, replace(p, ev=ev))[0, :, 0]
        assert abs(bent[k] - new[k]) < abs(plain[k] - new[k]) and np.abs(bent - plain)[ramp < MID / 4].max() < 5e-3
    jpg = np.clip(x, 0, 1)
    q = analyze(jpg, False) + Bias(ev=-0.4)
    assert np.array_equal(render(jpg, q, False), render(jpg, replace(q, legacy=True), False))


def test_bright_signs_keep_shape_and_color():
    """灯牌：超出屏幕的红、蓝、紫要看得出深浅，颜色不跑偏；白的、普通的颜色和以前调好的照片不变。"""
    from dataclasses import replace
    from attune.benshe import MID, render
    p = Params(sat=1.15)
    ramp = np.linspace(0.6, 2.0, 64, dtype=np.float32)
    for color in ((1, .05, .05), (.05, .1, 1), (1, .1, 1)):
        x = np.tile(ramp[None, :, None] * np.array(color, np.float32), (16, 1, 1))
        x[:4] = 0                                                             # 夜景里总有黑的地方
        new, old = render(x, p)[8], render(x, replace(p, clip=True))[8]
        assert (old.max(-1) > .9999).mean() > .6                                # 以前：几乎一整块截成纯色
        assert (new.max(-1) > .9999).mean() < (old.max(-1) > .9999).mean()
        assert np.all(np.diff(new.sum(-1)) > 0) and np.ptp(new.sum(-1)) > 1.1 * np.ptp(old.sum(-1))   # 现在：越亮越浅，深浅分得更开
    grey = np.repeat(np.tile(np.geomspace(MID / 64, 8, 512, dtype=np.float32), (32, 1))[..., None], 3, 2)
    calm = np.tile(np.linspace(.01, .3, 512, dtype=np.float32)[None, :, None] * np.array((1, .8, .6), np.float32), (32, 1, 1))
    assert np.abs(render(grey, p) - render(grey, replace(p, clip=True))).max() < .004
    assert np.array_equal(render(calm, p), render(calm, replace(p, clip=True)))
    with _server() as (request, root):
        pid = _import(request, root)
        a, b = [i["id"] for i in request("/api/project?id=" + pid)["items"]][:2]
        request("/api/look/choose", {"project": pid, "shot": a, "style": "本色", "ops": {"exposure": 0.2}})
        (root / "old_glow.json").unlink()
        app = App(Config(root, cpu=True), "测试")
        assert app.old_glow(a) and not app.old_glow(b)
        app.cat.close()


def test_upgrade_keeps_finished_photos_on_the_old_look():
    with _server() as (request, root):
        pid = _import(request, root)
        a, b = [i["id"] for i in request("/api/project?id=" + pid)["items"]][:2]
        request("/api/look/choose", {"project": pid, "shot": a, "style": "本色", "ops": {"exposure": 0.2}})
        (root / "old_tone.json").unlink()                             # 旧版本留下的数据：没有这份记录
        app = App(Config(root, cpu=True), "测试")
        assert app.old_tone(a) and not app.old_tone(b)
        app.cat.close()
        request("/api/look/choose", {"project": pid, "shot": b, "style": "本色", "ops": {"exposure": 0.2}})
        app = App(Config(root, cpu=True), "测试")
        assert app.old_tone(a) and not app.old_tone(b)                # 升级以后才调的，用新的
        seen = []
        with patch("attune.benshe.develop", lambda *k, **kw: (seen.append(kw["legacy"]), 1 / 0)):
            for i in (a, b):
                try:
                    app.base_render(i, 300)
                except ZeroDivisionError:
                    pass
        assert seen == [True, False]
        app.cat.close()
        (root / "old_tone.json").unlink()                             # 已删除、还能撤销的项目也算
        request("/api/project/delete", {"id": pid})
        app = App(Config(root, cpu=True), "测试")
        assert app.old_tone(a)
        app.cat.close()


def test_sliders_tell_what_the_default_look_did():
    """点开就看到本色调了多少；全拉回 0 就是没调过的样子；看这个数不会改动画面。"""
    from attune.autolook import KEYS, auto_ops
    from attune.benshe import render
    from attune.styles import apply_ops
    import cv2
    rng = np.random.default_rng(4)               # 一块一块的明暗，像照片，不是一个像素一个样的噪点
    x = np.exp(rng.normal(-1.9, 1.1, (8, 12, 1))) * rng.uniform(.7, 1.3, (8, 12, 3))
    x = np.clip(cv2.resize(x, (180, 120), interpolation=cv2.INTER_LINEAR), 0, 2).astype(np.float32)
    plain = render(x, Params(sat=1.15))
    assert auto_ops(x, plain, Params(sat=1.15), True) == {}                    # 什么都没调：全是 0
    for p in (Params(ev=.5, temp=.1, sat=1.3), Params(ev=-.5, contrast=1.1, sat=1.0)):
        done = render(x, p)
        before = done.copy()
        a = auto_ops(x, done, p, True)
        assert np.array_equal(done, before) and set(a) <= set(KEYS)
        assert a["exposure"] * p.ev > 0 and a["saturation"] * (p.sat - 1.15) > 0
        back = apply_ops(done, {k: -v for k, v in a.items()})
        assert np.abs(back - plain).mean() < .3 * np.abs(done - plain).mean()


def test_auto_values_come_with_the_photo_and_are_not_saved():
    with _server() as (request, root):
        pid = _import(request, root)
        i = request("/api/project?id=" + pid)["items"][0]["id"]
        a = request(f"/api/auto?id={i}")
        assert isinstance(a, dict) and "error" not in a and a == request(f"/api/auto?id={i}")
        request("/api/look/choose", {"project": pid, "shot": i, "style": "本色", "tweak": {"exposure": .2}})
        assert request("/api/project?id=" + pid)["edits"][str(i)]["tweak"] == {"exposure": .2}
