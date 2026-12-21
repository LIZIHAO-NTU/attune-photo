"""导出：把项目里选中的照片导出到用户指定的文件夹。

- 成片：JPEG / TIFF 16 位 / TIFF 8 位 / PNG / WebP / AVIF，统一嵌入 sRGB 色彩配置。
  「本色」（有按画面学到的偏好就叠加），如果你给这张调过，就按你的风格、强度、滑块和裁剪。
- 可选：同时复制原片（RAW、相机 JPG，连同已有的 .xmp），方便之后用别的软件重新修。
  复制完核对大小，原片本身从不移动、从不修改。
- 可选：写 .xmp 星级文件，复制原片时也写入裁剪和拉直；作者、版权（写进 EXIF 和 XMP）。
- 不带任何位置信息（只保留拍摄时间、相机、镜头和曝光参数）。
"""
from __future__ import annotations

import io
import shutil
import threading
import time
from pathlib import Path

import numpy as np
from PIL import Image

from . import geometry as G
from . import outfmt
from . import versions as V
from .style_pref import choices
from .styles import apply
from .xmp import sidecar_path, write_rating

NAMINGS = ("stem", "seq", "date", "custom")
ORIGINALS = ("none", "raw", "all")
SHARPEN = {"none": 0.0, "screen": 0.25, "print": 0.55}
_WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
    f"{prefix}{digit}" for prefix in ("COM", "LPT") for digit in "123456789¹²³"
}


def _exif_without_gps(src: str):
    """只复制拍摄时间、相机、镜头、曝光参数，不复制 GPS 和其他个人信息。"""
    try:
        with Image.open(src) as im:
            ex = im.getexif()
    except Exception:
        return None
    keep = Image.Exif()
    for tag in (0x010F, 0x0110, 0x0132):                 # Make, Model, DateTime
        if tag in ex:
            keep[tag] = ex[tag]
    sub = ex.get_ifd(0x8769)
    if sub:
        ifd = keep.get_ifd(0x8769)
        for tag in (0x9003, 0x9011, 0x829A, 0x829D, 0x8827, 0x920A, 0xA434):  # 时间、时区、快门、光圈、ISO、焦距、镜头
            if tag in sub:
                ifd[tag] = sub[tag]
    return keep


def _safe(name: str) -> str:
    """用作文件名 / 文件夹名：替换 Windows 不允许的字符，避开保留名。"""
    cleaned = "".join("_" if ch in '<>:"/\\|?*' or ord(ch) < 32 else ch for ch in name).strip(" .") or "照片"
    stem, dot, rest = cleaned.partition(".")
    # Windows 判断设备名时也会忽略扩展名前的空格。
    stem = stem.rstrip(" ")
    if stem.upper() in _WINDOWS_RESERVED:
        return f"{stem}_{dot}{rest}"
    return cleaned


def _free(folder: Path, stem: str, ext: str) -> Path:
    # 默认文件名和九图指定的文件名也要经过同一套规则。
    stem = _safe(stem)
    out = folder / f"{stem}{ext}"
    n = 1
    while out.exists():
        out = folder / f"{stem}（{n}）{ext}"
        n += 1
    return out


def copy_verified(src: Path, folder: Path, name: str | None = None) -> Path:
    """复制一个原片文件：先写 .part，核对大小后再改名。原文件只读不动。"""
    safe = Path(_safe(name or src.name))       # 原片在其他系统上可能有 Windows 禁用的字符
    dst = _free(folder, safe.stem, safe.suffix)
    tmp = dst.with_name(dst.name + ".part")
    shutil.copy2(src, tmp)
    if tmp.stat().st_size != src.stat().st_size:
        tmp.unlink(missing_ok=True)
        raise OSError(f"复制 {src.name} 时大小不一致，已放弃这个文件")
    tmp.replace(dst)
    return dst


class ExportJob:
    def __init__(self, app, pid: str, folder: str, size: int = 3000, xmp: bool = True,
                 ids: list[int] | None = None, overrides: dict | None = None, version: str | None = None,
                 quality: int = 95, naming: str = "stem", fmt: str = "jpeg", originals: str = "none",
                 artist: str = "", copyright: str = "", sharpen: str = "none", prefix: str = ""):
        """ids：只导出这些（默认 = 项目里已选的）。overrides[id]：dict(style, strength, delta, name)，
        九图导出用来指定统一风格、统一色调的调整量和 01–09 的文件名。
        size：长边像素，0 = 原尺寸（RAW 按解码出的最大尺寸）。
        naming：stem 原文件名 / seq 项目名_序号 / date 拍摄日期_原文件名 / custom 自定义文字_序号。
        fmt：outfmt.FORMATS 之一，或 none（只复制原片）。originals：none / raw（有 RAW 复制 RAW，没有就复制 JPG）/ all。"""
        if not folder or not str(folder).strip():
            raise ValueError("请填写导出到哪个文件夹")
        if fmt != "none" and fmt not in outfmt.FORMATS:
            raise ValueError("不认识的格式")
        if originals not in ORIGINALS:
            raise ValueError("原片选项不对")
        if fmt == "none" and originals == "none":
            raise ValueError("成片和原片至少要导出一样")
        self.app, self.pid, self.xmp = app, pid, xmp
        self.size = 0 if not size or size <= 0 else max(320, min(12000, int(size)))
        self.quality = max(60, min(100, int(quality)))
        self.naming = naming if naming in NAMINGS else "stem"
        self.prefix = _safe(outfmt._clean_text(prefix, 60)) if prefix else ""
        self.fmt, self.originals = fmt, originals
        self.artist, self.copyright = outfmt._clean_text(artist), outfmt._clean_text(copyright)
        self.sharpen = SHARPEN.get(sharpen, 0.0)
        self.ids, self.overrides, self.version = ids, overrides or {}, version
        self.folder = Path(folder.strip().strip('"')).expanduser()
        if not self.folder.is_absolute() or not Path(self.folder.anchor).exists():
            raise ValueError("请填写完整的文件夹路径，并确认所在的磁盘已连接")
        both = fmt != "none" and originals != "none"
        self.out_dir = self.folder / "成片" if both else self.folder
        self.orig_dir = self.folder / "原片" if both else self.folder
        self.state = dict(stage="排队中", done=0, total=0, error=None, folder=str(self.folder))
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self.thread.start()
        return self

    def _name(self, k: int, r: dict, ov: dict, rec: dict) -> str:
        if ov.get("name"):
            return ov["name"]
        if self.naming == "seq":
            return f"{_safe(rec['name'])}_{k + 1:03d}"
        if self.naming == "custom":
            return f"{self.prefix or _safe(rec['name'])}_{k + 1:03d}"
        if self.naming == "date" and "shot_time" in r.keys() and r["shot_time"]:
            return f"{str(r['shot_time'])[:10].replace('-', '').replace(':', '')}_{r['stem']}"
        return r["stem"]

    def _preview_aspect(self, sid: int) -> float:
        with Image.open(io.BytesIO(self.app.thumb(sid, 440))) as t:
            return t.width / t.height

    def _render(self, sid: int, ov: dict, c: dict | None, geo: dict | None):
        app = self.app
        # 裁剪后还要有目标尺寸：按裁剪框放大解码尺寸
        need = 100000 if not self.size else self.size
        if geo and self.size:
            ar = self._preview_aspect(sid)
            wn, hn = (1.0, 1 / ar) if ar >= 1 else (ar, 1.0)          # 以长边 = 1 计
            need = min(100000, int(self.size / max(geo["w"] * wn, geo["h"] * hn, 0.05)) + 1)
        x = app.base_render(sid, need, cache=False)
        aspect = x.shape[1] / x.shape[0]
        x = G.apply(x, geo)   # 先裁剪 / 拉直，和预览一致
        if ov.get("delta") is not None:
            from .nine import apply_delta
            x = apply_delta(x, np.asarray(ov["delta"], np.float32))
        if c and c["style"] != "本色":
            try:
                x = apply(x, app.find_style(c["style"]), c.get("strength", 1.0))
            except KeyError:
                pass            # 风格已被删除：按本色导出
        if c and c.get("tweak"):
            from .styles import apply_ops
            x = apply_ops(x, c["tweak"])
        x = self._resize(x)
        return self._output_sharpen(x), aspect

    def _resize(self, x):
        h, w = x.shape[:2]
        if self.size and max(h, w) > self.size:
            s = self.size / max(h, w)
            import cv2
            x = cv2.resize(x, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)
        return x

    def _output_sharpen(self, x):
        if self.sharpen:
            from .styles import _detail_scale, _sharpen
            x = np.clip(_sharpen(x, self.sharpen, radius=1.0 / max(_detail_scale(x), 1e-3)), 0, 1)              # 输出锐化：缩小之后做
        return x

    def _run(self):
        try:
            app = self.app
            rec = app.projects.get(self.pid)
            sel = self.ids if self.ids is not None else rec.get("selected", [])
            picks = {p["id"]: p for p in rec.get("picks", [])}
            style_of = {c["shot"]: c for c in choices(app.profile.read_events())}
            self.state.update(stage="导出", total=len(sel))
            with app.cat.lock:
                rows = {r["id"]: r for r in app.cat.shots(f"id IN ({','.join(map(str, sel)) or '0'})")}
            targets = {p.resolve() for p in (self.folder, self.out_dir, self.orig_dir)}
            for r in rows.values():
                f = Path(r["folder"]).resolve()
                # 忽略大小写的文件系统上，不同拼写也可能指向同一个原片文件夹。
                if f in targets or (f.exists() and any(p.exists() and p.samefile(f) for p in targets)):
                    raise ValueError("请选一个新的文件夹：不能导出到原片所在的文件夹（原图永远不动）")
            if self.fmt != "none":
                self.out_dir.mkdir(parents=True, exist_ok=True)
            if self.originals != "none":
                self.orig_dir.mkdir(parents=True, exist_ok=True)
            sizes, copied = [], 0
            ext = outfmt.FORMATS[self.fmt][1] if self.fmt != "none" else ""
            for k, sid in enumerate(sel):
                r = rows[sid]
                ov = self.overrides.get(sid, {})
                # 成片和原片旁车共用所选版本的裁剪。九图有自己的调整，不套用版本裁剪。
                geo = None
                if "style" in ov:
                    edit = ov
                elif rec.get("versions") and (self.fmt != "none" or self.xmp):
                    edit = V.edit_of(rec, sid, self.version)
                    if not ov:
                        geo = G.clean(edit.get("crop"))
                else:
                    edit = style_of.get(sid)  # 老项目按调色记录导出
                aspect = None
                rating = 4 if picks.get(sid, {}).get("status") == "pick" else 3
                rated = set()
                if self.fmt != "none":
                    x, aspect = self._render(sid, ov, edit, geo)
                    sizes.append((x.shape[1], x.shape[0]))
                    out = _free(self.out_dir, self._name(k, r, ov, rec), ext)
                    outfmt.save(x, out, self.fmt, self.quality, _exif_without_gps(r["jpg"] or r["raw"]),
                                self.artist, self.copyright)
                    if self.originals == "none":
                        rated.add(out.with_suffix(".xmp"))
                if self.originals != "none":
                    files = [r["raw"], r["jpg"]] if self.originals == "all" else [r["raw"] or r["jpg"]]
                    for f in filter(None, files):
                        dst = copy_verified(Path(f), self.orig_dir)
                        copied += 1
                        # 旁车跟随清理或避重后的导出名，原片及其旁车只读。
                        side = sidecar_path(Path(f), None)
                        side_dst = dst.with_suffix(".xmp")
                        if side.exists() and not side_dst.exists():
                            copy_verified(side, self.orig_dir, side_dst.name)
                        rated.add(side_dst)
                if self.xmp:
                    crop = geo if self.originals != "none" else None
                    if crop and crop["angle"]:
                        # 只复制原片时不渲染。导入尺寸和预览都已按拍摄方向摆正。
                        if aspect is None:
                            row = dict(r)
                            w, h = row.get("width"), row.get("height")
                            aspect = w / h if w and h else self._preview_aspect(sid)
                        crop = dict(crop, aspect=aspect)
                    for side_dst in rated:
                        write_rating(side_dst, rating, "Green", out_dir=side_dst.parent, crop=crop)
                self.state.update(done=k + 1)
            if sizes:
                longs = sorted(max(s) for s in sizes)
                self.state.update(long_side=[longs[0], longs[-1]])
            self.state.update(copied=copied)
            app.profile.log("export", project=self.pid, n=len(sel), fmt=self.fmt, originals=self.originals)
            self.state.update(stage="完成")
        except Exception as e:
            self.state.update(stage="出错", error=str(e))
