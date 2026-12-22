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

GITHUB = "LIZIHAO-NTU/attune-photo"   # 仓库公开之前，只有开发者自己能打开这个链接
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
             f"{platform.system()} {release} {platform.version()} {platform.machine()}, {os.cpu_count()} CPU",
             f"onnxruntime: {gpu}; culling model: {'yes' if model else 'no'}"]
    return "\n".join(lines + [f"error: {x}" for x in RECENT])