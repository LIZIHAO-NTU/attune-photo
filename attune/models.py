"""点了才下载的 AI 模型：一共有哪几个、放在哪个文件夹、下载、删除、换位置。

默认放在数据目录的 models 里；用户可以换到别的盘，换的时候已经下载的一起搬过去。
"""
from __future__ import annotations

import json
import os
import shutil
import threading
from pathlib import Path

KEYS = ("cull", "people", "denoise")
_DIRS: dict[Path, Path] = {}                  # 数据目录 → 模型文件夹
MOVING = threading.Lock()                     # 正在搬模型


def _names():
    """选了一个盘或普通文件夹时，在里面建的文件夹叫什么（两种语言）。"""
    from .i18n import t
    return [t("同调模型", lang=x) for x in ("zh", "en")]


def folder(data: Path) -> Path:
    data = Path(data)
    if data not in _DIRS:
        try:
            d = Path(json.loads((data / "models.json").read_text("utf-8"))["dir"])
        except (OSError, ValueError, KeyError, TypeError):
            d = data / "models"
        _DIRS[data] = d if d.is_absolute() else data / "models"
    return _DIRS[data]


def _module(key):
    from . import ai_denoise, people, vision_model
    return dict(cull=vision_model, people=people, denoise=ai_denoise)[key]


def path(data: Path, key: str) -> Path:
    return folder(data) / _module(key).FILE


def ready(app, key: str) -> bool:
    if key == "cull":
        from .vision_model import ready as cull_ready
        return cull_ready(app.cfg)
    try:
        return path(app.cfg.data, key).stat().st_size == _module(key).SIZE
    except OSError:
        return False


def _free(p: Path) -> int | None:
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        return shutil.disk_usage(p).free
    except OSError:
        return None


def _job(app):
    """正在下载模型的任务 (id, job)。"""
    return next(((k, j) for k, j in list(app.jobs.items())
                 if type(j).__name__ == "VisionJob" and j.finished_at is None), None)


def state(app) -> dict:
    data = app.cfg.data
    if not ready(app, "cull") and path(data, "cull").is_file():       # 移动硬盘刚插回来
        from .vision_model import use
        use(app, path(data, "cull"))
    d, job = folder(data), _job(app)
    items = []
    for key in KEYS:
        ok = ready(app, key)
        # 用 --model 指定的文件不是软件下载的，不能删
        own = key != "cull" or (ok and Path(app.cfg.model) == path(data, key))
        items.append(dict(key=key, size=_module(key).SIZE, ready=ok, own=ok and own))
    return dict(items=items, dir=str(d), free=_free(d), job=job[0] if job else None)


def check_space(app, keys) -> None:
    from .i18n import t
    need, free = sum(_module(k).SIZE for k in keys) + (50 << 20), _free(folder(app.cfg.data))
    if free is not None and free < need:
        raise ValueError(t("这个盘的空间不够，请换一个位置。"))


def _idle(app) -> None:
    from .i18n import t
    if _job(app):
        raise ValueError(t("正在下载模型，请等下载完成或先取消。"))


def remove(app, key: str) -> None:
    from .i18n import t
    if key not in KEYS:
        raise ValueError(key)
    _idle(app)
    if not next(i for i in state(app)["items"] if i["key"] == key)["own"]:
        return
    try:
        path(app.cfg.data, key).unlink(missing_ok=True)
    except OSError:
        raise ValueError(t("模型正在使用，请稍后再删。")) from None
    app.models_changed()


def move(app, chosen: str) -> None:
    """换位置：先全部复制到新文件夹，都好了才改记录、删旧的；中途出错就还用原来的。"""
    from .i18n import t
    data = app.cfg.data
    to = Path(chosen)
    if not to.is_absolute() or not to.is_dir():
        raise ValueError(t("找不到这个文件夹。"))
    files = [_module(k).FILE for k in KEYS]
    if to != data / "models" and to.name not in _names() and not any((to / f).is_file() for f in files):
        to = to / t("同调模型")
    if not MOVING.acquire(blocking=False):
        raise ValueError(t("上一个还没做完，请稍等。"))
    made = []
    try:
        _idle(app)
        old = folder(data)
        if to == old or (to.exists() and old.exists() and os.path.samefile(to, old)):
            return
        have = [f for f in files if (old / f).is_file()]
        todo = [f for f in have if not ((to / f).is_file() and (to / f).stat().st_size == (old / f).stat().st_size)]
        free = _free(to)
        if free is not None and free < sum((old / f).stat().st_size for f in todo) + (50 << 20):
            raise ValueError(t("这个盘的空间不够，请换一个位置。"))
        try:
            to.mkdir(parents=True, exist_ok=True)
            for f in todo:
                part = to / (f + ".part")
                made.append(part)
                shutil.copyfile(old / f, part)
                os.replace(part, to / f)
                made[-1] = to / f
            tmp = data / "models.json.tmp"
            tmp.write_text(json.dumps({"dir": str(to)}, ensure_ascii=False), "utf-8")
            os.replace(tmp, data / "models.json")
        except OSError:
            for p in made:
                try:
                    p.unlink(missing_ok=True)
                except OSError:
                    pass
            raise ValueError(t("这个文件夹写不进去，请换一个。")) from None
        _DIRS[data] = to
        if app.cfg.model and Path(app.cfg.model) == old / files[0]:
            app.cfg.model = to / files[0]
        app.models_changed()
        for f in have:                         # 旧的删不掉（还在用）不影响：只是多占一点空间
            try:
                (old / f).unlink()
            except OSError:
                pass
    finally:
        MOVING.release()