import numpy as np
from PIL import Image

from photoassist.compose import ComposePref, candidates, crop_features, fit_pref, saliency, suggest_crop


def _scene():
    a = np.full((300, 450, 3), 120, np.uint8)
    a[:120] = (150, 190, 230)          # 天空
    a[160:220, 290:330] = (220, 30, 30)  # 红色主体，在右三分附近
    return Image.fromarray(a)


def test_saliency_finds_subject():
    s = saliency(_scene())
    h, w = s.shape
    y, x = np.unravel_index(np.argmax(s), s.shape)
    assert 0.55 < x / w < 0.8 and 0.45 < y / h < 0.8


def test_learns_thirds_preference_and_suggests():
    im = _scene()
    sal = saliency(im)
    cs = candidates(im)
    feats = [crop_features(sal, c, None) for c in cs]
    rng = np.random.default_rng(0)
    answers = []
    for _ in range(30):
        idx = rng.choice(len(cs), 3, replace=False)
        opts = [feats[i] for i in idx]
        chosen = int(np.argmax([o["thirds"] - o["center"] for o in opts]))
        answers.append(dict(options=opts, chosen=chosen))
    answers.append(dict(options=opts, chosen=None))   # 「差不多」不影响
    pref = fit_pref(answers)
    assert pref.n == 30
    w = dict(zip(["tight", "center", "thirds", "low_hz"], pref.w))
    assert w["thirds"] > w["center"]
    assert any("三分" in s for s in pref.describe())
    best = suggest_crop(im, pref)[0][0]
    assert "三分" in best.label


def test_no_pref_returns_original():
    assert suggest_crop(_scene(), ComposePref.neutral())[0][0].label == "原图"
