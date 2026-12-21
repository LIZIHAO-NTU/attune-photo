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
