"""在软件里调过、导出过的照片，用来学「本色」的调色习惯。

- 导出时只记下「这张在本色上又调了什么」，不读照片；用户同意以后才在后台计算。
- 每张照片只算一次，结果存下来，下次只算新导出的。
- 新偏好要在「现在的偏好没学过的照片」上明显更接近用户的成片才启用，否则继续用旧的。
- 启用新偏好之前，把调过、导出过的照片固定在当时的偏好上：以前调好的照片颜色不会变。

数据按档位存在档案的 color 文件夹，里面有照片编号，不随 .paprofile 分享出去。
"""
from __future__ import annotations

import json
import time
from collections import OrderedDict
from contextlib import closing
from pathlib import Path

import numpy as np
from PIL import Image

from .benshe import Bias, implied_bias, lab_stats, prepare, show
from .catalog import Catalog
from .exportfiles import keep_broken
from .i18n import source
from .jobs import Cancelled, Job

MIN_SAMPLES = 20       # 一共至少这么多张才学得出规律
MIN_NEW = 10           # 新导出的至少这么多张才值得再学一次
MIN_TWEAKED = 5        # 其中至少这么多张动过滑块；全都没动说明现在的偏好就合适
MARGIN = 0.97          # 误差至少小 3% 才算更好，免得来回换
SIZE = 500
_EMPTY = dict(pins={}, samples={}, pending={}, trained=0.0, sec=None, redone=0.0)
_seen: OrderedDict = OrderedDict()
_models: OrderedDict = OrderedDict()


def _path(prof, slot: str) -> Path:
    return prof.dir / "color" / f"{prof.slot_dir(slot).name}.json"


def _pin_ok(v) -> bool:
    return v is None or (isinstance(v, list) and len(v) == 5 and all(isinstance(x, (int, float)) for x in v))


def _load(path: Path) -> dict:
    return _parse(path)[0]


def _parse(path: Path) -> tuple[dict, bool]:
    """(内容, 文件是不是坏了)。坏掉的部分按空的算，其余照用。"""
    try:
        d = json.loads(path.read_text("utf-8"))
    except FileNotFoundError:
        d = {}
        bad = False
    except ValueError:
        d, bad = {}, True
    else:
        bad = not isinstance(d, dict)
        d = {} if bad else d
    out = {}
    for k, v in _EMPTY.items():
        got = d.get(k)
        ok = isinstance(got, dict) if isinstance(v, dict) else got is None or isinstance(got, (int, float))
        bad |= k in d and not ok
        out[k] = got if ok and got is not None else {} if isinstance(v, dict) else v
    pins = {i: v for i, v in out["pins"].items() if _pin_ok(v)}
    return dict(out, pins=pins), bad or len(pins) < len(out["pins"])


def read(prof, slot: str) -> dict:
    """只读。看图时每次都要问，按文件的修改时间缓存。"""
    path = _path(prof, slot)
    try:
        s = path.stat()
    except OSError:
        return _load(path)
    stamp = (s.st_mtime_ns, s.st_size)
    hit = _seen.get(path)
    if hit is None or hit[0] != stamp:
        with prof.lock:
            hit = _seen[path] = (stamp, _load(path))
        while len(_seen) > 8:
            _seen.popitem(last=False)
    return hit[1]


def update(prof, slot: str, change) -> dict:
    from .prefs import _write_json
    with prof.lock:
        prof.require_writable()
        path = _path(prof, slot)
        path.parent.mkdir(exist_ok=True)
        d, bad = _parse(path)
        if bad:                            # 不直接盖掉坏的，留一份在旁边
            keep_broken(path)
        change(d)
        _write_json(path, d)
        _seen.pop(path, None)
        return d


def pinned(prof, slot: str, sid: int):
    """(有没有固定, 固定的偏好)。偏好是 None 时表示当时还没学过，按默认「本色」。"""
    pins = read(prof, slot)["pins"]
    if str(sid) not in pins:
        return False, None
    v = pins[str(sid)]
    return True, None if v is None else _bias(v)


def _bias(v) -> Bias:
    return Bias(ev=v[0], temp=v[1], tint=v[2], contrast=v[3], sat=v[4])


def _values(b: Bias) -> list[float]:
    return [round(float(x), 5) for x in (b.ev, b.temp, b.tint, b.contrast, b.sat)]


def _model(prof, slot):
    from .benshe_learn import SceneBias
    p = prof.slot_dir(slot) / "benshe_scene.npz"
    try:
        s = p.stat()
    except OSError:
        return None
    stamp, hit = (s.st_mtime_ns, s.st_size), _models.get(p)
    if hit is None or hit[0] != stamp:                 # 看图时每次都要问，按修改时间缓存
        hit = _models[p] = (stamp, SceneBias.load_or_none(p))
        while len(_models) > 8:
            _models.popitem(last=False)
    return hit[1]


def fits(model, old: bool):
    """这张照片能不能用学到的偏好：偏好是相对哪一版「本色」学的，就只用在那一版上。"""
    return model if model is not None and (model.base == 1) == bool(old) else None


def _stale(d: dict) -> list[str]:
    """相对旧「本色」量的样本：成片还作数，「本色」那一半要重新量。"""
    from .benshe_learn import BASE
    return [i for i, s in d["samples"].items() if s.get("v", 1) != BASE and i not in d["pending"]]


def stamp(prof, slot):
    """现在用的是哪一份偏好：换了档位或学了新的就会变。"""
    try:
        s = (prof.slot_dir(slot) / "benshe_scene.npz").stat()
        return slot, s.st_mtime_ns, s.st_size
    except OSError:
        return slot, 0, 0


def _features(cat, ids) -> dict:
    ids, have = list(ids), []
    for i in range(0, len(ids), 900):
        part = ids[i:i + 900]
        have += [r[0] for r in cat.db.execute(
            f"SELECT id FROM features WHERE length(emb) > 2 AND id IN ({','.join('?' * len(part))})", part)]
    if not have:
        return {}
    E, _ = cat.features(have)
    return dict(zip(have, E))


# ---------------------------------------------------------------- 固定以前的照片

def touched(projects, events, owner: str | None = None) -> set[int]:
    """单独调过的照片，和导出过的照片。owner：只看这个使用者的项目。"""
    # 以前的导出记录没写是哪几张，按项目里选中的算
    exported = {e.get("project") for e in events if e.get("kind") == "export" and "shots" not in e}
    out = {int(i) for e in events if e.get("kind") in ("export", "export_partial") for i in e.get("shots") or ()}
    for rec in projects.all():
        if owner is not None and rec.get("profile") not in (None, owner):
            continue
        for v in rec.get("versions") or []:
            out.update(int(i) for i in v.get("edits") or {})
        styled = any((v.get("default") or {}).get("style", "本色") != "本色" for v in rec.get("versions") or [])
        if styled or rec["id"] in exported:
            out.update(rec.get("selected") or [])
    out.update(int(e["shot"]) for e in events if e.get("kind") == "style_choice" and "shot" in e)     # 老项目
    return out


def _with_deleted(projects):
    """连同删掉的项目：删掉的还能撤销，撤销以后颜色不能变。"""
    from types import SimpleNamespace
    from .projects import _valid
    recs = list(projects.all())
    for p in (projects.dir / "deleted").glob("*.json"):
        try:
            rec = json.loads(p.read_text("utf-8"))
        except (OSError, ValueError):
            continue
        if _valid(rec, p.stem):
            recs.append(rec)
    return SimpleNamespace(all=lambda: recs)


def before_new_tone(data: Path, profiles: Path, projects, name: str = "old_tone.json") -> set[int]:
    """「本色」换算法之前就调过、导出过的照片，继续用以前的算法。升级后第一次打开时记一次。
    old_tone.json：换高光处理；old_jpg.json：JPG 改成默认保持原样；old_glow.json：灯牌的颜色不再直接截掉；
    old_base.json：「本色」改成对齐相机直出、按需要调光影；old_light.json：灰蒙蒙的提亮一点，逆光的人补光，高感光度压颜色噪点。"""
    from .exportfiles import write_text
    from .prefs import Profile, list_profiles
    path = data / name
    try:
        return {int(i) for i in json.loads(path.read_text("utf-8"))["shots"]}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    events = []
    # 用档案自己记的名字打开：文件夹名里空格和标点换成了下划线，按它找会另建一个空档案
    for name in list_profiles(profiles) if profiles.is_dir() else ():
        events += Profile(profiles, name).read_events()
    out = touched(_with_deleted(projects), events)
    try:
        write_text(path.with_suffix(".tmp"), path, json.dumps(dict(shots=sorted(out))))
    except OSError:
        pass                                                  # 记不下来：下次打开再记
    return out


def activate(prof, slot: str, model, cat, projects) -> None:
    """启用新偏好。先把以前的照片固定住，再换模型：中途断电也只是多固定了几张。"""
    with prof.lock:
        prof.require_writable()
        old = _model(prof, slot)
        ids = touched(_with_deleted(projects), prof.read_events(), prof.name) - {int(i) for i in read(prof, slot)["pins"]}
        E = _features(cat, ids) if old is not None else {}
        before = before_new_tone(projects.dir.parent, prof.dir.parent, projects, "old_base.json")
        pins = {str(i): _values(old.predict(E[i])) if i in E and fits(old, i in before) else None for i in ids}
        update(prof, slot, lambda d: d["pins"].update(pins))
        path = prof.slot_dir(slot) / "benshe_scene.npz"
        if old is None and path.exists():
            keep_broken(path)
        model.save(path)
        update(prof, slot, lambda d: d.update(trained=time.time()))


# ---------------------------------------------------------------- 导出时记下来，要不要学由用户定

def queue(app, rec: dict, ids, version=None) -> None:
    """只收「本色」上调的：选了别的风格是另一种意思，不代表对本色的偏好。"""
    from . import versions as V
    from .denoise import split
    ids = [int(i) for i in ids]
    with app.cat.lock:
        rows = {r["id"]: r for r in app.cat.shots(f"id IN ({','.join(map(str, ids)) or '0'})")}
    new = {}
    for i in ids:
        e = V.edit_of(rec, i, version)
        if i in rows and rows[i]["raw"] and e.get("style", "本色") == "本色":
            tweak = split(e.get("tweak"))[1] or {}
            tweak.pop("protect_off", None)
            if tweak.get("bw") or tweak.get("saturation", 0) <= -0.6:
                continue                       # 黑白是一种风格，学进去会让所有照片褪色
            new[str(i)] = tweak

    def change(d):
        for i, tw in new.items():
            old = d["samples"].get(i)
            if old is None or old.get("tweak") != tw:      # 没变过的不用重算
                d["pending"][i] = tw
            else:                                          # 又调回学过的样子：中间那次不算数
                d["pending"].pop(i, None)
    if new:
        update(app.profile, app.active_slot(), change)


def offer(app) -> dict | None:
    """值得问用户要不要学时，返回张数和大约要多久。"""
    d = read(app.profile, app.active_slot())
    p, stale = d["pending"], _stale(d)
    # 「本色」换过算法：以前学到的要重新量一遍才能接着用，只提一次
    again = bool(stale) and not d["redone"] and _model(app.profile, app.active_slot()) is not None
    if not again and (len(p) < MIN_NEW or sum(bool(v) for v in p.values()) < MIN_TWEAKED):
        return None
    if len(set(p) | set(d["samples"])) < MIN_SAMPLES:
        return None
    n = len(p) + len(stale)
    return dict(n=n, minutes=max(1, round(n * (d["sec"] or 2.0) / 60)))


# ---------------------------------------------------------------- 学习和检验

def _stats(im) -> dict:
    return lab_stats(Image.fromarray(np.rint(np.clip(im, 0, 1) * 255).astype(np.uint8)))


def _errors(s: dict, b: Bias) -> float:
    from .benshe_learn import _dist, _predict_stats
    return sum(_dist(_predict_stats(s["n"], b.clamp(True)), s["f"]).values())


def is_better(new, old) -> bool:
    """同一批照片上两种偏好各自和成片差多少。中位数要小得够多，而且多数照片都更接近。"""
    new, old = np.asarray(new, float), np.asarray(old, float)
    return bool(len(new) and np.median(new) < np.median(old) * MARGIN and np.mean(new < old) >= 0.6)


def surely_better(new, old, rounds: int = 300) -> bool:
    """照片少时差距可能是碰巧：反复抽样，95% 的情况都还是更好才算数。乱调的模拟里误判从 2% 降到 0。"""
    if not is_better(new, old):
        return False
    new, old = np.asarray(new, float), np.asarray(old, float)
    i = np.random.default_rng(0).integers(0, len(new), (rounds, len(new)))
    return bool(np.mean(new[i].mean(1) < old[i].mean(1) * MARGIN) >= 0.95)


def train(samples: dict, E: dict, current, trained: float, folds: int = 5):
    """返回 (新模型, 检验用的照片, 交叉检验里没见过这些照片的模型, 是否更好)。"""
    from .benshe_learn import SceneBias
    ids = [i for i in samples if int(i) in E]
    if len(ids) < MIN_SAMPLES:
        return None, [], {}, False
    X = np.stack([E[int(i)] for i in ids])
    B = [implied_bias(samples[i]["n"], samples[i]["f"]).clamp(True) for i in ids]
    # 现在的偏好学过的照片对它有利、对新的不公平，只用它没学过的来比
    fresh = np.array([current is None or samples[i]["t"] > trained for i in ids])
    fold = np.random.default_rng(0).integers(0, folds, len(ids))
    new, old, seen = [], [], {}
    for k in range(folds):
        te = np.flatnonzero((fold == k) & fresh)
        if not len(te):
            continue
        m = SceneBias().fit(X[fold != k], [B[i] for i in np.flatnonzero(fold != k)], current)
        for i in te:
            seen[ids[i]] = m
            new.append(_errors(samples[ids[i]], m.predict(X[i])))
            old.append(_errors(samples[ids[i]], current.predict(X[i]) if current else Bias()))
    ok = len(new) >= MIN_NEW and surely_better(new, old)
    return SceneBias().fit(X, B, current), list(seen), seen, ok


class ColorLearnJob(Job):
    def __init__(self, app):
        from .server import job_app
        self.app = job_app(app)
        self.app.profile.require_writable()
        self.state = dict(stage=source("排队中"), done=0, total=0, error=None, updated=False)
        super().__init__()

    def _sample(self, cat, sid: int, tweak: dict):
        from .benshe_learn import BASE
        from .styles import apply_ops
        row = next(iter(cat.shots(f"id = {int(sid)}")), None)
        if row is None or not row["raw"]:
            return None
        x, raw, look = prepare(row["raw"], SIZE)
        prof, slot, old = self.app.profile, self.app.active_slot(), self.app.old_base(sid)
        fixed, bias = pinned(prof, slot, sid)
        model = fits(self.model, old)
        if not fixed and model is not None and sid in self.E:
            bias = model.predict(self.E[sid])
        then = prepare(row["raw"], SIZE, lively=False)[2] if self.app.old_light(sid) and not old else look
        final = show(x, raw, then, bias, old, self.app.old_tone(sid), self.app.old_glow(sid))[0]       # 用户当时看到的样子
        if tweak:
            final = apply_ops(final, tweak)
        return dict(n=_stats(show(x, raw, look)[0]), f=_stats(final), t=time.time(), tweak=tweak, v=BASE)

    def _again(self, cat, sid: int, sample: dict):
        """「本色」换过算法：成片不变，重新量「本色」那一半。"""
        from .benshe_learn import BASE
        row = next(iter(cat.shots(f"id = {int(sid)}")), None)
        if row is None or not row["raw"]:
            return None
        x, raw, look = prepare(row["raw"], SIZE)
        return dict(sample, n=_stats(show(x, raw, look)[0]), v=BASE)

    def _real_check(self, cat, samples, ids, seen) -> bool:
        """换算是近似的，再真的显影几张，看成品是不是也更接近。"""
        from .benshe_learn import _dist
        new, old = [], []
        for i in ids[-10:]:
            self.check_cancel()
            row = next(iter(cat.shots(f"id = {int(i)}")), None)
            try:
                x, raw, look = prepare(row["raw"], SIZE)
            except (TypeError, OSError, ValueError, RuntimeError):
                continue
            e = self.E[int(i)]
            for out, b in ((new, seen[i].predict(e)), (old, self.current.predict(e) if self.current else None)):
                st = _stats(show(x, raw, look, b)[0])
                out.append(sum(_dist(st, samples[i]["f"]).values()))
        return len(new) >= 5 and is_better(new, old)

    def _run(self):
        from .benshe_learn import BASE
        try:
            prof, slot = self.app.profile, self.app.active_slot()
            start = read(prof, slot)
            pending = dict(start["pending"])
            again = [i for i in _stale(start)]
            self.model = _model(prof, slot)
            self.current = fits(self.model, False)
            self.tick(stage=source("学习调色习惯"), total=len(pending) + len(again))
            with closing(Catalog(self.app.cfg.catalog)) as cat:
                self.E = _features(cat, {int(i) for i in [*pending, *start["samples"]]})
                fresh, done, t0 = {}, [], time.monotonic()
                try:
                    for k, i in enumerate([*pending, *again]):
                        self.check_cancel()
                        try:
                            s = self._sample(cat, int(i), pending[i]) if i in pending else self._again(cat, int(i), start["samples"][i])
                        except (OSError, ValueError, RuntimeError):
                            s = None                       # 原片不在或读不了：这张不学
                        done.append(i)
                        if s:
                            fresh[i] = s
                        self.tick(done=k + 1)
                finally:                                   # 中途取消也不白算
                    sec = (time.monotonic() - t0) / max(1, len(done))

                    def keep(d):
                        for i in done:                     # 学的时候又导出了别的样子：以新的为准，这次的不留
                            if i not in pending:
                                if i in fresh and d["samples"].get(i) == start["samples"][i]:
                                    d["samples"][i] = fresh[i]
                            elif d["pending"].get(i) == pending[i]:
                                del d["pending"][i]
                                if i in fresh:
                                    d["samples"][i] = fresh[i]
                        if done:
                            d["sec"] = round(sec, 2)
                        if len(done) == len(pending) + len(again):
                            d["redone"] = time.time()
                    d = update(prof, slot, keep)
                samples = {i: s for i, s in d["samples"].items() if s.get("v", 1) == BASE}
                model, ids, seen, ok = train(samples, self.E, self.current, d["trained"])
                if ok and self._real_check(cat, samples, ids, seen):
                    self.check_cancel()
                    activate(prof, slot, model, cat, self.app.projects)
                    self.app.clear_base_cache()
                    prof.log("color_learn", n=len(samples), new=len(fresh))
                    self.state.update(updated=True)
            self.state.update(stage=source("完成"), message=source("学好了：以后的照片，「本色」会更接近你的调色习惯。已经调过的照片不变。")
                              if self.state["updated"] else source("这次学到的没有比现在的更好，继续用原来的。"))
        except Cancelled:
            self.state.update(stage=source("已取消"))
        except Exception as e:
            from . import feedback
            feedback.note(e, "color_learn")
            self.state.update(stage=source("出错"), error=str(e))


def remember_samples(prof, slot: str, samples) -> None:
    """从老照片学习时算好的配对也留着，以后接着学不会忘掉。"""
    from .benshe_learn import BASE
    now = time.time()
    update(prof, slot, lambda d: d["samples"].update(
        {str(s["card_id"]): dict(n=s["benshe"], f=s["final"], t=now, v=BASE) for s in samples}))

