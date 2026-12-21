"""基础单元测试：只用程序生成的图片和数据，不依赖任何用户照片。"""
import json

import numpy as np
from PIL import Image, ImageFilter

from attune.evaluate import auc, group_top1, review_fraction
from attune.group import scene_groups
from attune.prefs import Head, Profile, assemble
from attune.tech import measure


def _checker(blur=0):
    rng = np.random.default_rng(0)
    a = (rng.random((96, 128)) > 0.5).repeat(8, 0).repeat(8, 1).astype(np.uint8) * 200 + 20
    im = Image.fromarray(np.stack([a] * 3, -1))
    return im.filter(ImageFilter.GaussianBlur(blur)) if blur else im


def test_sharpness_orders_blur():
    sharp, soft = measure(_checker()), measure(_checker(4))
    assert sharp["sharp_peak"] > soft["sharp_peak"] * 1.5


def test_clipping():
    im = Image.new("RGB", (200, 100), (255, 255, 255))
    assert measure(im)["clip_hi"] > 0.99


def test_metrics():
    y = np.array([1, 0, 0, 1, 0, 0, 0, 0, 0, 0])
    s = np.array([9, 1, 2, 8, 3, 0, 0, 0, 0, 0], float)
    assert auc(s, y) == 1.0
    assert abs(review_fraction(s, y) - 0.2) < 1e-9
    top1, base, n = group_top1(s, y, np.array([0, 0, 0, 1, 1, 1, 2, 2, 2, 2]))
    assert (top1, n) == (1.0, 2)


def test_scene_groups_split_on_gap_and_content():
    E = np.array([[1, 0], [1, 0], [0, 1], [0, 1]], np.float32)
    t = ["2026-01-01 10:00:00", "2026-01-01 10:00:02", "2026-01-01 10:00:04", "2026-01-01 11:00:00"]
    assert scene_groups(t, E).tolist() == [0, 0, 1, 2]


def test_head_learns_group_choice(tmp_path):
    rng = np.random.default_rng(0)
    n, d = 400, 16
    E = rng.normal(size=(n, d)).astype(np.float32)
    E /= np.linalg.norm(E, axis=1, keepdims=True)
    gid = np.repeat(np.arange(n // 4), 4)
    taste = rng.normal(size=d)
    y = np.zeros(n, int)
    for g in range(n // 4):
        m = np.flatnonzero(gid == g)
        y[m[np.argmax(E[m] @ taste)]] = 1
    tech = [dict(sharp_peak=1, sharp_mid=1, sharp_global=1, motion=0, clip_hi=0, clip_lo=0, luma=100,
                 contrast=100, noise=1, sat=50)] * n
    parts = assemble(E, tech, gid)
    h = Head(use=("E",)).fit(parts, y, gid, sample=np.arange(300))
    test = np.arange(300, n)
    s = h.score({k: v[test] for k, v in parts.items()})
    top1, base, _ = group_top1(s, y[test], gid[test])
    assert top1 > base + 0.3
    p = Profile(tmp_path, "测试用户")
    p.save_head(h, 0.5)
    assert p.current_head() is not None
    p.log("remove", shot=1)
    assert p.read_events()[0]["kind"] == "remove"
    s2 = Profile(tmp_path, "测试用户").settings
    s2["learning"] = False
    p.save_settings(s2)
    p.log("remove", shot=2)          # 关闭学习后不再记录
    assert len(p.read_events()) == 1


def test_old_head_drops_prior_and_keeps_the_rest(tmp):
    """旧版偏好头用过第三方美学分：读出来时去掉那两处权重，其余偏好不变。"""
    use, dims = ("E", "T", "P", "R", "B"), dict(E=5, T=10, P=1, R=4, B=6)
    rng = np.random.default_rng(0)
    h = Head(use=use, w=rng.normal(size=26).astype(np.float32), b=0.3)
    h.mean = {k: rng.normal(size=n).astype(np.float32) for k, n in dims.items()}
    h.std = {k: np.ones(n, np.float32) + 0.5 for k, n in dims.items()}
    parts = {k: rng.normal(size=(7, n)).astype(np.float32) for k, n in dims.items()}
    parts["P"][:] = h.mean["P"]                      # 美学分取平均值 = 没有影响
    parts["R"][:, 3] = h.mean["R"][3]
    want = h.score(parts)
    h.save(tmp / "old.npz")
    new = Head.load(tmp / "old.npz")
    assert new.use == ("E", "T", "R", "B") and len(new.w) == 24
    parts.pop("P")
    parts["R"] = parts["R"][:, :3]
    assert np.allclose(new.score(parts), want, atol=1e-5)
    assert abs(new.weight("B", 1) - h.weight("B", 1)) < 1e-6


def test_embedder_refuses_scoring_model():
    """带打分输出的旧模型文件不再接受。"""
    from types import SimpleNamespace as N
    from unittest.mock import patch
    from attune.embed import Embedder

    def fake(names):
        return N(get_providers=lambda: ["CPUExecutionProvider"], get_inputs=lambda: [N(name="input", shape=[1, 3, 384, 384])],
                 get_outputs=lambda: [N(name=n) for n in names])
    with patch("onnxruntime.InferenceSession", return_value=fake(["embedding"])):
        assert Embedder("x.onnx", cpu=True).size == 384
    with patch("onnxruntime.InferenceSession", return_value=fake(["output", "feature"])):
        try:
            Embedder("x.onnx", cpu=True)
            assert False
        except ValueError as e:
            assert "模型文件不对" in str(e)


def test_cold_start_prefers_sharp_last_and_bigger_groups():
    from attune.cull import cold_score
    tech = [dict(sharp_peak=s, sharp_mid=s, sharp_global=s, motion=0, clip_hi=0, clip_lo=0, luma=100,
                 contrast=100, noise=1, sat=50) for s in (1, 1, 1, 1, 0.1)]
    s = cold_score(assemble(np.eye(5, 8), tech, np.array([0, 0, 0, 1, 1])))
    assert s[2] == max(s)                            # 一样清晰：最大那组的最后一张
    assert s[3] > s[4]                               # 最后一张明显更糊时，选清晰的那张