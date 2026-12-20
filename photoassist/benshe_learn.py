"""从「原片 → 你的成片」配对里学习「本色」的偏好偏移，并检验学到的偏移是否真的更接近你的成片。

只学几个方向性的量（亮度、冷暖、对比、饱和度），按白天 / 夜景分开，
不去复刻任何一张成片的具体调色。
"""
from __future__ import annotations

import json
import random
from dataclasses import asdict

import numpy as np
from PIL import Image

from .benshe import Bias, analyze, decode_linear, implied_bias, lab_stats, median_bias, render
from .catalog import Catalog
from .imageio import load_preview

KEYS = ["L50", "L5", "L95", "a", "b", "C", "Lstd"]


def _dist(s, t):
    """两组统计量之间的差：亮度（L*）、色偏（a*b*）、饱和度（C*）、反差（L* 标准差）。"""
    return dict(L=abs(s["L50"] - t["L50"]), ab=float(np.hypot(s["a"] - t["a"], s["b"] - t["b"])),
                C=abs(s["C"] - t["C"]), Lstd=abs(s["Lstd"] - t["Lstd"]))


def collect(cat: Catalog, n=200, size=700, seed=0, log=print):
    pairs = cat.db.execute(
        "SELECT p.final_id, p.card_id, f.jpg AS final, c.raw AS raw, c.jpg AS cam FROM pairs p "
        "JOIN shots f ON f.id=p.final_id JOIN shots c ON c.id=p.card_id WHERE c.raw IS NOT NULL AND f.jpg IS NOT NULL"
    ).fetchall()
    random.Random(seed).shuffle(pairs)
    out = []
    for r in pairs[:n]:
        try:
            x, raw = decode_linear(r["raw"], size)
            p = analyze(x, raw)
            neutral = Image.fromarray(np.rint(render(x, p, raw) * 255).astype(np.uint8))
            fin = load_preview(r["final"], size)
            cam = load_preview(r["cam"], size) if r["cam"] else None
            night = p.compress < 0 or (p.ev == 0 and p.temp == 0)
            out.append(dict(final_id=r["final_id"], card_id=r["card_id"], night=bool(night),
                            params=asdict(p), benshe=lab_stats(neutral), final=lab_stats(fin),
                            cam=lab_stats(cam) if cam else None))
        except Exception as e:
            log("skip", r["raw"], e)
        if len(out) % 25 == 0 and out:
            log(f"  {len(out)}/{n}")
    return out


def learn_and_test(samples, log=print):
    rng = np.random.default_rng(0)
    idx = rng.permutation(len(samples))
    half = len(idx) // 2
    train, test = [samples[i] for i in idx[:half]], [samples[i] for i in idx[half:]]
    bias = {}
    for night in (False, True):
        bs = [implied_bias(s["benshe"], s["final"]) for s in train if s["night"] == night]
        bias[night] = median_bias(bs) if len(bs) >= 5 else Bias()
    # 用学到的偏移预测成片统计：在本色统计上加上偏移对应的变化（与 implied_bias 互逆的线性近似）
    def predict(st, b: Bias):
        q = dict(st)
        q["L50"] = st["L50"] + b.ev * 14
        q["b"] = st["b"] + b.temp * 40 + (b.tint * 60) / 3
        q["a"] = st["a"] + b.tint * 60
        q["Lstd"] = (st["Lstd"] + 1) * b.contrast - 1
        q["C"] = (st["C"] + 1) * b.sat - 1
        return q
    res = {"相机直出": [], "本色": [], "本色+你的偏好": []}
    for s in test:
        if s["cam"]:
            res["相机直出"].append(_dist(s["cam"], s["final"]))
        res["本色"].append(_dist(s["benshe"], s["final"]))
        res["本色+你的偏好"].append(_dist(predict(s["benshe"], bias[s["night"]]), s["final"]))
    summary = {k: {m: float(np.median([d[m] for d in v])) for m in ("L", "ab", "C", "Lstd")} for k, v in res.items()}
    for k, v in summary.items():
        log(f"{k:10s} " + "  ".join(f"Δ{m}={x:.2f}" for m, x in v.items()))
    return dict(bias={("夜景" if k else "白天"): asdict(v) for k, v in bias.items()}, summary=summary,
                n_train=len(train), n_test=len(test))


def run(cat: Catalog, cfg, n=200, log=print):
    samples = collect(cat, n, log=log)
    res = learn_and_test(samples, log=log)
    with open(cfg.reports / "benshe_bias.json", "w", encoding="utf-8") as f:
        json.dump(dict(result=res, samples=samples), f, ensure_ascii=False, indent=2)
    return res
