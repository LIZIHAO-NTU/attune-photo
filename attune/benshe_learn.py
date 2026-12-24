"""从「原片 → 你的成片」配对里学习「本色」的偏好偏移，并检验学到的偏移是否真的更接近你的成片。

只学几个方向性的量（亮度、冷暖、对比、饱和度），按白天 / 夜景分开，
不去复刻任何一张成片的具体调色。
"""
from __future__ import annotations

import io
import json
import random
import zipfile
from dataclasses import asdict
from pathlib import Path

import numpy as np
from PIL import Image

from .i18n import t
from .benshe import Bias, implied_bias, lab_stats, median_bias, prepare, show
from .catalog import Catalog
from .history import pair_scope
from .imageio import load_preview

KEYS = ["L50", "L5", "L95", "a", "b", "C", "Lstd"]


def _dist(s, t):
    """两组统计量之间的差：亮度（L*）、色偏（a*b*）、饱和度（C*）、反差（L* 标准差）。"""
    return dict(L=abs(s["L50"] - t["L50"]), ab=float(np.hypot(s["a"] - t["a"], s["b"] - t["b"])),
                C=abs(s["C"] - t["C"]), Lstd=abs(s["Lstd"] - t["Lstd"]))


BASE = 2               # 偏好是「相对哪一版本色」学的。本色换了算法，以前学到的偏移就对不上，要重新量

BIAS_KEYS = ["ev", "temp", "tint", "contrast", "sat"]


class SceneBias:
    """按画面预测「本色」偏好：偏好 = 全局中位数 + 岭回归(图像特征)。
    开发者数据上（约 70 对训练）：和成片的颜色统计距离中位数 本色 14.7 → 全局偏好 12.8 → 按画面 11.5。"""

    def __init__(self, lam=3.0):
        self.lam = lam
        self.med = self.mu = self.W = None
        self.base = BASE

    @staticmethod
    def _y(b: Bias):
        return [b.ev, b.temp, b.tint, np.log(b.contrast), np.log(b.sat)]

    def fit(self, E: np.ndarray, biases: list[Bias], base: SceneBias | None = None):
        """base：在已有的偏好上接着学，只学它还差多少。照片少的时候从头学会把以前学到的忘掉。"""
        Y = np.array([self._y(b) for b in biases], float)
        if base is not None:
            Y = Y - (base.med + (E - base.mu) @ base.W)
        self.med = np.median(Y, 0)
        self.mu = E.mean(0)
        X = E - self.mu
        self.W = np.linalg.solve(X.T @ X + self.lam * np.eye(X.shape[1]), X.T @ (Y - self.med))
        if base is not None:                                 # 两个线性模型相加还是一个
            self.med = self.med + base.med + (self.mu - base.mu) @ base.W
            self.W = self.W + base.W
        return self

    def predict(self, e: np.ndarray) -> Bias:
        y = self.med + (e - self.mu) @ self.W
        return Bias(ev=float(y[0]), temp=float(y[1]), tint=float(y[2]),
                    contrast=float(np.exp(y[3])), sat=float(np.exp(y[4])))

    def save(self, path):
        from .exportfiles import atomic_output
        with atomic_output(Path(path), ".npz") as tmp:
            np.savez(tmp, med=self.med, mu=self.mu, W=self.W, lam=self.lam, base=self.base)

    @classmethod
    def load(cls, path):
        z = np.load(io.BytesIO(Path(path).read_bytes()))       # 不占着文件，坏了也能立刻换掉
        m = cls(float(z["lam"]))
        m.med, m.mu, m.W = z["med"], z["mu"], z["W"]
        m.base = int(z["base"]) if "base" in z else 1
        return m

    @classmethod
    def load_or_none(cls, path):
        """还没学过，或者文件坏了（写到一半断电、磁盘出错）：都当作没学过，看图和导出照常。"""
        try:
            return cls.load(path)
        except FileNotFoundError:
            return None
        except (ValueError, KeyError, TypeError, EOFError, zipfile.BadZipFile) as e:
            from . import feedback
            feedback.note(e, "benshe_model")
            return None


def collect(cat: Catalog, n=200, size=700, seed=0, log=print, card_where: str = "1", args: tuple = (), *,
            card_ids=None, final_ids=None):
    """card_where：只用这些原片（例如迁移向导里用户选的那个文件夹），条件里用 c. 指原片。"""
    scope, scope_args = pair_scope(card_ids, final_ids)
    pairs = cat.db.execute(
        "SELECT p.final_id, p.card_id, f.jpg AS final, c.raw AS raw, c.jpg AS cam FROM pairs p "
        "JOIN shots f ON f.id=p.final_id JOIN shots c ON c.id=p.card_id WHERE c.raw IS NOT NULL AND f.jpg IS NOT NULL "
        f"AND ({card_where}) AND ({scope})", args + scope_args
    ).fetchall()
    random.Random(seed).shuffle(pairs)
    out = []
    for r in pairs[:n]:
        try:
            x, raw, look = prepare(r["raw"], size)
            out_, p = show(x, raw, look)
            neutral = Image.fromarray(np.rint(out_ * 255).astype(np.uint8))
            fin = load_preview(r["final"], size)
            cam = load_preview(r["cam"], size) if r["cam"] else None
            night = look.night if look else p.compress < 0 or (p.ev == 0 and p.temp == 0)
            out.append(dict(final_id=r["final_id"], card_id=r["card_id"], night=bool(night),
                            raw_path=r["raw"], final_path=r["final"], cam_path=r["cam"],
                            params=asdict(p), benshe=lab_stats(neutral), final=lab_stats(fin),
                            cam=lab_stats(cam) if cam else None))
        except Exception as e:
            log("skip", r["raw"], e)
        if len(out) % 5 == 0 and out:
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


def render_test(samples, bias: dict, cfg, size=700, sheet_n=6, log=print):
    """真正用「本色 + 学到的偏好」渲染留出的照片，和成片比较（不是线性近似）。顺便出对照图。"""
    from .benshe import develop
    rng = np.random.default_rng(0)
    idx = rng.permutation(len(samples))
    test = [samples[i] for i in idx[len(idx) // 2:]]
    rows, tiles = [], []
    for s in test:
        b = Bias(**bias["夜景" if s["night"] else "白天"])
        im, _, _ = develop(s["raw_path"], b, size)
        st = lab_stats(im)
        rows.append(dict(base=_dist(s["benshe"], s["final"]), pref=_dist(st, s["final"]),
                         cam=_dist(s["cam"], s["final"]) if s["cam"] else None))
        if len(tiles) < sheet_n:
            base, _, _ = develop(s["raw_path"], None, size)
            cam = load_preview(s["cam_path"], size) if s["cam_path"] else Image.new("RGB", base.size)
            fin = load_preview(s["final_path"], size)
            h = 300
            ims = [x.resize((round(x.width * h / x.height), h)) for x in (cam, base, im, fin)]
            t = Image.new("RGB", (sum(x.width for x in ims) + 30, h), (16, 16, 16))
            xo = 0
            for x in ims:
                t.paste(x, (xo, 0))
                xo += x.width + 10
            tiles.append(t)
    summ = {}
    for k in ("cam", "base", "pref"):
        v = [r[k] for r in rows if r[k]]
        summ[{"cam": "相机直出", "base": "本色", "pref": "本色+你的偏好"}[k]] = {
            m: float(np.median([d[m] for d in v])) for m in ("L", "ab", "C", "Lstd")}
    closer = float(np.mean([sum(r["pref"].values()) < sum(r["base"].values()) for r in rows]))
    summ["本色+偏好 更接近成片的比例"] = closer
    for k, v in summ.items():
        log(k, v)
    if tiles:
        W = max(t.width for t in tiles)
        S = Image.new("RGB", (W, sum(t.height + 10 for t in tiles)), (0, 0, 0))
        y = 0
        for t in tiles:
            S.paste(t, (0, y))
            y += t.height + 10
        S.save(cfg.reports / "benshe_bias_sheet.jpg", quality=85)
    return summ


def _predict_stats(st, b: Bias):
    q = dict(st)
    q["L50"] = st["L50"] + b.ev * 14
    q["b"] = st["b"] + b.temp * 40 + (b.tint * 60) / 3
    q["a"] = st["a"] + b.tint * 60
    q["Lstd"] = (st["Lstd"] + 1) * b.contrast - 1
    q["C"] = (st["C"] + 1) * b.sat - 1
    return q


def scene_run(cat: Catalog, cfg, n=800, profile="default", folds=5, render_n=40, log=print,
              card_where: str = "1", args: tuple = (), progress=None, slot=None, *, card_ids=None, final_ids=None):
    """大样本版：按画面预测「本色」偏好。K 折交叉验证 + 一小批真实渲染检验，最后用全部数据训练并存进档案。"""
    from .benshe import develop
    from .color_learn import _model, activate, remember_samples
    from .prefs import Profile
    from .projects import Projects
    prof = profile if isinstance(profile, Profile) else Profile(cfg.profiles, profile)
    settings = prof.require_writable()
    slot = slot or settings["active_style"]
    samples = collect(cat, n, size=500, log=progress or log, card_where=card_where, args=args,
                      card_ids=card_ids, final_ids=final_ids)
    if len(samples) < 20:
        raise ValueError(t("能配对的 RAW 原片和成片只有 {n} 对，太少，先不学「本色」偏好", n=len(samples)))
    have = {r[0] for r in cat.db.execute("SELECT id FROM features WHERE length(emb) > 2")}
    samples = [s for s in samples if s["card_id"] in have]
    E, _ = cat.features([s["card_id"] for s in samples])
    B = [implied_bias(s["benshe"], s["final"]) for s in samples]
    current = _model(prof, slot)
    if current is not None and current.base != BASE:
        current = None                                    # 相对旧「本色」学的，没法直接比
    now = []                                              # 现在的偏好和成片的差距
    rng = np.random.default_rng(0)
    fold = rng.integers(0, folds, len(samples))
    dist = {"本色": [], "全局偏好": [], "按画面": []}
    real = {"本色": [], "按画面": []}
    for k in range(folds):
        tr, te = np.flatnonzero(fold != k), np.flatnonzero(fold == k)
        m = SceneBias().fit(E[tr], [B[i] for i in tr])
        g = median_bias([B[i] for i in tr])
        for i in te:
            s = samples[i]
            if current is not None:
                now.append(sum(_dist(_predict_stats(s["benshe"], current.predict(E[i]).clamp(True)), s["final"]).values()))
            for name, b in (("本色", Bias()), ("全局偏好", g), ("按画面", m.predict(E[i]))):
                dist[name].append(sum(_dist(_predict_stats(s["benshe"], b.clamp(True)), s["final"]).values()))
        for i in te[: render_n // folds]:          # 真实渲染
            s = samples[i]
            im, _, _ = develop(s["raw_path"], m.predict(E[i]), 500)
            real["按画面"].append(sum(_dist(lab_stats(im), s["final"]).values()))
            real["本色"].append(sum(_dist(s["benshe"], s["final"]).values()))
    summ = dict(n=len(samples), folds=folds,
                **{f"近似·{k}": float(np.median(v)) for k, v in dist.items()},
                **{f"真实渲染·{k}": float(np.median(v)) for k, v in real.items()},
                真实渲染更接近比例=float(np.mean(np.array(real["按画面"]) < np.array(real["本色"]))))
    log(json.dumps(summ, ensure_ascii=False, indent=1))
    better = summ["近似·按画面"] < summ["近似·本色"] and summ["真实渲染更接近比例"] >= 0.5
    if now:
        summ["近似·现在的偏好"] = float(np.median(now))
        better = better and summ["近似·按画面"] < summ["近似·现在的偏好"]
    summ["saved"] = bool(better)
    remember_samples(prof, slot, samples)
    if better:                                           # 不比默认「本色」、不比现在的偏好更好，就不启用
        activate(prof, slot, SceneBias().fit(E, B), cat, Projects(cfg.data))
    scoped = card_where != "1" or card_ids is not None or final_ids is not None
    out = (prof.slot_dir(slot) if scoped else cfg.reports) / "benshe_scene.json"
    with open(out, "w", encoding="utf-8") as f:
        json.dump(summ, f, ensure_ascii=False, indent=2)
    return summ


def run(cat: Catalog, cfg, n=200, log=print):
    samples = collect(cat, n, log=log)
    res = learn_and_test(samples, log=log)
    res["rendered"] = render_test(samples, res["bias"], cfg, log=log)
    with open(cfg.reports / "benshe_bias.json", "w", encoding="utf-8") as f:
        json.dump(dict(result=res, samples=samples), f, ensure_ascii=False, indent=2)
    return res
