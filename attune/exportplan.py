"""导出方案：把一次导出的设置存下来，下次直接用；默认导出到系统的「下载」文件夹。"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

from . import outfmt
from .i18n import t
from .exportfiles import atomic_output
from .prefs import profile_lock

DEFAULT = dict(fmt="jpeg", size=3000, quality=95, naming="stem", prefix="", originals="none", xmp=True,
               artist="", copyright="", sharpen="none", base="", sub=True)


def downloads_dir() -> Path:
    """系统的「下载」文件夹，找不到系统配置就用 ~/Downloads。"""
    if sys.platform == "win32":
        # Known Folder 只在 Windows 上可用，也可能指向其他盘。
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
                try:
                    if p.value:
                        return Path(p.value)
                finally:
                    ctypes.windll.ole32.CoTaskMemFree(p)
        except Exception:
            pass
    home = Path.home()
    if sys.platform.startswith("linux"):
        # Linux 桌面可能把下载目录改了位置或改成了本地语言名称。
        path = _xdg_path(os.environ.get("XDG_DOWNLOAD_DIR", ""), home)
        if path:
            return path
        config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
        if not config.is_absolute():
            config = home / ".config"
        try:
            for line in (config / "user-dirs.dirs").read_text(encoding="utf-8").splitlines():
                match = re.fullmatch(r'\s*XDG_DOWNLOAD_DIR\s*=\s*"((?:[^"\\]|\\.)*)"\s*(?:#.*)?', line)
                if match and (path := _xdg_path(match[1], home, quoted=True)):
                    return path
        except (OSError, UnicodeError):
            pass
    return home / "Downloads"


def _xdg_path(value: str, home: Path, quoted: bool = False) -> Path | None:
    # 只展开配置支持的 HOME 前缀和引号转义，不执行 shell。
    base = ""
    for prefix in ("$HOME", "${HOME}"):
        if value == prefix or value.startswith(prefix + "/"):
            base, value = str(home), value[len(prefix):]
            break
    if quoted:
        value = re.sub(r'\\(["\\$\x60])', r'\1', value)
    value = base + value
    if value and "\0" not in value:
        path = Path(value)
        if path.is_absolute():
            return path
    return None


def long_side(size: int) -> int:
    size = int(size or 0)
    return 0 if size <= 0 else max(320, min(12000, size))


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
            v = long_side(v) if k == "size" else max(60, min(100, v))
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
    def __init__(self, folder: Path, check_write=None):
        self.path = Path(folder) / "export_plans.json"
        self.check_write = check_write
        self._lock = profile_lock(self.path.parent)

    def read(self) -> dict:
        try:
            with self._lock:
                d = json.loads(self.path.read_text("utf-8"))
            # 有一项不对就整个不动：跳过它再保存，会把用户的方案悄悄弄丢
            if not (isinstance(d, dict) and isinstance(d.get("last") or {}, dict) and isinstance(d.get("saved", []), list)
                    and all(isinstance(s, dict) and isinstance(s.get("name"), str) and isinstance(s.get("plan") or {}, dict)
                            for s in d.get("saved", []))):
                raise ValueError(self.path.name)
        except FileNotFoundError:
            d = {}
        except (OSError, ValueError) as e:
            raise ValueError(t("导出方案暂时无法读取，原文件已保留，请稍后重试")) from e
        return dict(last=clean(d["last"]) if d.get("last") else None,
                    saved=[dict(name=s["name"], plan=clean(s.get("plan"))) for s in d.get("saved", []) if s.get("name")])

    @contextmanager
    def _update(self):
        with self._lock:
            if self.check_write:
                self.check_write()
            d = self.read()
            yield d
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with atomic_output(self.path) as tmp:
                tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), "utf-8")

    def set_last(self, plan: dict):
        with self._update() as d:
            d["last"] = clean(plan)

    def save(self, name: str, plan: dict):
        name = outfmt._clean_text(name, 40)
        if not name:
            raise ValueError(t("给这个方案起个名字"))
        with self._update() as d:
            d["saved"] = [s for s in d["saved"] if s["name"] != name] + [dict(name=name, plan=clean(plan))]
            if len(d["saved"]) > 30:   # 不悄悄删掉用户的老方案，让用户自己决定删哪个
                raise ValueError(t("方案太多了（最多 30 个），先删掉一些"))

    def delete(self, name: str):
        with self._update() as d:
            d["saved"] = [s for s in d["saved"] if s["name"] != name]


# 先告诉 Windows 这个窗口认得高分屏，不然会按 100% 画好再放大，整个窗口都是糊的。
# 很旧的 Windows 10 没有前两个函数，退回最早的那个。
_SHARP = r"""
import ctypes, sys
if sys.platform == 'win32':
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    except AttributeError:
        ctypes.windll.user32.SetProcessDPIAware()
"""
_PICK = _SHARP + r"""
import sys, tkinter as tk
from tkinter import filedialog
r = tk.Tk()
try:
    r.withdraw()
    if sys.platform == 'win32':
        r.attributes('-topmost', True)
    if sys.argv[3:]:
        p = filedialog.askopenfilename(parent=r, initialdir=sys.argv[1] or None, title=sys.argv[2],
                                       filetypes=[(sys.argv[3], sys.argv[3].split())])
    else:
        p = filedialog.askdirectory(parent=r, initialdir=sys.argv[1] or None, title=sys.argv[2], mustexist=False)
finally:
    r.destroy()
sys.stdout.buffer.write((p or '').encode('utf-8'))
"""


def pick_folder(start: str = "", title: str = "", files: str = "") -> str:
    """弹出系统的选择文件夹窗口（单独一个进程，不卡住服务）。取消返回空字符串。
    files：给了就改成选一个文件，内容是能选的类型，比如 "*.cube *.xmp"。"""
    start = start if start and os.path.isdir(start) else ""
    if sys.platform == "darwin":
        return _pick_folder_mac(start, title or t("选择导出到哪个文件夹"), bool(files))
    # Tk 在独立进程的主线程运行，只有 Windows 接受隐藏控制台的启动参数。
    options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    try:
        r = subprocess.run([sys.executable, "-c", _PICK, start, title or t("选择导出到哪个文件夹"), *([files] if files else [])], capture_output=True, timeout=600, **options)
    except subprocess.TimeoutExpired:
        raise RuntimeError(t("选择窗口等太久了，可以把它拖进窗口。")) from None
    except OSError:
        raise RuntimeError(t("打不开选择窗口，可以把它拖进窗口。")) from None
    if r.returncode:
        raise RuntimeError(t("打不开选择窗口：当前 Python 可能缺少 Tk，或系统没有可用的桌面会话。可以把它拖进窗口。"))
    # 保留路径本身的空格，只有 Windows 需要转换 Tk 返回的斜杠。
    path = r.stdout.decode("utf-8")
    return path.replace("/", "\\") if os.name == "nt" else path


def _pick_folder_mac(start: str, title: str, file: bool = False) -> str:
    """macOS 用系统自带的「选择文件夹」窗口（osascript），不依赖 Tk。取消返回空字符串。"""
    def quote(x):
        return '"' + x.replace("\\", "\\\\").replace('"', '\\"') + '"'
    script = f"POSIX path of (choose {'file' if file else 'folder'} with prompt {quote(title)}"
    if start:
        script += f" default location (POSIX file {quote(start)})"
    script += ")"
    try:
        r = subprocess.run(["osascript", "-e", script], capture_output=True, timeout=600)
    except subprocess.TimeoutExpired:
        raise RuntimeError(t("选择窗口等太久了，可以把它拖进窗口。")) from None
    except OSError:
        raise RuntimeError(t("打不开选择窗口，可以把它拖进窗口。")) from None
    if r.returncode:
        if b"-128" in (getattr(r, "stderr", b"") or b""):          # 用户点了取消
            return ""
        raise RuntimeError(t("打不开选择窗口：当前 Python 可能缺少 Tk，或系统没有可用的桌面会话。可以把它拖进窗口。"))
    # osascript 在末尾加一个换行，文件夹路径以 / 结尾；路径本身的空格保留
    path = r.stdout.decode("utf-8").removesuffix("\n")
    return path[:-1] if len(path) > 1 and path.endswith("/") else path
