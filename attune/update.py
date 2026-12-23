"""检查更新：只在用户点了「检查更新」以后问一次 GitHub，不会自己查，也不会自己下载安装。

发布页上 Windows 和 Mac 是两条记录（v0.2.2 和 v0.2.2-mac1），所以只认带有本系统安装包的那条。
更新内容写在 v0.2.2 的发布说明里：英文是正文，中文放在网页上看不见的 <!-- zh ... --> 里。
"""
from __future__ import annotations

import json
import re
import sys

from . import __version__
from .feedback import GITHUB

API = f"https://api.github.com/repos/{GITHUB}/releases?per_page=50"
PAGE = f"https://github.com/{GITHUB}/releases"
MAX_BYTES = 4 << 20
_TAG = re.compile(r"v(\d{1,4})\.(\d{1,4})\.(\d{1,4})(-mac\d{1,3})?")


def _fetch(url: str) -> bytes:
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "AttunePhoto", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.read(MAX_BYTES)


def notes(body: str, language: str = "en") -> list[str]:
    """发布说明里「改了什么」的那几条，去掉 Markdown 记号；安装和反馈的部分不要。"""
    body = (body or "").replace("\r\n", "\n")
    zh = re.search(r"<!--\s*zh\s*\n(.*?)-->", body, re.S)
    if zh and language.startswith("zh"):
        lines = zh[1].split("\n")
    else:
        lines, keep = [], False
        for line in re.sub(r"<!--.*?-->", "", body, flags=re.S).split("\n"):
            if line.startswith("#"):
                keep = line.strip("# ").lower() not in ("install", "feedback")
            elif keep:
                lines.append(line)
    out = []
    for line in lines:
        if m := re.match(r"\s*[-*] +(.+)", line):
            x = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", m[1])
            out.append(x.replace("**", "").replace("`", "").strip()[:300])
    return out[:12]


def check(language: str = "en", fetch=None) -> dict:
    """有没有比现在新的版本。没有时 newer 为空；网络或内容不对时抛出异常。"""
    mac = sys.platform == "darwin"
    now = tuple(int(x) for x in __version__.split("."))
    found, bodies = {}, {}
    for r in json.loads((fetch or _fetch)(API)):
        m = _TAG.fullmatch(str(r.get("tag_name")))
        if not m or r.get("draft"):
            continue
        v = tuple(int(x) for x in m.groups()[:3])
        if not m[4]:
            bodies[v] = r.get("body")
        names = [str(a.get("name")) for a in r.get("assets") or []]
        if v > now and bool(m[4]) == mac and any(n.endswith(".dmg" if mac else ".exe") for n in names):
            found.setdefault(v, m[0])       # 同一版的 mac2 排在 mac1 前面
    newer = [dict(version=".".join(map(str, v)), url=f"{PAGE}/tag/{found[v]}", notes=notes(bodies.get(v), language))
             for v in sorted(found, reverse=True)]
    return dict(current=__version__, newer=newer)
