"""本地选片界面（只监听 127.0.0.1）。

  attune serve [--profile 名字] [--port 8765]
  attune new-project --tag <来源标签> [--day 2026-12-13]

界面里的每一次增删都会写进当前用户的偏好档案（可在设置里关闭学习）。
"""
from __future__ import annotations

import io
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import numpy as np
from PIL import Image

from .catalog import Catalog
from .cull import cull
from .imageio import load_preview
from .prefs import Profile
from .projects import Projects

_LOCK = threading.Lock()

_TWEAK_KEYS = {"temp": 2, "tint": 2, "exposure": 2, "contrast": 1, "blacks": 2, "whites": 2, "highlights": 1,
               "shadows": 1, "vibrance": 1, "saturation": 1, "fade": 0.2, "grain": 1, "vignette": 1,
               "texture": 1, "clarity": 1, "dehaze": 1, "sharpen": 1, "denoise": 1, "denoise_color": 1}
_NONNEG = {"fade", "grain", "sharpen", "denoise", "denoise_color"}


def _clean_curve(c):
    if not isinstance(c, list) or not 2 <= len(c) <= 16:
        return None
    pts = []
    for p in c:
        if not (isinstance(p, list) and len(p) == 2 and all(isinstance(v, (int, float)) and v == v for v in p)):
            return None
        pts.append([round(max(0.0, min(1.0, float(p[0]))), 4), round(max(0.0, min(1.0, float(p[1]))), 4)])
    pts.sort()
    if all(abs(a - b) < 1e-3 for a, b in pts):      # 一条直线 = 没调
        return None
    return pts


def _clean_ops(o) -> dict:
    """自然语言微调的参数：只收白名单里的键，数值限幅。"""
    from .styles import HSL_BANDS
    out = {}
    if not isinstance(o, dict):
        return out
    for k, lim in _TWEAK_KEYS.items():
        v = o.get(k)
        if isinstance(v, (int, float)) and v == v:
            out[k] = max(0.0 if k in _NONNEG else -lim, min(lim, float(v)))
    for k in ("curve", "curve_r", "curve_g", "curve_b"):
        c = _clean_curve(o.get(k))
        if c:
            out[k] = c
    g = o.get("grade")
    if isinstance(g, dict):
        gg = {}
        for k in ("shadow", "mid", "high"):
            v = g.get(k)
            if isinstance(v, list) and len(v) == 2 and all(isinstance(t, (int, float)) and t == t for t in v) and v[1] > 0:
                gg[k] = [float(v[0]) % 360, max(0.0, min(1.0, float(v[1])))]
        b = g.get("balance")
        if gg:
            if isinstance(b, (int, float)) and b == b:
                gg["balance"] = max(-1.0, min(1.0, float(b)))
            out["grade"] = gg
    h = o.get("hsl")
    if isinstance(h, dict):
        hsl = {}
        for band, vals in h.items():
            if band in HSL_BANDS and isinstance(vals, list) and len(vals) == 3 and \
                    all(isinstance(x, (int, float)) and x == x for x in vals):
                hsl[band] = [max(-30, min(30, float(vals[0]))), max(-1, min(1, float(vals[1]))),
                             max(-1, min(1, float(vals[2])))]
        if hsl:
            out["hsl"] = hsl
    return out


def _safe_name(name: str) -> str:
    from .exporter import _safe
    return _safe(name)


class App:
    def __init__(self, cfg, profile: str):
        self.cfg = cfg
        self.cat = Catalog(cfg.catalog)
        self.cat.db.execute("PRAGMA query_only=0")
        self.profile = Profile(cfg.profiles, profile)
        self.projects = Projects(cfg.data)
        self.thumbs = cfg.data / "thumbs"
        self.thumbs.mkdir(exist_ok=True)

    # ---------- 档案 / 风格 ----------
    def switch_profile(self, name: str):
        self.profile = Profile(self.cfg.profiles, name)
        self._base_cache.clear()

    def find_style(self, name: str):
        from .sharing import load_styles
        from .styles import BUILTIN
        for s in list(BUILTIN) + load_styles(self.profile):
            if s.name == name:
                return s
        raise KeyError(name)

    def profile_info(self) -> dict:
        from .prefs import list_profiles
        from .sharing import load_styles
        s = self.profile.settings
        return dict(current=self.profile.name, profiles=list_profiles(self.cfg.profiles), settings=s,
                    slots=self.profile.slots(), active_slot=s.get("active_style"),
                    styles=[dict(name=x.name, note=x.note, source=x.source, lut=x.lut is not None)
                            for x in load_styles(self.profile)])

    # ---------- 导入 ----------
    jobs: dict = {}

    def start_import(self, folder: str, by_shoot_date: bool) -> str:
        from .importer import ImportJob
        job = ImportJob(self, folder, by_shoot_date).start()
        jid = str(int(time.time() * 1000))
        self.jobs[jid] = job
        return jid

    def start_migrate(self, cards: str, finals: str, learn_color: bool) -> str:
        from .migrate import MigrateJob
        if any(getattr(j, "state", {}).get("stage") not in ("完成", "出错") and type(j).__name__ == "MigrateJob"
               for j in self.jobs.values()):
            raise ValueError("已经有一个迁移任务在进行中")
        job = MigrateJob(self, cards, finals, learn_color).start()
        jid = "m" + str(int(time.time() * 1000))
        self.jobs[jid] = job
        return jid

    def start_nine(self, pid: str, n: int, unify_tone: bool, style: str, strength: float) -> str:
        from .nine import NineJob
        job = NineJob(self, pid, n, unify_tone, style, strength).start()
        jid = "n" + str(int(time.time() * 1000))
        self.jobs[jid] = job
        return jid

    def _downloads(self) -> Path:
        if not hasattr(self, "_dl"):
            from .exportplan import downloads_dir
            self._dl = downloads_dir()
        return self._dl

    def export_plans(self):
        from .exportplan import Plans
        return Plans(self.profile.dir)

    def start_export(self, pid: str, folder: str, xmp: bool, nine: str | None = None, version: str | None = None,
                     size: int = 3000, quality: int = 95, naming: str = "stem", ids: list | None = None,
                     **more) -> str:
        from .exporter import ExportJob
        overrides = None
        if ids is not None:
            rec = self.projects.get(pid)
            ids = [int(i) for i in ids if int(i) in set(rec["shots"])]
        if nine:
            nj = self.jobs[nine]
            st = nj.state
            ids = st["ids"]
            overrides = {sid: dict(style=nj.style, strength=nj.strength, delta=st["deltas"][str(sid)],
                                   name=f"{k + 1:02d}") for k, sid in enumerate(ids)}
            self.profile.log("nine", project=pid, ids=ids, unify=nj.unify_tone, style=nj.style)
        job = ExportJob(self, pid, folder, size=size, xmp=xmp, ids=ids, overrides=overrides, version=version,
                        quality=quality, naming=naming, **more).start()
        jid = "e" + str(int(time.time() * 1000))
        self.jobs[jid] = job
        return jid

    # ---------- 项目 ----------
    def create_project(self, where: str, args=(), name=None, source="") -> dict:
        rows = self.cat.db.execute(
            f"SELECT s.id FROM shots s JOIN features f ON f.id=s.id WHERE length(f.emb)>2 AND ({where}) "
            f"ORDER BY s.shot_time, s.subsec, s.stem", args).fetchall()
        rec = self.projects.create([r[0] for r in rows], name, source)
        rec["profile"] = self.profile.name          # 多人共用一台电脑：每个人只看到自己的项目
        self.projects.save(rec)
        self.compute(rec)
        return rec

    def compute(self, rec: dict):
        ids = rec["shots"]
        if not ids:
            rec["picks"] = []
            self.projects.save(rec)
            return rec
        shots = {r["id"]: r for r in self.cat.shots(f"id IN ({','.join(map(str, ids))})")}
        rows = [dict(id=i, time=shots[i]["shot_time"] or "", day=(shots[i]["shot_time"] or "")[:10]) for i in ids]
        E, prior, tj = self.cat.features(ids)
        tech = [json.loads(t) for t in tj]
        picks = cull(rows, E, prior, tech, self.profile.current_head())
        rec["picks"] = [p.__dict__ for p in picks]
        rec["selected"] = [p.id for p in picks if p.status == "pick"]
        rec["computed"] = time.strftime("%Y-%m-%d %H:%M:%S")
        self.projects.save(rec)
        return rec

    def project_view(self, pid: str) -> dict:
        rec = self.projects.get(pid)
        ids = rec["shots"]
        meta = {r["id"]: r for r in self.cat.shots(f"id IN ({','.join(map(str, ids)) or '0'})")}
        items = []
        for p in rec.get("picks", []):
            s = meta.get(p["id"])
            if not s:
                continue
            items.append(dict(p, name=s["stem"], time=s["shot_time"], raw=bool(s["raw"]),
                              exif=f"{s['focal'] or '?'}mm f/{s['fnum'] or '?'} 1/{round(1 / s['exposure']) if s['exposure'] else '?'}s ISO{s['iso'] or '?'}"))
        from . import versions as V
        V.ensure(rec)
        return dict(id=rec["id"], name=rec["name"], created=rec["created"], items=items,
                    selected=rec.get("selected", []), settings=self.profile.settings,
                    profile=self.profile.name,
                    versions=[dict(id=v["id"], name=v["name"]) for v in rec["versions"]],
                    active_version=rec["active_version"],
                    edited=sorted(int(k) for k in V.get(rec)["edits"]),
                    edits=V.get(rec)["edits"], version_default=V.get(rec)["default"],
                    vedits={v["id"]: dict(edits=v["edits"], default=v["default"]) for v in rec["versions"]},
                    export_dir=str(self._downloads() / _safe_name(rec["name"])))

    def project_summary(self, p: dict, events: list | None = None) -> dict:
        """主页「胶片时间线」用：拍摄日期、拍摄参数范围、6 张代表缩略图。"""
        ids = p["shots"]
        sel = p.get("selected", [])
        with self.cat.lock:
            rows = self.cat.shots(f"id IN ({','.join(map(str, ids)) or '0'})")
        times = sorted(r["shot_time"] for r in rows if r["shot_time"])

        def rng(vals, pre="", post=""):
            vals = sorted({v for v in vals if v})
            if not vals:
                return ""
            body = f"{vals[0]:g}" if len(vals) == 1 else f"{vals[0]:g}–{vals[-1]:g}"
            return pre + body + post
        exif = " · ".join(x for x in (rng([r["focal"] for r in rows], post="mm"),
                                      rng([r["fnum"] for r in rows], pre="f/"),
                                      rng([r["iso"] for r in rows], pre="ISO ")) if x)
        pool = sel or [x["id"] for x in p.get("picks", []) if x["status"] == "pick"] or ids
        thumbs = [pool[round(i * (len(pool) - 1) / 5)] for i in range(6)] if len(pool) > 6 else pool[:6]
        exported = any(e.get("kind") == "export" and e.get("project") == p["id"]
                       for e in (events if events is not None else self._recent_events()))
        return dict(id=p["id"], name=p["name"], created=p["created"], n=len(ids),
                    picks=sum(x["status"] == "pick" for x in p.get("picks", [])), selected=len(sel),
                    day=times[0][:10] if times else "", exif=exif, thumbs=thumbs, exported=exported)

    def _recent_events(self):
        try:
            return self.profile.read_events()
        except Exception:
            return []

    def review(self, pid: str) -> dict:
        from .review import shoot_review
        rec = self.projects.get(pid)
        ids = rec["shots"]
        with self.cat.lock:
            shots = [dict(id=r["id"], shot_time=r["shot_time"], focal=r["focal"], fnum=r["fnum"], exposure=r["exposure"])
                     for r in self.cat.shots(f"id IN ({','.join(map(str, ids)) or '0'})")]
            _, _, tj = self.cat.features(ids)
        tech = {i: json.loads(t) for i, t in zip(ids, tj)}
        # 你以往的留片率：同一个人的其他项目（至少 20 张）
        rates = [len(p.get("selected", [])) / len(p["shots"]) for p in self.projects.all()
                 if p["id"] != pid and len(p["shots"]) >= 20 and p.get("profile") in (None, self.profile.name)]
        return shoot_review(shots, rec.get("picks", []), rec.get("selected", []), tech,
                            float(np.mean(rates)) if rates else None)

    def toggle(self, pid: str, sid: int, on: bool):
        with _LOCK:
            rec = self.projects.get(pid)
            sel = set(rec.get("selected", []))
            status = next((p["status"] for p in rec["picks"] if p["id"] == sid), "rest")
            if on and sid not in sel:
                sel.add(sid)
                self.profile.log("add" if status != "pick" else "keep", shot=sid, project=pid, was=status)
            elif not on and sid in sel:
                sel.discard(sid)
                self.profile.log("remove" if status == "pick" else "unselect", shot=sid, project=pid, was=status)
            rec["selected"] = sorted(sel)
            self.projects.save(rec)
            return rec["selected"]

    # ---------- 构图小测 ----------
    def quiz_questions(self, pid: str, n: int) -> list[dict]:
        """每题：同一张照片的 3 种差异明显的裁切。题库默认应来自标准开放图集；
        开发阶段先用当前项目里的照片（这一点在待办里请人工确认）。"""
        import random
        from .compose import candidates, crop_features, horizon, saliency
        rec = self.projects.get(pid)
        ids = [p["id"] for p in rec["picks"] if p["status"] in ("pick", "near")] or rec["shots"]
        rng = random.Random(len(ids))
        rng.shuffle(ids)
        qs = []
        for sid in ids[:n]:
            im = load_preview(self.path_of(sid), 900)
            sal, hz = saliency(im), horizon(im)
            cs = candidates(im)
            feats = [crop_features(sal, c, hz) for c in cs]
            ok = [i for i, f in enumerate(feats) if f["kept"] > 0.6]
            if len(ok) < 3:
                continue
            # 选彼此差别最大的 3 个（贪心最远点）
            F = np.array([[feats[i][d] for d in ("tight", "center", "thirds", "low_hz")] for i in ok])
            pick = [int(np.argmax(F[:, 0]))]
            while len(pick) < 3:
                dmin = np.min([np.linalg.norm(F - F[j], axis=1) for j in pick], axis=0)
                pick.append(int(np.argmax(dmin)))
            opts = [dict(key=f"{sid}:{cs[ok[j]].label}", crop=cs[ok[j]].__dict__, feats=feats[ok[j]]) for j in pick]
            qs.append(dict(shot=sid, options=opts))
        # 一致性检查：最后重复一道前面的题，选项顺序打乱
        if len(qs) >= 4:
            r = dict(qs[1])
            r["options"] = list(reversed(r["options"]))
            r["repeat_of"] = 1
            qs.append(r)
        return qs

    def quiz_crop(self, sid: int, x: float, y: float, w: float, h: float) -> bytes:
        im = load_preview(self.path_of(sid), 900)
        W, H = im.size
        c = im.crop((round(x * W), round(y * H), round((x + w) * W), round((y + h) * H)))
        c.thumbnail((520, 520))
        buf = io.BytesIO()
        c.save(buf, "JPEG", quality=88)
        return buf.getvalue()

    def quiz_submit(self, answers: list[dict]) -> dict:
        from .compose import fit_pref
        pref = fit_pref(answers)
        (self.profile.dir / "compose.json").write_text(pref.to_json(), "utf-8")
        self.profile.log("compose_quiz", n=pref.n, consistency=pref.consistency)
        return dict(describe=pref.describe(), n=pref.n, consistency=pref.consistency)

    # ---------- 调色：本色 + 固定风格 ----------
    _base_cache: dict = {}

    def base_render(self, sid: int, size: int = 1400, cache: bool = True) -> np.ndarray:
        """「本色」结果（浮点 sRGB）。有按画面学到的偏好时自动叠加。缓存最近 12 张（导出大图不缓存）。"""
        key = (sid, size, self.profile.name, self.profile.settings.get("active_style"))
        if key in self._base_cache:
            return self._base_cache[key]
        from .benshe import develop
        bias = None
        sb = self.profile.slot_dir() / "benshe_scene.npz"
        if sb.exists():          # 「自动学习」关掉只是不再学新的，已学到的照样用
            from .benshe_learn import SceneBias
            with self.cat.lock:
                E, _, _ = self.cat.features([sid])
            bias = SceneBias.load(sb).predict(E[0])
        with self.cat.lock:
            r = self.cat.db.execute("SELECT raw, jpg FROM shots WHERE id=?", (sid,)).fetchone()
        im, _, _ = develop(r["raw"] or r["jpg"], bias, size)
        x = np.asarray(im, np.float32) / 255
        if not cache:
            return x
        if len(self._base_cache) > 12:
            self._base_cache.pop(next(iter(self._base_cache)))
        self._base_cache[key] = x
        return x

    def style_hint(self, sid: int) -> list[dict]:
        from .style_pref import choices, suggest
        past = choices(self.profile.read_events())
        if not past:
            return []
        with self.cat.lock:
            Ep, _, _ = self.cat.features([p["shot"] for p in past])
            e, _, _ = self.cat.features([sid])
        return suggest(e[0], Ep, past)

    def look(self, sid: int, style: str, strength: float, size: int = 1400, tweak: dict | None = None,
             crop: dict | None = None) -> bytes:
        from . import geometry as G
        from .styles import apply, apply_ops
        x = G.apply(self.base_render(sid, size), crop)     # 先裁剪：暗角、颗粒按裁剪后的画面算
        if style and style != "本色":
            x = apply(x, self.find_style(style), strength)
        if tweak:
            x = apply_ops(x, tweak)
        buf = io.BytesIO()
        Image.fromarray(np.rint(x * 255).astype(np.uint8)).save(buf, "JPEG", quality=90)
        return buf.getvalue()

    def wb_pick(self, sid: int, style: str, strength: float, crop: dict | None, x: float, y: float) -> dict:
        """白平衡吸管：点一块本该是白色或灰色的地方，算出让它变中性的色温、色调。"""
        from . import geometry as G
        from .styles import apply, wb_from_patch
        im = G.apply(self.base_render(sid, 1400), crop)
        if style and style != "本色":
            im = apply(im, self.find_style(style), strength)
        H, W = im.shape[:2]
        r = max(2, round(min(H, W) * 0.006))
        cx, cy = round(min(max(x, 0), 1) * (W - 1)), round(min(max(y, 0), 1) * (H - 1))
        patch = im[max(0, cy - r):cy + r + 1, max(0, cx - r):cx + r + 1].reshape(-1, 3)
        m = patch.mean(0)
        if m.max() < 0.04 or m.min() > 0.985:
            return dict(error="这里太暗或者过曝了，换一块灰色或白色的地方试试")
        t, g = wb_from_patch(m)
        return dict(temp=round(t, 3), tint=round(g, 3))

    def original(self, sid: int, size: int = 1400, crop: dict | None = None) -> bytes:
        """相机直出（内嵌预览），套上和调整后一样的裁剪，方便左右对比。"""
        from . import geometry as G
        im = G.apply_pil(load_preview(self.path_of(sid), size), crop)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=90)
        return buf.getvalue()

    def crop_suggest(self, sid: int, aspect: float | None) -> dict:
        """「按你的习惯裁剪」：先自动拉直，再按你学到的构图偏好给 3 个裁法。
        没学到偏好时只拉直、不替你做主（如实告诉你需要先做构图小测）。"""
        from . import geometry as G
        from .compose import ComposePref, suggest_crop
        im = load_preview(self.path_of(sid), 1000)
        W, H = im.size
        _li = G.level_info(im)
        ang0, why = _li["angle"], _li["why"]
        ang = ang0 or 0.0
        p = self.profile.dir / "compose.json"
        pref = ComposePref(**json.loads(p.read_text("utf-8"))) if p.exists() else ComposePref.neutral()
        rot = G.apply_pil(im, dict(x=0, y=0, w=1, h=1, angle=ang)) if ang else im
        out = []
        for c, score in suggest_crop(rot, pref, aspect or W / H):
            f = G.fit(dict(x=c.x, y=c.y, w=c.w, h=c.h, angle=ang), W, H)
            if not any(abs(f["x"] - o["x"]) < 0.02 and abs(f["w"] - o["w"]) < 0.02 for o in out):
                out.append(dict(f, label=c.label))
        return dict(angle=ang0, why=why, crops=out, learned=pref.n > 0,
                    describe=pref.describe() if pref.n else [], aspect=W / H)

    # ---------- 图片 ----------
    def path_of(self, sid: int) -> str:
        with self.cat.lock:
            r = self.cat.db.execute("SELECT jpg, raw FROM shots WHERE id=?", (sid,)).fetchone()
        return r["jpg"] or r["raw"]

    def thumb(self, sid: int, size: int) -> bytes:
        p = self.thumbs / f"{sid}_{size}.jpg"
        if not p.exists():
            im = load_preview(self.path_of(sid), size)
            im.save(p, quality=85)
        return p.read_bytes()

    def _region(self, sid: int) -> tuple[float, float, float]:
        """在参考照片上找「主体」区域：中等尺度的清晰结构 × 偏向画面中心，避开树叶这类细碎纹理。
        返回相对坐标 (cx, cy, 半边长)。"""
        import cv2
        im = load_preview(self.path_of(sid), 1000)
        y = cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2GRAY).astype(np.float32)
        dog = np.abs(cv2.GaussianBlur(y, (0, 0), 2) - cv2.GaussianBlur(y, (0, 0), 6))
        fine = np.abs(y - cv2.GaussianBlur(y, (0, 0), 1))
        h, w = y.shape
        k = max(24, min(h, w) // 4)
        score = cv2.boxFilter(dog, -1, (k, k)) / (cv2.boxFilter(fine, -1, (k, k)) + 2)  # 结构清晰、纹理不过碎
        yy, xx = np.mgrid[0:h, 0:w]
        score *= np.exp(-(((xx - w / 2) / (0.4 * w)) ** 2 + ((yy - h / 2) / (0.4 * h)) ** 2))
        cy, cx = np.unravel_index(np.argmax(score), score.shape)
        return cx / w, cy / h, k / max(h, w)

    def crop(self, sid: int, ref: int | None = None) -> bytes:
        """主体放大：整组用同一块区域（在参考照片上选），放大后并排比较对焦和细节。"""
        ref = ref or sid
        p = self.thumbs / f"{sid}_crop_{ref}.jpg"
        if not p.exists():
            cx, cy, r = self._region(ref)
            im = load_preview(self.path_of(sid), 2400)
            s = r * max(im.size)
            box = (int(max(0, cx * im.width - s)), int(max(0, cy * im.height - s)),
                   int(min(im.width, cx * im.width + s)), int(min(im.height, cy * im.height + s)))
            c = im.crop(box)
            c.thumbnail((360, 360), Image.Resampling.LANCZOS)
            c.save(p, quality=90)
        return p.read_bytes()


HTML = r"""<!doctype html><html lang="zh"><head><meta charset="utf-8"><title>同调 Attune Photo</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
:root,[data-theme="dark"]{--bg:#141518;--card:#1e2024;--panel:#1a1b1f;--hd:#17181cee;--btn:#25272d;--line:#33363e;--box:#1f2125;--input:#111215;
 --fg:#ececf0;--mut:#a3a6b0;--accent:#8fa2ff;--on-acc:#101218;--tab-on:#2f3552;--tab-on-line:#56609a;--strip:#0e0f12;--hole:#2c2e36;--img:#000;--why:#d0d2d8;
 --pick:#3fb36b;--near:#e0a43a;--rej:#d65151;--sel:#5aa7ff}
[data-theme="film"]{--bg:#17140f;--card:#211d16;--panel:#1d1913;--hd:#1a1611ee;--btn:#2a241c;--line:#3a3228;--box:#1f1b15;--input:#120f0b;
 --fg:#efe6d8;--mut:#c2b6a3;--accent:#e8b46a;--on-acc:#17140f;--tab-on:#4a3a22;--tab-on-line:#8a6a3a;--strip:#0b0a08;--hole:#3a332a;--img:#0b0a08;--why:#e2d6c3;--sel:#e8b46a}
[data-theme="light"]{--bg:#f3eee4;--card:#fbf8f2;--panel:#ebe4d7;--hd:#f3eee4ee;--btn:#fbf8f2;--line:#dcd3c3;--box:#fbf8f2;--input:#fdfbf7;
 --fg:#1f1b16;--mut:#6b6358;--accent:#7a4b2a;--on-acc:#fbf8f2;--tab-on:#eadcc8;--tab-on-line:#b8987a;--strip:#2a241e;--hole:#5a5045;--img:#e6dece;--why:#3d3730;
 --pick:#3d7a4a;--near:#a8701a;--rej:#a8402f;--sel:#7a4b2a}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.5 system-ui,"Microsoft YaHei",sans-serif;transition:background .2s,color .2s}
header{position:sticky;top:0;z-index:5;background:var(--hd);backdrop-filter:blur(6px);padding:10px 16px;display:flex;gap:12px;align-items:center;border-bottom:1px solid var(--line)}
header h1{font-size:16px;margin:0 8px 0 0}button,.tab{background:var(--btn);color:var(--fg);border:1px solid var(--line);border-radius:8px;padding:5px 10px;cursor:pointer}
.tab.on{background:var(--tab-on);border-color:var(--tab-on-line)}.grow{flex:1}.mut{color:var(--mut)}
button.primary{background:var(--accent);color:var(--on-acc);border-color:transparent;font-weight:600}
input,select{background:var(--input);color:var(--fg);border:1px solid var(--line);border-radius:6px}
/* 系统控件跟着主题走：滚动条细、半透明，鼠标放上去才明显；单选、复选、下拉都用主题色 */
:root,[data-theme="dark"]{color-scheme:dark;--sb:#ffffff1f;--sb-h:#ffffff55}
[data-theme="film"]{color-scheme:dark;--sb:#e8d8be22;--sb-h:#e8d8be5c}
[data-theme="light"]{color-scheme:light;--sb:#5a40282a;--sb-h:#5a402866}
*{scrollbar-width:thin;scrollbar-color:var(--sb) transparent}
*:hover{scrollbar-color:var(--sb-h) transparent}
input[type=radio],input[type=checkbox],input[type=range],progress{accent-color:var(--accent)}
/* 单选、复选都画成方框：不用浏览器自带的蓝色圆点 */
input[type=radio],input[type=checkbox]{appearance:none;-webkit-appearance:none;flex:none;width:15px;height:15px;margin:0 4px 0 0;vertical-align:-3px;cursor:pointer;
 border:1.5px solid var(--mut);border-radius:3px;background:var(--input);display:inline-grid;place-content:center;transition:border-color .15s,background .15s}
input[type=radio]:hover,input[type=checkbox]:hover{border-color:var(--fg)}
input[type=radio]:checked{border-color:var(--accent)}
input[type=radio]:checked::after{content:"";width:7px;height:7px;border-radius:1px;background:var(--accent)}
input[type=checkbox]:checked{border-color:var(--accent);background:var(--accent)}
input[type=checkbox]:checked::after{content:"";width:4px;height:8px;margin-top:-2px;border:solid var(--on-acc);border-width:0 2px 2px 0;transform:rotate(45deg)}
.opt label:has(input:checked){color:var(--fg);font-weight:600}
select{padding:5px 8px;cursor:pointer}select option{background:var(--panel);color:var(--fg)}
input:where(:not([type=range],[type=radio],[type=checkbox])){padding:5px 8px}
input:focus-visible,select:focus-visible,button:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
input::placeholder{color:var(--mut);opacity:.7}
::selection{background:var(--accent);color:var(--on-acc)}
a{color:var(--accent)}
.group{margin:14px 16px;padding:10px;background:var(--panel);border-radius:10px}
.ghead{display:flex;gap:10px;align-items:center;margin-bottom:8px;color:var(--mut);font-size:12px}
.row{display:flex;gap:8px;flex-wrap:wrap}
.card{width:220px;background:var(--card);border-radius:8px;overflow:hidden;position:relative;border:2px solid transparent;cursor:pointer}
.card.sel{border-color:var(--sel)}.card.focus{outline:2px solid var(--fg)}
.card img{width:100%;height:150px;object-fit:contain;background:var(--img);display:block}
.badge{position:absolute;top:6px;left:6px;font-size:11px;padding:1px 6px;border-radius:6px;color:#000}
.b-pick{background:var(--pick)}.b-near{background:var(--near)}.b-reject{background:var(--rej);color:#fff}
.chk{position:absolute;top:6px;right:6px;width:22px;height:22px;border-radius:50%;background:#0008;border:2px solid #fff;color:#fff;display:grid;place-items:center;font-size:13px}
.card.sel .chk{background:var(--sel)}
.lk{position:absolute;top:118px;right:6px;font-size:11px;padding:1px 7px;border-radius:6px;background:#000a;color:#fff;border:1px solid #fff6;opacity:0;transition:opacity .15s}
.card:hover .lk,.lk.on{opacity:1}.lk.on{border-color:var(--sel)}
.info{padding:5px 8px;font-size:11px;color:var(--mut)}.why{color:var(--why)}
.q{display:inline-grid;place-items:center;width:20px;height:20px;border-radius:50%;background:var(--btn);border:1px solid var(--line);cursor:pointer;font-size:12px}
.modal{position:fixed;inset:0;background:#000a;display:none;place-items:center;z-index:20}.modal.on{display:grid}
.box{background:var(--box);color:var(--fg);max-width:min(92vw,1600px);padding:20px 24px;border-radius:12px;max-height:88vh;overflow:auto}
.box h2{margin-top:0;font-size:18px}.box p{max-width:640px}.cmp{display:flex;gap:10px;flex-wrap:wrap}.cmp div{text-align:center;font-size:12px;border-radius:6px;padding:3px}
.cmp img{width:280px;height:280px;object-fit:cover;border-radius:6px;display:block}
.cmp img.qimg{width:min(27vw,420px);height:min(27vw,420px);object-fit:contain;background:var(--img)}
.cmp div:hover img.qimg{outline:2px solid var(--sel)}
header{flex-wrap:wrap}header button,header .tab{white-space:nowrap}
.ask{border:1px solid var(--accent);border-radius:8px;padding:10px 12px;margin:8px}
.seg-s{position:relative;display:inline-grid;grid-auto-flow:column;grid-auto-columns:1fr;background:var(--panel);border:1px solid var(--line);border-radius:999px;padding:3px;flex:none}
.seg-s button{position:relative;z-index:1;background:none;border:none;border-radius:999px;color:var(--mut);white-space:nowrap;display:flex;gap:6px;align-items:center;justify-content:center;transition:color .2s}
.seg-s button.on{color:var(--on-acc)}.seg-s button:hover:not(.on){color:var(--fg)}
.seg-s .knob{position:absolute;top:3px;bottom:3px;left:3px;border-radius:999px;background:var(--accent);transition:transform .3s cubic-bezier(.3,.8,.2,1);pointer-events:none}
.pnav{margin:0 auto}.pnav button{padding:7px 32px;font-size:15px;font-weight:600;letter-spacing:2px}
.tnav button{padding:2px 8px;font-size:11px;gap:4px}.tnav i{width:7px;height:7px;border-radius:4px;border:1px solid var(--line);display:inline-block}
.search{width:min(320px,40vw);height:32px;padding:0 14px;border-radius:16px}
.home{display:flex;gap:28px;padding:24px 28px;align-items:flex-start;flex-wrap:wrap}
.drop{width:240px;flex:none;border:1.5px dashed var(--line);border-radius:12px;background:var(--panel);padding:28px 18px;text-align:center;display:flex;flex-direction:column;gap:10px;align-items:center}
.drop svg{stroke:var(--accent)}
.rolls{flex:999 1 560px;min-width:0;display:flex;flex-direction:column;gap:14px}
.month{font-size:12px;letter-spacing:2px;color:var(--accent);font-weight:600;margin-top:6px}
.roll{display:flex;align-items:center;gap:18px;cursor:pointer;flex-wrap:wrap}
.roll .meta{width:170px;flex:none}.roll .meta b{font-size:16px}.roll .meta div{font-size:12px;color:var(--mut)}
.strip{display:flex;gap:5px;padding:9px 7px;background:var(--strip);border-radius:4px;border-top:4px dotted var(--hole);border-bottom:4px dotted var(--hole);overflow:hidden;max-width:100%}
.strip img{width:92px;height:62px;object-fit:cover;display:block;flex:none;background:#000}
.roll:hover .strip{outline:2px solid var(--accent)}
.roll .acts{display:flex;gap:8px;margin-left:auto}
.fs{position:sticky;bottom:-20px;z-index:2;display:flex;gap:4px;overflow-x:auto;padding:8px 6px;margin-top:10px;background:var(--strip);border-radius:4px;border-top:4px dotted var(--hole);border-bottom:4px dotted var(--hole);max-width:min(86vw,1200px)}
.fs img{width:84px;height:56px;object-fit:cover;flex:none;cursor:pointer;opacity:.6;border:2px solid transparent;border-radius:2px}
.fs img.sel{opacity:.85}.fs img:hover{opacity:1}.fs img.cur{opacity:1;border-color:var(--accent)}
:root,[data-theme="dark"]{--stage:#202125}[data-theme="film"]{--stage:#100e0b}[data-theme="light"]{--stage:#e2d9c9}

.hrow{flex-basis:100%;display:flex;gap:8px;align-items:center;flex-wrap:wrap}
/* ---- 调整 / 导出：左边照片，右边一竖栏功能 ---- */
.ed{height:100vh;display:flex;flex-direction:column}.ed header{position:static}
.edmain{flex:1;display:flex;min-height:0}
.left{flex:1;min-width:0;display:flex;flex-direction:column}
.stage{flex:1;position:relative;overflow:hidden;background:var(--stage);cursor:grab;touch-action:none;user-select:none}
.stage.drag{cursor:grabbing}.stage.cropping{cursor:default}
.view{position:absolute;left:0;top:0;transform-origin:0 0}
.view img{position:absolute;left:0;top:0;display:block;-webkit-user-drag:none;transform-origin:50% 50%}
#oimg{display:none}.stage.cmp #oimg,.stage.hold #oimg{display:block}.stage.hold #oimg{clip-path:none!important}
.split{position:absolute;top:0;bottom:0;width:0;border-left:2px solid #fffd;display:none;cursor:ew-resize;z-index:2}
.split:before{content:"";position:absolute;left:-12px;top:0;bottom:0;width:22px}
.stage.cmp .split{display:block}.stage.hold .split{display:none}
.split span{position:absolute;top:10px;font-size:12px;padding:2px 8px;border-radius:10px;background:#000a;color:#fff;white-space:nowrap}
.split span:first-child{right:10px}.split span:last-child{left:10px}
.olabel{position:absolute;top:10px;left:10px;font-size:12px;padding:2px 10px;border-radius:10px;background:#000a;color:#fff;display:none}
.stage.hold .olabel{display:block}
.busy{position:absolute;top:10px;right:10px;width:16px;height:16px;border-radius:50%;border:2px solid #fff6;border-top-color:#fff;opacity:0;transition:opacity .2s;animation:spin .8s linear infinite}
.busy.on{opacity:1}@keyframes spin{to{transform:rotate(360deg)}}
.sbar{display:flex;align-items:center;gap:6px;padding:5px 10px;border-top:1px solid var(--line);background:var(--panel);font-size:12px;min-height:40px}
.sbar button{font-size:12px;padding:3px 9px}.sbar .zp{min-width:44px;color:var(--mut)}
.ico{width:34px;height:28px;padding:0!important;display:inline-grid;place-items:center}.ico.on{background:var(--tab-on);border-color:var(--tab-on-line)}
.ico svg{width:18px;height:18px;fill:none;stroke:currentColor;stroke-width:1.6}
.left .fs{position:static;margin:0;max-width:none;border-radius:0;min-height:76px}
.side{width:330px;flex:none;overflow-y:auto;background:var(--panel);border-left:1px solid var(--line)}
.rail{width:48px;flex:none;display:flex;flex-direction:column;gap:6px;padding:10px 6px;background:var(--panel);border-left:1px solid var(--line);align-items:center}
.rail button{width:36px;height:36px;padding:0;display:grid;place-items:center}.rail button.on{background:var(--tab-on);border-color:var(--tab-on-line)}
.rail svg{width:20px;height:20px;fill:none;stroke:currentColor;stroke-width:1.6}
.histo{padding:10px 12px 6px;border-bottom:1px solid var(--line)}.histo canvas{width:100%;height:84px;display:block;background:var(--input);border-radius:4px}
.histo .ex{display:flex;justify-content:space-between;font-size:12px;color:var(--mut);margin-top:5px;gap:6px}
.side section{padding:10px 14px;border-bottom:1px solid var(--line)}
.side h3{margin:0 0 8px;font-size:13px;display:flex;gap:6px;align-items:center;cursor:pointer;user-select:none}
.side h3 .car{display:inline-block;transition:transform .15s;font-size:10px;color:var(--mut)}.side section.shut h3 .car{transform:rotate(-90deg)}
.side section.shut .body{display:none}
.sl{display:grid;grid-template-columns:1fr auto;gap:0 8px;margin:3px 0 7px;font-size:12px;align-items:center}
.sl label{cursor:default}.sl output{min-width:48px;text-align:right;background:var(--input);border:1px solid var(--line);border-radius:4px;padding:0 5px;font-variant-numeric:tabular-nums}
.sl input[type=range]{grid-column:1/3;width:100%;margin:2px 0 0;-webkit-appearance:none;appearance:none;height:16px;background:transparent;border:none}
.sl input[type=range]::-webkit-slider-runnable-track{height:3px;border-radius:2px;background:var(--track,var(--line))}
.sl input[type=range]::-moz-range-track{height:3px;border-radius:2px;background:var(--track,var(--line))}
.sl input[type=range]::-webkit-slider-thumb{-webkit-appearance:none;width:13px;height:13px;border-radius:50%;background:var(--fg);margin-top:-5px;border:2px solid var(--panel)}
.sl input[type=range]::-moz-range-thumb{width:11px;height:11px;border-radius:50%;background:var(--fg);border:2px solid var(--panel)}
.sl.changed label{color:var(--accent)}
.styles{display:grid;grid-template-columns:repeat(3,1fr);gap:6px}.sty{padding:6px 2px;font-size:12px}
.sty.on{background:var(--tab-on);border-color:var(--tab-on-line)}
.small{font-size:12px}.side p{margin:.4em 0}.side .full{width:100%}.side input[type=text],.side input:not([type]){width:100%;padding:5px 7px}
.seg{display:flex;flex-wrap:wrap;gap:4px}.seg button{font-size:12px;padding:3px 8px}.seg button.on{background:var(--tab-on);border-color:var(--tab-on-line)}
.ai{display:flex;gap:8px;align-items:center;width:100%;justify-content:center;padding:8px;font-weight:600}
.ai svg{width:18px;height:18px;fill:none;stroke:currentColor;stroke-width:1.6}
.cbox{position:absolute;outline:calc(1.5px*var(--inv,1)) solid #fff;box-shadow:0 0 0 99999px #000b;cursor:move;
 background-image:linear-gradient(#fff6,#fff6),linear-gradient(#fff6,#fff6),linear-gradient(90deg,#fff6,#fff6),linear-gradient(90deg,#fff6,#fff6);
 background-size:100% calc(1px*var(--inv,1)),100% calc(1px*var(--inv,1)),calc(1px*var(--inv,1)) 100%,calc(1px*var(--inv,1)) 100%;
 background-position:0 33.33%,0 66.67%,33.33% 0,66.67% 0;background-repeat:no-repeat}
.cbox b{position:absolute;width:calc(14px*var(--inv,1));height:calc(14px*var(--inv,1));background:#fff;border:calc(1px*var(--inv,1)) solid #000;margin:calc(-7px*var(--inv,1)) 0 0 calc(-7px*var(--inv,1))}
.cbox b[data-h=nw]{left:0;top:0;cursor:nwse-resize}.cbox b[data-h=n]{left:50%;top:0;cursor:ns-resize}.cbox b[data-h=ne]{left:100%;top:0;cursor:nesw-resize}
.cbox b[data-h=e]{left:100%;top:50%;cursor:ew-resize}.cbox b[data-h=se]{left:100%;top:100%;cursor:nwse-resize}.cbox b[data-h=s]{left:50%;top:100%;cursor:ns-resize}
.cbox b[data-h=sw]{left:0;top:100%;cursor:nesw-resize}.cbox b[data-h=w]{left:0;top:50%;cursor:ew-resize}
.xgrid{flex:1;overflow:auto;padding:16px;display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));grid-auto-rows:max-content;gap:10px;align-content:start}
.xc{background:var(--card);border-radius:8px;overflow:hidden;font-size:11px;color:var(--mut)}
.xc img{width:100%;height:134px;object-fit:contain;background:var(--img);display:block}.xc div{padding:4px 8px;display:flex;gap:4px;flex-wrap:wrap}
.pill{border-radius:8px;padding:0 6px;border:1px solid var(--line)}.pill.warn{border-color:var(--near);color:var(--near)}
.chk2{list-style:none;padding:0;margin:0;font-size:12px}.chk2 li{display:flex;gap:8px;margin:5px 0}.chk2 .i{flex:none;width:16px;text-align:center}
.chk2 .ok{color:var(--pick)}.chk2 .warn{color:var(--near)}.chk2 .bad{color:var(--rej)}
.bar{height:6px;border-radius:3px;background:var(--input);overflow:hidden}.bar i{display:block;height:100%;background:var(--accent);transition:width .3s}
.opt{display:flex;flex-direction:column;gap:4px;font-size:12px}.opt label{display:flex;gap:8px;align-items:flex-start;cursor:pointer;padding:3px 6px;border-radius:6px}.opt label:hover{background:var(--btn)}
.opt label input{margin-top:2px}
</style></head><body>
<div id="app"></div>
<div class="modal" id="m"><div class="box" id="mb"></div></div>
<script>
{const t=new URLSearchParams(location.search).get('theme');if(['film','dark','light'].includes(t))localStorage.setItem('theme',t)}
document.documentElement.dataset.theme=localStorage.getItem('theme')||(matchMedia('(prefers-color-scheme: light)').matches?'light':'film');
const $=s=>document.querySelector(s); let P=null, filter='all', focusIdx=0;
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const HELP={
 versions:`<h2>调色版本</h2><p>同一组照片可以调好几套颜色，例如一套「本色」给自己存档，一套「电影感」发朋友圈。每一套各自记住每张照片的调整，互不覆盖；导出时选导出哪一套。</p><p>点名字切换；双击可以改名或删除；点「＋」新建。</p>`,
 sync:`<h2>同步到已选</h2><p>把这张的风格、强度和你的微调原样同步到其他已选照片，同时用一句话告诉你这次调整做了什么（更亮、更暖……）。结果写进当前的调色版本，每张都还能单独再调。</p><p><b>按每张适配（实验）</b>：不照抄数值，而是按每张照片自己的亮度和颜色重新计算调整量。我们用真实修图检验过：对大多数人的习惯，照搬反而更接近，所以默认关闭。</p><p>全部在你的电脑上计算，照片不会上传。</p>`,
 status:`<h2>推荐、差一点入选、技术问题是什么意思？</h2>
 <p><b style="color:var(--pick)">推荐</b>：同一组相似照片里，最符合你以往选片习惯的那一张。卡片下面会写出理由。</p>
 <p><b style="color:var(--near)">差一点入选</b>：排名紧挨着入选线的照片。系统最拿不准的就是它们，你加回来或者不加，都能帮它更懂你。</p>
 <p><b style="color:var(--rej)">技术问题</b>：整张不清晰、明显抖动、大面积过曝等客观问题。这只是提醒，不代表照片不好——有时候你就是喜欢那种模糊。</p>
 <p>点击照片可以选中 / 取消。你每一次加回或去掉，都会被记下来，下次推荐会更像你。（设置里可以关闭学习。）</p>
 <p class="mut">我们不评判照片美不美，只学习你喜欢什么。</p>`,
 compare:`<h2>主体放大对比</h2><p>把这一组每张照片里最清晰的区域裁出来并排放大，一眼看出哪张对焦最准，不用一张张点开看。</p>`,
 keys:`<h2>快捷键</h2><p>← → 移动 · 空格 选中/取消 · C 放大对比当前组 · G 打开「调整」 · ? 帮助</p><p>「调整」页里还有更多快捷键，点那里的 ⌨ 查看。</p>`,
 migrate:`<h2>从老照片学习</h2><p>你以前留下了哪些照片、怎么修的，本身就是最好的偏好数据。我们按拍摄时间把「原片」和「成片」一一对上：进了成片的就是你留下的，没进的就是你淘汰的。</p>
 <p>学到的只是你自己的习惯，存在你的档案里；不会上传，也不会给别人用。之后你在界面里的每次增删还会继续更新它，新的不如旧的就不启用。</p>`,
 nine:`<h2>九图</h2><p>从你已选的照片里挑出一组：优先你更可能喜欢的，同时避开太像的（同一组连拍最多一张）。分数最高的放在正中间，其余按冷暖排开。</p>
 <p><b>统一色调</b>：把每张的亮度和冷暖往这一组的中间值拉近一些，不会把夜景拉成白天。也可以给整组套同一个风格。</p>
 <p><b>配文</b>：根据拍摄时间和整体色调给几条朴素的建议，完全离线，不读位置。原图不会被改动。</p>`,
 profile:`<h2>档案是什么？</h2>
 <p><b>使用者</b>：一台电脑可以有好几个人用，每个人一份档案，各学各的，互不影响。</p>
 <p><b>「本色」偏好档位</b>：「本色」会慢慢学你的调色习惯。想换一种口味时点「重新开始」，会新建一个空档位；旧档位原样保留，随时可以切回去。</p>
 <p><b>分享</b>：单个风格用一串<b>分享码</b>，复制给朋友就行；整份档案（你的选片偏好、调色偏好和风格）用<b>文件</b>分享。导入别人的东西只会新增，不会覆盖你自己的任何东西；别人的档案导入后是只读的参考档案。</p>`,
 look:`<h2>「本色」和「风格」</h2>
 <p><b>本色</b>：还原你拍摄时看到的颜色和明暗，只修正过曝、欠曝和偏色，不额外加风格。它会根据你的习惯慢慢微调，越用越像你想要的样子。</p>
 <p><b>风格</b>：调好的电影感、胶片、梦核等风格，效果固定，每次都一样稳定。用强度滑块控制浓淡。我们会记住你在什么画面下喜欢用哪个风格，但不会改变风格本身。</p>`
};
function modal(html){$('#mb').innerHTML=html+'<p style="text-align:right"><button onclick="closeM()">知道了</button></p>';$('#m').classList.add('on')}
function closeM(){$('#m').classList.remove('on')}
async function api(u,b){const r=await fetch(u,b?{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(b)}:{});return r.json()}
function firstTime(key){const s=P&&P.settings||{}; if(s.experience==='expert')return; if(localStorage.getItem('seen_'+key))return; localStorage.setItem('seen_'+key,1); modal(HELP[key])}
const THEMES=[['film','胶片','#e8b46a'],['dark','暗色','#3a3d48'],['light','亮色','#efe6d6']];
function curTheme(){return localStorage.getItem('theme')||(matchMedia('(prefers-color-scheme: light)').matches?'light':'film')}
const SEGPOS={};
function segS(id,items,cur,label,click){const k=Math.max(0,items.findIndex(x=>x[0]===cur)),from=SEGPOS[id]??k;SEGPOS[id]=k;
 if(from!==k)setTimeout(()=>segMove(id,k),30);
 return `<span class="seg-s ${id}" id="${id}" role="tablist" aria-label="${label}">${items.map(([v,html],i)=>`<button role="tab" aria-selected="${i===k}" class="${i===from?'on':''}" onclick="${click}('${v}')">${html}</button>`).join('')}<span class="knob" style="width:calc((100% - 6px)/${items.length});transform:translateX(${from*100}%)"></span></span>`}
function segMove(id,k){const el=document.getElementById(id);if(!el)return;SEGPOS[id]=k;el.querySelector('.knob').style.transform=`translateX(${k*100}%)`;
 el.querySelectorAll('button').forEach((b,i)=>{b.classList.toggle('on',i===k);b.setAttribute('aria-selected',i===k)})}
function setTheme(t){localStorage.setItem('theme',t);document.documentElement.dataset.theme=t;segMove('tnav',THEMES.findIndex(x=>x[0]===t))}
const themeBar=()=>segS('tnav',THEMES.map(([k,n,c])=>[k,`<i style="background:${c}"></i>${n}`]),curTheme(),'界面配色','setTheme');
let HOME=null, HQ='';
async function home(){PAGE='home';route('');
 HOME=await api('/api/projects'); if(!HOME.experience){askExp();}
 const d=HOME;
 $('#app').innerHTML=`<header><h1>同调 <span class="mut" style="font-size:.7em;font-weight:400">Attune Photo</span></h1>
 <input class="search" id="hq" placeholder="搜索项目、日期、相机参数…" aria-label="搜索项目" value="${esc(HQ)}" oninput="HQ=this.value;rolls()">
 <span class="grow"></span>${themeBar()}<button onclick="profOpen()" title="切换使用者、偏好档位、分享">档案：${esc(d.profile)}</button></header>
 <div class="home"><div class="drop">
  <svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke-width="1.8" aria-hidden="true"><path d="M12 15V3M7 8l5-5 5 5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4"/></svg>
  <b style="font-size:16px">放进新的一卷</b><span class="mut" style="font-size:12px">导入一个文件夹的照片<br>只分析你选的照片，原图不动</span>
  <button class="primary" onclick="impOpen()">＋ 导入照片</button>
  <button onclick="migOpen()" title="用你以前的原片和成片，直接学会你的选片和调色偏好">从老照片学习我的习惯</button></div>
 <div class="rolls" id="rolls"></div></div>`;
 rolls()}
const MONTHS=['一','二','三','四','五','六','七','八','九','十','十一','十二'];
function rolls(){const d=HOME,q=HQ.trim().toLowerCase();
 const ps=d.projects.filter(p=>!q||[p.name,p.day,p.created,p.exif].join(' ').toLowerCase().includes(q));
 if(!d.projects.length){$('#rolls').innerHTML='<p class="mut">还没有项目。点左边「导入照片」，选一个照片文件夹就开始。</p>';return}
 if(!ps.length){$('#rolls').innerHTML=`<p class="mut">没有找到和「${esc(HQ)}」有关的项目。</p>`;return}
 let h='',last='';
 for(const p of ps){const day=p.day||p.created.slice(0,10);const m=day.slice(0,7);
  if(m!==last){h+=`<div class="month">${day.slice(0,4)} · ${MONTHS[+day.slice(5,7)-1]}月</div>`;last=m}
  const status=p.exported?`已导出 · 已选 ${p.selected}`:`已选 ${p.selected} · 推荐 ${p.picks}`;
  h+=`<div class="roll" onclick="openP('${esc(p.id)}')"><div class="meta"><b>${esc(p.name)}</b><div>${p.n} 张 · ${status}</div><div>${esc(p.exif)}</div></div>
  <div class="strip">${p.thumbs.map(t=>`<img loading="lazy" src="/thumb/${t}?s=200" alt="">`).join('')}</div>
  <span class="acts"><button class="${p.exported?'':'primary'}" onclick="event.stopPropagation();openP('${esc(p.id)}')">${p.exported?'打开':'继续选片'}</button><button onclick="event.stopPropagation();ren(${esc(JSON.stringify(p.id))},${esc(JSON.stringify(p.name))})">重命名</button></span></div>`}
 $('#rolls').innerHTML=h}
function impOpen(){$('#mb').innerHTML=`<h2>导入照片</h2>
 <p>从系统文件管理器复制照片文件夹的路径，粘贴到这里。</p>
 <p><input id="impP" style="width:min(70vw,640px);padding:6px;border-radius:6px" placeholder="照片所在文件夹的完整路径"></p>
 <p><label><input type="checkbox" id="impD"> 用拍摄日期命名项目（默认用今天的导入日期）</label></p>
 <p class="mut">只分析你选的这个文件夹，不会扫描其他地方，也不会改动、移动原图。</p>
 <p id="impMsg" class="mut"></p><p><button onclick="impGo()">开始导入</button> <button onclick="closeM()">取消</button></p>`;$('#m').classList.add('on');$('#impP').focus()}
async function impGo(){const r=await api('/api/import',{folder:$('#impP').value,by_shoot_date:$('#impD').checked});
 if(r.error){$('#impMsg').textContent=r.error;return}
 const poll=async()=>{const s=await api('/api/import/status?job='+r.job);
  if(s.stage==='完成'){closeM();openP(s.project);return}
  if(s.stage==='出错'){$('#mb').innerHTML=`<h2>导入没有完成</h2><p>${esc(s.error)}</p><p><button onclick="closeM()">知道了</button></p>`;return}
  $('#mb').innerHTML=`<h2>正在导入…</h2><p>${esc(s.stage)}${s.total?`：${s.done} / ${s.total}`:''}</p><p class="mut">第一次分析每张照片要一点时间，之后会很快。</p>`;setTimeout(poll,800)};poll()}
function migOpen(){$('#mb').innerHTML=`<h2>从老照片学习 <span class="q" onclick="modal(HELP.migrate)">?</span></h2>
 <p>如果你以前就有「相机原片」和「修好的成片」，指给我这两个文件夹，就能直接学到你的选片和调色习惯，不用从零做题。</p>
 <p>原片文件夹（存储卡备份，RAW 或 JPG）：<br>${inp('mgC','相机备份文件夹的完整路径')}</p>
 <p>成片文件夹（你导出的成片）：<br>${inp('mgF','成片文件夹的完整路径')}</p>
 <p><label><input type="checkbox" id="mgB" checked> 同时学习「本色」调色偏好（需要 RAW 原片，多花 10–20 分钟）</label></p>
 <p class="mut">只分析这两个文件夹，原图不会被改动。照片越多学得越准；时间主要花在第一次分析画面上（大约每分钟 300–400 张）。</p>
 <p id="mgMsg" class="mut"></p><p><button onclick="migGo()">开始</button> <button onclick="closeM()">取消</button></p>`;$('#m').classList.add('on')}
async function migGo(){const r=await api('/api/migrate',{cards:$('#mgC').value,finals:$('#mgF').value,color:$('#mgB').checked});
 if(r.error){$('#mgMsg').textContent=r.error;return}
 const poll=async()=>{const s=await api('/api/import/status?job='+r.job);
  if(s.stage==='完成'){const x=s.result;$('#mb').innerHTML=`<h2>学好了</h2><p>原片 ${x.cards} 张，成片 ${x.finals} 张，其中 ${x.matched} 张原片找到了对应的成片。</p>
   <p>${esc(x.head)}</p>${x.color?`<p>${esc(x.color)}</p>`:''}<p class="mut">以后导入新照片时会自动用上。你在界面里的每次增删也会继续让它更懂你。</p><p><button onclick="closeM();home()">好</button></p>`;return}
  if(s.stage==='出错'){$('#mb').innerHTML=`<h2>没有完成</h2><p>${esc(s.error)}</p><p><button onclick="closeM()">知道了</button></p>`;return}
  $('#mb').innerHTML=`<h2>正在学习…</h2><p>${esc(s.stage)}${s.total?`：${s.done} / ${s.total}`:''}</p><p class="mut">可以先去做别的，关掉这个窗口也会在后台继续（不要关闭程序）。</p><p><button onclick="closeM()">放到后台</button></p>`;setTimeout(poll,1000)};poll()}
async function reviewOpen(){const r=await api('/api/review?project='+encodeURIComponent(P.id));
 modal(`<h2>拍摄复盘 · ${esc(P.name)}</h2>${r.sections.map(s=>`<p><b>${esc(s.title)}</b></p>${s.lines.map(l=>`<p class="mut" style="margin:.2em 0 .2em 1em">${esc(l)}</p>`).join('')}`).join('')}
 <p class="mut" style="margin-top:1em">只说事实，不评判照片好不好看。</p>`)}
let NJ=null;
async function nineOpen(){if(!window.STY)window.STY=await api('/api/styles');
 $('#mb').innerHTML=`<h2>九图 <span class="q" onclick="modal(HELP.nine)">?</span></h2>
 <p>从已选的照片里挑出 <select id="nN" style="border-radius:6px;padding:3px">${[9,6,4,3].map(n=>`<option>${n}</option>`).join('')}</select> 张：既多样，又像同一组。</p>
 <p><label><input type="checkbox" id="nU" checked> 统一色调（把亮度和冷暖往这一组的中间拉近一些）</label></p>
 <p>整组套用：<select id="nS" style="border-radius:6px;padding:3px">${STY.map(x=>`<option>${esc(x.name)}</option>`).join('')}</select>
  强度 <input type="range" id="nT" min="0" max="1.5" step="0.05" value="1" style="vertical-align:middle"></p>
 <p><button onclick="nineGo()">生成预览</button> <button onclick="closeM()">取消</button></p><div id="nOut"></div>`;$('#m').classList.add('on');firstTime('nine')}
async function nineGo(){const r=await api('/api/nine',{project:P.id,n:+$('#nN').value,unify:$('#nU').checked,style:$('#nS').value,strength:+$('#nT').value});
 const poll=async()=>{const s=await api('/api/import/status?job='+r.job);
  if(s.stage==='完成'){NJ=r.job;$('#nOut').innerHTML=`<p><img src="/nine/${r.job}" style="max-width:min(80vw,560px);max-height:60vh;border-radius:6px"></p>
   <p class="mut">配文建议（只用拍摄时间和整体色调，不读位置；点一下复制）：</p>${s.captions.map(c=>`<p><span class="tab" onclick="navigator.clipboard&&navigator.clipboard.writeText(this.textContent);this.classList.add('on')">${esc(c)}</span></p>`).join('')}
   <p>导出到：${inp('nF','新文件夹的完整路径')} <button onclick="nineExp()">导出这组（01–${String(s.ids.length).padStart(2,'0')}）</button></p><p id="nMsg" class="mut"></p>`;return}
  if(s.stage==='出错'){$('#nOut').innerHTML=`<p>${esc(s.error)}</p>`;return}
  $('#nOut').innerHTML=`<p class="mut">${esc(s.stage)}… ${s.done} / ${s.total}</p>`;setTimeout(poll,700)};poll()}
async function nineExp(){const r=await api('/api/export',{project:P.id,folder:$('#nF').value,xmp:false,nine:NJ});
 if(r.error){$('#nMsg').textContent=r.error;return}
 const poll=async()=>{const s=await api('/api/import/status?job='+r.job);
  if(s.stage==='完成'){$('#nMsg').textContent=`已导出 ${s.done} 张到 ${s.folder}`;return}
  if(s.stage==='出错'){$('#nMsg').textContent=s.error;return}
  $('#nMsg').textContent=`正在导出… ${s.done} / ${s.total}`;setTimeout(poll,800)};poll()}
const inp=(id,ph)=>`<input id="${id}" style="width:min(60vw,520px);padding:5px;border-radius:6px" placeholder="${ph}">`;
async function profOpen(msg){if(!window.STY)window.STY=await api('/api/styles');const d=await api('/api/profile');const s=d.settings;
 $('#mb').innerHTML=`<h2>档案 <span class="q" onclick="modal(HELP.profile)">?</span></h2>${msg?`<p style="color:var(--near)">${esc(msg)}</p>`:''}
 <p><b>使用者</b>：${d.profiles.map(n=>`<span class="tab ${n===d.current?'on':''}" onclick="profAct('switch',{name:${esc(JSON.stringify(n))}})">${esc(n)}</span>`).join(' ')}
  ${inp('pfN','新使用者的名字')} <button onclick="profAct('create',{name:$('#pfN').value})">新建</button></p>
 ${s.read_only?`<p class="mut">这是别人分享给你的参考档案：可以用它选片、调色，但不会学习，也不会改变你自己的档案。</p>`:''}
 <p><b>「本色」偏好档位</b>：${d.slots.map(n=>`<span class="tab ${n===d.active_slot?'on':''}" onclick="profAct('use_slot',{name:${esc(JSON.stringify(n))}})">${esc(n)}</span>`).join(' ')}
  ${s.read_only?'':`<button onclick="profAct('new_slot',{})">重新开始（旧档位保留）</button>`}</p>
 <p><label><input type="checkbox" ${s.learning?'checked':''} ${s.read_only?'disabled':''} onchange="profAct('learning',{on:this.checked})"> 自动学习我的选择</label>
  <span class="mut">关掉后不再记录任何操作，已学到的偏好保持不变。</span></p>
 <p><b>风格</b>（内置 6 个 + 你导入的 ${d.styles.length} 个）：${d.styles.map(x=>`<span class="tab" title="${esc(x.note)}">${esc(x.name)}</span>`).join(' ')||'<span class="mut">还没有</span>'}</p>
 <p>分享某个风格：<select id="pfS" style="border-radius:6px;padding:4px">${(window.STY||[]).concat([]).map(x=>x.name).filter(n=>n!=='本色').map(n=>`<option>${esc(n)}</option>`).join('')}</select>
  <button onclick="profCode()">生成分享码</button> <span id="pfC" class="mut"></span></p>
 <p>导入：${inp('pfI',s.read_only?'只读档案里只能导入别人的 .paprofile 档案文件':'粘贴分享码（PA1-…），或文件路径：.cube / .xmp 预设 / 参考照片 / .paprofile 档案')} <button onclick="profImport()">导入</button></p>
 <p><a href="/api/profile/export" download><button>导出整份档案（文件）</button></a> <span class="mut">包含学到的偏好和你的风格，不含任何照片和操作记录。</span></p>
 <p style="text-align:right"><button onclick="closeM();home()">完成</button></p>`;$('#m').classList.add('on')}
async function profAct(act,body){const r=await api('/api/profile/'+act,body);if(r.error)return profOpen(r.error);window.STY=null;profOpen()}
async function profCode(){if(!window.STY)window.STY=await api('/api/styles');const r=await api('/api/style/code',{name:$('#pfS').value});$('#pfC').textContent=r.code||r.error}
async function profImport(){const v=$('#pfI').value.trim();if(!v)return;
 const r=v.startsWith('PA1-')?await api('/api/style/import_code',{code:v}):await api('/api/style/import_file',{path:v});
 window.STY=null;if(r.error)return profOpen(r.error);
 profOpen(r.profile?`已导入参考档案「${r.name}」，在「使用者」里切换过去就能用。`:`已导入为新风格「${r.name}」。`)}
function askExp(){$('#mb').innerHTML=`<h2>你以前修过图吗？</h2><p class="mut">我们会按你的经验决定要不要主动弹出说明。随时可以在设置里改。</p>
 <p><button onclick="setExp('beginner')">完全新手</button> <button onclick="setExp('app')">用过手机修图 App</button> <button onclick="setExp('expert')">有经验（Lightroom 等）</button></p>`;$('#m').classList.add('on')}
async function setExp(v){await api('/api/settings',{experience:v});closeM()}
async function ren(id,old){const n=prompt('项目名称',old);if(n){await api('/api/rename',{id,name:n});home()}}
async function openP(id){P=await api('/api/project?id='+id);render();firstTime('status')}
function groups(){const g=new Map();for(const it of P.items){if(!g.has(it.group))g.set(it.group,[]);g.get(it.group).push(it)}return [...g.values()]}
function visible(it){return filter==='all'||it.status===filter||(filter==='sel'&&P.selected.includes(it.id))}
function render(){
 PAGE='cull';route('cull/'+P.id);
 const sel=new Set(P.selected),G=groups();
 const cnt=k=>P.items.filter(i=>i.status===k).length;
 let h=`<header><button onclick="home()">← 项目</button><h1>${esc(P.name)}</h1>${pagesNav('cull')}${themeBar()}<div class="hrow">
 <span class="tab ${filter==='all'?'on':''}" onclick="setF('all')">全部 ${P.items.length}</span>
 <span class="tab ${filter==='pick'?'on':''}" onclick="setF('pick')">推荐 ${cnt('pick')}</span>
 <span class="tab ${filter==='near'?'on':''}" onclick="setF('near')">差一点入选 ${cnt('near')}</span>
 <span class="tab ${filter==='reject'?'on':''}" onclick="setF('reject')">技术问题 ${cnt('reject')}</span>
 <span class="tab ${filter==='sel'?'on':''}" onclick="setF('sel')">已选 ${sel.size}</span>
 <span class="q" title="这些标签是什么意思？" onclick="modal(HELP.status)">?</span><span class="grow"></span>
 ${verTabs()}
 <button onclick="reviewOpen()" title="这次拍摄的客观小结，想看再点">拍摄复盘</button><button onclick="nineOpen()">九图</button><button onclick="quizStart()">构图小测</button><button onclick="learn()">用我的增删更新偏好</button><span class="q" onclick="modal(HELP.keys)">⌨</span></div></header>`;
 let k=0;
 for(const g of G){const vis=g.filter(visible); if(!vis.length)continue;
  h+=`<div class="group"><div class="ghead">第 ${g[0].group+1} 组 · ${g.length} 张 · ${g[0].time||''}
  ${g.length>1?`<button onclick="cmp(${g[0].group})">放大对比</button><span class="q" onclick="modal(HELP.compare)">?</span>`:''}</div><div class="row">`;
  for(const it of vis){const b={pick:'推荐',near:'差一点入选',reject:'技术问题'}[it.status];
   h+=`<div class="card ${sel.has(it.id)?'sel':''}" data-k="${k++}" data-id="${it.id}" onclick="tog(${it.id})" title="${it.name}">
   <img loading="lazy" src="/thumb/${it.id}?s=440">${b?`<span class="badge b-${it.status}">${b}</span>`:''}<span class="chk">${sel.has(it.id)?'✓':''}</span><span class="lk${P.edited.includes(it.id)?' on':''}" title="${P.edited.includes(it.id)?'这组调色里已调过':'打开「调整」'}（G）" onclick="event.stopPropagation();lookOpen(${it.id})">调整</span>
   <div class="info">${it.name} · ${it.exif}${it.raw?' · RAW':''}<div class="why">${(it.reasons||[]).join('；')}</div></div></div>`}
  h+='</div></div>'}
 $('#app').innerHTML=h; mark()}
function setF(f){filter=f;render()}
const verTabs=()=>`<span class="mut" title="同一个项目可以有好几组调色，互不覆盖">调色版本</span>${P.versions.map(v=>`<span class="tab ${v.id===P.active_version?'on':''}" onclick="verAct('switch',{id:'${v.id}'})" ondblclick="verRen('${v.id}',${esc(JSON.stringify(v.name))})">${esc(v.name)}</span>`).join('')}<span class="tab" title="新建一组调色（不会覆盖现在这组）" onclick="verNew()">＋</span><span class="q" onclick="modal(HELP.versions)">?</span>`;
async function verAct(act,body){if(PAGE==='edit')await edLeave();const r=await api('/api/version/'+act,Object.assign({project:P.id},body));if(r.error)return modal(`<p>${esc(r.error)}</p>`);
 P=await api('/api/project?id='+P.id);if(PAGE==='edit'&&E)lookOpen(E.id,true);else render()}
function verNew(){modal(`<h2>新建调色版本</h2><p class="mut">在同一组照片上再调一套颜色，例如一套「本色」、一套「电影感」。现在这组不会被覆盖，导出时可以选导出哪一组。</p>
 <p>名字 ${inp('vN','例如 电影感')}</p><p><label><input type="checkbox" id="vC"> 在现在这组的基础上改（复制每张已做的调整）</label></p>
 <p><button onclick="verAct('create',{name:$('#vN').value,copy_from:$('#vC').checked?P.active_version:null});closeM()">新建</button> <button onclick="closeM()">取消</button></p>`)}
function verRen(id,old){const n=prompt('调色版本名称（留空 = 删除这一组）',old);if(n===null)return;
 if(n.trim())verAct('rename',{id,name:n});else if(confirm('删除这组调色？照片本身不受影响。'))verAct('delete',{id})}
async function tog(id){const on=!P.selected.includes(id);const r=await api('/api/toggle',{project:P.id,id,on});P.selected=r.selected;render()}
function cmp(g){const its=P.items.filter(i=>i.group===g);const s=P.settings||{};
 const ref=(its.find(i=>i.status==='pick')||its[0]).id;
 const tip=(s.experience!=='expert'&&!localStorage.getItem('seen_compare'))?'<p class="mut">把每张照片里最清晰的区域裁出来并排放大，一眼看出哪张对焦最准。点一张可以选中或取消。</p>':'';
 localStorage.setItem('seen_compare',1);
 modal(`<h2>主体放大对比</h2>${tip}<div class="cmp">`+its.map(i=>`<div onclick="tog(${i.id}).then(()=>cmp(${g}))" style="cursor:pointer;outline:${P.selected.includes(i.id)?'2px solid var(--sel)':'none'}"><img src="/crop/${i.id}?ref=${ref}"><span>${i.name} ${{pick:'· 推荐',near:'· 差一点',reject:'· 技术问题'}[i.status]||''} ${P.selected.includes(i.id)?'✓':''}</span></div>`).join('')+'</div>')}
async function learn(){const r=await api('/api/learn',{project:P.id});modal(`<h2>${r.message&&r.message.startsWith('已用')?'偏好已更新':'这次没有更新'}</h2><p>${r.message||r.error}</p>`)}
// ================= 第 2 步「调整」：左边照片（可缩放拖动），右边一竖栏功能 =================
let PAGE='home',E=null;const Z={s:1,x:0,y:0,W:0,H:0,nat:0,hi:false,fit:true};
const enc=encodeURIComponent;
Object.assign(HELP,{
 crop:`<h2>裁剪与拉直</h2><p>拖动框的边和角调整裁剪；选一个比例后框会锁定比例。角度滑块用来拉直，转动后框会自动缩小，保证四角没有空白。</p><p>原图不会被改动：裁剪只在预览和导出时生效，随时可以回来改。Enter 完成，Esc 取消。</p>`,
 aicrop:`<h2>按你的习惯裁剪</h2><p>先试着自动拉直（找楼边、柱子这类竖直线共同的「消失点」，仰拍造成的梯形不会被当成歪；把握不够就不转，交给你手动拉），再按<b>你自己</b>的构图习惯给出几种裁法：比如你喜欢主体更紧、放在三分线、地平线偏低……</p><p>这些习惯来自你的构图小测，不是别人的审美。还没学到的时候，它只帮你拉直，不替你决定怎么裁。全部在你的电脑上计算。</p>`,
 editkeys:`<h2>调整页快捷键</h2><p>← → 上一张 / 下一张 · 空格 选中 / 取消 · 按住 \\ 看原片 · Y 左右对比 · R 裁剪 · Z 适应 / 100% · Ctrl+Z 撤销 · Ctrl+Shift+Z 重做 · Esc 回到选片</p><p>滚轮缩放，按住拖动照片；双击滑块的名字复位。</p>`,
 outsharp:`<h2>输出锐化</h2><p>照片缩小以后会显得有点软，导出时补一点锐化可以抵消。</p><p><b>屏幕</b>：发网上、在手机电脑上看。<b>打印</b>：纸张会吃掉细节，所以锐化更多一些，屏幕上看会稍微偏硬，这是正常的。</p><p>调整页里的「锐化」是修图本身的一部分，这里的是针对输出用途额外加的，两者可以同时用。</p>`,
 origcopy:`<h2>复制原片</h2><p>把这些照片的原始文件（RAW，或相机直出的 JPG）复制一份到导出文件夹，方便之后用 Lightroom、Capture One、Photoshop 等软件重新修。</p><p>原片旁边如果已经有 .xmp（别的软件的修图记录），会一起复制。复制完会核对文件大小；原来的文件不会被移动或修改。</p><p>同时导出成片和原片时，会分成「成片」「原片」两个文件夹。</p>`,
 wb:`<h2>白平衡吸管</h2><p>点「白平衡吸管」，再点照片里<b>本来应该是白色或灰色</b>的地方（白墙、灰色路面、云），色温和色调会自动调到让那里变成中性。</p><p>点到有颜色的东西上会整张偏色；不满意可以撤销（Ctrl+Z）或者再点一处。</p>`,
 curve:`<h2>曲线</h2><p>横轴是原来的亮度（左暗右亮），纵轴是调整后的亮度。曲线往上拱，那一段变亮；往下压，变暗。</p><p>常用：轻微的 S 形（暗部往下、亮部往上）加对比；把左下角的点往上提，暗部发灰、有胶片感。</p><p>红 / 绿 / 蓝 曲线分别调一个颜色通道，可以用来做偏色效果。背景是当前照片的直方图。</p>`,
 hsl:`<h2>分色调整（HSL）</h2><p>单独调某一种颜色：比如只让天空的蓝更深、只让树叶的绿更柔和，其他颜色不动。</p><p>先在上面选「色相 / 饱和度 / 明度」，再拖对应颜色的滑块。色相是把这种颜色往相邻颜色推（比如绿往黄推）。</p>`,
 grade:`<h2>三区着色</h2><p>给阴影、中间调、高光分别加一点颜色。常见的用法：阴影偏青蓝、高光偏橙，就是电影里常见的冷暖对比。</p><p>色相选颜色，浓度决定加多少；「平衡」决定阴影和高光的分界偏向哪边。</p>`});
function pagesNav(cur){return segS('pnav',[['cull','选片'],['edit','调整'],['export','导出']],cur,'步骤','goPage')}
async function goPage(k){if(PAGE==='edit')await edLeave();
 if(k==='cull'){render();return}
 if(k==='export'){expPage();return}
 const its=lookList();const id=(E&&P.items.some(i=>i.id===E.id))?E.id:(P.selected[0]||(its[0]&&its[0].id));
 if(id)lookOpen(id);else modal('<p>这个项目里还没有照片。</p>')}
async function goHome(){if(PAGE==='edit')await edLeave();home()}
const ICON={
 tone:'<svg viewBox="0 0 24 24"><path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/></svg>',
 crop:'<svg viewBox="0 0 24 24"><path d="M6 2v16h16M2 6h16v16"/></svg>',
 hold:'<svg viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="14" rx="1"/><rect x="3" y="5" width="9" height="14" fill="currentColor" opacity=".45" stroke="none"/><path d="M12 5v14"/></svg>',
 cmp:'<svg viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="14" rx="1"/><rect x="7.5" y="9" width="9" height="6"/></svg>',
 ai:'<svg viewBox="0 0 24 24"><path d="M6 2v16h16M2 6h16v16"/><path d="M15 1.5l1.1 2.4 2.4 1.1-2.4 1.1L15 8.5l-1.1-2.4L11.5 5l2.4-1.1z" fill="currentColor" stroke="none"/></svg>',
 undo:'<svg viewBox="0 0 24 24"><path d="M9 14L4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 0 12h-3"/></svg>'};
function lookList(){return P.items.filter(i=>visible(i)||(E&&i.id===E.id))}
async function lookOpen(id,rebuild){
 if(PAGE==='edit'&&E&&E.id!==id)await edLeave();
 if(!window.STY)window.STY=await api('/api/styles');
 const e=(P.edits||{})[id]||P.version_default||{};const was=(PAGE==='edit'&&E)?E:null;
 E={id,style:e.style||'本色',s:e.strength??1,t:JSON.parse(JSON.stringify(e.tweak||{})),crop:e.crop?Object.assign({},e.crop):null,
  said:[],unk:[],hist:[],redo:[],dirty:false,tool:'tone',cmp:was?was.cmp:'single',sx:was?was.sx:.5,ratio:'orig',hint:[]};
 E.hist=[snap()];
 if(PAGE!=='edit'||rebuild){PAGE='edit';edFrame()}route('edit/'+P.id+'/'+id);
 edPanel();edStrip();Z.W=0;edLoad(true);firstTime('look');
 api('/api/style_hint?id='+id).then(h=>{if(E&&E.id===id&&Array.isArray(h)){E.hint=h;if(E.tool==='tone')edPanel()}})}
function edFrame(){
 $('#app').innerHTML=`<div class="ed"><header><button onclick="goHome()">← 项目</button><h1>${esc(P.name)}</h1>${pagesNav('edit')}${verTabs()}<span class="q" title="快捷键" onclick="modal(HELP.editkeys)">⌨</span>${themeBar()}</header>
 <div class="edmain"><div class="left">
  <div class="stage" id="stage"><div class="view" id="view"><img id="eimg" alt="调整后的照片" draggable="false"><img id="oimg" alt="原片" draggable="false"><div id="cbox" class="cbox" style="display:none">${['nw','n','ne','e','se','s','sw','w'].map(h=>`<b data-h="${h}"></b>`).join('')}</div></div>
   <div class="split" id="split"><span>原片</span><span>调整后</span></div><div class="olabel">原片（相机直出）</div><div class="busy" id="busy"></div></div>
  <div class="sbar"><button onclick="zoomFit()" title="整张放进窗口（Z 键切换）">适应</button><button onclick="zoom100()" title="按实际像素看细节（Z 键切换）">100%</button><span class="zp" id="zp"></span>
   <span class="grow"></span><span id="ename" class="mut"></span><button id="esel" onclick="edSel()" title="选中 / 取消（空格）"></button><span class="grow"></span>
   <button class="ico" title="撤销（Ctrl+Z）" aria-label="撤销" onclick="undo()">${ICON.undo}</button>
   <button class="ico" id="bcmp" title="对比视图：左边原片、右边调整后，拖中间的线（Y）" aria-label="左右对比" onclick="cmpToggle()">${ICON.cmp}</button>
   <button class="ico" id="bhold" title="按住看原片（相机直出），松开回到调整后；也可以按住 \\ 键" aria-label="按住看原片" onpointerdown="hold(true)" onpointerup="hold(false)" onpointerleave="hold(false)">${ICON.hold}</button></div>
  <div class="fs" id="fs" aria-label="胶片条：点一张换过去，也可以按 ← →"></div></div>
  <aside class="side"><div class="histo"><canvas id="hist" width="300" height="84" aria-label="直方图"></canvas><div class="ex" id="hex"></div></div><div id="panel"></div></aside>
  <nav class="rail" aria-label="工具"><button id="r_tone" title="调色" aria-label="调色" onclick="setTool('tone')">${ICON.tone}</button><button id="r_crop" title="裁剪与拉直（R）" aria-label="裁剪与拉直" onclick="setTool('crop')">${ICON.crop}</button></nav></div></div>`;
 const st=$('#stage');
 st.addEventListener('wheel',e=>{e.preventDefault();const r=st.getBoundingClientRect();zoomAt(Math.exp(-e.deltaY*.0015),e.clientX-r.left,e.clientY-r.top)},{passive:false});
 st.addEventListener('pointerdown',panStart);
 st.addEventListener('dblclick',e=>{if(E.tool==='crop')return;const r=st.getBoundingClientRect();Z.fit?zoom100(e.clientX-r.left,e.clientY-r.top):zoomFit()});
 $('#split').addEventListener('pointerdown',splitDrag);
 $('#cbox').addEventListener('pointerdown',e=>cropDrag(e,e.target.dataset.h||'move'))}
// ---- 缩放、拖动 ----
function applyZ(){const v=$('#view');if(!v)return;v.style.width=Z.W+'px';v.style.height=Z.H+'px';
 v.style.transform=`translate(${Z.x}px,${Z.y}px) scale(${Z.s})`;v.style.setProperty('--inv',1/Z.s);
 const zp=$('#zp');if(zp)zp.textContent=Z.W&&Z.nat?Math.round(Z.s*Z.W/Z.nat*100)+'%':'';splitPos()}
function fitS(){const r=$('#stage').getBoundingClientRect();return Math.max(.01,Math.min((r.width-32)/Z.W,(r.height-32)/Z.H))}
function zoomFit(){if(!Z.W)return;const r=$('#stage').getBoundingClientRect();Z.s=fitS();Z.x=(r.width-Z.W*Z.s)/2;Z.y=(r.height-Z.H*Z.s)/2;Z.fit=true;applyZ()}
function zoomAt(f,mx,my){if(!Z.W)return;const lo=fitS()*.5,hi=Math.max(fitS()*1.5,4*3200/Math.max(Z.W,Z.H));
 const s=Math.max(lo,Math.min(hi,Z.s*f));Z.x=mx-(mx-Z.x)*s/Z.s;Z.y=my-(my-Z.y)*s/Z.s;Z.s=s;Z.fit=false;applyZ();clearTimeout(Z.t);Z.t=setTimeout(maybeHi,250)}
function zoom100(mx,my){if(!Z.W)return;const r=$('#stage').getBoundingClientRect();if(mx===undefined){mx=r.width/2;my=r.height/2}
 const go=()=>zoomAt((Z.nat/Z.W)/Z.s,mx,my);if(Z.hi)go();else{go();loadHi(go)}}
function maybeHi(){if(E&&Z.W&&!Z.hi&&Z.s*Z.W>Z.nat*1.1)loadHi()}
function loadHi(cb){if(Z.hi||Z.hiBusy||!E)return;Z.hiBusy=true;const id=E.id,key=snap()+E.tool,u=edURL(true),im=new Image();$('#busy').classList.add('on');
 im.onload=()=>{Z.hiBusy=false;$('#busy').classList.remove('on');if(!E||E.id!==id||snap()+E.tool!==key||!$('#eimg'))return;
  Z.hi=true;Z.nat=im.naturalWidth;$('#eimg').src=u;$('#oimg').src=origURL(true);applyZ();cb&&cb()};
 im.onerror=()=>{Z.hiBusy=false;$('#busy').classList.remove('on')};im.src=u}
function panStart(e){if(e.button!==0||e.target.closest('#cbox')||e.target.closest('#split'))return;
 if(E.pick&&E.tool!=='crop'){e.preventDefault();return wbAt(e)}
 const st=$('#stage');st.classList.add('drag');const x0=e.clientX-Z.x,y0=e.clientY-Z.y;
 const mv=ev=>{Z.x=ev.clientX-x0;Z.y=ev.clientY-y0;Z.fit=false;applyZ()};
 const up=()=>{st.classList.remove('drag');removeEventListener('pointermove',mv);removeEventListener('pointerup',up);maybeHi()};
 addEventListener('pointermove',mv);addEventListener('pointerup',up)}
addEventListener('resize',()=>{if(PAGE==='edit'&&Z.fit)zoomFit();else if(PAGE==='edit')applyZ()});
// ---- 出图 ----
function geoQ(){return E.tool!=='crop'&&E.crop?'&c='+enc(JSON.stringify(E.crop)):''}
function edURL(hi){return `/look/${E.id}?style=${enc(E.style)}&s=${E.s}`+(Object.keys(E.t).length?'&t='+enc(JSON.stringify(E.t)):'')+geoQ()+`&w=${hi?3200:1400}`}
function origURL(hi){return `/orig/${E.id}?w=${hi?3200:1400}`+geoQ()}
const LD={busy:0,pend:0};
function edLoad(refit){if(!E)return;if(LD.busy){LD.pend=Math.max(LD.pend,refit?2:1);return}
 LD.busy=1;const id=E.id,u=edURL(false),im=new Image();$('#busy')&&$('#busy').classList.add('on');
 const next=()=>{LD.busy=0;$('#busy')&&$('#busy').classList.remove('on');if(LD.pend){const r=LD.pend===2;LD.pend=0;edLoad(r)}};
 im.onload=()=>{const ei=$('#eimg');
  if(E&&E.id===id&&ei){
   if(refit||!Z.W||Math.abs(im.naturalWidth/im.naturalHeight-Z.W/Z.H)>.01){Z.W=im.naturalWidth;Z.H=im.naturalHeight;
    for(const x of [ei,$('#oimg')]){x.style.width=Z.W+'px';x.style.height=Z.H+'px'}$('#oimg').src=origURL(false);zoomFit()}
   ei.src=u;Z.nat=im.naturalWidth;Z.hi=false;hist(im);cropDraw();applyZ();clearTimeout(Z.t);Z.t=setTimeout(maybeHi,600)}
  next()};
 im.onerror=next;im.src=u}
function hist(im){const c=$('#hist');if(!c)return;const w=160,h=Math.max(1,Math.round(160*im.naturalHeight/im.naturalWidth));
 const o=document.createElement('canvas');o.width=w;o.height=h;const g=o.getContext('2d');g.drawImage(im,0,0,w,h);
 const d=g.getImageData(0,0,w,h).data,B=[0,1,2,3].map(()=>new Array(64).fill(0));
 for(let i=0;i<d.length;i+=4){B[0][d[i]>>2]++;B[1][d[i+1]>>2]++;B[2][d[i+2]>>2]++;B[3][(d[i]*.2126+d[i+1]*.7152+d[i+2]*.0722)>>2]++}
 window.HB=B;curveDraw();
 const mx=Math.max(1,...B.slice(0,3).flatMap(b=>b.slice(1,63)))*1.1,x=c.getContext('2d'),W=c.width,H=c.height;
 x.globalCompositeOperation='source-over';x.fillStyle='#111';x.fillRect(0,0,W,H);x.globalCompositeOperation='lighter';
 ['rgba(235,70,70,.8)','rgba(70,200,90,.8)','rgba(80,130,240,.8)'].forEach((col,k)=>{x.fillStyle=col;x.beginPath();x.moveTo(0,H);
  B[k].forEach((v,i)=>x.lineTo(i*W/63,H-Math.min(1,v/mx)*(H-4)));x.lineTo(W,H);x.closePath();x.fill()});
 x.globalCompositeOperation='source-over'}
// ---- 面板 ----
function edBar(){const it=P.items.find(i=>i.id===E.id),its=lookList(),k=its.findIndex(i=>i.id===E.id);
 $('#ename').textContent=`${it.name} · ${k+1} / ${its.length}`;const on=P.selected.includes(E.id);
 const b=$('#esel');b.textContent=on?'✓ 已选':'选中';b.classList.toggle('primary',on);
 $('#hex').innerHTML=esc(it.exif).split(' ').map(s=>`<span>${s}</span>`).join('');
 $('#bcmp').classList.toggle('on',E.cmp==='split');['tone','crop'].forEach(t=>$('#r_'+t).classList.toggle('on',E.tool===t));
 const st=$('#stage');st.classList.toggle('cmp',E.cmp==='split'&&E.tool!=='crop');st.classList.toggle('cropping',E.tool==='crop')}
async function edSel(){const on=!P.selected.includes(E.id);const r=await api('/api/toggle',{project:P.id,id:E.id,on});P.selected=r.selected;edBar();edStrip();if(E.tool==='tone')edPanel()}
function edStrip(){const its=lookList();$('#fs').innerHTML=its.map(i=>`<img loading="lazy" src="/thumb/${i.id}?s=200" title="${esc(i.name)}" alt="" class="${i.id===E.id?'cur':''} ${P.selected.includes(i.id)?'sel':''}" onclick="lookOpen(${i.id})">`).join('');
 const c=$('#fs .cur');c&&c.scrollIntoView({block:'nearest',inline:'center'})}
function lookStep(d){const its=lookList();const k=its.findIndex(i=>i.id===E.id);const n=its[k+d];if(n)lookOpen(n.id)}
const SATG='linear-gradient(90deg,#888,#e84c4c,#e8c23a,#4cc96b,#4c8de8)';
const HUEG='linear-gradient(90deg,#e84c4c,#e8c23a,#4cc96b,#4cc9c9,#4c6de8,#b04ce8,#e84c4c)';
// [路径, 名字, 最小, 最大, 步长, 显示值 × sc = 存的值, 轨道颜色]
const SL=[['明暗',[['exposure','曝光',-2,2,.05,1],['contrast','对比度',-100,100,1,.01],['highlights','高光',-100,100,1,.01],['shadows','阴影',-100,100,1,.01],['whites','白色',-100,100,1,.02],['blacks','黑色',-100,100,1,.02]]],
 ['白平衡与色彩',[['temp','色温',-100,100,1,.02,'linear-gradient(90deg,#3d6bd8,#bbb,#e8c23a)'],['tint','色调',-100,100,1,.02,'linear-gradient(90deg,#3cae4a,#bbb,#c94fc9)'],['vibrance','自然饱和度',-100,100,1,.01,SATG],['saturation','饱和度',-100,100,1,.01,SATG]]],
 ['质感',[['texture','纹理',-100,100,1,.01],['clarity','清晰度',-100,100,1,.01],['dehaze','去除薄雾',-100,100,1,.01]]],
 ['锐化与降噪',[['sharpen','锐化',0,100,1,.01],['denoise','降噪（明亮度）',0,100,1,.01],['denoise_color','降噪（颜色）',0,100,1,.01]]],
 ['效果',[['vignette','暗角',-100,100,1,.01],['grain','颗粒',0,100,1,.01],['fade','褪色',0,100,1,.002]]]];
const BANDS=[['Red','红','#e84c4c'],['Orange','橙','#e8913a'],['Yellow','黄','#e8d23a'],['Green','绿','#4cc96b'],['Aqua','青','#4cc9c9'],['Blue','蓝','#4c6de8'],['Purple','紫','#9a4ce8'],['Magenta','品红','#e84cc0']];
const HSLM=[['色相',0,.3],['饱和度',1,.01],['明度',2,.01]];
const ZONES=[['shadow','阴影',210],['mid','中间调',35],['high','高光',45]];
const SHUT=JSON.parse(localStorage.getItem('shut')||'{"曲线":1,"分色":1,"三区着色":1,"锐化与降噪":1}');
// ---- 通用：按路径读写调整值（hsl.Red.1、grade.shadow.0 这样的路径） ----
function getP(p){const k=p.split('.');let o=E.t;for(const x of k){if(o==null)return undefined;o=o[x]}return o}
function setPv(p,v){const k=p.split('.');
 if(k.length===1){if(Math.abs(v)<1e-6)delete E.t[k[0]];else E.t[k[0]]=+(+v).toFixed(4);return}
 if(k[0]==='hsl'){const h=E.t.hsl=E.t.hsl||{},b=h[k[1]]=h[k[1]]||[0,0,0];b[+k[2]]=+(+v).toFixed(4);if(b.every(x=>!x))delete h[k[1]];if(!Object.keys(h).length)delete E.t.hsl;return}
 if(k[0]==='grade'){const g=E.t.grade=E.t.grade||{};
  if(k[1]==='balance'){if(Math.abs(v)<1e-6)delete g.balance;else g.balance=+(+v).toFixed(3)}
  else{const z=g[k[1]]=g[k[1]]||[ZONES.find(t=>t[0]===k[1])[2],0];z[+k[2]]=+(+v).toFixed(3);if(!z[1])delete g[k[1]]}
  if(!['shadow','mid','high'].some(z=>g[z]))delete E.t.grade}}
const fmt=(v,st)=>st<1?(v>0?'+':'')+(+v).toFixed(2):(v>0?'+':'')+Math.round(v);
const pid=p=>p.replace(/\./g,'_');
function slRow([p,label,mn,mx,st,sc,tr],def){const raw=getP(p),v=(raw??def??0)/sc,on=raw!=null&&raw!==(def??0)&&raw!==0;
 return `<div class="sl ${on?'changed':''}" id="sl_${pid(p)}"><label title="双击复位" ondblclick="setT('${p}',${def??0})">${label}</label><output id="o_${pid(p)}">${fmt(v,st)}</output>
 <input type="range" min="${mn}" max="${mx}" step="${st}" value="${v}" aria-label="${label}" ${tr?`style="--track:${tr}"`:''} oninput="setT('${p}',this.value*${sc},1,${st},${sc})" onchange="commit()" ondblclick="setT('${p}',${def??0})"></div>`}
function setT(p,v,live,st,sc){setPv(p,+v);
 if(st!==undefined){const o=$('#o_'+pid(p));if(o)o.textContent=fmt(+v/sc,st);const el=$('#sl_'+pid(p));if(el)el.classList.toggle('changed',!!+v)}
 if(!live){commit();edPanel()}changed()}
function sec(key,title,body,extra=''){return `<section class="${SHUT[key]?'shut':''}"><h3 onclick="SHUT['${key}']=!SHUT['${key}'];localStorage.setItem('shut',JSON.stringify(SHUT));this.parentNode.classList.toggle('shut');if(!SHUT['${key}']&&'${key}'==='曲线')curveDraw()"><span class="car">▼</span>${title}${extra}</h3><div class="body">${body}</div></section>`}
function edPanel(){const p=$('#panel');if(!p)return;edBar();p.innerHTML=E.tool==='crop'?cropPanel():tonePanel();cropDraw();if(E.tool!=='crop')curveDraw()}
const rows=t=>SL.find(s=>s[0]===t)[1].map(r=>slRow(r)).join('');
const QH=h=>` <span class="q" onclick="event.stopPropagation();modal(HELP.${h})">?</span>`;
let HSLMODE=0,CCH='curve';
function tonePanel(){const note=(STY.find(s=>s.name===E.style)||{}).note||'';const others=P.selected.filter(i=>i!==E.id).length;
 return sec('风格','风格',`<div class="styles">${STY.map(s=>`<button class="sty ${s.name===E.style?'on':''}" title="${esc(s.note)}" onclick="setStyle(${esc(JSON.stringify(s.name))})">${esc(s.name)}</button>`).join('')}</div>
  ${E.style!=='本色'?`<div class="sl" style="margin-top:8px"><label>强度</label><output id="o_str">${Math.round(E.s*100)}%</output><input type="range" min="0" max="150" value="${Math.round(E.s*100)}" aria-label="风格强度" oninput="E.s=this.value/100;$('#o_str').textContent=this.value+'%';changed()" onchange="commit()"></div>`:''}
  <p class="mut small">${esc(note)}</p>
  ${E.hint&&E.hint.length?`<p class="mut small">类似的画面你常用：${E.hint.slice(0,2).map(h=>`<a href="#" onclick="E.style=${esc(JSON.stringify(h.style))};E.s=${h.strength.toFixed(2)};commit();edPanel();changed();return false">${esc(h.style)}（${Math.round(h.share*100)}%）</a>`).join('、')}</p>`:''}`,QH('look'))
 +sec('一句话','一句话微调',`<input id="ltw" placeholder="例如：再暖一点、天空更蓝、别那么灰" onkeydown="if(event.key==='Enter')lookTweak()"><p><button onclick="lookTweak()">试试</button></p>
  ${E.said.length||E.unk.length?`<p class="mut small">${E.said.length?'已调整：'+esc(E.said.join('、')):''}${E.unk.length?`　没听懂：${esc(E.unk.join('、'))}（可以换个说法，比如「更亮」「更冷」）`:''}</p>`:''}<p class="mut small">听懂的话会直接改下面的滑块。</p>`)
 +sec('明暗','明暗',rows('明暗'))
 +sec('白平衡与色彩','白平衡与色彩',`<p><button id="wbp" class="${E.pick?'primary':''}" onclick="wbPick()" title="点一下这个按钮，再点照片里本该是白色或灰色的地方">${E.pick?'在照片上点一处白色或灰色…':'白平衡吸管'}</button></p>`+rows('白平衡与色彩'),QH('wb'))
 +sec('曲线','曲线',`<div class="seg" style="margin-bottom:6px">${[['curve','亮度'],['curve_r','红'],['curve_g','绿'],['curve_b','蓝']].map(([k,t])=>`<button class="${CCH===k?'on':''}" onclick="CCH='${k}';edPanel()">${t}${E.t[k]?' ·':''}</button>`).join('')}</div>
  <canvas id="crv" width="300" height="300" style="width:100%;aspect-ratio:1;background:#111;border-radius:4px;touch-action:none;cursor:crosshair" aria-label="曲线：点一下加点，拖动调整，双击删点"></canvas>
  <p class="small mut" style="display:flex;justify-content:space-between"><span>点一下加点，拖动调整，双击删点</span><a href="#" onclick="delete E.t[CCH];commit();edPanel();changed();return false">复位</a></p>`,QH('curve'))
 +sec('分色','分色调整（HSL）',`<div class="seg" style="margin-bottom:6px">${HSLM.map(([t],i)=>`<button class="${HSLMODE===i?'on':''}" onclick="HSLMODE=${i};edPanel()">${t}</button>`).join('')}</div>
  ${BANDS.map(([b,n,c])=>slRow([`hsl.${b}.${HSLMODE}`,n,-100,100,1,HSLM[HSLMODE][2],HSLMODE===0?`linear-gradient(90deg,${c}88,${c},${c}88)`:HSLMODE===1?`linear-gradient(90deg,#888,${c})`:`linear-gradient(90deg,#222,${c},#eee)`])).join('')}`,QH('hsl'))
 +sec('三区着色','三区着色',ZONES.map(([z,n,h])=>`<p class="small" style="margin:6px 0 0"><b>${n}</b></p>`+slRow([`grade.${z}.0`,'色相',0,360,1,1,HUEG],h)+slRow([`grade.${z}.1`,'浓度',0,100,1,.01])).join('')
  +slRow(['grade.balance','平衡（偏阴影 ↔ 偏高光）',-100,100,1,.01]),QH('grade'))
 +sec('质感','质感',rows('质感'))
 +sec('锐化与降噪','锐化与降噪',rows('锐化与降噪')+'<p class="mut small">放大到 100% 看效果更准。</p>')
 +sec('效果','效果',rows('效果'))
 +sec('同步','同步',`<p><button class="full" onclick="lookSync()" ${others?'':'disabled'} title="把这张的风格、强度和所有滑块同步到其他已选照片（裁剪不同步）">同步到已选的 ${others} 张</button></p>
  <p><label class="mut small" title="实验功能：按每张照片自己的亮度和颜色重新计算调整量"><input type="checkbox" id="lad"> 按每张适配（实验）</label></p>`,QH('sync'))
 +`<section><button class="full" onclick="edReset()">复位这张（回到这组的默认）</button></section>`}
// ---- 白平衡吸管 ----
function wbPick(){E.pick=!E.pick;$('#stage').style.cursor=E.pick?'crosshair':'';edPanel()}
async function wbAt(e){const p=npt(e);E.pick=false;$('#stage').style.cursor='';if(p.x<0||p.y<0||p.x>1||p.y>1){edPanel();return}
 const r=await api(`/api/wb?id=${E.id}&style=${enc(E.style)}&s=${E.s}`+geoQ()+`&x=${p.x}&y=${p.y}`);
 if(r.error){edPanel();return modal(`<p>${esc(r.error)}</p>`)}
 setPv('temp',r.temp);setPv('tint',r.tint);commit();edPanel();changed()}
// ---- 曲线 ----
function curvePts(){return (E.t[CCH]||[[0,0],[1,1]]).map(p=>p.slice())}
function curveFn(pts){const P2=pts.slice().sort((a,b)=>a[0]-b[0]),xs=P2.map(p=>p[0]),ys=P2.map(p=>p[1]),n=xs.length;
 const h=[],d=[];for(let i=0;i<n-1;i++){h.push(xs[i+1]-xs[i]||1e-6);d.push((ys[i+1]-ys[i])/(h[i]))}
 const m=new Array(n);m[0]=d[0];m[n-1]=d[n-2];for(let i=1;i<n-1;i++)m[i]=d[i-1]*d[i]<=0?0:3*(h[i-1]+h[i])/((2*h[i]+h[i-1])/d[i-1]+(h[i]+2*h[i-1])/d[i]);
 return t=>{if(t<=xs[0])return ys[0];if(t>=xs[n-1])return ys[n-1];let k=0;while(k<n-2&&t>xs[k+1])k++;const s=(t-xs[k])/h[k];
  return Math.min(1,Math.max(0,(2*s**3-3*s**2+1)*ys[k]+(s**3-2*s**2+s)*h[k]*m[k]+(-2*s**3+3*s**2)*ys[k+1]+(s**3-s**2)*h[k]*m[k+1]))}}
function curveDraw(){const c=$('#crv');if(!c||!c.offsetWidth)return;const x=c.getContext('2d'),W=c.width,H=c.height,pts=curvePts(),f=curveFn(pts);
 x.clearRect(0,0,W,H);x.fillStyle='#111';x.fillRect(0,0,W,H);
 if(window.HB){const B=HB[{curve:3,curve_r:0,curve_g:1,curve_b:2}[CCH]],mx=Math.max(1,...B.slice(1,63))*1.1;x.fillStyle='#ffffff22';x.beginPath();x.moveTo(0,H);B.forEach((v,i)=>x.lineTo(i*W/63,H-Math.min(1,v/mx)*H));x.lineTo(W,H);x.fill()}
 x.strokeStyle='#ffffff22';x.lineWidth=1;for(let i=1;i<4;i++){x.beginPath();x.moveTo(i*W/4,0);x.lineTo(i*W/4,H);x.moveTo(0,i*H/4);x.lineTo(W,i*H/4);x.stroke()}
 x.beginPath();x.moveTo(0,H);x.lineTo(W,0);x.stroke();
 x.strokeStyle={curve:'#eee',curve_r:'#f06060',curve_g:'#60d080',curve_b:'#6090f0'}[CCH];x.lineWidth=2;x.beginPath();
 for(let i=0;i<=W;i+=2){const y=f(i/W);i?x.lineTo(i,H-y*H):x.moveTo(i,H-y*H)}x.stroke();
 x.fillStyle='#fff';for(const [a,b] of pts){x.beginPath();x.arc(a*W,H-b*H,5,0,7);x.fill()}
 if(!c.dataset.on){c.dataset.on=1;c.addEventListener('pointerdown',curveDown);c.addEventListener('dblclick',curveDbl)}}
function cxy(e){const r=$('#crv').getBoundingClientRect();return [Math.min(1,Math.max(0,(e.clientX-r.left)/r.width)),Math.min(1,Math.max(0,1-(e.clientY-r.top)/r.height))]}
function curveSet(pts){const id=pts.every(([a,b])=>Math.abs(a-b)<1e-3);if(id)delete E.t[CCH];else E.t[CCH]=pts.map(([a,b])=>[+a.toFixed(4),+b.toFixed(4)]);curveDraw();changed()}
function curveDown(e){e.preventDefault();const [px,py]=cxy(e);let pts=curvePts().sort((a,b)=>a[0]-b[0]);
 let k=pts.findIndex(([a,b])=>Math.hypot(a-px,b-py)<.04);
 if(k<0){if(pts.length>=12)return;const f=curveFn(pts);pts.push([px,f(px)]);pts.sort((a,b)=>a[0]-b[0]);k=pts.findIndex(p=>p[0]===px)}
 const mv=ev=>{const [x2,y2]=cxy(ev);const lo=k>0?pts[k-1][0]+.01:0,hi=k<pts.length-1?pts[k+1][0]-.01:1;
  pts[k]=[k===0?0:k===pts.length-1?1:Math.min(hi,Math.max(lo,x2)),y2];curveSet(pts)};
 const up=()=>{removeEventListener('pointermove',mv);removeEventListener('pointerup',up);commit();edPanel()};
 addEventListener('pointermove',mv);addEventListener('pointerup',up);curveSet(pts)}
function curveDbl(e){const [px,py]=cxy(e);const pts=curvePts().sort((a,b)=>a[0]-b[0]);const k=pts.findIndex(([a,b])=>Math.hypot(a-px,b-py)<.05);
 if(k>0&&k<pts.length-1){pts.splice(k,1);curveSet(pts);commit();edPanel()}}
function setStyle(n){E.style=n;if(n!=='本色'&&!E.s)E.s=1;commit();edPanel();changed()}
// ---- 撤销、保存 ----
const snap=()=>JSON.stringify({style:E.style,s:E.s,t:E.t,crop:E.crop});
function changed(){E.dirty=true;clearTimeout(E.rt);E.rt=setTimeout(()=>edLoad(false),90);saveSoon()}
function commit(){const s=snap();if(E.hist[E.hist.length-1]!==s){E.hist.push(s);if(E.hist.length>80)E.hist.shift();E.redo=[]}}
function restore(s){const o=JSON.parse(s),geo=JSON.stringify(o.crop)!==JSON.stringify(E.crop);Object.assign(E,o);E.dirty=true;saveSoon();edPanel();edLoad(geo)}
function undo(){if(!E||E.tool==='crop'||E.hist.length<2)return;E.redo.push(E.hist.pop());restore(E.hist[E.hist.length-1])}
function redo(){if(!E||E.tool==='crop'||!E.redo.length)return;const s=E.redo.pop();E.hist.push(s);restore(s)}
function saveSoon(){clearTimeout(E.sv);E.sv=setTimeout(()=>edSave(false),700)}
async function edSave(log){if(!E)return;clearTimeout(E.sv);const id=E.id,ed={style:E.style,strength:E.s,tweak:JSON.parse(JSON.stringify(E.t))};if(E.crop)ed.crop=Object.assign({},E.crop);
 await api('/api/look/choose',{project:P.id,shot:id,style:ed.style,strength:ed.strength,tweak:ed.tweak,crop:ed.crop||null,log});
 P.edits[id]=ed;if(P.vedits&&P.vedits[P.active_version])P.vedits[P.active_version].edits[id]=ed;if(!P.edited.includes(id))P.edited.push(id)}
async function edLeave(){if(!E)return;if(E.tool==='crop')cropDone(true);if(E.dirty){E.dirty=false;await edSave(true)}}
function edReset(){const d=P.version_default||{},g=!!E.crop;E.style=d.style||'本色';E.s=d.strength??1;E.t={};E.crop=null;E.said=[];E.unk=[];commit();edPanel();changed();if(g)edLoad(true)}
async function lookTweak(){const v=$('#ltw').value.trim();if(!v)return;const r=await api('/api/tweak',{text:v,ops:E.t,shot:E.id});
 E.t=r.ops;E.said=E.said.concat(r.understood);E.unk=r.unknown;commit();edPanel();changed()}
async function lookSync(){const tg=P.selected.filter(i=>i!==E.id);if(!tg.length)return modal('<p>先在「选片」里选中要同步的照片。</p>');
 const adapt=!!($('#lad')&&$('#lad').checked);await edSave(true);E.dirty=false;
 const r=await api('/api/sync',{project:P.id,src:E.id,targets:tg,adapt});$('#mb').innerHTML='<h2>同步中…</h2>';$('#m').classList.add('on');
 const poll=async()=>{const s=await api('/api/import/status?job='+r.job);
  const said=s.said&&s.said.length?`<p>我理解你想要：<b>${esc(s.said.join('、'))}</b></p>`:'';
  if(s.stage==='完成'){const p=await api('/api/project?id='+P.id);Object.assign(P,p);$('#mb').innerHTML=`<h2>同步好了</h2>${said}<p>${s.done} 张已同步（裁剪不同步，每张保留自己的）。每张都可以再单独微调。</p><p><button onclick="closeM()">好</button></p>`;return}
  if(s.stage==='出错'){$('#mb').innerHTML=`<h2>没有完成</h2><p>${esc(s.error)}</p><p><button onclick="closeM()">知道了</button></p>`;return}
  $('#mb').innerHTML=`<h2>同步中…</h2>${said}<p>${s.done} / ${s.total}</p>`;setTimeout(poll,600)};poll()}
// ---- 看原片、左右对比 ----
function hold(on){if(!E||E.tool==='crop')return;const st=$('#stage');if(!st)return;st.classList.toggle('hold',on);$('#bhold').classList.toggle('on',on)}
function cmpToggle(){if(!E||E.tool==='crop')return;E.cmp=E.cmp==='split'?'single':'split';edBar();splitPos()}
function splitPos(){const st=$('#stage');if(!st||!E)return;const r=st.getBoundingClientRect(),sx=E.sx*r.width;$('#split').style.left=sx+'px';
 $('#oimg').style.clipPath=E.cmp==='split'?`inset(0 ${Math.max(0,Z.W-(sx-Z.x)/Z.s)}px 0 0)`:''}
function splitDrag(e){e.preventDefault();e.stopPropagation();const r=$('#stage').getBoundingClientRect();
 const mv=ev=>{E.sx=Math.min(.98,Math.max(.02,(ev.clientX-r.left)/r.width));splitPos()};
 const up=()=>{removeEventListener('pointermove',mv);removeEventListener('pointerup',up)};addEventListener('pointermove',mv);addEventListener('pointerup',up)}
// ---- 裁剪与拉直 ----
const RAT=[['orig','原比例'],['free','自由'],['1:1','1:1'],['4:5','4:5'],['3:2','3:2'],['2:3','2:3'],['16:9','16:9'],['9:16','9:16']];
const cp=o=>Object.assign({},o);
function setTool(t){if(!E)return;if(E.tool==='crop'){cropDone();return}
 if(t==='crop'){E.c0=E.crop?cp(E.crop):null;E.crop=E.crop?cp(E.crop):{x:0,y:0,w:1,h:1,angle:0};E.cbase=cp(E.crop);E.tool='crop';E.ai=null;hold(false);edPanel();edLoad(true);firstTime('crop')}}
function cropDone(silent){const c=E.crop;if(c&&Math.abs(c.angle)<.01&&c.w>.999&&c.h>.999)E.crop=null;E.tool='tone';
 if(JSON.stringify(E.crop)!==JSON.stringify(E.c0)){commit();E.dirty=true;saveSoon()}if(!silent){edPanel();edLoad(true)}else cropDraw()}
function cropCancel(){E.crop=E.c0;E.tool='tone';edPanel();edLoad(true)}
function cropFull(){E.crop={x:0,y:0,w:1,h:1,angle:0};E.cbase=cp(E.crop);E.ai=null;edPanel()}
function cropDraw(){const b=$('#cbox');if(!b||!E)return;const on=E.tool==='crop'&&!!E.crop;b.style.display=on?'block':'none';
 const rot=on&&E.crop.angle?`rotate(${-E.crop.angle}deg)`:'';$('#eimg').style.transform=rot;$('#oimg').style.transform=rot;
 if(!on)return;const c=E.crop;Object.assign(b.style,{left:c.x*100+'%',top:c.y*100+'%',width:c.w*100+'%',height:c.h*100+'%'});
 const a=$('#angv');if(a)a.textContent=(c.angle>0?'+':'')+(+c.angle).toFixed(1)+'°'}
function cvalid(c){const a=c.angle*Math.PI/180,ca=Math.cos(a),sa=Math.sin(a),W=Z.W,H=Z.H;
 if(c.x<-1e-6||c.y<-1e-6||c.x+c.w>1+1e-6||c.y+c.h>1+1e-6)return false;
 for(const [px,py] of [[c.x,c.y],[c.x+c.w,c.y],[c.x,c.y+c.h],[c.x+c.w,c.y+c.h]]){const dx=(px-.5)*W,dy=(py-.5)*H;
  if(Math.abs(ca*dx-sa*dy)>W/2+.5||Math.abs(sa*dx+ca*dy)>H/2+.5)return false}return true}
function cfit(c){if(cvalid(c))return c;for(const center of [0,1]){const cx=center?.5:c.x+c.w/2,cy=center?.5:c.y+c.h/2;let lo=0,hi=1;
 for(let i=0;i<30;i++){const m=(lo+hi)/2;if(cvalid(Object.assign({},c,{w:c.w*m,h:c.h*m,x:cx-c.w*m/2,y:cy-c.h*m/2})))lo=m;else hi=m}
 if(lo>.05)return Object.assign({},c,{w:c.w*lo,h:c.h*lo,x:cx-c.w*lo/2,y:cy-c.h*lo/2})}return Object.assign({},c,{x:.25,y:.25,w:.5,h:.5})}
function ratioPx(){const k=E.ratio;if(k==='free')return 0;if(k==='orig')return Z.W/Z.H;const [a,b]=k.split(':').map(Number);return a/b}
function ratioN(){const r=ratioPx();return r?r*Z.H/Z.W:0}
function setRatio(k){E.ratio=k;const rn=ratioN();if(rn){const c=E.crop,w=rn>=1?1:rn,h=rn>=1?1/rn:1,cx=c.x+c.w/2,cy=c.y+c.h/2;
  E.crop=cfit(Object.assign({},c,{w,h,x:Math.min(Math.max(cx-w/2,0),1-w),y:Math.min(Math.max(cy-h/2,0),1-h)}));E.cbase=cp(E.crop)}
 edPanel()}
function setAngle(v){v=Math.max(-15,Math.min(15,+v||0));E.crop=cfit(Object.assign({},E.cbase||E.crop,{angle:v}));cropDraw()}
function npt(e){const r=$('#stage').getBoundingClientRect();return {x:(e.clientX-r.left-Z.x)/Z.s/Z.W,y:(e.clientY-r.top-Z.y)/Z.s/Z.H}}
function cropDrag(e,h){if(e.button!==0)return;e.preventDefault();e.stopPropagation();const p0=npt(e),b0=cp(E.crop);
 const mv=ev=>{const p=npt(ev),dx=p.x-p0.x,dy=p.y-p0.y;let b;
  if(h==='move'){b=Object.assign({},b0,{x:Math.min(Math.max(b0.x+dx,0),1-b0.w),y:Math.min(Math.max(b0.y+dy,0),1-b0.h)});
   if(!cvalid(b)){const bx=Object.assign({},b0,{x:b.x}),by=Object.assign({},b0,{y:b.y});b=cvalid(bx)?bx:cvalid(by)?by:null}}
  else{let x0=b0.x,y0=b0.y,x1=b0.x+b0.w,y1=b0.y+b0.h;const m=.03;
   if(h.includes('w'))x0=Math.min(Math.max(x0+dx,0),x1-m);if(h.includes('e'))x1=Math.max(Math.min(x1+dx,1),x0+m);
   if(h.includes('n'))y0=Math.min(Math.max(y0+dy,0),y1-m);if(h.includes('s'))y1=Math.max(Math.min(y1+dy,1),y0+m);
   b=Object.assign({},b0,{x:x0,y:y0,w:x1-x0,h:y1-y0});const rn=ratioN();
   if(rn){if(h==='n'||h==='s'){const w=b.h*rn;b.x=b0.x+b0.w/2-w/2;b.w=w}
    else if(h==='e'||h==='w'){const hh=b.w/rn;b.y=b0.y+b0.h/2-hh/2;b.h=hh}
    else{const hh=b.w/rn;if(h.includes('n'))b.y=y1-hh;b.h=hh}}}
  if(b&&cvalid(b)){E.crop=b;E.ai&&(E.ai.k=-1);cropDraw()}};
 const up=()=>{removeEventListener('pointermove',mv);removeEventListener('pointerup',up);E.cbase=cp(E.crop)};
 addEventListener('pointermove',mv);addEventListener('pointerup',up)}
function cropPanel(){const c=E.crop||{angle:0};
 return `<section><h3>裁剪与拉直 <span class="q" onclick="modal(HELP.crop)">?</span></h3>
  <p style="display:flex;gap:6px;align-items:center"><button class="ai primary" onclick="cropAI()" title="先自动拉直，再按你学到的构图习惯给出裁法">${ICON.ai}按你的习惯裁剪</button><span class="q" onclick="modal(HELP.aicrop)">?</span></p>
  ${E.ai?aiBox(E.ai):''}</section>
 <section><h3>比例</h3><div class="seg">${RAT.map(([k,t])=>`<button class="${E.ratio===k?'on':''}" onclick="setRatio('${k}')">${t}</button>`).join('')}</div></section>
 <section><h3>角度<span class="grow"></span><output id="angv" class="small"></output></h3>
  <div class="sl"><input type="range" min="-15" max="15" step="0.1" value="${c.angle}" aria-label="拉直角度" style="--track:linear-gradient(90deg,var(--line),var(--line))" oninput="setAngle(this.value)" ondblclick="setAngle(0);this.value=0"></div>
  <p><button onclick="cropLevel()">自动拉直</button> <button onclick="setAngle(0);edPanel()">角度归零</button></p><p class="mut small" id="lvmsg"></p></section>
 <section><p><button onclick="cropFull()">复位裁剪</button></p><p style="display:flex;gap:8px"><button class="primary" style="flex:1" onclick="cropDone()">完成（Enter）</button><button onclick="cropCancel()">取消（Esc）</button></p>
  <p class="mut small">拖动框和四角调整；在框外拖动可以移动照片，滚轮缩放。原图不会被改动。</p></section>`}
function lvText(a,why){return a?`按${why||'竖直的线'}，建议转 ${a>0?'+':''}${a.toFixed(1)}°（已经转好，不对就点「角度归零」）。`:(a===0?'看起来已经是正的。':`这张照片上自动拉直不可用（${why||'把握不够'}），请拖动下面的角度滑块手动拉直。`)}
function aiBox(a){if(a.loading)return '<p class="mut small">正在看这张照片…</p>';
 if(!a.learned)return `<p class="small">${lvText(a.angle,a.why)}</p><p class="mut small">还没学到你的构图习惯，所以这次只做了拉直，不替你决定怎么裁。做一次构图小测（约 1 分钟），以后这里会按你的习惯给出裁法。</p><p><button onclick="quizStart()">去做构图小测</button></p>`;
 return `<p class="small">${lvText(a.angle,a.why)}按你的习惯给了 ${a.crops.length} 种裁法：</p><div class="seg">${a.crops.map((c,i)=>`<button class="${a.k===i?'on':''}" onclick="aiPick(${i})">${'ABCDE'[i]}</button>`).join('')}</div>
 <p class="mut small">${a.describe.map(esc).join('；')}</p>`}
async function cropAI(){firstTime('aicrop');const rp=ratioPx(),id=E.id;E.ai={loading:true};edPanel();
 const r=await api(`/api/crop/suggest?id=${id}`+(E.ratio!=='orig'&&rp?`&aspect=${rp}`:''));
 if(!E||E.id!==id||E.tool!=='crop')return;E.ai=r;
 if(r.learned&&r.crops.length){aiPick(0);return}
 if(r.angle){E.cbase={x:0,y:0,w:1,h:1,angle:0};setAngle(r.angle)}edPanel()}
function aiPick(i){const c=cp(E.ai.crops[i]);delete c.label;E.crop=c;E.cbase=cp(c);E.ai.k=i;edPanel()}
async function cropLevel(){$('#lvmsg').textContent='正在找水平线…';const id=E.id;const r=await api(`/api/crop/suggest?id=${id}`);if(!E||E.id!==id||E.tool!=='crop')return;
 if(r.angle){E.cbase=E.cbase||cp(E.crop);setAngle(r.angle)}edPanel();$('#lvmsg').textContent=lvText(r.angle,r.why)}
// ---- 键盘 ----
function edKey(e){const t=e.target,tag=t.tagName,typing=(tag==='INPUT'&&t.type!=='range'&&t.type!=='checkbox'&&t.type!=='radio')||tag==='TEXTAREA';if(typing)return;
 const k=e.key;
 if((e.ctrlKey||e.metaKey)&&(k==='z'||k==='Z')){e.preventDefault();e.shiftKey?redo():undo();return}
 if((e.ctrlKey||e.metaKey)&&(k==='y'||k==='Y')){e.preventDefault();redo();return}
 if(e.ctrlKey||e.metaKey||e.altKey)return;
 if(E.tool==='crop'){if(k==='Enter'){e.preventDefault();cropDone()}else if(k==='Escape')cropCancel();else if(k==='r'||k==='R')cropDone();return}
 if(k==='ArrowRight'||k==='ArrowLeft'){if(tag==='INPUT')return;e.preventDefault();lookStep(k==='ArrowRight'?1:-1)}
 else if(k==='\\'){e.preventDefault();hold(true)}
 else if(k==='y'||k==='Y')cmpToggle();
 else if(k==='r'||k==='R')setTool('crop');
 else if(k==='z'||k==='Z'){Z.fit?zoom100():zoomFit()}
 else if(k===' '){e.preventDefault();edSel()}
 else if(k==='Escape')goPage('cull');
 else if(k==='?')modal(HELP.editkeys)}
document.addEventListener('keyup',e=>{if(e.key==='\\'&&PAGE==='edit')hold(false)});
// ================= 第 3 步「导出」 =================
const XDEF={fmt:'jpeg',size:3000,quality:95,naming:'stem',prefix:'',originals:'none',xmp:true,artist:'',copyright:'',sharpen:'none',base:'',sub:true};
const X=Object.assign({version:null,job:null,custom:2400,pid:null,asked:false,plan:''},XDEF);
let XP=null;
const SIZES=[[0,'原尺寸','照片本身的最大尺寸，文件最大'],[3000,'长边 3000 像素','推荐：清晰，文件适中'],[2048,'长边 2048 像素','朋友圈、微博'],[1440,'长边 1440 像素','小红书、Instagram'],[-1,'自定义','']];
const ORIG=[['none','不复制原片',''],['raw','复制 RAW','没有 RAW 的照片复制相机 JPG'],['all','RAW 和相机 JPG 都复制','']];
const NAMES=[['stem','原文件名'],['date','拍摄日期_原文件名'],['seq','项目名_序号'],['custom','自定义文字_序号']];
const SHARP=[['none','不锐化'],['screen','屏幕'],['print','打印']];
const vOf=()=>(P.vedits||{})[X.version]||{edits:P.edits||{},default:P.version_default||{}};
// 和后端用同一套导出命名规则，预览也要避开 Windows 设备名。
function safeName(n){const s=n.replace(/[<>:"\/\\|?*\x00-\x1f]/g,'_').replace(/^[ .]+|[ .]+$/g,'')||'照片';
 return /^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]|CONIN\$|CONOUT\$)$/i.test(s.split('.')[0].replace(/ +$/,''))?'_'+s:s}
// 分隔符由本地服务提供，保留根目录和 POSIX 路径里合法的反斜杠。
function xFolder(){const b=X.base||(XP&&XP.downloads)||'';if(!X.sub||!b)return b;const sep=XP.path_sep;
 return b+(b.endsWith(sep)||(sep==='\\'&&b.endsWith('/'))?'':sep)+safeName(P.name)}
const xPlan=()=>Object.fromEntries(Object.keys(XDEF).map(k=>[k,X[k]]));
function xPlanText(p){const f=XP.formats.find(x=>x[0]===p.fmt);
 return [p.fmt==='none'?'只导出原片':(f?f[1]:p.fmt),p.fmt!=='none'?(p.size?`长边 ${p.size}`:'原尺寸'):'',p.originals!=='none'?(p.originals==='raw'?'+ 复制 RAW':'+ 复制 RAW 和 JPG'):'',
  p.artist?'作者：'+p.artist:'',p.base?'到 '+p.base:''].filter(Boolean).join(' · ')}
async function expPage(){PAGE='export';route('export/'+P.id);if(X.pid!==P.id){X.pid=P.id;X.job=null;X.version=null}if(!X.version||!(P.vedits||{})[X.version])X.version=P.active_version;
 if(!XP)XP=await api('/api/export/plans');
 $('#app').innerHTML=`<div class="ed"><header><button onclick="goHome()">← 项目</button><h1>${esc(P.name)}</h1>${pagesNav('export')}${themeBar()}</header>
 <div class="edmain"><div class="left"><div class="xgrid" id="xgrid"></div></div><aside class="side" id="xside" style="width:380px"></aside></div></div>`;
 xGrid();xSide()}
function lookURLof(id,w){const v=vOf(),e=v.edits[id]||Object.assign({tweak:{}},v.default);
 return `/look/${id}?style=${enc(e.style||'本色')}&s=${e.strength??1}`+(e.tweak&&Object.keys(e.tweak).length?'&t='+enc(JSON.stringify(e.tweak)):'')+(e.crop?'&c='+enc(JSON.stringify(e.crop)):'')+`&w=${w}`}
function xGrid(){const ids=P.selected,v=vOf();if(!ids.length){$('#xgrid').innerHTML='<p class="mut">还没有选中照片。回到「选片」点照片选中，再来导出。</p>';return}
 $('#xgrid').innerHTML=ids.map(id=>{const it=P.items.find(i=>i.id===id)||{name:id},e=v.edits[id];
  return `<div class="xc"><img loading="lazy" src="${lookURLof(id,440)}" alt="" onclick="lookOpen(${id})" style="cursor:pointer" title="点一下回去调整"><div><span>${esc(it.name)}</span>${e?'<span class="pill">已调整</span>':''}${e&&e.crop?'<span class="pill">已裁剪</span>':''}${it.status==='reject'?'<span class="pill warn">技术问题</span>':''}</div></div>`}).join('')}
function xUse(p){Object.assign(X,XDEF,p);X.asked=true;if(p.size&&!SIZES.some(z=>z[0]===p.size))X.custom=p.size;xSide()}
async function xPlanSave(){const n=prompt('给这个导出方案起个名字（例如「发小红书」「给客户」「印刷」）',X.plan||'');if(!n)return;
 const r=await api('/api/export/plans',{action:'save',name:n,plan:xPlan()});if(r.error)return modal(`<p>${esc(r.error)}</p>`);XP=Object.assign(XP,r);X.plan=n;xSide()}
async function xPlanDel(){if(!X.plan||!confirm(`删除方案「${X.plan}」？（只删这个设置，不影响任何照片）`))return;
 const r=await api('/api/export/plans',{action:'delete',name:X.plan});XP=Object.assign(XP,r);X.plan='';xSide()}
async function xPick(){const b=$('#xpick');b.disabled=true;b.textContent='在弹出的窗口里选…';
 const r=await api('/api/pickdir',{start:X.base||XP.downloads});b.disabled=false;
 if(r.error){modal(`<p>${esc(r.error)}</p>`)}else if(r.path){X.base=r.path}xSide()}
const radio=(name,list,cur,set)=>`<div class="opt">${list.map(([v,t,d])=>`<label><input type="radio" name="${name}" ${cur===v?'checked':''} onchange="${set}('${v}')"> <span>${t}${d?` <span class="mut">${d}</span>`:''}</span></label>`).join('')}</div>`;
function xSet(k,v){X[k]=v;X.plan='';xSide()}
function xSide(){const ids=P.selected,v=vOf(),E2=v.edits,item=i=>P.items.find(t=>t.id===i)||{};
 const edited=ids.filter(i=>E2[i]).length,cropped=ids.filter(i=>E2[i]&&E2[i].crop).length,
  tight=ids.filter(i=>{const c=E2[i]&&E2[i].crop;return c&&c.w*c.h<.3}).length,rej=ids.filter(i=>item(i).status==='reject').length,raw=ids.some(i=>item(i).raw),noraw=ids.filter(i=>!item(i).raw).length;
 const fin=X.fmt!=='none',both=fin&&X.originals!=='none',folder=xFolder(),first=item(ids[0]).name||'DSC_0001',ext=fin?({jpeg:'.jpg',tiff16:'.tif',tiff8:'.tif',png:'.png',webp:'.webp',avif:'.avif'})[X.fmt]:'';
 const chk=[ids.length?['ok','✓',`${ids.length} 张已选，全部导出`]:['bad','✗','还没有选中照片'],
  ...(fin?[['ok','✓',`${edited} 张按你的调整导出${ids.length-edited?`；其余 ${ids.length-edited} 张按这组的默认「${esc((v.default||{}).style||'本色')}」`:''}`],
   ...(cropped?[['ok','✓',`${cropped} 张带裁剪 / 拉直`]]:[]),
   ...(tight?[['warn','!',`${tight} 张裁得比较紧（保留不到三成画面），导出后会小于所选尺寸`]]:[]),
   ['ok','✓','嵌入 sRGB 色彩配置：在任何屏幕、浏览器、打印店看到的颜色都一致']]:[]),
  ...(X.originals==='raw'&&noraw?[['ok','✓',`${noraw} 张没有 RAW，会复制相机 JPG`]]:[]),
  ...(both?[['ok','✓','成片放进「成片」文件夹，原片放进「原片」文件夹']]:[]),
  ...(rej?[['warn','!',`${rej} 张被标为「技术问题」（例如模糊），确认一下是不是故意留下的`]]:[]),
  ['ok','✓','不带位置信息（GPS 已去掉），只保留拍摄时间、相机和镜头'],['ok','✓','原图不会被改动或移动；原片是复制一份，复制完会核对']];
 const preset=SIZES.some(z=>z[0]===X.size&&z[0]>=0),lossy=['jpeg','webp','avif'].includes(X.fmt);
 const ask=!X.asked&&XP.last?`<section class="ask"><p><b>按上次的方案导出？</b></p><p class="small mut">${esc(xPlanText(XP.last))}</p><p style="display:flex;gap:8px"><button class="primary" onclick="xUse(XP.last)">按上次的来</button><button onclick="X.asked=true;xSide()">重新设置</button></p></section>`:'';
 $('#xside').innerHTML=ask+`<section><h3>导出方案</h3><div style="display:flex;gap:6px"><select aria-label="导出方案" style="flex:1" onchange="if(this.value){X.plan=this.value;xUse(XP.saved.find(s=>s.name===this.value).plan);X.plan=this.value;xSide()}">
   <option value="">${XP.saved.length?'选一个存过的方案…':'还没有存过方案'}</option>${XP.saved.map(s=>`<option ${s.name===X.plan?'selected':''}>${esc(s.name)}</option>`).join('')}</select>
   <button onclick="xPlanSave()" title="把下面的设置存成一个方案，下次一键用">存成方案</button>${X.plan?`<button onclick="xPlanDel()" title="删除这个方案">删除</button>`:''}</div></section>
 <section><h3>调色版本</h3>${P.versions.length>1?`<div class="seg">${P.versions.map(x=>`<button class="${x.id===X.version?'on':''}" onclick="X.version='${x.id}';xGrid();xSide()">${esc(x.name)}</button>`).join('')}</div>`:`<p class="small">${esc(P.versions[0].name)}</p>`}</section>
 <section><h3>成片格式</h3>${radio('xfmt',[...XP.formats,['none','不导出成片','只复制原片']],X.fmt,'xSetFmt')}</section>
 ${fin?`<section><h3>尺寸</h3><div class="opt">${SIZES.map(([s,t,d])=>`<label><input type="radio" name="xs" ${(s>=0?X.size===s:!preset)?'checked':''} onchange="xSet('size',${s<0?'X.custom':s})"> <span>${t} <span class="mut">${d}</span></span></label>`).join('')}
  ${!preset?`<label>长边 <input type="number" min="320" max="12000" step="10" value="${X.size}" style="width:90px;padding:2px 6px" onchange="X.custom=X.size=Math.max(320,Math.min(12000,+this.value||2400));X.plan=''"> 像素</label>`:''}
  ${X.size===0&&raw?'<span class="mut">RAW 会完整解码，比较慢（每张几秒）。</span>':''}</div></section>
 ${lossy?`<section><h3>画质</h3><div class="seg">${[[95,'高'],[90,'标准'],[80,'小文件']].map(([q,t])=>`<button class="${X.quality===q?'on':''}" onclick="xSet('quality',${q})">${t}（${q}）</button>`).join('')}</div></section>`:''}
 <section><h3>输出锐化${QH('outsharp')}</h3><div class="seg">${SHARP.map(([k,t])=>`<button class="${X.sharpen===k?'on':''}" onclick="xSet('sharpen','${k}')">${t}</button>`).join('')}</div></section>`:''}
 <section><h3>原片${QH('origcopy')}</h3>${radio('xo',ORIG,X.originals,'xSetOrig')}</section>
 ${fin?`<section><h3>文件名</h3><div class="opt">${NAMES.map(([k,t])=>`<label><input type="radio" name="xn" ${X.naming===k?'checked':''} onchange="xSet('naming','${k}')"> ${t}</label>`).join('')}</div>
  ${X.naming==='custom'?`<p><input value="${esc(X.prefix)}" placeholder="${esc(P.name)}" aria-label="文件名前面的文字" oninput="X.prefix=this.value;X.plan='';$('#xeg').textContent=xEg()"></p>`:''}
  <p class="mut small">例如：<span id="xeg">${esc(xEg())}</span></p></section>`:''}
 <section><h3>作者与版权 <span class="mut small">（可以不填）</span></h3>
  <p><input value="${esc(X.artist)}" placeholder="作者，例如：张三 / Zhang San" aria-label="作者" oninput="X.artist=this.value;X.plan=''"></p>
  <p><input value="${esc(X.copyright)}" placeholder="版权，例如：© 2026 张三" aria-label="版权" oninput="X.copyright=this.value;X.plan=''"></p>
  <p class="mut small">写进照片信息里（EXIF 和 XMP），中文也可以。不会印在照片上。</p></section>
 <section><h3>星级</h3><p><label class="small"><input type="checkbox" ${X.xmp?'checked':''} onchange="X.xmp=this.checked;X.plan=''"> 同时写 .xmp 星级文件（Lightroom、Bridge 可以直接读）</label></p></section>
 <section><h3>导出到</h3><div style="display:flex;gap:6px"><input id="xf" value="${esc(X.base||XP.downloads)}" oninput="X.base=this.value;X.plan='';$('#xff').textContent=xFolder()" aria-label="导出到哪个文件夹" style="flex:1"><button id="xpick" onclick="xPick()">选择…</button></div>
  <p><label class="small"><input type="checkbox" ${X.sub?'checked':''} onchange="X.sub=this.checked;X.plan='';$('#xff').textContent=xFolder()"> 在里面新建一个「${esc(safeName(P.name))}」文件夹</label></p>
  <p class="mut small">会导出到：<span id="xff" style="word-break:break-all">${esc(folder)}</span>${both?'（里面分「成片」「原片」两个文件夹）':''}</p>
  ${X.base&&X.base!==XP.downloads?`<p class="small"><a href="#" onclick="X.base='';X.plan='';xSide();return false">改回「下载」文件夹</a></p>`:''}</section>
 <section><h3>导出前检查</h3><ul class="chk2">${chk.map(([c,i,t])=>`<li><span class="i ${c}">${i}</span><span>${t}</span></li>`).join('')}</ul></section>
 <section id="xrun">${xRun()}</section>`}
function xSetFmt(v){xSet('fmt',v)}
function xSetOrig(v){xSet('originals',v)}
function xEg(){const it=P.items.find(t=>t.id===P.selected[0])||{},n=it.name||'DSC_0001',ext=({jpeg:'.jpg',tiff16:'.tif',tiff8:'.tif',png:'.png',webp:'.webp',avif:'.avif'})[X.fmt]||'';
 const d=(it.time||'').slice(0,10).replace(/[-:]/g,'')||'20260101';
 return ({stem:safeName(n),date:safeName(d+'_'+n),seq:safeName(P.name)+'_001',custom:safeName(X.prefix||P.name)+'_001'})[X.naming]+ext}
function xRun(){const j=X.job;
 if(j&&j.state){const s=j.state;
  if(s.stage==='完成'){const ls=s.long_side;return `<p><b>导出完成</b>：${s.done} 张${ls?`，长边 ${ls[0]===ls[1]?ls[0]:ls.join('–')} 像素`:''}${s.copied?`；复制了 ${s.copied} 个原片文件`:''}</p><p class="mut small">${esc(s.folder)}</p><p style="display:flex;gap:8px"><button class="primary" onclick="api('/api/reveal',{job:X.job.id})">打开文件夹</button><button onclick="X.job=null;xSide()">再导出一次</button></p>`}
  if(s.stage==='出错')return `<p style="color:var(--rej)">没有完成：${esc(s.error)}</p><p><button onclick="X.job=null;xSide()">知道了</button></p>`;
  return `<p>正在导出… ${s.done} / ${s.total||P.selected.length}</p><div class="bar"><i style="width:${s.total?100*s.done/s.total:0}%"></i></div>`}
 return `<button class="primary full" style="padding:9px" ${P.selected.length?'':'disabled'} onclick="xGo()">导出 ${P.selected.length} 张</button><p class="mut small" id="xmsg"></p>`}
async function xGo(){const p=xPlan();
 const r=await api('/api/export',{project:P.id,folder:xFolder(),xmp:X.xmp,version:X.version,size:X.size,quality:X.quality,naming:X.naming,
  fmt:X.fmt,originals:X.originals,artist:X.artist,copyright:X.copyright,sharpen:X.sharpen,prefix:X.prefix,plan:p});
 if(r.error){$('#xmsg').textContent=r.error;return}
 XP.last=p;X.asked=true;
 X.job={id:r.job,state:{stage:'排队中',done:0,total:P.selected.length}};$('#xrun').innerHTML=xRun();
 const poll=async()=>{const s=await api('/api/import/status?job='+r.job);if(!X.job||X.job.id!==r.job)return;X.job.state=s;if(PAGE==='export'&&$('#xrun'))$('#xrun').innerHTML=xRun();
  if(s.stage!=='完成'&&s.stage!=='出错')setTimeout(poll,700)};poll()}
let Q=null;
function quizStart(){modal(`<h2>构图小测</h2><p>每题是同一张照片的三种裁法，选你最喜欢的一张。拿不准就点「差不多」，都不喜欢就点「都不好」——没有对错，我们只是想知道你的习惯。</p>
 <p><button onclick="quizGo(5)">快速 · 约 1 分钟</button> <button onclick="quizGo(12)">标准 · 约 3 分钟</button> <button onclick="quizGo(30)">深入 · 8–10 分钟</button></p>`)}
async function quizGo(n){$('#mb').innerHTML='<p>正在准备题目…</p>';const qs=await api(`/api/quiz?project=${P.id}&n=${n}`);Q={qs,i:0,ans:[]};quizShow()}
function quizShow(){const q=Q.qs[Q.i];if(!q)return quizEnd();
 $('#mb').innerHTML=`<h2>第 ${Q.i+1} / ${Q.qs.length} 题</h2><div class="cmp">`+q.options.map((o,k)=>`<div onclick="quizAns(${k})" style="cursor:pointer"><img class="qimg" src="/qcrop/${q.shot}?x=${o.crop.x}&y=${o.crop.y}&w=${o.crop.w}&h=${o.crop.h}"><span>${'ABC'[k]}</span></div>`).join('')+
 `</div><p><button onclick="quizAns(null)">差不多</button> <button onclick="quizAns(-1)">都不好</button> <span class="mut">都不好的题不会用来学习，但会提醒我们换一种出题方式</span></p>`}
function quizAns(k){const q=Q.qs[Q.i];Q.ans.push({options:q.options.map(o=>o.feats),chosen:(k===null||k<0)?null:k,chosen_key:(k===null||k<0)?null:q.options[k].key,repeat_of:q.repeat_of??null});Q.i++;quizShow()}
async function quizEnd(){const r=await api('/api/quiz',{answers:Q.ans});
 modal(`<h2>你的构图习惯</h2><ul>${r.describe.map(s=>`<li>${s}</li>`).join('')}</ul><p class="mut">有效回答 ${r.n} 题${r.consistency!=null?`，重复题一致率 ${Math.round(r.consistency*100)}%`:''}。这只描述你的习惯，不代表好坏；以后裁切建议会参考它，你可以随时重测。</p>`)}
function mark(){document.querySelectorAll('.card').forEach(c=>c.classList.toggle('focus',+c.dataset.k===focusIdx))}
document.addEventListener('keydown',e=>{if(!P||$('#m').classList.contains('on')){if(e.key==='Escape')closeM();return}
 if(PAGE==='edit')return edKey(e);if(PAGE!=='cull')return;
 const cs=[...document.querySelectorAll('.card')];if(e.key==='ArrowRight'){focusIdx=Math.min(cs.length-1,focusIdx+1)}else if(e.key==='ArrowLeft'){focusIdx=Math.max(0,focusIdx-1)}
 else if(e.key===' '){e.preventDefault();const c=cs[focusIdx];if(c)tog(+c.dataset.id);return}else if(e.key==='c'||e.key==='C'){const c=cs[focusIdx];if(c){const it=P.items.find(i=>i.id==c.dataset.id);cmp(it.group)}return}
 else if(e.key==='g'||e.key==='G'){const c=cs[focusIdx];if(c)lookOpen(+c.dataset.id);return}
 else if(e.key==='?'){modal(HELP.status);return}else return; mark();cs[focusIdx]&&cs[focusIdx].scrollIntoView({block:'nearest'})});
function route(h){if(location.hash.slice(1)!==h)history.replaceState(null,'','#'+h)}
(async()=>{const m=location.hash.slice(1).split('/');
 if(m.length>=2&&['cull','edit','export'].includes(m[0])){try{P=await api('/api/project?id='+encodeURIComponent(m[1]));if(P.error)throw 0;
  if(m[0]==='edit'&&m[2])return lookOpen(+m[2]);if(m[0]==='export')return expPage();return render()}catch(e){}}
 home()})();
</script></body></html>"""


def make_handler(app: App):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body: bytes, ctype="application/json; charset=utf-8"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

        def _local_only(self) -> bool:
            """防 DNS 重绑定：只接受 Host 是本机的请求。"""
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
            if host not in ("127.0.0.1", "localhost", "::1"):
                self._json({"error": "forbidden"}, 403)
                return False
            return True

        def do_GET(self):
            if not self._local_only():
                return
            u = urlparse(self.path)
            q = parse_qs(u.query)
            try:
                if u.path == "/":
                    return self._send(200, HTML.encode("utf-8"), "text/html; charset=utf-8")
                if u.path == "/api/projects":
                    ev = app._recent_events()
                    ps = [app.project_summary(p, ev) for p in app.projects.all()
                          if p.get("profile") in (None, app.profile.name)]
                    ps.sort(key=lambda p: p["day"] or p["created"], reverse=True)
                    return self._json(dict(projects=ps, profile=app.profile.name,
                                           experience=app.profile.settings.get("experience")))
                if u.path == "/api/project":
                    with app.cat.lock:
                        return self._json(app.project_view(q["id"][0]))
                if u.path.startswith("/thumb/"):
                    return self._send(200, app.thumb(int(u.path.split("/")[2]), int(q.get("s", ["440"])[0])), "image/jpeg")
                if u.path == "/api/import/status":
                    job = app.jobs.get(q["job"][0])
                    return self._json(job.state if job else {"stage": "出错", "error": "找不到任务"})
                if u.path == "/api/styles":
                    from .sharing import load_styles
                    from .styles import BUILTIN
                    return self._json([dict(name="本色", note="还原你拍摄时看到的样子")] +
                                      [dict(name=s.name, note=s.note) for s in list(BUILTIN) + load_styles(app.profile)])
                if u.path == "/api/profile":
                    return self._json(app.profile_info())
                if u.path == "/api/profile/export":
                    from .sharing import PROFILE_EXT, export_profile
                    from urllib.parse import quote
                    data = export_profile(app.profile)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Disposition",
                                     f"attachment; filename*=UTF-8''{quote(app.profile.name + PROFILE_EXT)}")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if u.path == "/api/review":
                    return self._json(app.review(q["project"][0]))
                if u.path == "/api/style_hint":
                    return self._json(app.style_hint(int(q["id"][0])))
                if u.path.startswith("/nine/"):
                    job = app.jobs.get(u.path.split("/")[2])
                    if not job or not getattr(job, "preview", None):
                        return self._json({"error": "not found"}, 404)
                    return self._send(200, job.preview, "image/jpeg")
                if u.path.startswith("/look/"):
                    from . import geometry as G
                    sid = int(u.path.split("/")[2])
                    t = _clean_ops(json.loads(q["t"][0])) if "t" in q and len(q["t"][0]) < 8000 else {}
                    c = G.clean(json.loads(q["c"][0])) if "c" in q and len(q["c"][0]) < 300 else None
                    w = max(200, min(3200, int(q.get("w", ["1400"])[0])))
                    return self._send(200, app.look(sid, q.get("style", ["本色"])[0], float(q.get("s", ["1"])[0]),
                                                    w, t, c), "image/jpeg")
                if u.path.startswith("/orig/"):
                    from . import geometry as G
                    c = G.clean(json.loads(q["c"][0])) if "c" in q and len(q["c"][0]) < 300 else None
                    w = max(200, min(3200, int(q.get("w", ["1400"])[0])))
                    return self._send(200, app.original(int(u.path.split("/")[2]), w, c), "image/jpeg")
                if u.path == "/api/wb":
                    from . import geometry as G
                    c = G.clean(json.loads(q["c"][0])) if "c" in q and len(q["c"][0]) < 300 else None
                    return self._json(app.wb_pick(int(q["id"][0]), q.get("style", ["本色"])[0],
                                                  float(q.get("s", ["1"])[0]), c, float(q["x"][0]), float(q["y"][0])))
                if u.path == "/api/export/plans":
                    from .outfmt import FORMATS
                    return self._json(dict(app.export_plans().read(), downloads=str(app._downloads()), path_sep=os.sep,
                                           formats=[[k, v[0], v[2]] for k, v in FORMATS.items()]))
                if u.path == "/api/crop/suggest":
                    a = q.get("aspect", [""])[0]
                    return self._json(app.crop_suggest(int(q["id"][0]), float(a) if a else None))
                if u.path == "/api/quiz":
                    return self._json(app.quiz_questions(q["project"][0], int(q.get("n", ["8"])[0])))
                if u.path.startswith("/qcrop/"):
                    sid = int(u.path.split("/")[2])
                    x, y, w, h = (float(q[k][0]) for k in "xywh")
                    return self._send(200, app.quiz_crop(sid, x, y, w, h), "image/jpeg")
                if u.path.startswith("/crop/"):
                    ref = int(q["ref"][0]) if "ref" in q else None
                    return self._send(200, app.crop(int(u.path.split("/")[2]), ref), "image/jpeg")
                self._json({"error": "not found"}, 404)
            except Exception as e:
                self._json({"error": str(e)}, 500)

        def do_POST(self):
            if not self._local_only():
                return
            # 只接受 JSON：其他网站的普通表单无法不经预检就发这种请求（防 CSRF）
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self._json({"error": "json only"}, 415)
            u = urlparse(self.path)
            n = int(self.headers.get("Content-Length", 0))
            b = json.loads(self.rfile.read(n) or b"{}")
            try:
                if u.path == "/api/toggle":
                    return self._json(dict(selected=app.toggle(b["project"], int(b["id"]), bool(b["on"]))))
                if u.path == "/api/quiz":
                    return self._json(app.quiz_submit(b["answers"]))
                if u.path.startswith("/api/profile/") or u.path.startswith("/api/style/"):
                    from .sharing import import_profile, save_style, style_code, style_from_code
                    try:
                        act = u.path.rsplit("/", 1)[1]
                        ro = app.profile.settings.get("read_only")
                        if ro and (act in ("new_slot", "learning", "import_code") or
                                   (act == "import_file" and not str(b.get("path", "")).strip().strip('"').lower().endswith(".paprofile"))):
                            raise ValueError("这是只读的参考档案：请先切换到你自己的档案再导入风格")
                        if act == "switch":
                            app.switch_profile(b["name"])
                        elif act == "create":
                            from .prefs import list_profiles
                            name = str(b["name"]).strip()[:30]
                            if not name or name in list_profiles(app.cfg.profiles):
                                raise ValueError("名字不能为空，也不能和已有档案重名")
                            app.switch_profile(name)
                        elif act == "new_slot":
                            app.profile.new_slot(b.get("name") or None)
                            app._base_cache.clear()
                        elif act == "use_slot":
                            app.profile.use_slot(b["name"])
                            app._base_cache.clear()
                        elif act == "code":
                            return self._json({"code": style_code(app.find_style(b["name"]))})
                        elif act == "import_code":
                            return self._json({"name": save_style(app.profile, style_from_code(b["code"]))})
                        elif act == "import_file":
                            p = Path(str(b["path"]).strip().strip('"'))
                            if p.suffix.lower() == ".cube":
                                from .styles import load_cube
                                return self._json({"name": save_style(app.profile, load_cube(p))})
                            if p.suffix.lower() == ".xmp":
                                from .styles import load_lightroom_preset
                                return self._json({"name": save_style(app.profile, load_lightroom_preset(p))})
                            if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".heic", ".tif", ".tiff"):
                                from .reference import style_from_reference
                                im = load_preview(str(p), 800)
                                return self._json({"name": save_style(app.profile, style_from_reference(im, p.stem + " 仿色"))})
                            if p.suffix.lower() == ".paprofile":
                                prof = import_profile(p.read_bytes(), app.cfg.profiles)
                                return self._json({"name": prof.name, "profile": True})
                            raise ValueError("支持 .cube（LUT）、.xmp（Lightroom 预设）、照片（参考图仿色）和 .paprofile（档案）")
                        elif act == "learning":
                            s = app.profile.settings
                            s["learning"] = bool(b["on"])
                            app.profile.save_settings(s)
                        else:
                            return self._json({"error": "not found"}, 404)
                        return self._json(app.profile_info())
                    except (ValueError, KeyError, OSError) as e:
                        return self._json({"error": str(e)}, 400)
                if u.path == "/api/migrate":
                    try:
                        return self._json({"job": app.start_migrate(b["cards"], b["finals"], bool(b.get("color", True)))})
                    except ValueError as e:
                        return self._json({"error": str(e)}, 400)
                if u.path == "/api/nine":
                    return self._json({"job": app.start_nine(b["project"], int(b.get("n", 9)), bool(b.get("unify", True)),
                                                             str(b.get("style", "本色")), float(b.get("strength", 1.0)))})
                if u.path == "/api/export":
                    try:
                        more = {k: str(b[k]) for k in ("fmt", "originals", "artist", "copyright", "sharpen", "prefix")
                                if k in b}
                        jid = app.start_export(
                            b["project"], b["folder"], bool(b.get("xmp", True)), b.get("nine"), b.get("version"),
                            size=int(b.get("size", 3000)), quality=int(b.get("quality", 95)),
                            naming=str(b.get("naming", "stem")), ids=b.get("ids"), **more)
                        if isinstance(b.get("plan"), dict):
                            app.export_plans().set_last(b["plan"])      # 记住这次的设置，下次问要不要照用
                        return self._json({"job": jid})
                    except ValueError as e:
                        return self._json({"error": str(e)}, 400)
                if u.path == "/api/export/plans":
                    P = app.export_plans()
                    try:
                        if b.get("action") == "save":
                            P.save(str(b.get("name", "")), b.get("plan") or {})
                        elif b.get("action") == "delete":
                            P.delete(str(b.get("name", "")))
                    except ValueError as e:
                        return self._json({"error": str(e)}, 400)
                    return self._json(P.read())
                if u.path == "/api/pickdir":
                    from .exportplan import pick_folder
                    try:
                        return self._json({"path": pick_folder(str(b.get("start", "")))})
                    except RuntimeError as e:
                        return self._json({"error": str(e)}, 500)
                if u.path == "/api/reveal":
                    # 只打开「导出任务」自己的文件夹，不接受任意路径
                    job = app.jobs.get(str(b.get("job")))
                    if type(job).__name__ != "ExportJob" or job.state.get("stage") != "完成":
                        return self._json({"error": "找不到这次导出"}, 404)
                    import subprocess
                    import sys
                    folder = str(job.folder)
                    # 打开目录的外壳命令随平台而异。
                    if sys.platform == "win32":
                        os.startfile(folder)
                    else:
                        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", folder])
                    return self._json({"ok": True})
                if u.path == "/api/import":
                    try:
                        return self._json({"job": app.start_import(b["folder"], bool(b.get("by_shoot_date")))})
                    except ValueError as e:
                        return self._json({"error": str(e)}, 400)
                if u.path == "/api/look/choose":
                    # 风格本身不学习，只记下「这张照片选了哪个风格、多浓」
                    from . import geometry as G
                    ed = dict(style=str(b["style"]), strength=float(b.get("strength", 1.0)), tweak=_clean_ops(b.get("tweak")))
                    if b.get("log", True):          # 拖滑块时的自动保存不记录，离开这张时记一次
                        app.profile.log("style_choice", shot=int(b["shot"]), **ed)
                    c = G.clean(b.get("crop"))
                    if c:
                        ed["crop"] = c
                    if b.get("project"):
                        from . import versions as V
                        with _LOCK:                     # 写进当前调色版本，其他版本不受影响
                            rec = app.projects.get(b["project"])
                            V.set_edit(rec, int(b["shot"]), ed)
                            app.projects.save(rec)
                    return self._json({"ok": True})
                if u.path.startswith("/api/version/"):
                    from . import versions as V
                    act = u.path.rsplit("/", 1)[1]
                    try:
                        with _LOCK:
                            rec = app.projects.get(b["project"])
                            if act == "create":
                                V.create(rec, str(b.get("name", "")), str(b.get("style", "本色")),
                                         float(b.get("strength", 1.0)), b.get("copy_from"))
                            elif act == "switch":
                                V.switch(rec, str(b["id"]))
                            elif act == "rename":
                                V.rename(rec, str(b["id"]), str(b.get("name", "")))
                            elif act == "delete":
                                V.delete(rec, str(b["id"]))
                            else:
                                return self._json({"error": "not found"}, 404)
                            app.projects.save(rec)
                        return self._json(dict(versions=[dict(id=v["id"], name=v["name"]) for v in rec["versions"]],
                                               active=rec["active_version"]))
                    except (KeyError, ValueError) as e:
                        return self._json({"error": str(e)}, 400)
                if u.path == "/api/sync":
                    from .intent import SyncJob
                    job = SyncJob(app, b["project"], int(b["src"]), [int(x) for x in b.get("targets", [])],
                                  bool(b.get("adapt"))).start()
                    jid = "y" + str(int(time.time() * 1000))
                    app.jobs[jid] = job
                    return self._json({"job": jid})
                if u.path == "/api/tweak":
                    from .tweak import merge, parse
                    ops, ok, bad = parse(str(b.get("text", ""))[:200])
                    app.profile.log("tweak", shot=b.get("shot"), text=str(b.get("text", ""))[:200], understood=ok)
                    return self._json(dict(ops=merge(_clean_ops(b.get("ops")), ops), understood=ok, unknown=bad))
                if u.path == "/api/rename":
                    app.projects.rename(b["id"], b["name"])
                    return self._json({"ok": True})
                if u.path == "/api/settings":
                    s = app.profile.settings
                    s.update({k: v for k, v in b.items() if k in ("experience", "learning", "two_layer_presets")})
                    app.profile.save_settings(s)
                    return self._json(s)
                if u.path == "/api/learn":
                    from .learn import update_from_events
                    return self._json(dict(message=update_from_events(app)))
                self._json({"error": "not found"}, 404)
            except Exception as e:
                self._json({"error": str(e)}, 500)
    return H


def serve(cfg, profile="default", port=8765, log=print):
    app = App(cfg, profile)
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app))
    log(f"选片界面：http://127.0.0.1:{port}  （档案：{profile}，按 Ctrl+C 退出）")
    srv.serve_forever()
