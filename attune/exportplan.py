"""导出方案：把一次导出的设置存下来，下次直接用；默认导出到系统的「下载」文件夹。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from . import outfmt

DEFAULT = dict(fmt="jpeg", size=3000, quality=95, naming="stem", prefix="", originals="none", xmp=True,
               artist="", copyright="", sharpen="none", base="", sub=True)


def downloads_dir() -> Path:
    """系统的「下载」文件夹：Windows 读系统设置（用户可能把它挪到了别的盘），Mac / Linux 是 ~/Downloads。"""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes
            from uuid import UUID

            class GUID(ctypes.Structure):
                _fields_ = [("d1", wintypes.DWORD), ("d2", wintypes.WORD), ("d3", wintypes.WORD), ("d4", ctypes.c_ubyte * 8)]

            u = UUID("374DE290-123F-4565-9164-39C4925E467B")               # FOLDERID_Downloads
            g = GUID(u.fields[0], u.fields[1], u.fields[2], (ctypes.c_ubyte * 8)(*u.bytes[8:]))
            p = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(p)) == 0:
                path = Path(p.value)
                ctypes.windll.ole32.CoTaskMemFree(p)
                if path.exists():
                    return path
        except Exception:
            pass
    d = Path.home() / "Downloads"
    return d if d.exists() else Path.home()


def clean(plan: dict | None) -> dict:
    p = dict(DEFAULT)
    for k, v in (plan or {}).items():
        if k not in DEFAULT:
            continue
        if k == "fmt":
            v = v if v == "none" or v in outfmt.FORMATS else "jpeg"
        elif k in ("size", "quality"):
            try:
                v = int(v)
            except (TypeError, ValueError):
                continue
            v = max(0, min(12000, v)) if k == "size" else max(60, min(100, v))
        elif k == "naming":
            v = v if v in ("stem", "seq", "date", "custom") else "stem"
        elif k == "originals":
            v = v if v in ("none", "raw", "all") else "none"
        elif k == "sharpen":
            v = v if v in ("none", "screen", "print") else "none"
        elif k in ("xmp", "sub"):
            v = bool(v)
        elif k in ("artist", "copyright") and not isinstance(v, str):
            continue
        else:
            v = outfmt._clean_text(str(v), 400 if k == "base" else 200)
        p[k] = v
    return p


class Plans:
    def __init__(self, folder: Path):
        self.path = Path(folder) / "export_plans.json"

    def read(self) -> dict:
        try:
            d = json.loads(self.path.read_text("utf-8"))
        except (OSError, ValueError):
            d = {}
        return dict(last=clean(d["last"]) if d.get("last") else None,
                    saved=[dict(name=s["name"], plan=clean(s.get("plan"))) for s in d.get("saved", []) if s.get("name")])

    def _write(self, d: dict):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), "utf-8")
        tmp.replace(self.path)

    def set_last(self, plan: dict):
        d = self.read()
        d["last"] = clean(plan)
        self._write(d)

    def save(self, name: str, plan: dict):
        name = outfmt._clean_text(name, 40)
        if not name:
            raise ValueError("给这个方案起个名字")
        d = self.read()
        d["saved"] = [s for s in d["saved"] if s["name"] != name] + [dict(name=name, plan=clean(plan))]
        if len(d["saved"]) > 30:   # 不悄悄删掉用户的老方案，让用户自己决定删哪个
            raise ValueError("方案太多了（最多 30 个），先删掉一些")
        self._write(d)

    def delete(self, name: str):
        d = self.read()
        d["saved"] = [s for s in d["saved"] if s["name"] != name]
        self._write(d)


_PICK = r"""
import sys, tkinter as tk
from tkinter import filedialog
r = tk.Tk(); r.withdraw(); r.attributes('-topmost', True)
p = filedialog.askdirectory(initialdir=sys.argv[1] or None, title='选择导出到哪个文件夹', mustexist=False)
sys.stdout.buffer.write((p or '').encode('utf-8'))
"""


def pick_folder(start: str = "") -> str:
    """弹出系统的选择文件夹窗口（单独一个进程，不卡住服务）。取消返回空字符串。"""
    start = start if start and os.path.isdir(start) else ""
    r = subprocess.run([sys.executable, "-c", _PICK, start], capture_output=True, timeout=600,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return r.stdout.decode("utf-8", "ignore").strip().replace("/", os.sep)
