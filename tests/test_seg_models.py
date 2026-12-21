import numpy as np

from attune import seg_models as S
from attune.segment import Finder


def _fake(x):
    """假的场景模型：上半张是天空（2 号），下半张左边是水（21 号）、右边是树（4 号）。"""
    _, _, H, W = x.shape
    z = np.zeros((1, 150, H // 4, W // 4), np.float32)
    h, w = H // 4, W // 4
    z[0, 2, : h // 2] = 9
    z[0, 21, h // 2:, : w // 2] = 9
    z[0, 4, h // 2:, w // 2:] = 9
    return z


def test_groups_classes_and_scales_back():
    m = S.SceneModel(_fake)
    img = np.random.default_rng(0).random((300, 450, 3)).astype(np.float32)
    sky, water, plant = m("sky", img), m("water", img), m("plant", img)
    assert sky.shape == (300, 450)
    assert sky[:120].mean() > 0.95 and sky[180:].mean() < 0.05
    assert water[200:, :200].mean() > 0.95 and plant[200:, 250:].mean() > 0.95
    assert m("building", img).max() < 0.05


def test_labels_from_model_package_win_over_default_numbers():
    ids = S.class_ids({0: "wall", 7: "sky", 8: "tree, trees", 9: "lake"})
    assert ids["sky"] == [7] and ids["plant"] == [8] and ids["water"] == [9] and ids["person"] == []


def test_finder_prefers_the_model_when_installed():
    f = Finder(S.SceneModel(_fake))
    k = f.kinds()
    assert k["water"] == "model" and k["sky"] == "model" and k["subject"] == "none" and k["object"] == "basic"
    img = np.random.default_rng(1).random((200, 300, 3)).astype(np.float32)
    assert f("water", img)[150:, :100].mean() > 0.95


def test_subject_and_background_are_complements():
    def run(x):
        z = np.full((1, 1, 1024, 1024), -8, np.float32)
        z[0, 0, 300:700, 300:700] = 8
        return z
    m = S.SubjectModel(run)
    img = np.random.default_rng(2).random((400, 400, 3)).astype(np.float32)
    a, b = m("subject", img), m("background", img)
    assert a[180:220, 180:220].mean() > 0.99 and a[:60, :60].mean() < 0.01 and np.allclose(a + b, 1)


def test_sam_turns_strokes_into_point_prompts_and_reuses_the_image_features():
    calls = []

    def encode(x):
        calls.append(x.shape)
        return "features"

    seen = {}

    def decode(emb, pts, lab, size):
        seen.update(emb=emb, pts=pts, lab=lab)
        h, w = size
        z = np.full((1, 1, h, w), -1.0, np.float32)
        z[0, 0, : h // 2] = 1.0
        return z

    m = S.SamModel(encode, decode)
    img = np.zeros((500, 1000, 3), np.float32)
    want = dict(e=0, r=0.02, p=[0.1, 0.1, 0.2, 0.1, 0.3, 0.1])
    nope = dict(e=1, r=0.02, p=[0.5, 0.9, 0.6, 0.9])
    a = m("object", img, [want, nope])
    assert a.shape == (500, 1000) and a[:200].min() == 1 and a[300:].max() == 0
    assert seen["emb"] == "features" and seen["lab"].tolist() == [[1, 1, 1, 0, 0]]
    assert np.allclose(seen["pts"][0, 0], (0.1 * 1000 * 1.024, 0.1 * 500 * 1.024))   # 长边缩到 1024 的坐标
    m("object", img, [want])
    assert len(calls) == 1                                            # 同一张图只编码一次
    assert m("object", img, [nope]).max() == 0                        # 只有「不要」时什么也不选


def test_models_combine_for_the_finder():
    both = S.Models(S.SceneModel(_fake), S.SubjectModel(lambda x: np.zeros((1, 1, 1024, 1024), np.float32)), None)
    k = Finder(both).kinds()
    assert k["subject"] == "model" and k["water"] == "model" and k["object"] == "basic"
