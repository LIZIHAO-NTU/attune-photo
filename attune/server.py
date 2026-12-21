"""本地选片界面（只监听 127.0.0.1）。

  attune serve [--profile 名字] [--port 8765]
  attune new-project --tag <来源标签> [--day 2026-12-13]

界面里的每一次增删都会写进当前用户的偏好档案（可在设置里关闭学习）。
"""
from __future__ import annotations

import io
import json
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

_TWEAK_KEYS = {"temp": 1, "tint": 1, "exposure": 2, "contrast": 1, "blacks": 2, "whites": 2, "highlights": 1,
               "shadows": 1, "vibrance": 1, "saturation": 1, "fade": 0.2, "grain": 1, "vignette": 1}


def _clean_ops(o) -> dict:
    """自然语言微调的参数：只收白名单里的键，数值限幅。"""
    from .styles import HSL_BANDS
    out = {}
    if not isinstance(o, dict):
        return out
    for k, lim in _TWEAK_KEYS.items():
        v = o.get(k)
        if isinstance(v, (int, float)) and v == v:
            out[k] = max(-lim, min(lim, float(v)))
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

    def start_export(self, pid: str, folder: str, xmp: bool, nine: str | None = None, version: str | None = None) -> str:
        from .exporter import ExportJob
        ids = overrides = None
        if nine:
            nj = self.jobs[nine]
            st = nj.state
            ids = st["ids"]
            overrides = {sid: dict(style=nj.style, strength=nj.strength, delta=st["deltas"][str(sid)],
                                   name=f"{k + 1:02d}") for k, sid in enumerate(ids)}
            self.profile.log("nine", project=pid, ids=ids, unify=nj.unify_tone, style=nj.style)
        job = ExportJob(self, pid, folder, xmp=xmp, ids=ids, overrides=overrides, version=version).start()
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
                    edits=V.get(rec)["edits"], version_default=V.get(rec)["default"])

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

    def look(self, sid: int, style: str, strength: float, size: int = 1400, tweak: dict | None = None) -> bytes:
        from .styles import apply, apply_ops
        x = self.base_render(sid, size)
        if style and style != "本色":
            x = apply(x, self.find_style(style), strength)
        if tweak:
            x = apply_ops(x, tweak)
        buf = io.BytesIO()
        Image.fromarray(np.rint(x * 255).astype(np.uint8)).save(buf, "JPEG", quality=90)
        return buf.getvalue()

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
[data-theme="light"]{--bg:#f6f5f2;--card:#ffffff;--panel:#efede8;--hd:#f6f5f2ee;--btn:#ffffff;--line:#d8d4cc;--box:#ffffff;--input:#ffffff;
 --fg:#1d1c1a;--mut:#5f5b55;--accent:#2f5bd3;--on-acc:#ffffff;--tab-on:#dfe6fb;--tab-on-line:#9fb3ee;--strip:#2a2723;--hole:#5a554d;--img:#e9e6e0;--why:#3d3a36;
 --pick:#1f8a4c;--near:#b8790f;--rej:#c03b3b;--sel:#2f5bd3}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.5 system-ui,"Microsoft YaHei",sans-serif;transition:background .2s,color .2s}
header{position:sticky;top:0;z-index:5;background:var(--hd);backdrop-filter:blur(6px);padding:10px 16px;display:flex;gap:12px;align-items:center;border-bottom:1px solid var(--line)}
header h1{font-size:16px;margin:0 8px 0 0}button,.tab{background:var(--btn);color:var(--fg);border:1px solid var(--line);border-radius:8px;padding:5px 10px;cursor:pointer}
.tab.on{background:var(--tab-on);border-color:var(--tab-on-line)}.grow{flex:1}.mut{color:var(--mut)}
button.primary{background:var(--accent);color:var(--on-acc);border-color:transparent;font-weight:600}
input,select{background:var(--input);color:var(--fg);border:1px solid var(--line);border-radius:6px}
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
.theme{display:flex;gap:3px;padding:3px;border-radius:18px;background:var(--panel);border:1px solid var(--line);align-items:center}
.theme button{border:none;border-radius:14px;padding:3px 10px;background:transparent;display:flex;gap:6px;align-items:center;font-size:12px}
.theme button.on{background:var(--accent);color:var(--on-acc)}.theme i{width:10px;height:10px;border-radius:5px;border:1px solid var(--line);display:inline-block}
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
</style></head><body>
<div id="app"></div>
<div class="modal" id="m"><div class="box" id="mb"></div></div>
<script>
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
 keys:`<h2>快捷键</h2><p>← → 移动 · 空格 选中/取消 · C 放大对比当前组 · G 调色 · ? 帮助</p>`,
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
const THEMES=[['film','胶片','#e8b46a'],['dark','暗色','#3a3d48'],['light','亮色','#ffffff']];
function curTheme(){return localStorage.getItem('theme')||(matchMedia('(prefers-color-scheme: light)').matches?'light':'film')}
function setTheme(t){localStorage.setItem('theme',t);document.documentElement.dataset.theme=t;document.querySelectorAll('.theme button').forEach(b=>{b.classList.toggle('on',b.dataset.t===t);b.setAttribute('aria-pressed',b.dataset.t===t)})}
const themeBar=()=>`<span class="theme" role="group" aria-label="界面配色" title="界面配色">${THEMES.map(([k,n,c])=>`<button data-t="${k}" class="${curTheme()===k?'on':''}" aria-pressed="${curTheme()===k}" onclick="setTheme('${k}')"><i style="background:${c}"></i>${n}</button>`).join('')}</span>`;
let HOME=null, HQ='';
async function home(){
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
 <p>把照片文件夹的路径粘贴到这里（在资源管理器里选中文件夹，按 Ctrl+Shift+C 复制路径）。</p>
 <p><input id="impP" style="width:min(70vw,640px);padding:6px;border-radius:6px" placeholder="例如 D:\\照片\\2026-12-21"></p>
 <p><label><input type="checkbox" id="impD"> 用拍摄日期命名项目（默认用今天的导入日期）</label></p>
 <p class="mut">只分析你选的这个文件夹，不会扫描其他地方，也不会改动、移动原图。</p>
 <p id="impMsg" class="mut"></p><p><button onclick="impGo()">开始导入</button> <button onclick="closeM()">取消</button></p>`;$('#m').classList.add('on');$('#impP').focus()}
async function impGo(){const r=await api('/api/import',{folder:$('#impP').value,by_shoot_date:$('#impD').checked});
 if(r.error){$('#impMsg').textContent=r.error;return}
 const poll=async()=>{const s=await api('/api/import/status?job='+r.job);
  if(s.stage==='完成'){closeM();openP(s.project);return}
  if(s.stage==='出错'){$('#mb').innerHTML=`<h2>导入没有完成</h2><p>${esc(s.error)}</p><p><button onclick="closeM()">知道了</button></p>`;return}
  $('#mb').innerHTML=`<h2>正在导入…</h2><p>${esc(s.stage)}${s.total?`：${s.done} / ${s.total}`:''}</p><p class="mut">第一次分析每张照片要一点时间，之后会很快。</p>`;setTimeout(poll,800)};poll()}
function expOpen(){$('#mb').innerHTML=`<h2>导出已选的 ${P.selected.length} 张</h2>
 <p>导出到这个文件夹（没有会自动新建）：</p>
 <p><input id="expP" style="width:min(70vw,640px);padding:6px;border-radius:6px" placeholder="例如 D:\\导出\\${esc(P.name)}"></p>
 <p><label><input type="checkbox" id="expX" checked> 同时写 .xmp 星级文件（Lightroom 可以直接读）</label></p>
 ${P.versions.length>1?`<p>导出哪组调色：<select id="expV" style="border-radius:6px;padding:4px">${P.versions.map(v=>`<option value="${v.id}" ${v.id===P.active_version?'selected':''}>${esc(v.name)}</option>`).join('')}</select></p>`:''}
 <p class="mut">按这组调色导出：调过的照片按你的调整，没调过的按这组的默认（「本色」）。导出的照片不带位置信息，原图不会被改动。</p>
 <p id="expMsg" class="mut"></p><p><button onclick="expGo()">开始导出</button> <button onclick="closeM()">取消</button></p>`;$('#m').classList.add('on')}
async function expGo(){const r=await api('/api/export',{project:P.id,folder:$('#expP').value,xmp:$('#expX').checked,version:$('#expV')?$('#expV').value:null});
 if(r.error){$('#expMsg').textContent=r.error;return}
 const poll=async()=>{const s=await api('/api/import/status?job='+r.job);
  if(s.stage==='完成'){$('#mb').innerHTML=`<h2>导出完成</h2><p>${s.done} 张已保存到 ${esc(s.folder)}</p><p><button onclick="closeM()">好</button></p>`;return}
  if(s.stage==='出错'){$('#mb').innerHTML=`<h2>导出没有完成</h2><p>${esc(s.error)}</p><p><button onclick="closeM()">知道了</button></p>`;return}
  $('#mb').innerHTML=`<h2>正在导出…</h2><p>${s.done} / ${s.total}</p>`;setTimeout(poll,800)};poll()}
function migOpen(){$('#mb').innerHTML=`<h2>从老照片学习 <span class="q" onclick="modal(HELP.migrate)">?</span></h2>
 <p>如果你以前就有「相机原片」和「修好的成片」，指给我这两个文件夹，就能直接学到你的选片和调色习惯，不用从零做题。</p>
 <p>原片文件夹（存储卡备份，RAW 或 JPG）：<br>${inp('mgC','例如 D:\\\\相机备份\\\\2025')}</p>
 <p>成片文件夹（你导出的成片）：<br>${inp('mgF','例如 D:\\\\作品\\\\2025')}</p>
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
   <p>导出到：${inp('nF','一个新的文件夹，例如 D:\\\\导出\\\\九图')} <button onclick="nineExp()">导出这组（01–${String(s.ids.length).padStart(2,'0')}）</button></p><p id="nMsg" class="mut"></p>`;return}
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
 const sel=new Set(P.selected),G=groups();
 const cnt=k=>P.items.filter(i=>i.status===k).length;
 let h=`<header><button onclick="home()">← 项目</button><h1>${esc(P.name)}</h1>
 <span class="tab ${filter==='all'?'on':''}" onclick="setF('all')">全部 ${P.items.length}</span>
 <span class="tab ${filter==='pick'?'on':''}" onclick="setF('pick')">推荐 ${cnt('pick')}</span>
 <span class="tab ${filter==='near'?'on':''}" onclick="setF('near')">差一点入选 ${cnt('near')}</span>
 <span class="tab ${filter==='reject'?'on':''}" onclick="setF('reject')">技术问题 ${cnt('reject')}</span>
 <span class="tab ${filter==='sel'?'on':''}" onclick="setF('sel')">已选 ${sel.size}</span>
 <span class="q" title="这些标签是什么意思？" onclick="modal(HELP.status)">?</span><span class="grow"></span>
 <span class="mut" title="同一个项目可以有好几组调色，互不覆盖">调色版本</span>${P.versions.map(v=>`<span class="tab ${v.id===P.active_version?'on':''}" onclick="verAct('switch',{id:'${v.id}'})" ondblclick="verRen('${v.id}',${esc(JSON.stringify(v.name))})">${esc(v.name)}</span>`).join('')}<span class="tab" title="新建一组调色（不会覆盖现在这组）" onclick="verNew()">＋</span><span class="q" onclick="modal(HELP.versions)">?</span>
 <button onclick="reviewOpen()" title="这次拍摄的客观小结，想看再点">拍摄复盘</button><button onclick="nineOpen()">九图</button><button onclick="expOpen()">导出已选</button><button onclick="quizStart()">构图小测</button><button onclick="learn()">用我的增删更新偏好</button><span class="q" onclick="modal(HELP.keys)">⌨</span>${themeBar()}</header>`;
 let k=0;
 for(const g of G){const vis=g.filter(visible); if(!vis.length)continue;
  h+=`<div class="group"><div class="ghead">第 ${g[0].group+1} 组 · ${g.length} 张 · ${g[0].time||''}
  ${g.length>1?`<button onclick="cmp(${g[0].group})">放大对比</button><span class="q" onclick="modal(HELP.compare)">?</span>`:''}</div><div class="row">`;
  for(const it of vis){const b={pick:'推荐',near:'差一点入选',reject:'技术问题'}[it.status];
   h+=`<div class="card ${sel.has(it.id)?'sel':''}" data-k="${k++}" data-id="${it.id}" onclick="tog(${it.id})" title="${it.name}">
   <img loading="lazy" src="/thumb/${it.id}?s=440">${b?`<span class="badge b-${it.status}">${b}</span>`:''}<span class="chk">${sel.has(it.id)?'✓':''}</span><span class="lk${P.edited.includes(it.id)?' on':''}" title="${P.edited.includes(it.id)?'这组里已调过':'调色'}（G）" onclick="event.stopPropagation();lookOpen(${it.id})">调色</span>
   <div class="info">${it.name} · ${it.exif}${it.raw?' · RAW':''}<div class="why">${(it.reasons||[]).join('；')}</div></div></div>`}
  h+='</div></div>'}
 $('#app').innerHTML=h; mark()}
function setF(f){filter=f;render()}
async function verAct(act,body){const r=await api('/api/version/'+act,Object.assign({project:P.id},body));if(r.error)return modal(`<p>${esc(r.error)}</p>`);openP(P.id)}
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
let L=null;
async function lookOpen(id){if(!window.STY)window.STY=await api('/api/styles');
 const s=P.settings||{};const e=(P.edits||{})[id]||P.version_default||{};
 L={id,style:e.style||'本色',s:e.strength??1,t:e.tweak||{},said:[],unk:[],tip:s.experience!=='expert'&&!localStorage.getItem('seen_look')};localStorage.setItem('seen_look',1);
 L.hint=await api('/api/style_hint?id='+id);lookShow()}
function lookShow(){const it=P.items.find(i=>i.id===L.id);
 $('#mb').innerHTML=`<h2>调色 · ${esc(it.name)} <span class="q" onclick="L.tip=!L.tip;lookShow()">?</span></h2>
 ${L.tip?`<div class="mut" style="max-width:820px">${HELP.look.replace(/<h2>.*?<\/h2>/,'')}</div>`:''}
 <img id="limg" style="max-width:min(86vw,1200px);max-height:${L.tip?46:60}vh;display:block;margin:auto;border-radius:6px" src="/look/${L.id}?style=${encodeURIComponent(L.style)}&s=${L.s}${Object.keys(L.t).length?'&t='+encodeURIComponent(JSON.stringify(L.t)):''}">
 <p style="text-align:center;margin:.5em 0"><button id="lorig" title="按住看原片（相机直出），松开回到现在的效果；也可以按住 \\ 键" onpointerdown="origShow(true)" onpointerup="origShow(false)" onpointerleave="origShow(false)">按住看原片</button> <span class="mut" id="lstate" style="font-size:12px"></span></p>
 <p style="max-width:none">${STY.map(s=>`<span class="tab ${s.name===L.style?'on':''}" title="${esc(s.note)}" onclick="L.style=${esc(JSON.stringify(s.name))};lookShow()">${esc(s.name)}</span>`).join(' ')}</p>
 <p><input id="ltw" style="width:min(50vw,420px);padding:5px;border-radius:6px" placeholder="用一句话微调，例如：再暖一点、天空更蓝、别那么灰" onkeydown="if(event.key==='Enter')lookTweak()">
  <button onclick="lookTweak()">试试</button>${L.said.length?` <button onclick="L.t={};L.said=[];L.unk=[];lookShow()">撤销微调</button>`:''}</p>
 ${L.said.length||L.unk.length?`<p class="mut">${L.said.length?'已调整：'+esc(L.said.join('、')):''}${L.unk.length?`　没听懂：${esc(L.unk.join('、'))}（可以换个说法，比如「更亮」「更冷」「反差大一点」）`:''}</p>`:''}
 ${L.style!=='本色'?`<p>强度 <input type="range" min="0" max="150" value="${Math.round(L.s*100)}" oninput="this.nextElementSibling.textContent=this.value+'%'" onchange="L.s=this.value/100;lookShow()"> <span>${Math.round(L.s*100)}%</span></p>`:''}
 <p class="mut">${esc((STY.find(s=>s.name===L.style)||{}).note||'')}</p>
 ${(L.hint&&L.hint.length)?`<p class="mut">类似的画面你常用：${L.hint.slice(0,2).map(h=>`<a href="#" onclick="L.style=${esc(JSON.stringify(h.style))};L.s=${h.strength.toFixed(2)};lookShow();return false">${esc(h.style)}（${Math.round(h.share*100)}%，强度 ${Math.round(h.strength*100)}%）</a>`).join('、')}</p>`:''}
 <p><button onclick="lookChoose()">就用这个</button> <button onclick="lookSync()" title="把这张的风格、强度和微调同步到其他已选照片">同步到已选的 ${P.selected.filter(i=>i!==L.id).length} 张</button> <label class="mut" title="实验功能：按每张照片自己的亮度和颜色重新计算调整量"><input type="checkbox" id="lad"> 按每张适配（实验）</label> <span class="q" onclick="modal(HELP.sync)">?</span> <button onclick="closeM()">关闭</button></p>
 ${filmstrip()}`;$('#m').classList.add('on');const c=document.querySelector('.fs .cur');c&&c.scrollIntoView({block:'nearest',inline:'center'})}
function lookList(){return P.items.filter(visible)}
function filmstrip(){const its=lookList();if(its.length<2)return '';
 return `<div class="fs" aria-label="胶片条：点一张换过去，也可以按 ← →">${its.map(i=>`<img loading="lazy" src="/thumb/${i.id}?s=200" title="${esc(i.name)}" class="${i.id===L.id?'cur':''} ${P.selected.includes(i.id)?'sel':''}" onclick="lookOpen(${i.id})">`).join('')}</div>`}
function lookStep(d){const its=lookList();const k=its.findIndex(i=>i.id===L.id);const n=its[k+d];if(n)lookOpen(n.id)}
function origShow(on){const im=$('#limg');if(!im||!L)return;
 if(on){if(!im.dataset.cur)im.dataset.cur=im.src;im.src='/thumb/'+L.id+'?s=1400';$('#lstate').textContent='正在看：原片（相机直出）'}
 else if(im.dataset.cur){im.src=im.dataset.cur;delete im.dataset.cur;$('#lstate').textContent=''}}
document.addEventListener('keydown',e=>{if(e.key==='\\'&&L&&$('#limg')&&$('#m').classList.contains('on')&&e.target.tagName!=='INPUT'){e.preventDefault();origShow(true)}});
document.addEventListener('keyup',e=>{if(e.key==='\\')origShow(false)});
document.addEventListener('keydown',e=>{if(!(L&&$('#limg')&&$('#m').classList.contains('on'))||e.target.tagName==='INPUT')return;
 if(e.key==='ArrowRight'){e.preventDefault();lookStep(1)}else if(e.key==='ArrowLeft'){e.preventDefault();lookStep(-1)}});
async function lookChoose(){await api('/api/look/choose',{project:P&&P.id,shot:L.id,style:L.style,strength:L.s,tweak:L.t});closeM();openP(P.id)}
async function lookSync(){const tg=P.selected.filter(i=>i!==L.id);if(!tg.length)return modal('<p>先在总览里选中要同步的照片。</p>');
 await api('/api/look/choose',{project:P.id,shot:L.id,style:L.style,strength:L.s,tweak:L.t});
 const r=await api('/api/sync',{project:P.id,src:L.id,targets:tg,adapt:!!($('#lad')&&$('#lad').checked)});
 const poll=async()=>{const s=await api('/api/import/status?job='+r.job);
  const said=s.said&&s.said.length?`<p>我理解你想要：<b>${esc(s.said.join('、'))}</b></p>`:'';
  if(s.stage==='完成'){$('#mb').innerHTML=`<h2>同步好了</h2>${said}<p>${s.done} 张已同步。每张都可以再单独打开微调。</p><p><button onclick="closeM();openP(P.id)">好</button></p>`;return}
  if(s.stage==='出错'){$('#mb').innerHTML=`<h2>没有完成</h2><p>${esc(s.error)}</p><p><button onclick="closeM()">知道了</button></p>`;return}
  $('#mb').innerHTML=`<h2>同步中…</h2>${said}<p>${s.done} / ${s.total}</p>`;setTimeout(poll,600)};poll()}
async function lookTweak(){const v=$('#ltw').value.trim();if(!v)return;const r=await api('/api/tweak',{text:v,ops:L.t,shot:L.id});
 L.t=r.ops;L.said=L.said.concat(r.understood);L.unk=r.unknown;lookShow()}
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
 const cs=[...document.querySelectorAll('.card')];if(e.key==='ArrowRight'){focusIdx=Math.min(cs.length-1,focusIdx+1)}else if(e.key==='ArrowLeft'){focusIdx=Math.max(0,focusIdx-1)}
 else if(e.key===' '){e.preventDefault();const c=cs[focusIdx];if(c)tog(+c.dataset.id);return}else if(e.key==='c'||e.key==='C'){const c=cs[focusIdx];if(c){const it=P.items.find(i=>i.id==c.dataset.id);cmp(it.group)}return}
 else if(e.key==='g'||e.key==='G'){const c=cs[focusIdx];if(c)lookOpen(+c.dataset.id);return}
 else if(e.key==='?'){modal(HELP.status);return}else return; mark();cs[focusIdx]&&cs[focusIdx].scrollIntoView({block:'nearest'})});
home();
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
                    sid = int(u.path.split("/")[2])
                    t = _clean_ops(json.loads(q["t"][0])) if "t" in q and len(q["t"][0]) < 2000 else {}
                    return self._send(200, app.look(sid, q.get("style", ["本色"])[0], float(q.get("s", ["1"])[0]),
                                                    int(q.get("w", ["1400"])[0]), t), "image/jpeg")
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
                        return self._json({"job": app.start_export(b["project"], b["folder"], bool(b.get("xmp", True)),
                                                                   b.get("nine"), b.get("version"))})
                    except ValueError as e:
                        return self._json({"error": str(e)}, 400)
                if u.path == "/api/import":
                    try:
                        return self._json({"job": app.start_import(b["folder"], bool(b.get("by_shoot_date")))})
                    except ValueError as e:
                        return self._json({"error": str(e)}, 400)
                if u.path == "/api/look/choose":
                    # 风格本身不学习，只记下「这张照片选了哪个风格、多浓」
                    ed = dict(style=str(b["style"]), strength=float(b.get("strength", 1.0)), tweak=_clean_ops(b.get("tweak")))
                    app.profile.log("style_choice", shot=int(b["shot"]), **ed)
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
