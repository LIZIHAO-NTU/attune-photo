"""反馈：整理一段用户看得懂、能改、不含隐私的说明，由用户自己发出去。

- 程序不联网，也不会自动发送任何东西；
- 只记错误的类型和发生在哪一行代码。错误的原文可能带文件名或路径，所以不记；
- 没有填写的渠道不显示按钮。
"""
from __future__ import annotations

import os
import platform
import sys
import time
import traceback
from collections import deque
from pathlib import Path

from . import __version__

GITHUB = "LIZIHAO-NTU/attune-photo"   # 公开仓库，测试者在这里提 Issue
EMAIL = "zihao027@e.ntu.edu.sg"      # 开发者指定的收反馈邮箱（2026-12-22）

RECENT: deque = deque(maxlen=12)
_HERE = Path(__file__).resolve().parent


def note(e: BaseException, job: str = "") -> None:
    """记下最近一次出错的位置。"""
    where = [f for f in traceback.extract_tb(e.__traceback__) if Path(f.filename).resolve().parent == _HERE]
    spot = f"{Path(where[-1].filename).name}:{where[-1].lineno} {where[-1].name}" if where else "?"
    RECENT.append(f"{time.strftime('%H:%M')} {type(e).__name__} @ {spot}" + (f" ({job})" if job else ""))


def info(app, language: str) -> str:
    try:
        import onnxruntime
        gpu = ", ".join(p.replace("ExecutionProvider", "") for p in onnxruntime.get_available_providers())
    except Exception:
        gpu = "-"
    model = bool(app.cfg.model and Path(app.cfg.model).is_file())
    release = platform.release()
    if sys.platform == "win32" and sys.getwindowsversion().build >= 22000:
        release = "11"               # Windows 11 自报的还是 10
    lines = [f"Attune Photo {__version__} ({'app' if getattr(sys, 'frozen', False) else 'source'}, {language})",
             f"{platform.system()} {release} {platform.version()} {platform.machine()}, {os.cpu_count()} CPU, {_ram()}",
             f"onnxruntime: {gpu}; culling model: {'yes' if model else 'no'}; {_addons()}"]
    lines += _library(app)
    return "\n".join(lines + [f"error: {x}" for x in RECENT])


def _ram() -> str:
    """内存大小（GB）。大图、合成出问题时最常见的原因是内存不够。"""
    try:
        if sys.platform == "win32":
            import ctypes

            class M(ctypes.Structure):
                _fields_ = [("len", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in
                            ("total", "avail", "pt", "pa", "vt", "va", "ve")]
            m = M()
            m.len = ctypes.sizeof(M)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return f"{m.total / 2 ** 30:.0f} GB RAM ({m.avail / 2 ** 30:.0f} GB free)"
        return f"{os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') / 2 ** 30:.0f} GB RAM"
    except Exception:
        return "RAM ?"


def _addons() -> str:
    """点了才下载的东西有没有下载。"""
    out = []
    try:
        from . import lensdb
        out.append(f"lensfun: {'yes' if lensdb.available() else 'no'}")
    except Exception:
        pass
    try:
        from . import ai_denoise
        out.append(f"ai denoise: {'yes' if ai_denoise.ready() else 'no'}")
    except Exception:
        pass
    return "; ".join(out)


def _library(app) -> list[str]:
    """照片库里有哪些相机、哪些格式、多少张。只有相机型号和扩展名，没有文件名和路径。
    别的品牌、别的格式最容易出问题，开发者看这一行就知道要找什么样的照片来复现。"""
    try:
        with app.cat.lock:
            rows = app.cat.db.execute("SELECT model, jpg, raw FROM shots").fetchall()
    except Exception:
        return []
    from collections import Counter
    cams = Counter((r[0] or "?").strip()[:40] for r in rows)
    ext = Counter(Path(r[2] or r[1] or "").suffix.lower() or "?" for r in rows)
    top = lambda c: ", ".join(f"{k} x{v}" for k, v in c.most_common(6))
    return [f"photos: {len(rows)}; formats: {top(ext)}", f"cameras: {top(cams)}"] if rows else ["photos: 0"]