"""点了才下载的大文件（AI 降噪模型、画面分析模型）共用的下载：边下边算 SHA-256，对不上就删掉报错，不留半个文件。

只在用户点了「下载」以后才会被调用；软件自己从不联网。
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path


class Cancelled(Exception):
    pass


def _urlopen(url):
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "AttunePhoto"})
    with urllib.request.urlopen(req, timeout=60) as r:
        while True:
            b = r.read(1 << 20)
            if not b:
                return
            yield b


def fetch_file(url: str, dst: Path, size: int, sha256: str, progress=None, cancel=None, fetch=None) -> Path:
    """下载到 dst。fetch(url) -> 可迭代的字节块，测试时可以换掉。"""
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + ".part")
    h = hashlib.sha256()
    done = 0
    try:
        with open(part, "wb") as f:
            for b in (fetch or _urlopen)(url):
                if cancel and cancel():
                    raise Cancelled()
                done += len(b)
                if done > size * 1.1:
                    raise ValueError("download larger than expected")
                h.update(b)
                f.write(b)
                if progress:
                    progress(done, size)
        if h.hexdigest() != sha256:
            raise ValueError("checksum mismatch")
        os.replace(part, dst)
    finally:
        if part.exists():
            part.unlink()
    return dst
