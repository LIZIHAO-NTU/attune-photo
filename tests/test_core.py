"""基础单元测试：只用程序生成的图片和数据，不依赖任何用户照片。"""
import json

import numpy as np
from PIL import Image, ImageFilter

from photoassist.evaluate import auc, group_top1, review_fraction
from photoassist.group import scene_groups
from photoassist.prefs import Head, Profile, assemble
from photoassist.tech import measure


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
    parts = assemble(E, np.zeros(n), tech, gid)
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
