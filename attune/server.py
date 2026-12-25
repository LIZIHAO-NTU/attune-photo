"""本地选片界面（只监听 127.0.0.1）。

  attune serve [--profile 名字] [--port 8765]
  attune new-project --tag <来源标签> [--day 2026-12-13]

界面里的每一次增删都会写进当前用户的偏好档案（可在设置里关闭学习）。
"""
from __future__ import annotations

import io
import json
import os
import re
import threading
import time
from copy import copy
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import parse_qs, unquote, urlparse
from uuid import uuid4

import numpy as np
from PIL import Image

from . import i18n
from .i18n import source, t
from .catalog import Catalog, file_stamp
from .cull import Pick, cull
from .imageio import OriginalMissing, load_preview
from .prefs import Profile, ReadOnlyProfile
from .projects import Projects, in_shot_order, require_shots

# 嵌套时依次取目录库、项目、档案锁。任务登记和缓存各自单独加锁，锁内不启动线程或渲染。
_MAX_JOBS = 200
_CACHE_LOCK = threading.Lock()
NOISY_ISO, NOISY_COLOR = 3200, 0.3        # 感光度从多高开始自动压颜色噪点，压多少
_WEB_DIR = Path(__file__).with_name("web")
_WEB_TYPES = {".html": "text/html", ".css": "text/css", ".js": "text/javascript",
              ".svg": "image/svg+xml"}

_TWEAK_KEYS = {"temp": 5, "tint": 4, "exposure": 2, "contrast": 1, "black": 2, "whites": 2, "highlights": 1,
               "shadows": 1, "vibrance": 1, "saturation": 1, "fade": 0.2, "grain": 1, "vignette": 1,
               "texture": 1, "clarity": 1, "dehaze": 1, "sharpen": 1, "denoise": 1, "denoise_color": 1, "ai_denoise": 1, "protect_off": 1, "fill": 2,
               "defringe": 1, "defringe_green": 1, "sharpen_mask": 1, "skyglow": 1}
# fill、denoise_color 存的是在自动值上加减多少，可以是负的
_NONNEG = {"fade", "grain", "sharpen", "sharpen_mask", "denoise", "ai_denoise", "defringe", "defringe_green", "skyglow", "protect_off"}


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
    from .styles import HSL_BANDS, renamed
    out = {}
    if not isinstance(o, dict):
        return out
    o = renamed(o)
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


def _shutter(t) -> str:
    """快门速度：1 秒以上直接写秒数（2s、0.8s 写成 1/1s 不对），1 秒以下写成 1/N s。"""
    if not t:
        return "?s"
    if t >= 0.75:
        return f"{t:g}s" if t == round(t, 1) else f"{t:.1f}s"
    return f"1/{round(1 / t)}s"


def _safe_name(name: str) -> str:
    from .exporter import _safe
    return _safe(name)


LIVE_SIZE = 1000            # 正在拖滑块时的画面长边：小一点才跟得上手，手一停就换回清晰的
MID_CACHE_PX = 8_000_000       # 修图页自动换上的清晰图（长边 2780）
MASK_CACHE_PX = 3_000_000      # 只缓存预览大小的蒙版结果


def _trim(cache: dict, count: int, size):
    """缓存只留最近几张，加起来不超过约 600 MB。最新的一张总会留着。"""
    total = sum(map(size, cache.values()))
    while len(cache) > 1 and (len(cache) > count or total > 6e8):
        total -= size(cache.pop(next(iter(cache))))


def _view_size(q) -> int:
    """看图的尺寸。w=full 是照片的真实像素；内存不够时退回 3200，免得电脑卡住。"""
    w = q.get("w", ["1400"])[0]
    if w == "full":
        from .exporter import free_memory
        return 20000 if free_memory() > 3 else 3200
    return max(200, min(3200, int(w)))


def job_app(app):
    """任务共享数据库、项目和缓存，但保留启动时的档案对象和档位。"""
    ctx = copy(app)
    if isinstance(ctx, App):
        ctx._job_slot = ctx.active_slot()
    return ctx


def _no_constant(name):
    raise ValueError(name)            # NaN、Infinity 存进项目以后，页面就读不出这个项目了


def _after_export(app, rec, ids, job):
    """导出成功以后：选片偏好直接在后台更新；「本色」要读原片、花时间，只算好该不该问，由界面问用户。"""
    s = app.profile.settings
    if s.get("read_only") or not s.get("learning", True):
        return
    from . import color_learn, feedback
    try:
        if job.fmt != "none":
            color_learn.queue(app, rec, ids, job.version)
            job.state.update(color=color_learn.offer(app))
        job.state.update(learn=app.start_learn())
    except Exception as e:                     # 学习出问题不能算导出失败
        feedback.note(e, "learn")


class App:
    _job_slot = None

    def __init__(self, cfg, profile: str | None = None):
        """profile 不指定时，打开上次用的档案。"""
        from .prefs import last_profile
        self.cfg = cfg
        self.cat = Catalog(cfg.catalog)
        self.cat.db.execute("PRAGMA query_only=0")
        self.profile = Profile(cfg.profiles, profile or last_profile(cfg.data, cfg.profiles))
        self.projects = Projects(cfg.data)
        from .color_learn import before_new_tone
        self._old_tone = before_new_tone(cfg.data, cfg.profiles, self.projects)
        self._old_jpg = before_new_tone(cfg.data, cfg.profiles, self.projects, "old_jpg.json")
        self._old_glow = before_new_tone(cfg.data, cfg.profiles, self.projects, "old_glow.json")
        self._old_base = before_new_tone(cfg.data, cfg.profiles, self.projects, "old_base.json")
        self._old_light = before_new_tone(cfg.data, cfg.profiles, self.projects, "old_light.json")
        self.jobs = {}
        self._jobs_lock = threading.Lock()
        from . import orient
        orient.load(cfg.data)
        self.thumbs = cfg.data / "thumbs"
        self.thumbs.mkdir(exist_ok=True)
        self._base_cache = {}
        self._auto_ops = {}
        self._noise_cache = {}
        self._extras, self._fill_cache = {}, {}
        self._lens_states = {}
        self._drafts = {}
        self._heal_cache = {}
        self._mask_cache = {}
        from . import lensdb
        lensdb.use(cfg.data / "lensfun")
        from . import ai_denoise
        ai_denoise.use(cfg.data)
        self._mask_big = None
        self._style_cache = self._style_mid = None
        self._finder = self._full_style = None
        from .people import People
        self.people = People(cfg.data)

    # ---------- 档案 / 风格 ----------
    def aside(self):
        """在后台替别的照片算预览用的分身：现成的缓存照样用，新算出来的不放回去，免得把正在调的这张挤掉。"""
        _ = self.finder                                # 先建好，分身共用同一个
        ctx = copy(self)
        with _CACHE_LOCK:
            for k in ("_base_cache", "_noise_cache", "_heal_cache", "_mask_cache", "_fill_cache"):
                setattr(ctx, k, dict(getattr(self, k)))
        return ctx

    def switch_profile(self, name: str, create=False):
        self.profile = Profile.create(self.cfg.profiles, name) if create else Profile(self.cfg.profiles, name)
        from .prefs import remember_profile
        remember_profile(self.cfg.data, self.profile.name)
        self.clear_base_cache()

    def old_tone(self, sid: int) -> bool:
        return int(sid) in self._old_tone

    def old_glow(self, sid: int) -> bool:
        return int(sid) in self._old_glow

    def old_base(self, sid: int) -> bool:
        return int(sid) in self._old_base

    def old_light(self, sid: int) -> bool:
        return int(sid) in self._old_light

    def keeps_original(self, s) -> bool:
        """默认保持原样的照片：没有 RAW，也不是自己合成的全景、HDR，改规则之前也没调过、导出过。"""
        from .benshe import is_merged
        return not s["raw"] and not is_merged(s["jpg"]) and int(s["id"]) not in self._old_jpg

    def active_slot(self):
        return self._job_slot or self.profile.settings.get("active_style") or "默认"

    def style_list(self, sid: int | None = None) -> list:
        """界面上列出的风格（不含本色），顺序和按钮一致。sid：这张照片用的配方，见 find_style。"""
        from .sharing import load_styles
        from dataclasses import replace

        from .styles import BUILTIN, before
        old = sid is not None and (self.old_light(sid) or self.old_base(sid))
        mine = load_styles(self.profile)
        own = {s.name: s for s in mine}
        out = [(before(s, self.old_base(sid)) if old else s, False) for s in BUILTIN if not s.group] + [(s, True) for s in mine if not s.hidden]
        # 以前用分享码导入过的同名风格还用自己那份：没删就在上面，不再列一个；删了的也按那份显示，和 find_style 一致
        return out + [(replace(own[s.name], note=s.note, group=s.group) if s.name in own else s, False)
                      for s in BUILTIN if s.group and (s.name not in own or own[s.name].hidden)]

    def style_sheet(self, sid: int, crop: dict | None = None, protect: bool = True) -> bytes:
        """这张照片套上每个风格的小图，从上到下拼成一张，第一格是本色。给风格按钮当背景。"""
        import cv2
        from . import geometry as G
        from . import people
        W, H = 168, 112
        base = self.base_render(sid, 1400)
        x = G.apply(base, crop)
        a = people.alpha_for(self.people_in(sid), base, crop, x.shape) if protect else None
        h, w = x.shape[:2]
        k = max(W / w, H / h)

        def cell(v):
            v = cv2.resize(v, (max(W, round(w * k)), max(H, round(h * k))), interpolation=cv2.INTER_AREA)
            top, left = (v.shape[0] - H) // 2, (v.shape[1] - W) // 2
            return np.ascontiguousarray(v[top:top + H, left:left + W], np.float32)
        x, a = cell(x), None if a is None else cell(a)
        cells = [x] + [people.apply(x.copy(), s, 1.0, a) for s, _ in self.style_list(sid)]
        buf = io.BytesIO()
        Image.fromarray(np.rint(np.clip(np.concatenate(cells), 0, 1) * 255).astype(np.uint8)).save(buf, "JPEG", quality=88)
        return buf.getvalue()

    def find_style(self, name: str, sid: int | None = None):
        """sid：给哪张照片用。「本色」换算法以前就调好的照片，内置风格也用当时的配方。"""
        from .sharing import load_styles
        from .styles import BUILTIN, RENAMED, before
        name = RENAMED.get(name, name)
        for s in [*(s for s in BUILTIN if not s.group), *load_styles(self.profile), *(s for s in BUILTIN if s.group)]:
            if s.name == name:
                return before(s, self.old_base(sid)) if sid is not None and (self.old_light(sid) or self.old_base(sid)) else s
        raise KeyError(name)

    def profile_info(self) -> dict:
        from .prefs import list_profiles, list_users
        from .sharing import load_styles
        profile = self.profile
        s = profile.settings
        from . import CHANNEL, __version__, feedback
        return dict(current=profile.name, profiles=list_profiles(self.cfg.profiles), users=list_users(self.cfg.profiles),
                    settings=s, channel=CHANNEL, version=__version__, github=feedback.GITHUB,
                    slots=profile.slots(), active_slot=s.get("active_style"), damaged=self._damaged(),
                    styles=[dict(name=x.name, note=x.note, source=x.source, lut=x.lut is not None)
                            for x in load_styles(profile) if not x.hidden])

    def _damaged(self) -> list[str]:
        """哪些学到的东西读不出来了（磁盘出错、写到一半断电）。软件照常能用，只是这几样按默认的来。"""
        from .color_learn import _model
        prof, out = self.profile, []
        if prof.damaged():
            out.append(t("选片偏好"))
        slot = self.active_slot()
        if (prof.slot_dir(slot) / "benshe_scene.npz").exists() and _model(prof, slot) is None:
            out.append(t("「本色」偏好"))
        if self._compose_pref()[1]:
            out.append(t("构图习惯"))
        return out

    # ---------- 后台任务 ----------
    def _prune_jobs(self, limit=_MAX_JOBS):
        """调用时持有任务锁。只淘汰已结束的任务，先删最早结束的。"""
        cutoff = time.monotonic() - 3600
        done = sorted((job.finished_at, jid) for jid, job in self.jobs.items() if job.finished_at is not None)
        for finished, jid in done:
            if finished >= cutoff and len(self.jobs) <= limit:
                break
            del self.jobs[jid]

    def get_job(self, jid):
        with self._jobs_lock:
            self._prune_jobs()
            return self.jobs.get(jid)

    def _start_job(self, job, exclusive=False):
        with self._jobs_lock:
            if exclusive and any(isinstance(j, type(job)) and j.finished_at is None for j in self.jobs.values()):
                raise ValueError(t("已经有一个迁移任务在进行中"))
            self._prune_jobs(_MAX_JOBS - 1)
            if len(self.jobs) >= _MAX_JOBS:
                raise ValueError(t("正在运行的任务太多，请等一部分完成后再试"))
            jid = uuid4().hex[:12]
            while jid in self.jobs:
                jid = uuid4().hex[:12]
            self.jobs[jid] = job
        try:
            job.start()
        except Exception:
            with self._jobs_lock:
                del self.jobs[jid]
            raise
        return jid

    def start_import(self, folder: str | None, by_shoot_date: bool, into: str | None = None, items=None,
                     name: str | None = None, kind: str | None = None) -> str:
        from .importer import ImportJob
        return self._start_job(ImportJob(self, folder, by_shoot_date, into, items, name, kind))

    def start_average(self, pid: str, ids, median: bool) -> str:
        from .stack import AverageJob
        return self._start_job(AverageJob(self, pid, ids, median))

    def start_hdrpano(self, pid: str, ids, fill: bool = False) -> str:
        from .panorama import HdrPanoJob
        return self._start_job(HdrPanoJob(self, pid, ids, fill))

    def start_stack(self, pid: str, ids) -> str:
        from .stack import StackJob
        return self._start_job(StackJob(self, pid, ids))

    def start_hdr(self, pid: str, ids) -> str:
        from .hdr import HdrJob
        return self._start_job(HdrJob(self, pid, ids))

    def start_pano(self, pid: str, ids, fill: bool = False) -> str:
        from .panorama import PanoJob
        return self._start_job(PanoJob(self, pid, ids, fill))

    def start_migrate(self, cards: str, finals: str, learn_color: bool) -> str:
        from .migrate import MigrateJob
        return self._start_job(MigrateJob(self, cards, finals, learn_color), exclusive=True)

    def start_nine(self, pid: str, n: int, unify_tone: bool, style: str, strength: float) -> str:
        from .nine import NineJob
        return self._start_job(NineJob(self, pid, n, unify_tone, style, strength))

    def _downloads(self) -> Path:
        if not hasattr(self, "_dl"):
            from .exportplan import downloads_dir
            self._dl = downloads_dir()
        return self._dl

    def export_plans(self):
        from .exportplan import Plans
        profile = self.profile
        return Plans(profile.dir, profile.require_writable)

    def start_export(self, pid: str, folder: str, xmp: bool, nine: str | None = None, version: str | None = None,
                     size: int = 3000, quality: int = 95, naming: str = "stem", ids: list | None = None,
                     plan=None, **more) -> str:
        from .exporter import ExportJob
        overrides = None
        if ids is not None or nine is not None:
            rec = self.projects.get(pid)
        if nine is not None:
            from . import color_learn
            from .nine import NineJob
            nj = self.get_job(str(nine))
            if (not isinstance(nj, NineJob) or nj.state.get("stage") != "完成" or nj.pid != pid
                    or nj.base != color_learn.stamp(self.profile, self.active_slot())      # 预览以后「本色」变了
                    or rec.get("profile") not in (None, nj.profile_name)):
                raise ValueError(t("请在当前档案和项目里重新生成九图，等预览完成后再导出"))
            st = nj.state
            ids = st["ids"]
            require_shots(rec, ids)
            overrides = {sid: dict(style=nj.style, strength=nj.strength, delta=st["deltas"][str(sid)],
                                   name=f"{k + 1:02d}") for k, sid in enumerate(ids)}
        elif ids is not None:
            ids = [int(i) for i in ids]
            require_shots(rec, ids)
        job = ExportJob(self, pid, folder, size=size, xmp=xmp, ids=ids, overrides=overrides, version=version,
                        quality=quality, naming=naming, **more)
        profile = job.app.profile
        if nine is not None:
            if nj.profile_name != profile.name:
                raise ValueError(t("请在当前档案和项目里重新生成九图，等预览完成后再导出"))
            profile.log("nine", project=pid, ids=ids, unify=nj.unify_tone, style=nj.style)
        if isinstance(plan, dict) and not profile.settings.get("read_only"):
            job.app.export_plans().set_last(plan)
        if nine is None:                       # 九图是另挑的一组，不代表这次选片
            job.on_done = _after_export
        return self._start_job(job)

    def start_learn(self):
        from .learn import LearnJob
        with self._jobs_lock:
            if any(isinstance(j, LearnJob) and j.finished_at is None for j in self.jobs.values()):
                return None                    # 正在学；下次导出会把这次的也算进去
        return self._start_job(LearnJob(self))

    def start_color_learn(self) -> str:
        from .color_learn import ColorLearnJob
        with self._jobs_lock:
            if any(isinstance(j, ColorLearnJob) and j.finished_at is None for j in self.jobs.values()):
                raise ValueError(t("已经在学习调色习惯了"))
        return self._start_job(ColorLearnJob(self))

    # ---------- 缓存 ----------
    def _cache_files(self, kind: str) -> list[Path]:
        """只列软件自己算出来、删了能重新生成的文件。合成的照片、模型、镜头库都不在里面。"""
        if kind == "thumbs":
            return [p for p in self.thumbs.glob("*.jpg") if re.search(r"_[0-9a-f]{24}$", p.stem)]   # 只认自己起的名字
        from .ai_denoise import _cache_dir
        # .part.npy 正在写，不动；放了很久的是上次断电留下的
        return [p for p in _cache_dir().glob("*.npy")
                if not p.name.endswith(".part.npy") or time.time() - p.stat().st_mtime > 3600]

    def cache_info(self) -> dict:
        out = {}
        for kind in ("thumbs", "ai"):
            out[kind] = 0
            for p in self._cache_files(kind):
                try:
                    out[kind] += p.stat().st_size
                except OSError:
                    pass
        return out

    def clear_cache(self, kinds) -> dict:
        if not isinstance(kinds, list) or not kinds or not all(k in ("thumbs", "ai") for k in kinds):
            raise KeyError("kinds")
        freed = 0
        for kind in dict.fromkeys(kinds):
            for p in self._cache_files(kind):
                try:
                    n = p.stat().st_size
                    p.unlink()
                    freed += n
                except OSError:             # 正在用的那张留着
                    pass
        if "ai" in kinds:
            self.clear_base_cache()
        return dict(self.cache_info(), freed=freed)

    # ---------- 项目 ----------
    def _check_idle(self, pid: str):
        with self._jobs_lock:
            busy = any(j.finished_at is None and (pid in (getattr(j, "pid", None), getattr(j, "into", None))
                                                  or type(j).__name__ == "VisionJob") for j in self.jobs.values())
        if busy:
            raise ValueError(t("这个项目还有任务在进行，先取消或等它完成再删。"))

    def delete_project(self, pid: str):
        """只去掉项目记录（选片、调整），原片、导出的照片都不动。还有任务在用它时先不删。"""
        self._check_idle(pid)
        self.projects.delete(pid)

    def remove_shot(self, pid: str, sid: int):
        """把一张照片从项目里拿掉，原片不动。星级和调整留在记录里，撤销或重新导入时还在。"""
        self._check_idle(pid)

        def change(rec):
            require_shots(rec, [sid])
            picks, sel = rec.get("picks", []), rec.get("selected", [])
            k = next((i for i, p in enumerate(picks) if p["id"] == sid), None)
            rec.setdefault("removed", {})[str(sid)] = dict(
                at=rec["shots"].index(sid), k=k, pick=None if k is None else picks[k], selected=sid in sel)
            rec["shots"] = [i for i in rec["shots"] if i != sid]
            rec["picks"] = [p for p in picks if p["id"] != sid]
            rec["selected"] = [i for i in sel if i != sid]

        self.projects.update(pid, change)

    def restore_shot(self, pid: str, sid: int):
        def change(rec):
            old = rec.get("removed", {}).pop(str(sid), None)
            if not old or sid in rec["shots"]:
                return
            rec["shots"].insert(old["at"], sid)
            if old["pick"]:
                rec.setdefault("picks", []).insert(old["k"], old["pick"])
            if old["selected"]:
                rec["selected"] = sorted({*rec.get("selected", []), sid})

        self.projects.update(pid, change)

    def reveal_shot(self, pid: str, sid: int):
        """在资源管理器（访达）里指出这张原片。只认项目里的照片，不接受任意路径。"""
        import subprocess
        import sys
        require_shots(self.projects.get(pid), [sid])
        r = self._shot_files(sid)
        path = next((p for p in (r["raw"], r["jpg"]) if p and os.path.exists(p)), None)
        if not path:
            raise ValueError(t("原片找不到了（移动硬盘没插上，或者文件被移走了）"))
        path = os.path.abspath(path)
        if sys.platform == "win32":
            subprocess.Popen(f'explorer /select,"{path}"')
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path])
        else:
            subprocess.Popen(["xdg-open", os.path.dirname(path)])

    def saved_local(self, pid: str, sid: int, version: str | None) -> tuple[list, list]:
        """这张照片在这个版本里存下来的蒙版和去污点，导出页的小图用。"""
        from . import versions as V
        rec = self.projects.get(pid)
        require_shots(rec, [sid])
        e = V.edit_of(rec, sid, version)
        return e.get("masks") or [], e.get("heal") or []

    def create_project(self, where: str, args=(), name=None, source="", *, manual_notice="") -> dict:
        join = "" if manual_notice else "JOIN features f ON f.id=s.id AND length(f.emb)>2"
        with self.cat.lock:
            rows = self.cat.db.execute(
                f"SELECT s.id, s.shot_time FROM shots s {join} WHERE ({where}) "
                f"ORDER BY s.shot_time, s.subsec, s.stem", args).fetchall()
        rec = self.projects.create([r[0] for r in rows], name, source)
        profile = self.profile.name
        if manual_notice:
            groups = {}
            picks = []
            for r in rows:
                day = (r["shot_time"] or "")[:10]
                group = groups.setdefault(day, len(groups))
                picks.append(Pick(r["id"], group, 0.0, "rest", []).__dict__)

            def init_manual(project):
                project.update(profile=profile, auto_cull=False, picks=picks)
                project.setdefault("selected", [])

            return self.projects.update(rec["id"], init_manual)
        rec = self.projects.update(rec["id"], lambda p: p.update(profile=profile))
        try:
            return self.compute(rec)
        except Exception:                      # 没算完的项目打开是空的，不留在列表里
            self.projects.delete(rec["id"])
            raise

    def add_to_project(self, pid: str, where: str, args=(), *, manual_notice="") -> dict:
        """把新导入的照片并进已有项目。已经在里面的不重复加；选片、星级、调整都保留，
        重新分组和推荐后，新照片里被推荐的自动选上。"""
        join = "" if manual_notice else "JOIN features f ON f.id=s.id AND length(f.emb)>2"
        with self.cat.lock:
            got = [r[0] for r in self.cat.db.execute(f"SELECT s.id FROM shots s {join} WHERE ({where})", args)]
        added = []

        def add(rec):
            have = set(rec["shots"])
            added[:] = [i for i in dict.fromkeys(got) if i not in have]
            if not added:
                return
            ids = rec["shots"] + added
            with self.cat.lock:
                order = {r[0]: k for k, r in enumerate(self.cat.db.execute(
                    f"SELECT id FROM shots WHERE id IN ({','.join(map(str, ids))}) ORDER BY shot_time, subsec, stem"))}
            rec["shots"] = sorted(ids, key=lambda i: order.get(i, len(order)))
            if manual_notice or rec.get("auto_cull") is False:
                # 不能自动选片：新照片按拍摄日期接在后面，原来的分组不动
                with self.cat.lock:
                    days = {r[0]: (r[1] or "")[:10] for r in self.cat.db.execute(
                        f"SELECT id, shot_time FROM shots WHERE id IN ({','.join(map(str, added))})")}
                groups, base = {}, 1 + max((p["group"] for p in rec.get("picks", [])), default=-1)
                for i in added:
                    g = groups.setdefault(days.get(i, ""), base + len(groups))
                    rec.setdefault("picks", []).append(Pick(i, g, 0.0, "rest", []).__dict__)

        rec = self.projects.update(pid, add)
        if added and not (manual_notice or rec.get("auto_cull") is False):
            rec = self.compute(rec)
            new = set(added)

            def pick_new(r):
                r["selected"] = sorted({*r.get("selected", []), *(p["id"] for p in r["picks"]
                                                                  if p["id"] in new and p["status"] == "pick")})

            rec = self.projects.update(pid, pick_new)
        return dict(rec, _added=len(added))

    def compute(self, rec: dict):
        """分组和推荐。算的时候又有照片加进来（另一次导入）就按新的列表重算，不然后加的会看不见。"""
        while True:
            out = self._compute(rec)
            if out["shots"] == rec["shots"]:
                return out
            rec = out

    def _compute(self, rec: dict):
        ids = rec["shots"]
        if not ids:
            return rec
        with self.cat.lock:
            shots = {r["id"]: r for r in self.cat.shots(f"id IN ({','.join(map(str, ids))})")}
            seen = {r[0] for r in self.cat.db.execute("SELECT id FROM features WHERE length(emb)>2 AND id IN "
                                                      "(SELECT value FROM json_each(?))", (json.dumps(ids),))}
            good = [i for i in ids if i in seen]
            E, tj = self.cat.features(good)
        rows = [dict(id=i, time=shots[i]["shot_time"] or "", day=(shots[i]["shot_time"] or "")[:10]) for i in good]
        tech = [json.loads(t) for t in tj]
        picks = cull(rows, E, tech, self.profile.current_head()) if good else []
        # 读不出来的照片不参加推荐，但留在项目里，单独一组
        last = 1 + max((p.group for p in picks), default=-1)
        picks += [Pick(i, last, 0.0, "rest", []) for i in ids if i not in seen]

        def finish(project):
            if project["shots"] != ids:
                return
            project["picks"] = [p.__dict__ for p in picks]
            # 计算期间如果已经有人手动选片，保留他的选择。
            project.setdefault("selected", [p.id for p in picks if p.status == "pick"])
            project["computed"] = time.strftime("%Y-%m-%d %H:%M:%S")

        return self.projects.update(rec["id"], finish)

    def project_view(self, pid: str) -> dict:
        rec = self.projects.get(pid)
        ids = rec["shots"]
        with self.cat.lock:
            meta = {r["id"]: r for r in self.cat.shots(f"id IN ({','.join(map(str, ids)) or '0'})")}
        items = []
        stars = rec.get("stars", {})            # 没在这里打过星的，显示原片旁 .xmp 里已有的星级
        for p in rec.get("picks", []):
            s = meta.get(p["id"])
            if not s:
                continue
            items.append(dict(p, name=s["stem"], time=s["shot_time"], raw=bool(s["raw"]), plain=self.keeps_original(s),
                              stars=stars.get(str(p["id"]), s["rating"] if (s["rating"] or 0) > 0 else 0),
                              exif=f"{s['focal'] or '?'}mm f/{s['fnum'] or '?'} {_shutter(s['exposure'])} ISO{s['iso'] or '?'}"))
        from . import versions as V
        V.ensure(rec)
        # 原片读不到的张数（移动硬盘没插）：只查这个项目里的文件在不在，不扫别处
        missing = sum(1 for s in meta.values() if not any(s[k] and os.path.exists(s[k]) for k in ("jpg", "raw")))
        return dict(id=rec["id"], name=rec["name"], created=rec["created"], items=items, missing=missing,
                    auto_cull=rec.get("auto_cull") is not False,
                    selected=in_shot_order(rec, rec.get("selected", [])), settings=self.profile.settings,
                    profile=self.profile.name,
                    versions=V.summaries(rec),
                    active_version=rec["active_version"],
                    edited=sorted(int(k) for k in V.get(rec)["edits"]),
                    edits=V.get(rec)["edits"], version_default=V.get(rec)["default"],
                    vedits={v["id"]: dict(edits=v["edits"], default=v["default"]) for v in rec["versions"]},
                    export_dir=str(self._downloads() / _safe_name(rec["name"])))

    def project_summary(self, p: dict, events: list | None = None) -> dict:
        """主页「胶片时间线」用：拍摄日期、拍摄参数范围、代表缩略图（最多 30 张，页面按宽度决定显示几张）。"""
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
        thumbs = [pool[round(i * (len(pool) - 1) / 29)] for i in range(30)] if len(pool) > 30 else pool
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
        if not ids:
            return dict(sections=[], n=0, kept=0)
        with self.cat.lock:
            shots = [dict(id=r["id"], shot_time=r["shot_time"], focal=r["focal"], fnum=r["fnum"], exposure=r["exposure"])
                     for r in self.cat.shots(f"id IN ({','.join(map(str, ids)) or '0'})")]
            # 重扫会清除已变化照片的特征。复盘只用仍有的技术指标，不加载整批向量。
            stats = self.cat.db.execute(
                f"SELECT id, tech FROM features WHERE tech IS NOT NULL AND id IN ({','.join(map(str, ids))})"
            ).fetchall() if rec.get("auto_cull", True) else []
        tech = {sid: json.loads(t) for sid, t in stats}
        # 你以往的留片率：同一个人的其他项目（至少 20 张）
        rates = [len(p.get("selected", [])) / len(p["shots"]) for p in self.projects.all()
                 if p["id"] != pid and len(p["shots"]) >= 20 and p.get("profile") in (None, self.profile.name)]
        return shoot_review(shots, rec.get("picks", []), rec.get("selected", []), tech,
                            float(np.mean(rates)) if rates else None)

    def toggle(self, pid: str, sid: int, on: bool):
        said = []          # 改完项目再记操作：拿着项目的锁去等档案的锁，会和正在启用新偏好的后台任务互相等死

        def change(rec):
            require_shots(rec, [sid])
            sel = set(rec.get("selected", []))
            status = next((p["status"] for p in rec.get("picks", []) if p["id"] == sid), "rest")
            if on and sid not in sel:
                sel.add(sid)
                said.append(("add" if status != "pick" else "keep", status))
            elif not on and sid in sel:
                sel.discard(sid)
                said.append(("remove" if status == "pick" else "unselect", status))
            rec["selected"] = sorted(sel)

        out = self.projects.update(pid, change)["selected"]
        for kind, status in said:
            self.profile.log(kind, shot=sid, project=pid, was=status)
        return out

    def set_stars(self, pid: str, sid: int, n: int) -> dict:
        """打星（0 = 清除）。打了星的照片同时算作已选：没有人会给不要的照片打星。"""
        n = max(0, min(5, int(n)))
        added = []

        def change(rec):
            require_shots(rec, [sid])
            stars = rec.setdefault("stars", {})
            stars[str(sid)] = n                 # 0 也记下：表示看过、去掉了原片里带的星级
            if n and sid not in rec.get("selected", []):
                rec["selected"] = sorted({*rec.get("selected", []), sid})
                added.append(sid)

        rec = self.projects.update(pid, change)
        if added:
            self.profile.log("add", shot=sid, project=pid, was="stars")
        self.profile.log("stars", shot=sid, project=pid, n=n)
        return dict(selected=rec["selected"], stars=n)

    def foreign(self, pid) -> str | None:
        """项目是别的使用者的（换了人，另一个标签页还开着旧项目）就返回那个人的名字：不能改，也不能学进现在这个人的偏好。"""
        try:
            who = self.projects.get(pid).get("profile")
        except (KeyError, ValueError, TypeError, OSError):
            return None                        # 没有这个项目：由各接口自己报
        if who in (None, self.profile.name):
            return None
        from .prefs import profile_labels
        return dict(profile_labels(self.cfg.profiles)).get(who, who)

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
        right, bottom = x + w, y + h
        if not (0 <= x < right <= 1 and 0 <= y < bottom <= 1):
            raise ValueError(t("裁剪范围必须在照片内，且宽高必须大于零"))
        preview_size = 900
        im = load_preview(self.path_of(sid), preview_size)
        W, H = im.size
        x0, y0, x1, y1 = round(x * W), round(y * H), round(right * W), round(bottom * H)
        if x0 == x1 or y0 == y1 or (x1 - x0) * (y1 - y0) > preview_size ** 2:
            raise ValueError(t("裁剪区域像素数超出范围"))
        c = im.crop((x0, y0, x1, y1))
        c.thumbnail((520, 520))
        buf = io.BytesIO()
        c.save(buf, "JPEG", quality=88)
        return buf.getvalue()

    def quiz_submit(self, answers: list[dict]) -> dict:
        from .compose import fit_pref
        profile = self.profile
        profile.require_writable()
        pref = fit_pref(answers)
        if not pref.n:                         # 一题都没选出喜欢的：别拿空的盖掉以前学到的
            raise ValueError(t("这次没有选出喜欢的裁法，原来学到的构图习惯没有变。"))
        from .exportfiles import write_text
        if self._compose_pref()[1]:            # 旧文件坏了：换个名字留着，不直接盖掉
            os.replace(profile.dir / "compose.json", profile.dir / "compose.broken.json")
        write_text(profile.dir / "compose.tmp", profile.dir / "compose.json", pref.to_json())
        profile.log("compose_quiz", n=pref.n, consistency=pref.consistency)
        return dict(describe=pref.describe(), n=pref.n, consistency=pref.consistency)

    def _compose_pref(self):
        """(构图偏好, 文件是不是坏了)。坏了就当作还没做过小测。"""
        from .compose import ComposePref
        try:
            pref = ComposePref(**json.loads((self.profile.dir / "compose.json").read_text("utf-8")))
            len(pref.w), pref.n > 0
            return pref, False
        except FileNotFoundError:
            return ComposePref.neutral(), False
        except (ValueError, TypeError):
            return ComposePref.neutral(), True

    # ---------- 调色：本色 + 固定风格 ----------
    def clear_base_cache(self):
        with _CACHE_LOCK:
            self._base_cache.clear()
            self._auto_ops.clear()
            self._noise_cache.clear()
            self._extras.clear()
            self._fill_cache.clear()

    def base_render(self, sid: int, size: int = 1400, cache: bool = True, *, raw16: bool = False,
                    ai: float = 0.0, ai_compute: bool = False, auto_only: bool = False):
        """「本色」结果（浮点 sRGB）。有按画面学到的偏好时自动叠加。缓存最近 12 张（导出大图不缓存）。
        ai：AI 降噪强度（只对 RAW）；ai_compute：没算过就现算（导出用）。"""
        r = self._shot_files(sid)
        kw = {}
        if ai > 0 and r["raw"]:
            from . import ai_denoise
            kw = dict(ai=round(float(ai), 2), ai_compute=ai_compute)
            ai_key = (kw["ai"], ai_denoise.cached(r["raw"]) is not None)     # 算完以后要换掉没降噪的那张缓存
        else:
            ai_key = 0
        profile = self.profile
        slot = self._job_slot or profile.settings.get("active_style") or "默认"
        from . import orient
        from . import lensdb
        # 学过「本色」偏好时要看这张的画面特征；还没分析过的照片也照样缓存，分析完以后键变了，自然重做
        sb, emb = profile.slot_dir(slot) / "benshe_scene.npz", None
        model = None
        if sb.exists():          # 「自动学习」关掉只是不再学新的，已学到的照样用
            from .color_learn import _model, fits
            model = fits(_model(profile, slot), self.old_base(sid))
        if model is not None:
            try:
                with self.cat.lock:
                    E, _ = self.cat.features([sid])
                emb = E[0] if E.shape[1] > 1 else None
            except KeyError:
                pass  # 重扫已发现照片变化，可能还在重新分析画面。
        from .color_learn import pinned
        fixed, bias = pinned(profile, slot, sid)       # 调过、导出过的照片固定在当时的偏好上
        learned = sb.stat().st_mtime_ns if emb is not None else 0
        turns = orient.turns(r["raw"] or r["jpg"])
        key = (sid, size, profile.name, slot, learned, file_stamp(r, "jpg"), file_stamp(r, "raw"), orient.get(r["raw"] or r["jpg"]), lensdb.stamp(), ai_key)
        # 导出不能复用已经量化到 8 位的预览。
        if not raw16:
            with _CACHE_LOCK:
                cached = self._base_cache.get(key)
                if auto_only and key in self._auto_ops:
                    return self._auto_ops[key]
            if cached is not None and cache and not auto_only:     # 导出不用预览的：原片可能刚被别的软件改过
                return cached
        from .benshe import develop, develop_float
        kw["legacy"], kw["clip"], kw["old"] = self.old_tone(sid), self.old_glow(sid), self.old_base(sid)
        kw["lively"] = not self.old_light(sid)
        if int(sid) in self._old_jpg:
            kw["jpg_auto"] = True
        if emb is not None and not fixed:
            bias = model.predict(emb)
        if raw16:
            return develop_float(r["raw"] or r["jpg"], bias, size, **kw)[0]
        auto = {}
        if size == 1400 and not ai_key:
            kw["auto"] = auto
        im, _, _ = develop(r["raw"] or r["jpg"], bias, size, **kw)
        if orient.turns(r["raw"] or r["jpg"]) != turns:       # 算到一半用户转了照片：这张的方向说不准，不能存起来
            return self.base_render(sid, size, cache, ai=ai, ai_compute=ai_compute, auto_only=auto_only)
        x = np.asarray(im, np.float32) / 255
        if "auto" in kw:
            with _CACHE_LOCK:
                self._auto_ops[key] = auto
                _trim(self._auto_ops, 2000, lambda v: 0)
        if not cache:
            return x
        with _CACHE_LOCK:
            if x.nbytes > 1e8:                       # 原尺寸的一张两百多 MB，只留最后一张，别把前后几张的预览挤掉
                for k in [k for k, v in self._base_cache.items() if v.nbytes > 1e8]:
                    del self._base_cache[k]
            self._base_cache[key] = x
            _trim(self._base_cache, 12, lambda v: v.nbytes)
        return auto if auto_only else x

    def auto_ops(self, sid: int, wait: bool = True) -> dict:
        """「本色」给这张调了多少，换算成滑块的数值。打开照片时已经顺带算好。"""
        return dict(self.base_render(sid, auto_only=True), **self.extra(sid, wait))

    def extra(self, sid: int, wait: bool = True) -> dict:
        """「本色」另外给的两样：逆光的人补多少光（fill，几档）、高感光度压多少颜色噪点。以前调过的照片没有。
        wait=False：认人要一秒多，还没认过就先不管补光，带上 later=1（打开照片时先显示，认完再更新）。"""
        from . import backlight, lensdb, orient
        r = self._shot_files(sid)
        if not r["raw"] or self.old_light(sid) or self.old_base(sid):
            return {}
        key = (sid, file_stamp(r, "raw"), file_stamp(r, "jpg"), orient.get(r["raw"]), lensdb.stamp(), self.people.ready())
        with _CACHE_LOCK:
            if key in self._extras:
                return self._extras[key]
        out = {}
        with self.cat.lock:
            iso = self.cat.db.execute("SELECT iso FROM shots WHERE id=?", (sid,)).fetchone()[0]
        if (iso or 0) >= NOISY_ISO:
            out["denoise_color"] = NOISY_COLOR
        if self.people.ready():
            x = self.base_render(sid, 1400)
            if backlight.maybe(x):
                if not wait:
                    return dict(out, later=1)
                try:
                    ev = backlight.auto(x, self.people_in(sid))
                except Exception as e:              # 模型读不出来：照片照常显示、照常导出，只是不补光
                    from . import feedback
                    feedback.note(e, "backlight")
                    return out                      # 不记住：模型修好以后重新认
                if ev:
                    out["fill"] = ev
        with _CACHE_LOCK:
            self._extras[key] = out
            _trim(self._extras, 5000, lambda v: 0)
        return out

    def split(self, sid: int, tweak: dict | None, wait: bool = True):
        """denoise.split，先加上自动给的那部分。"""
        from .denoise import split
        tweak, auto = dict(tweak or {}), self.extra(sid, wait)
        auto = {k: v for k, v in auto.items() if k != "later"}
        for k, v in auto.items():
            tweak[k] = min(float(_TWEAK_KEYS[k]), max(0.0, float(tweak.get(k) or 0) + v))
        return split(tweak)

    def filled(self, sid: int, x: np.ndarray, ev: float, size: int | None = None) -> np.ndarray:
        """只把人提亮 ev 档。拖滑块时人的位置没变，记住最近几张的（size 是 None 时不记）。"""
        from . import backlight
        with _CACHE_LOCK:
            hit = self._fill_cache.get((sid, size)) if size else None
        if hit is not None and hit[0] is x:
            w, keep = hit[1:]
        else:
            try:
                who = self.people_in(sid)
            except Exception as e:                  # 模型读不出来：不补光，照片照样能看、能导出
                from . import feedback
                feedback.note(e, "backlight")
                who = None
            if who is None:
                return x
            w, keep = backlight.where(who, x), {}
            if size:
                with _CACHE_LOCK:
                    self._fill_cache[(sid, size)] = (x, w, keep)
                    _trim(self._fill_cache, 3, lambda v: v[1].nbytes)
        return backlight.apply(x, w, ev, keep)

    def suggest_ops(self, sid: int) -> dict:
        """默认保持原样的照片，点「自动」时该把滑块调到哪。只返回数值，不改动任何东西。"""
        from .benshe import develop_float
        r, auto = self._shot_files(sid), {}
        develop_float(r["raw"] or r["jpg"], None, 1400, auto=auto, jpg_auto=True)
        return auto

    def style_hint(self, sid: int) -> list[dict]:
        from .style_pref import choices, suggest
        past = choices(self.profile.read_events())
        if not past:
            return []
        try:
            with self.cat.lock:
                Ep, _ = self.cat.features([p["shot"] for p in past])
                e, _ = self.cat.features([sid])
        except KeyError:
            return []
        return suggest(e[0], Ep, past)

    def denoise_hint(self, sid: int) -> dict | None:
        """这个人在差不多的感光度下，习惯把降噪拉到多少。"""
        from . import noise_pref as N
        past = N.choices(self.profile.read_events())
        past.pop(sid, None)
        if len(past) < N.NEED:
            return None
        ids = [sid, *past]
        with self.cat.lock:
            iso = {}
            for k in range(0, len(ids), 500):
                part = ids[k:k + 500]
                iso.update(self.cat.db.execute(
                    f"SELECT id, iso FROM shots WHERE id IN ({','.join('?' * len(part))})", part).fetchall())
        return N.suggest(iso.get(sid), [(iso.get(i), v) for i, v in past.items()])

    def recommend_styles(self, pid: str, ids: list[int], skip=()) -> dict:
        """给这几张照片推荐两三个风格。只看缩略图和你自己的选择记录，不改动任何调整。"""
        from . import recommend as R
        from .sharing import load_styles
        from .style_pref import choices
        from .styles import BUILTIN
        ids = list(dict.fromkeys(int(i) for i in ids))
        if not ids:
            raise ValueError(t("请先选择照片"))
        require_shots(self.projects.get(pid), ids)
        sample = [ids[round(i * (len(ids) - 1) / 11)] for i in range(12)] if len(ids) > 12 else ids
        with self.cat.lock:
            meta = {r["id"]: r for r in self.cat.shots(f"id IN ({','.join(map(str, sample))})")}
        scenes = []
        for sid in sample:
            try:
                with Image.open(io.BytesIO(self.thumb(sid, 440))) as im:
                    x = np.asarray(im.convert("RGB").resize((240, 160)), np.float32) / 255
            except (OSError, ValueError):
                continue                     # 单张读不出来不影响其他照片
            scenes.append(R.scene(x, R.exposure_value(meta[sid])))
        profile = self.profile
        available = {s.name for s in [*BUILTIN, *load_styles(profile)] if not s.hidden}
        past = [p for p in choices(profile.read_events()) if p["style"] in available]
        mine = []
        if past:
            with self.cat.lock:
                have = {r[0] for r in self.cat.db.execute("SELECT id FROM features WHERE length(emb)>2")}
                past = [p for p in past if p["shot"] in have]
                known = [i for i in sample if i in have]
                if past and known:
                    Ep, _ = self.cat.features([p["shot"] for p in past])
                    E, _ = self.cat.features(known)
            if past and known:
                mine = R.personal(E, Ep, past)
        out = R.recommend(scenes, mine, available, skip)
        return dict(out, n=len(ids), picks=[dict(p, why=t(p["why"])) for p in out["picks"]])

    def apply_style(self, pid: str, ids: list[int], style: str, strength: float, version: str) -> dict:
        """把一个风格用到几张照片上，保留每张自己的滑块和裁剪。返回原来的调整，供撤销。"""
        from . import versions as V
        ids = list(dict.fromkeys(int(i) for i in ids))
        strength = float(np.clip(strength, 0, 1.5))
        if style != "本色":
            self.find_style(style)
        before, groups = {}, {}

        def change(rec):
            require_shots(rec, ids)
            edits = V.get(rec, version)["edits"]
            for sid in ids:
                before[str(sid)] = edits.get(str(sid))
                V.set_edit(rec, sid, dict(V.edit_of(rec, sid, version), style=style, strength=strength), version)
            groups.update({p["id"]: p.get("group") for p in rec.get("picks", [])})

        self.projects.update(pid, change)
        logged, shots = set(), []
        for sid in ids:                      # 一次套用整组只算一次选择，每组相似照片记一张
            g = groups.get(sid)
            if g is None or g not in logged:
                logged.add(g)
                shots.append(sid)
                # 套用风格时每张的滑块原样保留，这里的 tweak 是空的，标上来源，别当成「把滑块都拉回了 0」
                self.profile.log("style_choice", shot=sid, style=style, strength=strength, tweak={}, via="apply")
        return dict(ok=True, n=len(ids), before=before, logged=shots)

    def restore_edits(self, pid: str, before: dict, version: str, logged=(), applied=None) -> dict:
        """撤销一次套用：放回原来的调整，原来没调过的恢复成没调过。
        套用以后又改过的（比如在另一个标签页里）保留新的，不盖掉。applied：当时套用的 (风格, 强度)。"""
        from . import geometry as G
        from . import heal
        from . import masks as M
        from . import versions as V

        kept = []

        def rest(e):
            return {k: v for k, v in (e or {}).items() if k not in ("style", "strength") and v}

        def change(rec):
            require_shots(rec, [int(k) for k in before])
            edits = V.get(rec, version)["edits"]
            for k, e in before.items():
                now = edits.get(str(int(k))) or {}
                if rest(now) != rest(e) or applied and (now.get("style"), now.get("strength")) != tuple(applied):
                    kept.append(int(k))
                    continue
                if e is None:
                    edits.pop(str(int(k)), None)
                    continue
                ed = dict(style=str(e.get("style", "本色")), strength=float(e.get("strength", 1.0)), tweak=_clean_ops(e.get("tweak")))
                c = G.clean(e.get("crop"))
                ms, sp = M.clean(e.get("masks"), _clean_ops), heal.clean(e.get("heal"))
                edits[str(int(k))] = dict(ed, **({"crop": c} if c else {}), **({"masks": ms} if ms else {}), **({"heal": sp} if sp else {}))

        self.projects.update(pid, change)
        if logged:
            self.profile.log("style_undo", shots=[int(i) for i in logged if int(i) not in kept])
        return dict(ok=True, kept=len(kept))

    # ---------- 蒙版 ----------
    @property
    def finder(self):
        models = self.people if self.people.ready() else None
        if self._finder is None or self._finder.models is not models:       # 刚下载好模型：马上能用
            from .segment import Finder
            self._finder = Finder(models)
        return self._finder

    # ---------- 保护人物 ----------
    def people_in(self, sid: int):
        """这张照片里人在哪里（见 people.py）；没有人、模型没下载返回 None。预览和导出用同一份。"""
        from . import lensdb, orient
        r = self._shot_files(sid)
        turns = orient.turns(r["raw"] or r["jpg"])
        key = (sid, file_stamp(r, "jpg"), file_stamp(r, "raw"), orient.get(r["raw"] or r["jpg"]), lensdb.stamp())
        hit = self.people.find(key, lambda: self.base_render(sid, 1400))
        if orient.turns(r["raw"] or r["jpg"]) != turns:       # 找到一半用户转了照片：重新找
            self.people.forget()
            return self.people_in(sid)
        return hit

    def with_style(self, sid: int, x, style, strength: float, full, crop, protect: bool = True, mixed: bool = True):
        """给画面 x 套风格。full：没裁剪的同一张照片；protect：人跟得少一点；mixed=False：不按强度混合。"""
        from . import people
        a = people.alpha_for(self.people_in(sid), full, crop, x.shape) if protect and strength > 0 else None
        return people.apply(x, style, strength, a) if mixed else people.full(x, style, a)

    def denoised(self, sid: int, size: int, noise=(0.0, 0.0)) -> np.ndarray:
        """「本色」结果，先降噪。拖别的滑块时降噪没变，所以留着最近几张的结果。"""
        if len(noise) > 3:
            x = self.denoised(sid, size, noise[:3])
            key = (sid, size, *noise)
            with _CACHE_LOCK:
                hit = self._noise_cache.pop(key, None)
                if hit is not None:                 # 正在用的排到最后，不会先被挤掉
                    self._noise_cache[key] = hit
            if hit is not None and hit[0] is x:
                return hit[1]
            y = self.filled(sid, x, noise[3], size)
            with _CACHE_LOCK:
                self._noise_cache[key] = (x, y)
                _trim(self._noise_cache, 4, lambda v: v[1].nbytes)
            return y
        x = self.base_render(sid, size, **({"ai": noise[2]} if len(noise) > 2 else {}))
        if not any(noise[:2]):
            return x
        from .denoise import denoise
        key = (sid, size, *noise)
        with _CACHE_LOCK:
            hit = self._noise_cache.pop(key, None)
            if hit is not None:                 # 正在用的排到最后，不会先被挤掉
                self._noise_cache[key] = hit
        if hit is not None and hit[0] is x:
            return hit[1]
        y = denoise(x, *noise[:2])
        with _CACHE_LOCK:
            self._noise_cache[key] = (x, y)
            _trim(self._noise_cache, 4, lambda v: v[1].nbytes)
        return y

    def healed(self, sid: int, size: int, spots: list | None, noise=(0.0, 0.0)) -> np.ndarray:
        """降噪之后把污点盖掉。拖滑块时污点没变，所以留着最近几张的结果。"""
        x = self.denoised(sid, size, noise)
        if not spots:
            return x
        from . import heal
        key = (sid, size, json.dumps(spots, sort_keys=True))
        with _CACHE_LOCK:
            hit = self._heal_cache.get(key)
        if hit is not None and hit[0] is x:
            return hit[1]
        y = heal.apply(x, spots)
        with _CACHE_LOCK:
            self._heal_cache[key] = (x, y)
            _trim(self._heal_cache, 4, lambda v: v[1].nbytes)
        return y

    def _masked(self, sid, size, full, x, masks, crop):
        """蒙版在整体风格和滑块之前做，所以拖整体滑块时这一步的结果不变：留着最近几张，不用每次重算。
        只认同一个 full 对象（上游降噪、去污点、换照片都会给新的对象），不会拿错。"""
        from . import masks as M
        if x.shape[0] * x.shape[1] > MASK_CACHE_PX:
            # 放大到 100% 看细节：原尺寸一份就上百 MB，只留最后一张，存成 16 位整数（差别不到 1/255 的百分之一）
            key = (sid, size, json.dumps(crop, sort_keys=True), id(self.finder), M.generation(), json.dumps(masks, sort_keys=True))
            with _CACHE_LOCK:
                hit = self._mask_big
            if hit is not None and hit[0] == key and hit[1] is full:
                return hit[2].astype(np.float32) * np.float32(1 / 65535)
            y = M.apply(x, masks, full, crop, self.finder)
            with _CACHE_LOCK:
                self._mask_big = (key, full, np.rint(np.clip(y, 0, 1) * 65535).astype(np.uint16))
            return y
        # 蒙版是一个接一个叠上去的：改第 k 个时，前面 k-1 个叠好的结果也不变，从能接上的地方继续
        base = (sid, size, json.dumps(crop, sort_keys=True), id(self.finder), M.generation())
        keys = [base + (json.dumps(masks[:i], sort_keys=True),) for i in range(len(masks) + 1)]
        start, y = 0, x
        with _CACHE_LOCK:
            for i in range(len(masks), 0, -1):
                hit = self._mask_cache.get(keys[i])
                if hit is not None and hit[0] is full:
                    start, y = i, hit[1]
                    break
        for i in range(start, len(masks)):
            y = M.apply(y, masks[i:i + 1], full, crop, self.finder)
            with _CACHE_LOCK:
                self._mask_cache.pop(keys[i + 1], None)
                self._mask_cache[keys[i + 1]] = (full, y)
                _trim(self._mask_cache, 12, lambda v: v[1].nbytes)
        return y

    def mask_draft(self, masks, spots=None, shot: int | None = None) -> dict:
        """界面把蒙版放在这里换一个短编号，预览地址里只带编号（笔触太长，放不进地址）。"""
        import hashlib
        from . import masks as M
        from . import heal
        ms, sp = M.clean(masks, _clean_ops), heal.clean(spots)
        if sp and shot is not None:
            sp = heal.resolve(self.base_render(shot, 1400), sp)
        token = hashlib.sha1(json.dumps([ms, sp], sort_keys=True).encode()).hexdigest()[:16]
        with _CACHE_LOCK:
            self._drafts.pop(token, None)
            self._drafts[token] = (ms, sp)
            while len(self._drafts) > 60:
                self._drafts.pop(next(iter(self._drafts)))
        return dict(token=token, heal=sp)

    def drafted(self, token: str | None, which: int = 0) -> list[dict]:
        """which：0 蒙版，1 污点。"""
        if not token:
            return []
        with _CACHE_LOCK:
            return self._drafts[token][which]

    def mask_image(self, sid: int, token: str, mask: str, part: str | None, size: int, crop: dict | None,
                   noise=(0.0, 0.0)) -> bytes:
        """选区的灰度图，界面用它显示红色覆盖。part：只看其中一个部分。"""
        from . import geometry as G
        from . import masks as M
        m = next(m for m in self.drafted(token) if m["id"] == mask)
        if part:
            m = dict(m, invert=False, parts=[dict(p, mode="add", on=True) for p in m["parts"] if p["id"] == part])
        # 和调整时用同一张图：降噪以后亮度、颜色范围的选区更干净
        pic = M.Picture(self.healed(sid, size, self.drafted(token, 1), noise), self.finder)
        problems = []
        a = np.rint(np.clip(G.apply(pic.alpha(m, problems), crop), 0, 1) * 255).astype(np.uint8)
        rgba = np.zeros((*a.shape, 4), np.uint8)
        rgba[..., 3] = a
        rgba[..., :3] = 255
        buf = io.BytesIO()
        Image.fromarray(rgba).save(buf, "PNG", compress_level=1)
        return buf.getvalue()

    def mask_check(self, sid: int, token: str, noise=(0.0, 0.0)) -> list[dict]:
        """每个部分选中了多大面积，以及哪些算不出来。"""
        from . import masks as M
        pic = M.Picture(self.healed(sid, 1400, self.drafted(token, 1), noise), self.finder)
        out = []
        for m in self.drafted(token):
            for p in m["parts"]:
                r = dict(mask=m["id"], part=p["id"], area=0.0)
                try:
                    r["area"] = round(float(M._part_alpha(p, pic.work, pic.stamp, pic.find)[0].astype(np.float32).mean()), 4)
                except M.Unavailable as e:
                    r["error"] = str(e)
                out.append(r)
        return out

    def mask_sample(self, sid: int, x: float, y: float, noise=(0.0, 0.0)) -> list[float]:
        """颜色范围：吸取一小块的平均颜色（没裁剪的照片上的位置）。"""
        im = self.denoised(sid, 1400, noise)                # 和算选区时用同一张图
        H, W = im.shape[:2]
        cx, cy = round(min(max(x, 0), 1) * (W - 1)), round(min(max(y, 0), 1) * (H - 1))
        return [round(float(v), 4) for v in im[max(0, cy - 3):cy + 4, max(0, cx - 3):cx + 4].reshape(-1, 3).mean(0)]

    def look(self, sid: int, style: str, strength: float, size: int = 1400, tweak: dict | None = None,
             crop: dict | None = None, masks: list | None = None, spots: list | None = None, dust: bool = False,
             view: str = "", live: bool = False, wait: bool = True) -> bytes:
        from .styles import apply_ops
        noise, tweak = self.split(sid, tweak, wait)
        protect = not tweak.pop("protect_off", 0)
        full = self.healed(sid, size, spots, noise)
        x = self._styled(sid, LIVE_SIZE if live else size, full, crop, masks, style, strength, live, protect)
        if tweak:
            x = apply_ops(x, tweak)
        if view == "sharp":         # 拖「锐化蒙版」时：白的地方才锐化
            from .styles import sharpen_mask
            k = sharpen_mask(x, float((tweak or {}).get("sharpen_mask", 0)))
            x = np.ones_like(x) if k is None else np.repeat(k[..., None], 3, -1)
        if dust:                    # 「看清污点」：去掉大面积明暗，把小的起伏放大
            import cv2
            g = x @ np.array([0.2126, 0.7152, 0.0722], np.float32)
            d = cv2.GaussianBlur(g, (0, 0), size / 900) - cv2.GaussianBlur(g, (0, 0), size / 45)
            x = np.repeat(np.clip(0.55 + d * 7, 0, 1)[..., None], 3, -1)
        if size <= 3200:            # 拖滑块时每一帧都要走这里：OpenCV 压缩快四倍，画质参数和 Pillow 的一样
            import cv2
            return cv2.imencode(".jpg", cv2.cvtColor(cv2.convertScaleAbs(x, alpha=255), cv2.COLOR_RGB2BGR),
                                [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes()
        # 100% 看细节时用高画质：普通压缩会抹掉颜色噪点，看起来比导出的干净
        buf = io.BytesIO()
        Image.fromarray(np.rint(x * 255).astype(np.uint8)).save(buf, "JPEG", quality=95, subsampling=0)
        return buf.getvalue()

    def _styled(self, sid, size, full, crop, masks, style, strength, live=False, protect=True) -> np.ndarray:
        """裁剪 → 局部调整 → 风格。拖曝光、对比度这些滑块时这三步都没变：留着最近一张的结果，
        每帧只用再算滑块那一步（带风格时一帧从约 190 毫秒降到约 40 毫秒）。
        只认同一个 full 对象（降噪、去污点、换照片都会给新的对象）；风格按内容认，改了同名风格也不会拿错。"""
        from . import geometry as G
        from .styles import mix
        st = self.find_style(style, sid) if style and style != "本色" else None
        key = (sid, size, json.dumps(crop, sort_keys=True), json.dumps(masks, sort_keys=True), id(self.finder),
               style, None if st is None else (protect and self.people.ready(), st.to_json(), None if st.lut is None else hash(st.lut.tobytes())), float(strength))
        px = full.shape[0] * full.shape[1]
        small = px <= MASK_CACHE_PX
        if not small and px <= MID_CACHE_PX:            # 自动换上的清晰图单独留一份，不和拖滑块的小图互相顶掉
            with _CACHE_LOCK:
                hit = self._style_mid
            if hit is not None and hit[0] == key and hit[1] is full:
                return hit[2]
        if small:
            with _CACHE_LOCK:
                hit = self._style_cache
                near = self._full_style         # 只改了强度：风格原样的结果还在，重新混合就行
            if hit is not None and hit[0] == key and hit[1] is full:
                return hit[2]
            if near is not None and near[0] == key[:-1] and near[1] is full and strength > 0:
                x = mix(near[2], near[3], float(np.clip(strength, 0, 1.5)))
                with _CACHE_LOCK:
                    self._style_cache = (key, full, x)
                return x
        x = G.apply(full, crop)     # 先裁剪：暗角、颗粒按裁剪后的画面算
        k = size / max(x.shape[:2])
        if live and k < 1:
            import cv2
            x = cv2.resize(x, (max(1, round(x.shape[1] * k)), max(1, round(x.shape[0] * k))), interpolation=cv2.INTER_AREA)
        if masks:                   # 局部调整在整体风格之前做：压暗天空时高光还救得回来，黑白、颗粒也不会被打断
            x = self._masked(sid, size, full, x, masks, crop)
        if st is not None:
            y = self.with_style(sid, x, st, 1.0, full, crop, protect, mixed=False) if strength > 0 else x
            if small and strength > 0:
                with _CACHE_LOCK:
                    self._full_style = (key[:-1], full, x, y)
            x = mix(x, y, float(np.clip(strength, 0, 1.5)))
        if small:                   # 放大到 100% 的大图不留：一份就上百 MB
            with _CACHE_LOCK:
                self._style_cache = (key, full, x)
        elif px <= MID_CACHE_PX:
            with _CACHE_LOCK:
                self._style_mid = (key, full, x)
        return x

    def wb_pick(self, sid: int, style: str, strength: float, crop: dict | None, x: float, y: float,
                protect: bool = True) -> dict:
        """白平衡吸管：点一块本该是白色或灰色的地方，算出让它变中性的色温、色调。"""
        from . import geometry as G
        from .styles import wb_from_patch
        full = self.base_render(sid, 1400)
        im = G.apply(full, crop)
        if style and style != "本色":
            im = self.with_style(sid, im, self.find_style(style, sid), strength, full, crop, protect)
        H, W = im.shape[:2]
        r = max(2, round(min(H, W) * 0.006))
        cx, cy = round(min(max(x, 0), 1) * (W - 1)), round(min(max(y, 0), 1) * (H - 1))
        patch = im[max(0, cy - r):cy + r + 1, max(0, cx - r):cx + r + 1].reshape(-1, 3)
        m = patch.mean(0)
        if m.max() < 0.04 or m.min() > 0.985:
            return dict(error=t("这里太暗或者过曝了，换一块灰色或白色的地方试试"))
        temp, g = wb_from_patch(m)
        return dict(temp=round(temp, 3), tint=round(g, 3))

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
        from .compose import suggest_crop
        im = load_preview(self.path_of(sid), 1000)
        W, H = im.size
        _li = G.level_info(im)
        ang0, why = _li["angle"], _li["why"]
        ang = ang0 or 0.0
        pref = self._compose_pref()[0]
        rot = G.apply_pil(im, dict(x=0, y=0, w=1, h=1, angle=ang)) if ang else im
        out = []
        for c, score in suggest_crop(rot, pref, aspect or W / H):
            f = G.fit(dict(x=c.x, y=c.y, w=c.w, h=c.h, angle=ang), W, H)
            if not any(abs(f["x"] - o["x"]) < 0.02 and abs(f["w"] - o["w"]) < 0.02 for o in out):
                out.append(dict(f, label=c.label))
        return dict(angle=ang0, why=why, crops=out, learned=pref.n > 0,
                    describe=pref.describe() if pref.n else [], aspect=W / H)

    # ---------- 图片 ----------
    def _shot_files(self, sid: int):
        with self.cat.lock:
            return self.cat.db.execute(
                "SELECT jpg, raw, jpg_size, jpg_mtime_ns, raw_size, raw_mtime_ns FROM shots WHERE id=?", (sid,)
            ).fetchone()

    def relink(self, pid: str) -> dict:
        """移动硬盘换了盘符（上次是 I:，这次是 J:）：在别的盘符下找同样路径、同样大小的文件，找到就改回来。

        只看这个项目里找不到的照片、只试同一路径换盘符，不在硬盘里到处搜。"""
        import sqlite3
        import string
        from . import orient
        from .catalog import id_scope
        ids = list(self.projects.get(pid).get("shots", []))
        if not ids:
            return dict(fixed=0, still=0)
        where, args = id_scope("id", ids)
        with self.cat.lock:
            rows = [dict(r) for r in self.cat.db.execute(
                f"SELECT id, jpg, raw, jpg_size, raw_size, xmp_path FROM shots WHERE {where}", args)]
        drives = [f"{c}:" for c in string.ascii_uppercase if os.path.exists(f"{c}:\\")]
        found: dict[str, str] = {}               # 旧盘符 → 新盘符（找到一个后先试它）
        fixed = still = 0
        for r in rows:
            if any(r[k] and os.path.exists(r[k]) for k in ("jpg", "raw")):
                continue
            new = {}
            for k in ("jpg", "raw"):
                p = r[k]
                if not p:
                    continue
                d, rest = os.path.splitdrive(p)
                if len(d) != 2:
                    break
                order = [found[d.upper()]] if d.upper() in found else []
                for nd in order + [x for x in drives if x not in order and x != d.upper()]:
                    c = nd + rest
                    if os.path.isfile(c) and os.path.getsize(c) == r[f"{k}_size"]:
                        new[k] = c
                        found[d.upper()] = nd
                        break
                else:
                    break
            if not new or any(r[k] and k not in new for k in ("jpg", "raw")):
                still += 1
                continue
            xmp = r["xmp_path"]
            if xmp:
                d, rest = os.path.splitdrive(xmp)
                xmp = found.get(d.upper(), d) + rest if len(d) == 2 else xmp
            try:
                with self.cat.lock, self.cat.db:
                    self.cat.db.execute("UPDATE shots SET jpg=?, raw=?, xmp_path=? WHERE id=?",
                                        (new.get("jpg"), new.get("raw"), xmp, r["id"]))
            except sqlite3.IntegrityError:       # 新位置已经作为另一张导入过了
                still += 1
                continue
            for k in new:
                orient.move(r[k], new[k])
            fixed += 1
        return dict(fixed=fixed, still=still)

    def lens_state(self, sid: int) -> str:
        """修图页显示用：ok = 按镜头参数校正了；none = RAW 里读不到参数（别的品牌、手动 / 转接镜头），保持原样；
        camera = 只有 JPG，相机已经校正过；missing = 原片不在。每张只读一次文件头。"""
        cache = self._lens_states
        if sid in cache:
            return cache[sid]
        r = self._shot_files(sid)
        if r is None or self.missing(sid):
            return "missing"
        if r["raw"] and os.path.exists(r["raw"]):
            from .lens import read
            from . import lensdb
            try:
                if read(r["raw"]) is not None:
                    state = "ok"
                elif not lensdb.available():
                    state = "nodb"            # 还没下载镜头库：修图页给一个下载按钮
                else:
                    state = "db" if lensdb.profile(r["raw"]) is not None else "none"
            except Exception:
                state = "none"
        else:
            state = "camera"
        cache[sid] = state
        return state

    def download_lensdb(self) -> int:
        """用户点了才下载 Lensfun 镜头库；换上以后，已经显影过的底图都要重做。"""
        from . import lensdb
        n = lensdb.download()
        with _CACHE_LOCK:
            for c in (self._base_cache, self._noise_cache, self._heal_cache, self._mask_cache):
                c.clear()
        self._lens_states.clear()
        return n

    def ai_state(self, sid: int) -> dict:
        """AI 降噪弹窗要的信息：模型下载了没有、这张能不能做（只支持拜耳 RAW）、算过没有、有没有显卡。"""
        from . import ai_denoise as A
        r = self._shot_files(sid)
        raw = r["raw"] if r["raw"] and Path(r["raw"]).exists() else None
        cache = self.__dict__.setdefault("_ai_support", {})
        why = None
        if raw and raw not in cache:
            try:
                cache[raw] = A.supported_path(raw)
            except OSError as e:           # 这次读不了，不记下来：文件补好以后还能用
                why = str(e)
        return dict(model=A.ready(), mb=round(A.SIZE / 2 ** 20), gpu=A.gpu(), raw=bool(raw), why=why,
                    supported=bool(raw and cache.get(raw)), done=bool(raw and A.cached(raw)))

    def vision_state(self) -> dict:
        from . import vision_model as V
        recs = V.waiting(self)
        return dict(ready=V.ready(self.cfg), mb=round(V.SIZE / 2 ** 20), waiting=len(recs),
                    photos=sum(len(r["shots"]) for r in recs))

    def start_vision(self) -> str:
        """没有模型就先下载；有了就只给还没推荐的项目补上推荐。"""
        from . import vision_model as V
        with self._jobs_lock:
            if any(type(j).__name__ == "VisionJob" and j.finished_at is None for j in self.jobs.values()):
                raise ValueError(t("上一个还没做完，请稍等。"))
        return self._start_job(V.VisionJob(self, download=not V.ready(self.cfg)))

    def start_models(self, keys) -> str:
        """下载这几个模型（已经有的跳过），然后补上推荐。"""
        from . import models as M
        from . import vision_model as V
        keys = [k for k in M.KEYS if k in keys and not M.ready(self, k)]
        if not keys:
            raise ValueError(t("模型已经下载好了。"))
        M.check_space(self, keys)
        with self._jobs_lock:
            if M.MOVING.locked() or any(type(j).__name__ == "VisionJob" and j.finished_at is None for j in self.jobs.values()):
                raise ValueError(t("上一个还没做完，请稍等。"))
        return self._start_job(V.VisionJob(self, True, keys))

    def models_changed(self):
        """模型下载、删除或换了位置：正在用的软件马上跟着变。"""
        from . import vision_model as V
        from .models import path
        mine = path(self.cfg.data, "cull")
        if not V.ready(self.cfg):
            V.use(self, mine if mine.is_file() else None)
        self.people.reset()
        from .masks import forget
        forget()                               # 天空、人物的选区要用新的办法重新找
        with _CACHE_LOCK:                      # 有没有保护人物，画面不一样
            self._style_cache = self._style_mid = self._full_style = self._mask_big = None
            for c in (self._mask_cache, self._noise_cache, self._heal_cache, self._extras, self._fill_cache):
                c.clear()

    def start_ai(self, kind: str, sid: int | None = None) -> str:
        from . import ai_denoise as A
        if not A.ready():
            raise ValueError(t("还没有下载 AI 降噪模型。"))
        st = self.ai_state(int(sid))
        if not st["supported"]:
            raise ValueError(st["why"] or t("AI 降噪只支持常见的拜耳排列 RAW（大多数相机）；JPG 和富士 X-Trans 用普通降噪。"))
        path = self._shot_files(int(sid))["raw"]
        with self._jobs_lock:
            if any(type(j).__name__ == "AiJob" and j.finished_at is None and j.kind == kind for j in self.jobs.values()):
                raise ValueError(t("上一个还没做完，请稍等。"))
        return self._start_job(A.AiJob(self, kind, path))

    def missing(self, sid: int) -> bool:
        """这张的原片（JPG 和 RAW）都读不到了。"""
        r = self._shot_files(sid)
        return r is not None and not any(p and os.path.exists(p) for p in (r["jpg"], r["raw"]))

    def path_of(self, sid: int) -> str:
        r = self._shot_files(sid)
        return r["jpg"] or r["raw"]

    def _cached_jpeg(self, name: str, stamps, render, quality: int, steady=None) -> bytes:
        version = sha256(repr(stamps).encode()).hexdigest()[:24]
        p = self.thumbs / f"{name}_{version}.jpg"
        with _CACHE_LOCK:
            cached = _read_cached_jpeg(p)
        if cached is not None:
            return cached
        buf = io.BytesIO()
        render().save(buf, "JPEG", quality=quality)
        data = buf.getvalue()
        if steady is not None and not steady():      # 算到一半用户转了照片：方向可能是新的，不能按旧的存
            return data
        tmp = None
        try:
            with NamedTemporaryFile(dir=p.parent, suffix=".tmp", delete=False) as f:
                tmp = Path(f.name)
                f.write(data)
            # Windows 上必须先关临时文件，再用正式文件名发布完整 JPEG。
            with _CACHE_LOCK:
                cached = _read_cached_jpeg(p)
                if cached is not None:
                    return cached
                tmp.replace(p)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
        return data

    def thumb(self, sid: int, size: int) -> bytes:
        row = self._shot_files(sid)
        from . import orient
        stamp = file_stamp(row, "jpg") or file_stamp(row, "raw")
        n, k = orient.turns(stamp[0]), orient.get(stamp[0])
        try:
            return self._cached_jpeg(f"{sid}_{size}", (*stamp, k), lambda: load_preview(stamp[0], size), 85, lambda: orient.turns(stamp[0]) == n)
        except OSError:
            # 原片读不到（移动硬盘没插）：用缓存里这张别的尺寸缩一下，选片还能接着做
            old = self._any_cached(sid)
            if old is None:
                raise
            im = Image.open(io.BytesIO(old))
            im.thumbnail((size, size))
            buf = io.BytesIO()
            im.convert("RGB").save(buf, "JPEG", quality=85)
            return buf.getvalue()

    def _any_cached(self, sid: int) -> bytes | None:
        best = None
        for p in self.thumbs.glob(f"{sid}_*.jpg"):
            if p.name.split("_")[1].isdigit() and (best is None or p.stat().st_size > best.stat().st_size):
                best = p
        return _read_cached_jpeg(best) if best else None

    def rotate(self, sid: int, quarter: int) -> dict:
        """补转 90°（quarter：+1 顺时针，-1 逆时针）。所有项目、所有版本里这张的蒙版、去污点、裁剪跟着转。"""
        from . import orient
        with orient.TURNING:
            return self._rotate(sid, quarter)

    def _rotate(self, sid: int, quarter: int) -> dict:
        from . import orient
        from . import versions as V
        r = self._shot_files(sid)
        q = 1 if quarter > 0 else -1
        k = orient.turn([r["jpg"], r["raw"]], q)
        for rec in self.projects.all():
            # 很旧的项目还没有版本记录，调整在操作记录里；补上空版本会让导出不再读它们
            if sid not in rec.get("shots", []) or not rec.get("versions"):
                continue

            def change(p):
                for v in V.ensure(p)["versions"]:
                    e = v.get("edits", {}).get(str(sid))
                    if e:
                        v["edits"][str(sid)] = orient.turn_edit(e, q % 4)

            self.projects.update(rec["id"], change)
        self.clear_base_cache()
        with _CACHE_LOCK:
            self._drafts.clear()
        return dict(ok=True, orient=k)

    def full(self, sid: int) -> bytes:
        """选片时看 100%：照片的真实像素。一张好几 MB，不放进磁盘缓存。"""
        row = self._shot_files(sid)
        stamp = file_stamp(row, "jpg") or file_stamp(row, "raw")
        buf = io.BytesIO()
        load_preview(stamp[0], 20000).save(buf, "JPEG", quality=92)
        return buf.getvalue()


def _read_cached_jpeg(path: Path) -> bytes | None:
    try:
        data = path.read_bytes()
        if data.endswith(b"\xff\xd9"):
            with Image.open(io.BytesIO(data)) as im:
                if im.format == "JPEG":
                    im.load()
                    return data
    except (OSError, SyntaxError):
        pass
    return None


def make_handler(app: App):
    class H(BaseHTTPRequestHandler):
        def handle(self):
            if isinstance(app, App):
                i18n.language.set(i18n.read_language(app.cfg.data) or "zh")
            super().handle()

        def _language(self):
            from .styles import BUILTIN
            lang = i18n.language.get()
            self._json(dict(language=lang, languages=i18n.LANGUAGES, first=i18n.first_run(app.cfg.data),
                            messages=i18n.translations(lang), builtin_styles=["本色", *(s.name for s in BUILTIN)]))

        def log_message(self, *a):
            pass

        def _send(self, code, body: bytes, ctype="application/json; charset=utf-8", *, no_cache=False):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            if no_cache:
                self.send_header("Cache-Control", "no-cache")
            try:
                self.end_headers()
                self.wfile.write(body)
            except ConnectionError:          # 切走照片时网页会取消旧请求，不算出错，不记进反馈
                self.close_connection = True

        def _web(self, name):
            # 只接收单个文件名，拒绝子路径、Windows 盘符和符号链接。
            ctype = _WEB_TYPES.get(Path(name).suffix)
            if not ctype or any(c in name for c in "/\\:\0"):
                return self._json({"error": "not found"}, 404)
            path = _WEB_DIR / name
            if path.is_symlink() or not path.is_file():
                return self._json({"error": "not found"}, 404)
            self._send(200, path.read_bytes(), f"{ctype}; charset=utf-8", no_cache=True)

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
                    return self._web("index.html")
                if u.path.startswith("/web/"):
                    return self._web(unquote(u.path[5:]))
                if u.path == "/api/language":
                    return self._language()
                if u.path == "/api/projects":
                    from .prefs import list_users
                    ev = app._recent_events()
                    ps = [app.project_summary(p, ev) for p in app.projects.all()
                          if p.get("profile") in (None, app.profile.name)]
                    ps.sort(key=lambda p: p["day"] or p["created"], reverse=True)
                    return self._json(dict(projects=ps, broken=len(app.projects.broken), profile=app.profile.name,
                                           user=next((x for x in list_users(app.cfg.profiles)
                                                      if x["name"] == app.profile.name), None),
                                           experience=app.profile.settings.get("experience")))
                if u.path == "/api/project":
                    return self._json(app.project_view(q["id"][0]))
                if u.path.startswith("/thumb/"):
                    return self._send(200, app.thumb(int(u.path.split("/")[2]), int(q.get("s", ["440"])[0])),
                                      "image/jpeg", no_cache=True)
                if u.path == "/api/import/status":
                    job = app.get_job(q["job"][0])
                    state = dict(job.state) if job else {"stage": source("出错"), "error": t("找不到任务")}
                    stage = state["stage"]
                    state["status"] = {"完成": "done", "出错": "error", "已取消": "cancelled"}.get(stage, "running")
                    state["stage_label"] = t(stage)
                    state["cancelling"] = bool(job and job.cancelled and state["status"] == "running")
                    if state.get("message"):
                        state["message"] = t(state["message"])
                    if state.get("skipped"):
                        state["skipped"] = [dict(row, why=t(row["why"])) for row in state["skipped"]]
                    if state.get("said"):
                        state["said"] = [t(x) for x in state["said"]]
                    return self._json(state)
                if u.path == "/api/styles":
                    return self._json([dict(name=source("本色"), note=source("还原你拍摄时看到的样子"))] +
                                      [dict(name=s.name, note=s.note, **({"mine": True} if mine else {}), **({"group": s.group} if s.group else {}))
                                       for s, mine in app.style_list()])
                if u.path == "/api/cache":
                    return self._json(app.cache_info())
                if u.path == "/api/profile":
                    return self._json(app.profile_info())
                if u.path == "/avatar":
                    from .prefs import avatar_file
                    path = avatar_file(app.cfg.profiles, q["name"][0])
                    if not path:
                        return self._json({"error": "not found"}, 404)
                    return self._send(200, path.read_bytes(), "image/jpeg", no_cache=True)
                if u.path == "/api/profile/export":
                    from .sharing import PROFILE_EXT, export_profile
                    from urllib.parse import quote
                    data = export_profile(app.profile)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Disposition",
                                     f"attachment; filename*=UTF-8''{quote(app.profile.label + PROFILE_EXT)}")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if u.path == "/api/review":
                    return self._json(app.review(q["project"][0]))
                if u.path == "/api/style_hint":
                    return self._json(app.style_hint(int(q["id"][0])))
                if u.path == "/api/auto":
                    sid = int(q["id"][0])
                    return self._json(app.suggest_ops(sid) if "suggest" in q else app.auto_ops(sid, "all" in q))
                if u.path == "/api/denoise_hint":
                    return self._json(app.denoise_hint(int(q["id"][0])) or {})
                if u.path.startswith("/nine/"):
                    job = app.get_job(u.path.split("/")[2])
                    if not job or not getattr(job, "preview", None):
                        return self._json({"error": "not found"}, 404)
                    return self._send(200, job.preview, "image/jpeg")
                if u.path.startswith(("/styles/", "/look/", "/mask/", "/orig/")) and app.missing(int(u.path.split("/")[2])):
                    # 原片读不到（移动硬盘没插、文件被挪走）：说清楚，不要底层的「Input/output error」
                    return self._json({"error": t("找不到这张的原片：可能是移动硬盘没插上，或者文件被移动、改了名。插上硬盘后再点一下这张就好。"),
                                       "missing": True}, 404)
                if u.path.startswith("/styles/"):
                    from . import geometry as G
                    c = G.clean(json.loads(q["c"][0])) if "c" in q and len(q["c"][0]) < 300 else None
                    return self._send(200, app.style_sheet(int(u.path.split("/")[2]), c, "po" not in q), "image/jpeg", no_cache=True)
                if u.path.startswith("/look/"):
                    from . import geometry as G
                    sid = int(u.path.split("/")[2])
                    if q.get("v", [""])[0] == "warm":     # 胶片条里下一张：先把 RAW 解出来放进缓存，点过去就不用等
                        app.base_render(sid, _view_size(q))
                        app.extra(sid)
                        return self._send(204, b"", "text/plain")
                    ops = _clean_ops(json.loads(q["t"][0])) if "t" in q and len(q["t"][0]) < 8000 else {}
                    c = G.clean(json.loads(q["c"][0])) if "c" in q and len(q["c"][0]) < 300 else None
                    w = _view_size(q)
                    if "p" in q:                          # 导出页的小图：直接用项目里存下来的蒙版和去污点
                        ms, sp = app.saved_local(q["p"][0], sid, q.get("ver", [None])[0])
                    else:
                        ms, sp = (app.drafted(q.get("m", [""])[0], k) for k in (0, 1))
                    return self._send(200, (app.aside() if "bg" in q else app).look(sid, q.get("style", ["本色"])[0], float(q.get("s", ["1"])[0]),
                                                    w, ops, c, ms, sp,
                                                    q.get("v", [""])[0] == "dust", q.get("v", [""])[0], "live" in q, "nw" not in q), "image/jpeg", no_cache=True)
                if u.path.startswith("/mask/"):
                    from . import geometry as G
                    c = G.clean(json.loads(q["c"][0])) if "c" in q and len(q["c"][0]) < 300 else None
                    ops = _clean_ops(json.loads(q["t"][0])) if "t" in q and len(q["t"][0]) < 300 else {}
                    return self._send(200, app.mask_image(int(u.path.split("/")[2]), q["m"][0], q["k"][0], q.get("p", [None])[0],
                                                          max(200, min(1400, int(q.get("w", ["1000"])[0]))), c,
                                                          app.split(int(u.path.split("/")[2]), ops)[0]), "image/png", no_cache=True)
                if u.path == "/api/mask_hint":
                    from .mask_pref import choices, suggest
                    return self._json(suggest(choices(app.profile.read_events())))
                if u.path == "/api/feedback":
                    from . import feedback
                    return self._json(dict(info=feedback.info(app, i18n.language.get()), github=feedback.GITHUB, email=feedback.EMAIL))
                if u.path == "/api/lens":
                    return self._json(dict(state=app.lens_state(int(q["id"][0]))))
                if u.path == "/api/aidn":
                    return self._json(app.ai_state(int(q["id"][0])))
                if u.path == "/api/people":
                    return self._json({"people": app.people_in(int(q["id"][0])) is not None})
                if u.path == "/api/models":
                    from .models import state
                    return self._json(state(app))
                if u.path == "/api/vision":
                    return self._json(app.vision_state())
                if u.path == "/api/mask/kinds":
                    return self._json(app.finder.kinds())
                if u.path == "/api/mask/sample":
                    sid, ops = int(q["id"][0]), _clean_ops(json.loads(q.get("t", ["{}"])[0]))
                    return self._json({"color": app.mask_sample(sid, float(q["x"][0]), float(q["y"][0]), app.split(sid, ops)[0])})
                if u.path.startswith("/orig/"):
                    from . import geometry as G
                    c = G.clean(json.loads(q["c"][0])) if "c" in q and len(q["c"][0]) < 300 else None
                    w = _view_size(q)
                    return self._send(200, app.original(int(u.path.split("/")[2]), w, c), "image/jpeg")
                if u.path == "/api/wb":
                    from . import geometry as G
                    c = G.clean(json.loads(q["c"][0])) if "c" in q and len(q["c"][0]) < 300 else None
                    return self._json(app.wb_pick(int(q["id"][0]), q.get("style", ["本色"])[0],
                                                  float(q.get("s", ["1"])[0]), c, float(q["x"][0]), float(q["y"][0]),
                                                  "po" not in q))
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
                    try:
                        sid = int(u.path.split("/")[2])
                        x, y, w, h = (float(q[k][0]) for k in "xywh")
                        crop = app.quiz_crop(sid, x, y, w, h)
                    except ValueError:
                        return self._json({"error": t("裁剪参数无效，请检查照片编号、裁剪范围和大小")}, 400)
                    return self._send(200, crop, "image/jpeg")
                if u.path.startswith("/full/"):
                    return self._send(200, app.full(int(u.path.split("/")[2])), "image/jpeg", no_cache=True)
                self._json({"error": "not found"}, 404)
            except OriginalMissing as e:
                self._json({"error": str(e), "missing": True}, 404)
            except FileNotFoundError:
                self._json({"error": t("找不到请求的资源")}, 404)
            except KeyError as e:
                self._json({"error": t("缺少或无法识别的参数：{e}", e=e)}, 400)
            except Exception as e:
                from . import feedback
                feedback.note(e, u.path.split("/")[1])
                self._json({"error": str(e)}, 500)

        def do_POST(self):
            if not self._local_only():
                return
            # 只接受 JSON：其他网站的普通表单无法不经预检就发这种请求（防 CSRF）
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self._json({"error": "json only"}, 415)
            u = urlparse(self.path)
            try:
                n = int(self.headers.get("Content-Length", 0))
                if n < 0:
                    return self._json({"error": t("请求长度不正确")}, 400)
                b = json.loads(self.rfile.read(n) or b"{}", parse_constant=_no_constant)
            except ValueError:
                return self._json({"error": t("请求内容不是有效的 JSON")}, 400)
            if not isinstance(b, dict):
                return self._json({"error": t("请提交 JSON 对象")}, 400)
            if who := app.foreign(b.get("project")):
                return self._json({"error": t("这是「{name}」的项目，先点主页右上角的头像切换过去。", name=who)}, 400)
            try:
                if u.path == "/api/language":
                    i18n.save_language(app.cfg.data, b.get("language"))
                    i18n.language.set(b["language"])
                    return self._language()
                if u.path == "/api/stars":
                    return self._json(app.set_stars(b["project"], int(b["id"]), int(b["n"])))
                if u.path == "/api/toggle":
                    return self._json(dict(selected=app.toggle(b["project"], int(b["id"]), bool(b["on"]))))
                if u.path == "/api/quiz":
                    return self._json(app.quiz_submit(b["answers"]))
                if u.path.startswith("/api/profile/") or u.path.startswith("/api/style/"):
                    from .sharing import free_name, import_profile, name_conflict, save_style, style_code, style_from_code

                    def save_imported(style):
                        """导入的风格：重名时先不存，告诉前端让用户选另起名字还是替换自己的同名风格。"""
                        name = str(b.get("name") or "").strip()[:40]
                        if name:
                            style.name = name
                        overwrite = bool(b.get("overwrite"))
                        clash = name_conflict(profile, style.name)
                        if clash and not (overwrite and clash == "mine"):
                            return self._json({"conflict": style.name, "can_overwrite": clash == "mine",
                                               "suggest": free_name(profile, style.name)})
                        return self._json({"name": save_style(profile, style, overwrite=overwrite)})
                    try:
                        act = u.path.rsplit("/", 1)[1]
                        profile = app.profile
                        if act == "switch":
                            app.switch_profile(b["name"])
                        elif act == "create":
                            name = str(b["name"]).strip()[:30]
                            if not name:
                                raise ValueError(t("名字不能为空"))
                            app.switch_profile(name, create=True)
                        elif act == "rename":
                            profile.rename(app.cfg.profiles, b["name"])
                        elif act == "avatar":
                            import base64
                            profile.set_avatar(base64.b64decode(str(b.get("data") or "").rpartition(",")[2]))
                        elif act == "new_slot":
                            profile.new_slot(b.get("name") or None)
                            app.clear_base_cache()
                        elif act == "use_slot":
                            profile.use_slot(b["name"])
                            app.clear_base_cache()
                        elif act == "rename_slot":
                            profile.rename_slot(b["name"], b.get("label") or "")
                        elif act == "delete_slot":
                            # 后台任务（导出、学习）认的是开始时的档位，做完之前不能删
                            if any(j.finished_at is None and getattr(getattr(j, "app", None), "_job_slot", None) == b["name"]
                                   for j in list(app.jobs.values())):
                                raise ValueError(t("后台任务正在用这个档位，等它做完再删。"))
                            profile.delete_slot(b["name"])
                            app.clear_base_cache()
                        elif act == "code":
                            return self._json({"code": style_code(app.find_style(b["name"]))})
                        elif act == "save":
                            from .styles import compose
                            name = str(b.get("name", "")).strip()[:40]
                            if not name:
                                raise ValueError(t("名字不能为空"))
                            profile.require_writable()
                            old = str(b.get("style", "本色"))
                            tweak, strength = _clean_ops(b.get("tweak")), float(b.get("strength", 1.0))
                            tweak.pop("protect_off", None)          # 这张照片的选择，不是风格的一部分
                            tweak.pop("fill", None)
                            if tweak.get("denoise_color", 0) < 0:
                                del tweak["denoise_color"]
                            under = None if old == "本色" or strength <= 0 else app.find_style(old, b.get("shot"))
                            if under is None and not tweak:
                                raise ValueError(t("现在就是本色，没有可以存的调整"))
                            return self._json({"name": save_style(profile, compose(name, under, strength, tweak))})
                        elif act == "delete":
                            from .sharing import hide_style
                            hide_style(profile, str(b["name"]))
                            return self._json({"ok": True})
                        elif act == "import_code":
                            profile.require_writable()
                            return save_imported(style_from_code(b["code"]))
                        elif act == "import_file":
                            p = Path(str(b["path"]).strip().strip('"'))
                            if p.suffix.lower() != ".paprofile":
                                profile.require_writable()
                            if p.suffix.lower() == ".cube":
                                from .styles import load_cube
                                return save_imported(load_cube(p))
                            if p.suffix.lower() == ".xmp":
                                from .styles import load_lightroom_preset
                                return save_imported(load_lightroom_preset(p))
                            if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".heic", ".heif", ".hif", ".tif", ".tiff"):
                                from .reference import style_from_reference
                                im = load_preview(str(p), 800)
                                return save_imported(style_from_reference(im, p.stem + t(" 仿色")))
                            if p.suffix.lower() == ".paprofile":
                                prof = import_profile(p.read_bytes(), app.cfg.profiles)
                                return self._json({"name": prof.name, "profile": True})
                            raise ValueError(t("支持 .cube（LUT）、.xmp（Lightroom 预设）、照片（参考图仿色）和 .paprofile（档案）"))
                        elif act == "learning":
                            profile.update_settings(learning=bool(b["on"]))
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
                            naming=str(b.get("naming", "stem")), ids=b.get("ids"), plan=b.get("plan"), **more)
                        return self._json({"job": jid})
                    except ValueError as e:
                        return self._json({"error": str(e)}, 400)
                if u.path == "/api/export/retry":
                    from .exporter import ExportJob
                    job = app.get_job(str(b.get("job")))
                    if not isinstance(job, ExportJob) or job.finished_at is None:
                        return self._json({"error": t("找不到这次导出")}, 404)
                    try:
                        return self._json({"job": app._start_job(job.retry())})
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
                        why, start = b.get("purpose"), str(b.get("start", ""))
                        if why == "style":
                            kinds = ("*.paprofile" if app.profile.settings.get("read_only") else
                                     "*.cube *.xmp *.jpg *.jpeg *.png *.heic *.heif *.hif *.tif *.tiff *.paprofile")
                            return self._json({"path": pick_folder(start, t("选择要导入的文件"), kinds)})
                        return self._json({"path": pick_folder(start, t("选择照片所在的文件夹") if why == "import" else
                                                                t("选择模型放在哪里") if why == "models" else "")})
                    except RuntimeError as e:
                        return self._json({"error": str(e)}, 500)
                if u.path in ("/api/shot/remove", "/api/shot/restore", "/api/shot/reveal"):
                    getattr(app, u.path.rsplit("/", 1)[1] + "_shot")(str(b["project"]), int(b["id"]))
                    return self._json({"ok": True})
                if u.path == "/api/reveal":
                    # 只打开「导出任务」自己的文件夹，不接受任意路径
                    job = app.get_job(str(b.get("job")))
                    if type(job).__name__ != "ExportJob" or job.state.get("stage") not in ("完成", "已取消"):
                        return self._json({"error": t("找不到这次导出")}, 404)
                    import subprocess
                    import sys
                    folder = str(job.folder)
                    # 打开目录的外壳命令随平台而异。
                    if sys.platform == "win32":
                        os.startfile(folder)
                    else:
                        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", folder])
                    return self._json({"ok": True})
                if u.path == "/api/relink":
                    return self._json(app.relink(str(b["project"])))
                if u.path in ("/api/import", "/api/import/check"):
                    try:
                        items = b.get("items")
                        if items is None and not isinstance(b.get("folder"), str):
                            raise ValueError(t("找不到这个文件夹"))
                        if u.path == "/api/import/check":
                            from .importer import formats
                            return self._json(formats(b.get("folder"), items))
                        return self._json({"job": app.start_import(b.get("folder"), bool(b.get("by_shoot_date")),
                                                                   b.get("into") or None, items,
                                                                   b.get("name") if isinstance(b.get("name"), str) else None, b.get("kind"))})
                    except ValueError as e:
                        return self._json({"error": str(e)}, 400)
                if u.path == "/api/rotate":
                    out = app.rotate(int(b["id"]), int(b.get("q", 1)))
                    # 转过的裁剪、蒙版一起带回去：分两次要的话，中间断一下页面就会拿着旧方向的
                    return self._json(dict(out, project=app.project_view(b["project"])) if b.get("project") else out)
                if u.path == "/api/pano":
                    try:
                        return self._json({"job": app.start_pano(b["project"], b.get("ids") or [], b.get("fill") is True)})
                    except (ValueError, KeyError) as e:
                        return self._json({"error": str(e)}, 400)
                if u.path == "/api/hdr":
                    try:
                        return self._json({"job": app.start_hdr(b["project"], b.get("ids") or [])})
                    except (ValueError, KeyError) as e:
                        return self._json({"error": str(e)}, 400)
                if u.path == "/api/stack":
                    try:
                        return self._json({"job": app.start_stack(b["project"], b.get("ids") or [])})
                    except (ValueError, KeyError) as e:
                        return self._json({"error": str(e)}, 400)
                if u.path == "/api/hdrpano":
                    try:
                        return self._json({"job": app.start_hdrpano(b["project"], b.get("ids") or [], b.get("fill") is True)})
                    except (ValueError, KeyError) as e:
                        return self._json({"error": str(e)}, 400)
                if u.path == "/api/hdrpano/suggest":
                    from .hdr import suggest_pano
                    return self._json({"runs": suggest_pano(app, b["project"])})
                if u.path in ("/api/mean", "/api/median"):
                    try:
                        return self._json({"job": app.start_average(b["project"], b.get("ids") or [], u.path == "/api/median")})
                    except (ValueError, KeyError) as e:
                        return self._json({"error": str(e)}, 400)
                if u.path in ("/api/mean/suggest", "/api/median/suggest"):
                    from .stack import suggest_burst
                    return self._json({"runs": suggest_burst(app, b["project"])})
                if u.path == "/api/stack/suggest":
                    from .stack import suggest as stack_suggest
                    return self._json({"runs": stack_suggest(app, b["project"])})
                if u.path == "/api/hdr/suggest":
                    from .hdr import suggest as hdr_suggest
                    return self._json({"runs": hdr_suggest(app, b["project"])})
                if u.path == "/api/pano/suggest":
                    from .panorama import suggest
                    return self._json({"runs": suggest(app, b["project"])})
                if u.path == "/api/mask/draft":
                    return self._json(app.mask_draft(b.get("masks"), b.get("heal"), int(b["shot"]) if b.get("shot") is not None else None))
                if u.path == "/api/crop/upright":
                    from .geometry import upright
                    return self._json(upright(load_preview(app.path_of(int(b["shot"])), 1400)))
                if u.path == "/api/heal/find":
                    from . import heal
                    return self._json({"heal": heal.find_dust(app.base_render(int(b["shot"]), 2400, cache=False))})
                if u.path == "/api/mask/check":
                    from .denoise import split
                    return self._json({"parts": app.mask_check(int(b["shot"]), b["token"], app.split(int(b["shot"]), _clean_ops(b.get("t")))[0])})
                if u.path == "/api/look/choose":
                    # 风格本身不学习，只记下「这张照片选了哪个风格、多浓」
                    from . import geometry as G
                    from . import versions as V
                    pid, sid = b["project"], int(b["shot"])
                    ed = dict(style=str(b["style"]), strength=float(b.get("strength", 1.0)), tweak=_clean_ops(b.get("tweak")))
                    c = G.clean(b.get("crop"))
                    from . import masks as M
                    from . import heal
                    ms, sp = M.clean(b.get("masks"), _clean_ops), heal.clean(b.get("heal"))
                    full = dict(ed, **({"crop": c} if c else {}), **({"masks": ms} if ms else {}), **({"heal": sp} if sp else {}))

                    def save_edit(rec):
                        require_shots(rec, [sid])
                        if "version" in b and not b["version"]:
                            raise KeyError("version")
                        V.set_edit(rec, sid, full, b.get("version"))

                    try:
                        app.projects.update(pid, save_edit)
                    except KeyError:
                        return self._json({"error": t("这个调色版本已不存在，请刷新项目后再试")}, 409)
                    if b.get("log", True):          # 拖滑块时的自动保存不记录，离开这张时记一次
                        from .mask_pref import summary
                        extra = {"masks": mm} if (mm := summary(ms)) else {}
                        app.profile.log("style_choice", shot=sid, **ed, **extra)
                    return self._json({"ok": True})
                if u.path == "/api/recommend":
                    return self._json(app.recommend_styles(b["project"], b["ids"], b.get("skip") or ()))
                if u.path in ("/api/recommend/apply", "/api/recommend/restore"):
                    try:
                        if not b.get("version"):
                            raise KeyError("version")
                        if u.path.endswith("apply"):
                            return self._json(app.apply_style(b["project"], b["ids"], str(b["style"]),
                                                              float(b.get("strength", 1.0)), b["version"]))
                        return self._json(app.restore_edits(b["project"], b["before"], b["version"], b.get("logged") or (),
                                                            b.get("applied")))
                    except KeyError:
                        return self._json({"error": t("这个调色版本或风格已不存在，请刷新项目后再试")}, 409)
                if u.path.startswith("/api/version/"):
                    from . import versions as V
                    act = u.path.rsplit("/", 1)[1]
                    if act not in ("create", "switch", "rename", "delete"):
                        return self._json({"error": "not found"}, 404)

                    def change_version(rec):
                        if act == "create":
                            V.create(rec, str(b.get("name", "")), str(b.get("style", "本色")),
                                     float(b.get("strength", 1.0)), b.get("copy_from"))
                        elif act == "switch":
                            V.switch(rec, str(b["id"]))
                        elif act == "rename":
                            V.rename(rec, str(b["id"]), str(b.get("name", "")))
                        elif act == "delete":
                            V.delete(rec, str(b["id"]))

                    try:
                        rec = app.projects.update(b["project"], change_version)
                        return self._json(dict(versions=V.summaries(rec),
                                               active=rec["active_version"]))
                    except (KeyError, ValueError) as e:
                        return self._json({"error": str(e)}, 400)
                if u.path == "/api/sync":
                    from .intent import SyncJob
                    pid, src = b["project"], int(b["src"])
                    targets = [int(x) for x in b.get("targets", [])]
                    try:
                        job = SyncJob(app, pid, src, targets, bool(b.get("adapt")), version=b.get("version"),
                                      masks=bool(b.get("masks")), heal=bool(b.get("heal")), denoise=bool(b.get("denoise")))
                    except KeyError:
                        return self._json({"error": t("这个调色版本已不存在，请刷新项目后再试")}, 409)
                    return self._json({"job": app._start_job(job)})
                if u.path == "/api/tweak":
                    from .tweak import merge, parse
                    ops, ok, bad = parse(str(b.get("text", ""))[:200])
                    app.profile.log("tweak", shot=b.get("shot"), text=str(b.get("text", ""))[:200], understood=ok)
                    return self._json(dict(ops=merge(_clean_ops(b.get("ops")), ops), understood=ok, unknown=bad))
                if u.path == "/api/project/delete":
                    app.delete_project(str(b["id"]))
                    return self._json({"ok": True})
                if u.path == "/api/project/restore":
                    app.projects.restore(str(b["id"]))
                    return self._json({"ok": True})
                if u.path == "/api/cache/clear":
                    return self._json(app.clear_cache(b.get("kinds")))
                if u.path == "/api/job/cancel":
                    if job := app.get_job(str(b.get("job"))):
                        job.cancel()
                    return self._json({"ok": True})
                if u.path == "/api/rename":
                    app.projects.rename(b["id"], b["name"])
                    return self._json({"ok": True})
                if u.path == "/api/aidn/run":
                    try:
                        return self._json(dict(job=app.start_ai("run", b.get("id"))))
                    except ValueError as e:
                        return self._json(dict(error=str(e)))
                if u.path in ("/api/models/start", "/api/models/delete", "/api/models/dir"):
                    from . import models as M
                    try:
                        if u.path == "/api/models/start":
                            return self._json(dict(job=app.start_models(b.get("keys") or ())))
                        if u.path == "/api/models/delete":
                            M.remove(app, str(b.get("key")))
                        else:
                            M.move(app, str(b.get("dir", "")))
                        return self._json(M.state(app))
                    except ValueError as e:
                        return self._json(dict(error=str(e)))
                if u.path == "/api/vision/start":
                    try:
                        return self._json(dict(job=app.start_vision()))
                    except ValueError as e:
                        return self._json(dict(error=str(e)))
                if u.path == "/api/lensdb/download":
                    try:
                        return self._json(dict(ok=True, lenses=app.download_lensdb()))
                    except Exception as e:
                        return self._json(dict(ok=False, error=t("镜头库没有下载成功，请检查网络后再试。") + f"（{type(e).__name__}）"))
                if u.path == "/api/update/check":
                    from . import update
                    try:
                        return self._json(update.check(i18n.language.get()))
                    except Exception as e:      # 断网、超时、GitHub 打不开，都只是「没查到」
                        return self._json(dict(error=type(e).__name__))
                if u.path == "/api/settings":
                    changes = {k: v for k, v in b.items() if k in ("experience", "learning", "two_layer_presets", "experimental")}
                    if "experimental" in changes:
                        from . import CHANNEL
                        changes["experimental"] = bool(changes["experimental"]) and CHANNEL != "release"
                    return self._json(app.profile.update_settings(**changes))
                if u.path == "/api/learn/color":
                    return self._json({"job": app.start_color_learn()})
                if u.path == "/api/learn":
                    from .learn import learning_result
                    return self._json(learning_result(app))
                self._json({"error": "not found"}, 404)
            except ReadOnlyProfile as e:
                self._json({"error": str(e)}, 400)
            except OriginalMissing as e:
                self._json({"error": str(e), "missing": True}, 404)
            except FileNotFoundError:
                self._json({"error": t("找不到请求的资源")}, 404)
            except ValueError as e:
                self._json({"error": str(e)}, 400)
            except KeyError as e:
                self._json({"error": t("缺少或无法识别的参数：{e}", e=e)}, 400)
            except Exception as e:
                from . import feedback
                feedback.note(e, u.path.split("/")[1])
                self._json({"error": str(e)}, 500)
    return H


class _Server(ThreadingHTTPServer):
    def __init__(self, address, app, handler=None):
        super().__init__(address, handler or make_handler(app))
        self.app = app
        self._next_cleanup = 0

    def server_bind(self):
        # 标准库会在这里反查主机名，用不到，在 Mac 上却可能要等很久，窗口迟迟打不开
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def service_actions(self):
        # 没人再轮询时也要释放已过期的九图预览。
        now = time.monotonic()
        if now >= self._next_cleanup:
            if self.app is not None:
                with self.app._jobs_lock:
                    self.app._prune_jobs()
            self._next_cleanup = now + 60


def serve(cfg, profile=None, port=8765, log=print):
    app = App(cfg, profile)
    srv = _Server(("127.0.0.1", port), app)
    log(f"选片界面：http://127.0.0.1:{port}  （档案：{profile}，按 Ctrl+C 退出）")
    srv.serve_forever()
