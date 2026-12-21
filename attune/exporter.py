"""导出：把项目里选中的照片导出到用户指定的文件夹。

- 成片 JPG：「本色」（有按画面学到的偏好就叠加），如果你给这张选过风格，就按你选的风格和强度。
- 可选：同时写一份 .xmp（星级 + 颜色标签），Lightroom / Bridge 可以直接读。
- 导出的 JPG 不带任何位置信息（只保留拍摄时间、相机和镜头）。原图永远不动。
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

import numpy as np
from PIL import Image

from .benshe import develop
from .style_pref import choices
from .styles import apply
from .xmp import write_rating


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


class ExportJob:
    def __init__(self, app, pid: str, folder: str, size: int = 3000, xmp: bool = True,
                 ids: list[int] | None = None, overrides: dict | None = None, version: str | None = None):
        """ids：只导出这些（默认 = 项目里已选的）。overrides[id]：dict(style, strength, delta, name)，
        九图导出用来指定统一风格、统一色调的调整量和 01–09 的文件名。"""
        self.app, self.pid, self.size, self.xmp = app, pid, size, xmp
        self.ids, self.overrides, self.version = ids, overrides or {}, version
        self.folder = Path(folder.strip().strip('"')).expanduser()
        if not self.folder.parent.exists():
            raise ValueError("导出位置的上一级文件夹不存在")
        self.state = dict(stage="排队中", done=0, total=0, error=None, folder=str(self.folder))
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self.thread.start()
        return self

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
            target = self.folder.resolve()
            if any(Path(r["folder"]).resolve() == target for r in rows.values()):
                raise ValueError("请选一个新的文件夹：不能导出到原片所在的文件夹（原图永远不动）")
            self.folder.mkdir(parents=True, exist_ok=True)
            for k, sid in enumerate(sel):
                r = rows[sid]
                src = r["raw"] or r["jpg"]
                x = app.base_render(sid, self.size, cache=False)
                ov = self.overrides.get(sid, {})
                if ov.get("delta") is not None:
                    from .nine import apply_delta
                    x = apply_delta(x, np.asarray(ov["delta"], np.float32))
                if "style" in ov:
                    c = ov
                elif rec.get("versions"):
                    from . import versions as V
                    c = V.edit_of(rec, sid, self.version)       # 按选中的调色版本导出
                else:
                    c = style_of.get(sid)                       # 老项目：按调色记录
                if c and c["style"] != "本色":
                    try:
                        x = apply(x, app.find_style(c["style"]), c.get("strength", 1.0))
                    except KeyError:
                        pass            # 风格已被删除：按本色导出
                if c and c.get("tweak"):
                    from .styles import apply_ops
                    x = apply_ops(x, c["tweak"])    # 你用一句话做过的微调
                stem = ov.get("name") or r["stem"]
                out = self.folder / f"{stem}.jpg"
                n = 1
                while out.exists():
                    out = self.folder / f"{stem}（{n}）.jpg"
                    n += 1
                im = Image.fromarray(np.rint(x * 255).astype(np.uint8))
                ex = _exif_without_gps(r["jpg"] or r["raw"])
                im.save(out, quality=95, **({"exif": ex} if ex else {}))
                if self.xmp:
                    write_rating(src, 4 if picks.get(sid, {}).get("status") == "pick" else 3, "Green",
                                 out_dir=self.folder)
                self.state.update(done=k + 1)
            app.profile.log("export", project=self.pid, n=len(sel))
            self.state.update(stage="完成")
        except Exception as e:
            self.state.update(stage="出错", error=str(e))
