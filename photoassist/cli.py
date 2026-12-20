"""命令行入口。

  photoassist scan     --root <文件夹> --source card|final|import [--tag-depth N]
  photoassist features [--model aesthetic.onnx] [--accel dir]
  photoassist pair                     # 把成片和原片配对，生成历史选片标签
  photoassist evaluate                 # 在历史数据上评测选片排序
  photoassist report                   # 生成品味报告
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .catalog import Catalog
from .config import Config


def _tag_of(root: Path, depth: int):
    def f(p: Path):
        try:
            parts = p.relative_to(root).parts
        except ValueError:
            return root.name
        return parts[depth - 1] if len(parts) > depth else (parts[0] if len(parts) > 1 else root.name)
    return f


def main(argv=None):
    ap = argparse.ArgumentParser("photoassist")
    ap.add_argument("--data", help="本地数据目录（照片派生数据只放这里）")
    ap.add_argument("--model")
    ap.add_argument("--accel")
    ap.add_argument("--cpu", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scan")
    s.add_argument("--root", required=True, nargs="+")
    s.add_argument("--source", default="import", choices=["card", "final", "import"])
    s.add_argument("--tag-depth", type=int, default=1, help="用第几层子文件夹名作为分组标签")
    s.add_argument("--tag", help="直接指定分组标签")

    f = sub.add_parser("features")
    f.add_argument("--limit", type=int)
    f.add_argument("--source")

    sub.add_parser("pair")
    e = sub.add_parser("evaluate")
    e.add_argument("--out")
    sub.add_parser("report")

    a = ap.parse_args(argv)
    cfg = Config.load(a.data, a.model, a.accel, a.cpu)
    cat = Catalog(cfg.catalog)
    try:
        if a.cmd == "scan":
            from .scan import scan
            for r in a.root:
                root = Path(r)
                tag_of = (lambda p, t=a.tag: t) if a.tag else _tag_of(root, a.tag_depth)
                scan(cat, root, a.source, tag_of)
        elif a.cmd == "features":
            from .embed import Embedder, extract
            if not cfg.model:
                sys.exit("需要 --model 指定图像特征模型 (ONNX)")
            emb = Embedder(cfg.model, cfg.accel, cfg.cpu)
            where, args = ("source=?", (a.source,)) if a.source else ("1", ())
            extract(cat, emb, where, args, limit=a.limit)
        elif a.cmd == "pair":
            from .history import pair
            pair(cat)
        elif a.cmd == "evaluate":
            from .evaluate import run
            run(cat, cfg, a.out)
        elif a.cmd == "report":
            from .report import taste_report
            taste_report(cat, cfg)
    finally:
        cat.close()


if __name__ == "__main__":
    main()
