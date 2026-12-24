import numpy as np

from attune.intent import explain, measure, sync
from attune.styles import apply_ops


def _scene(gain=1.0, seed=0):
    rng = np.random.default_rng(seed)
    h, w = 120, 180
    y = np.linspace(0, 1, h)[:, None, None]
    sky = np.array([0.45, 0.6, 0.85]) * (1 - y) + np.array([0.5, 0.45, 0.35]) * y
    x = np.broadcast_to(sky, (h, w, 3)).copy()
    x[70:] = [0.25, 0.32, 0.18]                              # 地面
    x += rng.normal(0, 0.02, x.shape)
    return np.clip(x * gain, 0, 1).astype(np.float32)


def test_sync_matches_brightness_intent_not_parameters():
    a = _scene(0.5)                                          # A 欠曝
    b = _scene(1.0, seed=1)                                  # B 曝光正常
    a_ops = {"exposure": 1.0, "temp": 0.2, "hsl": {"Blue": [0, 0.2, 0]}}
    target = measure(apply_ops(a, a_ops))
    copy = measure(apply_ops(b, a_ops))
    b_ops = sync(a, a_ops, b)
    smart = measure(apply_ops(b, b_ops))
    want = target["L"] - measure(a)["L"]                     # A 亮了多少，B 也该亮多少；照搬会提过头
    got = [m["L"] - measure(b)["L"] - want for m in (copy, smart)]
    assert got[0] > 2 and abs(got[1]) < 0.6 * got[0]
    assert b_ops.get("exposure", 0) < a_ops["exposure"]
    assert b_ops["hsl"] == a_ops["hsl"]                       # 创意调整原样保留
    assert smart["b"] > measure(b)["b"]                       # 「更暖」的意图保留下来


def test_sync_same_photo_is_close_to_copy():
    a = _scene(0.8)
    a_ops = {"exposure": 0.3, "contrast": 0.2, "saturation": 0.1}
    b_ops = sync(a, a_ops, a.copy())
    m1, m2 = measure(apply_ops(a, a_ops)), measure(apply_ops(a, b_ops))
    assert abs(m1["L"] - m2["L"]) < 2 and abs(m1["contrast"] - m2["contrast"]) < 3


def test_explain():
    a = _scene(0.5)
    said = explain(a, {"exposure": 1.0, "temp": 0.3, "vignette": -0.3})
    assert "整体更亮" in said and "更暖" in said and any("创意" in s for s in said)
    assert explain(a, {}) == ["变化很小"]
    said = explain(_scene(1.0), {"exposure": 0.3, "contrast": -0.4})
    assert "反差更柔" in said and "反差更大" not in said and "更暖" not in said


def _sync_dn(app, pid, ids, **kw):
    from attune.intent import SyncJob
    job = SyncJob(app, pid, ids[0], ids[1:], **kw)
    job._run()
    edits = app.projects.get(pid)["versions"][0]["edits"]
    return job, [edits[str(i)]["tweak"] for i in ids[1:]]


def test_sync_denoise_is_a_choice():
    from unittest.mock import patch
    from attune import ai_denoise as A
    from test_retest2 import _edit
    from test_retest3 import _album
    with _album() as (app, pid, ids, _):
        _edit(app, pid, ids[0], {"exposure": .3, "denoise": .4, "ai_denoise": .7})
        _edit(app, pid, ids[1], {"contrast": .2, "denoise": .1})
        ran = []

        def compute(path, progress=None, cancel=None):
            ran.append(path)
            progress(1, 2)
            if len(ran) == stop:
                job[0].cancel()
                if cancel():
                    raise A.Cancelled()

        state = dict(supported=True, done=False)
        with patch.object(A, "compute", compute), patch.object(A, "ready", return_value=True), \
                patch.object(app, "ai_state", lambda i: state):
            stop = 0
            # 没勾：每张保留自己的降噪，也不去算
            j, got = _sync_dn(app, pid, ids)
            assert got[0] == {"exposure": .3, "denoise": .1} and got[1] == {"exposure": .3} and not ran
            assert j.state["wrote"][str(ids[1])]["tweak"] == got[0]
            # 勾了：数值跟过去，每张都算好
            j, got = _sync_dn(app, pid, ids, denoise=True)
            assert all(x == {"exposure": .3, "denoise": .4, "ai_denoise": .7} for x in got)
            assert len(ran) == len(ids) - 1 and j.state["ai_left"] == 0 and j.state["stage"] == "完成"
            # 算到一半停下：已经同步的调整还在，剩几张说清楚
            from attune.intent import SyncJob
            ran.clear()
            stop = 1
            job = [SyncJob(app, pid, ids[0], ids[1:], denoise=True)]
            job[0]._run()
            assert job[0].state["stage"] == "完成" and job[0].state["ai_left"] == len(ids) - 1 and len(ran) == 1
            state = dict(supported=False, done=False)
            j, _ = _sync_dn(app, pid, ids, denoise=True)
            assert j.state["ai_no"] == len(ids) - 1 and j.state["ai_left"] == 0
