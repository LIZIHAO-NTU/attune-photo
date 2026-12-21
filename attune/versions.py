"""调色版本：同一个项目里可以有好几组调色（例如「本色」一组、「电影感」一组），互不覆盖。

每个版本记下：整组默认用什么风格和强度，以及每张照片单独的调整（风格、强度、一句话微调）。
导出时选择导出哪个版本。纯数据操作，存在项目记录里。
"""
from __future__ import annotations

import copy
import time

from .i18n import t


DEFAULT = dict(id="v1", name="本色", default=dict(style="本色", strength=1.0), edits={})


def ensure(rec: dict) -> dict:
    """老项目没有版本信息：补一个「本色」版本。"""
    if not rec.get("versions"):
        rec["versions"] = [copy.deepcopy(DEFAULT)]
        rec["active_version"] = "v1"
    if rec.get("active_version") not in {v["id"] for v in rec["versions"]}:
        rec["active_version"] = rec["versions"][0]["id"]
    return rec


def current_names(rec: dict) -> dict:
    """内置风格改过名：把旧项目里的旧名换成现在的。"""
    from .styles import RENAMED
    for v in rec.get("versions") or []:
        for e in (v.get("default"), *(v.get("edits") or {}).values()):
            if e and e.get("style") in RENAMED:
                e["style"] = RENAMED[e["style"]]
    return rec


def get(rec: dict, vid: str | None = None) -> dict:
    ensure(rec)
    vid = vid or rec["active_version"]
    for v in rec["versions"]:
        if v["id"] == vid:
            return v
    raise KeyError(vid)


def create(rec: dict, name: str, style: str = "本色", strength: float = 1.0, copy_from: str | None = None) -> dict:
    """新建一个版本并切换过去。copy_from：在哪个版本的基础上（复制它每张的调整）；None = 从头开始。"""
    ensure(rec)
    n = 1 + max(rec.get("last_version", 0), max(int(v["id"][1:]) for v in rec["versions"]))
    names = {v["name"] for v in rec["versions"]}
    base, i = (name.strip()[:20] or style), 1
    name = base
    while name in names:
        name = f"{base}（{i}）"
        i += 1
    v = dict(id=f"v{n}", name=name, default=dict(style=style, strength=float(strength)),
             edits=copy.deepcopy(get(rec, copy_from)["edits"]) if copy_from else {},
             created=time.strftime("%Y-%m-%d %H:%M:%S"))
    rec["versions"].append(v)
    rec["active_version"] = v["id"]
    return v


def switch(rec: dict, vid: str):
    get(rec, vid)
    rec["active_version"] = vid


def rename(rec: dict, vid: str, name: str):
    version = get(rec, vid)
    if name.strip():
        version["name"] = name.strip()[:20]
        if vid == "v1":
            version["user_named"] = True


def summaries(rec):
    # 用户也可以把初始版本改名为「本色」，这时不再把它当成内置名称。
    return [{k: v[k] for k in ("id", "name", "user_named") if k in v} for v in rec["versions"]]


def delete(rec: dict, vid: str):
    ensure(rec)
    if len(rec["versions"]) == 1:
        raise ValueError(t("至少要保留一个调色版本"))
    get(rec, vid)
    # 删除后不能马上复用编号，旧页面和后台任务还可能拿着它。
    rec["last_version"] = max(rec.get("last_version", 0), int(vid[1:]))
    rec["versions"] = [v for v in rec["versions"] if v["id"] != vid]
    if rec["active_version"] == vid:
        rec["active_version"] = rec["versions"][0]["id"]


def set_edit(rec: dict, sid: int, edit: dict, vid: str | None = None):
    get(rec, vid)["edits"][str(sid)] = edit


def edit_of(rec: dict, sid: int, vid: str | None = None) -> dict:
    """这张照片在这个版本里的调整：单独调过的为准，否则用版本的默认风格。"""
    v = get(rec, vid)
    e = v["edits"].get(str(sid))
    return dict(e) if e else dict(v["default"], tweak={})
