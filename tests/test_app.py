"""选片、项目命名、反馈事件、本色的单元测试（只用合成数据）。"""
import tempfile
from datetime import date
from pathlib import Path

import numpy as np

from attune.benshe import analyze, render
from attune.cull import cull
from attune.learn import event_labels
from attune.projects import Projects, default_name, shoot_date_name


def _tech(sharp, motion=0.2, clip=0.0):
    return dict(sharp_peak=sharp, sharp_mid=sharp, sharp_global=sharp, motion=motion, clip_hi=clip,
                clip_lo=0.0, luma=0.5, contrast=0.2, noise=0.01, sat=0.3)


def test_project_names():
    d = date(2026, 12, 21)
    assert default_name(set(), d) == "2026年12月21日"
    assert default_name({"2026年12月21日"}, d) == "2026年12月21日（1）"
    assert default_name({"2026年12月21日", "2026年12月21日（1）"}, d) == "2026年12月21日（2）"
    assert shoot_date_name(["2026-12-19 10:00:00", "2026-12-21 09:00:00"]) == "2026年12月19日–21日"
    assert shoot_date_name(["2026-11-30 10:00:00", "2026-12-01 09:00:00"]) == "2026年11月30日–12月1日"
    with tempfile.TemporaryDirectory() as t:
        ps = Projects(Path(t))
        a = ps.create([1, 2])
        b = ps.create([3])
        assert a["id"] != b["id"]                                   # 同一秒建的两个项目不能撞编号
        assert ps.get(a["id"])["shots"] == [1, 2] and ps.get(b["id"])["shots"] == [3]
        for bad in ("../x", "..\\x", "20261221-035310/../a", "abc", ""):
            try:
                ps.get(bad)
                assert False, bad
            except FileNotFoundError:
                pass


def test_cull_one_pick_per_group_and_flags_blur():
    rng = np.random.default_rng(1)
    # 两个场景，每组 5 张；第二组有一张明显糊片
    base = [rng.normal(size=16), rng.normal(size=16)]
    E, rows, tech = [], [], []
    for g in range(2):
        for k in range(5):
            v = base[g] + 0.05 * rng.normal(size=16)
            E.append(v / np.linalg.norm(v))
            rows.append(dict(id=g * 10 + k, time=f"2026-12-21 10:{g * 30:02d}:{k:02d}", day="2026-12-21"))
            tech.append(_tech(0.05 if (g == 1 and k == 0) else 1.0 + 0.1 * k))
    E = np.array(E, np.float32)
    picks = cull(rows, E, tech, None, keep_rate=0.2)
    chosen = [p for p in picks if p.status == "pick"]
    assert len({p.group for p in chosen}) == len(chosen) == 2
    assert next(p for p in picks if p.id == 10).status == "reject"
    # 没有个人偏好时，不能说「最符合你以往的偏好」
    assert all("以往" not in r for p in chosen for r in p.reasons)


def test_event_labels_last_action_wins():
    ev = [dict(kind="add", shot=1), dict(kind="remove", shot=1), dict(kind="remove", shot=2),
          dict(kind="add", shot=2), dict(kind="setting")]
    lab = event_labels(ev)
    assert lab[1][0] == 0 and lab[2][0] == 1 and len(lab) == 2


def test_cull_keeps_technical_warning_on_recommended_photo():
    import json

    from attune.cull import to_json
    from attune.review import shoot_review

    row = dict(id=1, time="2026-12-21 10:00:00", day="2026-12-21")
    picks = json.loads(to_json(cull([row], np.ones((1, 4)), [_tech(1, clip=0.9)], None)))
    assert picks[0]["status"] == "pick"
    assert any("大面积过曝" in reason for reason in picks[0]["reasons"])
    assert "这一组只有这一张" in picks[0]["reasons"]
    # 正向推荐理由里的「抖动」不能计为技术问题。
    picks.append(dict(id=2, group=1, status="pick", reasons=["这组里最稳，没有抖动"]))
    report = shoot_review([dict(id=1), dict(id=2)], picks, [1, 2], {})
    section = next(s for s in report["sections"] if s["title"] == "技术问题")
    assert section["lines"][0] == "过曝 1 张。"


def test_scene_bias_learns_scene_dependent_warmth(tmp):
    from attune.benshe import Bias
    from attune.benshe_learn import SceneBias
    rng = np.random.default_rng(0)
    E = rng.normal(size=(200, 8))
    E /= np.linalg.norm(E, axis=1, keepdims=True)
    # 第 0 维代表「海边」：海边越冷，其他越暖
    bs = [Bias(temp=float(-0.2 * e[0] + 0.05), sat=1.2) for e in E]
    m = SceneBias(lam=0.1).fit(E[:150], bs[:150])
    pred = np.array([m.predict(e).temp for e in E[150:]])
    true = np.array([b.temp for b in bs[150:]])
    assert np.corrcoef(pred, true)[0, 1] > 0.9
    m.save(tmp / "sb.npz")
    assert abs(SceneBias.load(tmp / "sb.npz").predict(E[0]).sat - 1.2) < 0.05


def test_benshe_night_not_brightened_and_jpeg_identity():
    rng = np.random.default_rng(0)
    night = (rng.random((64, 64, 3)) ** 4 * 0.05).astype(np.float32)
    p = analyze(night, raw=True)
    assert p.ev <= 0.0 + 1e-6
    mid = np.full((32, 32, 3), 0.18, np.float32)
    q = analyze(mid, raw=False)
    out = render(mid, q, raw=False)
    srgb_mid = 0.18 ** (1 / 2.4) * 1.055 - 0.055
    assert abs(float(out.mean()) - srgb_mid) < 0.08


def test_cull_notes_a_tilted_horizon_without_changing_status():
    rows = [dict(id=i, time=f"2026-12-21 10:{i * 20:02d}:00", day="2026-12-21") for i in range(3)]
    E = np.eye(3, 4, dtype=np.float32)
    tech = [_tech(1.0), dict(_tech(1.0), tilt=-1.6), dict(_tech(1.0), tilt=0.6)]
    plain = cull(rows, E, [_tech(1.0)] * 3, None, keep_rate=1.0)
    picks = cull(rows, E, tech, None, keep_rate=1.0)
    note = "地平线或竖线有点歪，修图页「裁剪」里可以一键拉直"
    assert [note in p.reasons for p in picks] == [False, True, False]          # 0.6° 太小，不提
    assert [p.status for p in picks] == [p.status for p in plain]             # 只提示，不扣分
