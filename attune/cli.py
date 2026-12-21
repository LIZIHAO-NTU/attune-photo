"""命令行入口。

  attune scan     --root <文件夹> --source card|final|import [--tag-depth N]
  attune features [--model siglip.onnx] [--accel dir]
  attune pair                     # 把成片和原片配对，生成历史选片标签
  attune evaluate                 # 在历史数据上评测选片排序
  attune report                   # 生成品味报告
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
    ap = argparse.ArgumentParser("attune")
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
    sub.add_parser("curve", help="模拟新用户：回答 N 道组内选择题后的学习曲线")
    bl = sub.add_parser("benshe-learn", help="从原片→成片配对学习「本色」偏好偏移")
    bl.add_argument("-n", type=int, default=200)
    bl.add_argument("--scene", action="store_true", help="按画面预测偏好（大样本 + 交叉验证），结果存进档案")
    bl.add_argument("--profile", default="default")
    sv = sub.add_parser("serve", help="打开本地选片界面")
    sv.add_argument("--profile", default=None, help="不写就打开上次用的档案")
    sv.add_argument("--port", type=int, default=8765)
    np_ = sub.add_parser("new-project", help="把已扫描的一批照片建成一个项目（默认按导入日期命名）")
    np_.add_argument("--profile", default="default")
    np_.add_argument("--tag")
    np_.add_argument("--day", help="只取某一天，例如 2026-12-13")
    np_.add_argument("--name")
    np_.add_argument("--by-shoot-date", action="store_true", help="按拍摄日期命名")
    th = sub.add_parser("train", help="用历史选片数据训练当前档案的偏好头")
    th.add_argument("--profile", default="default")
    th.add_argument("--exclude-tag", help="训练时排除这张卡（用来做诚实的演示 / 测试）")
    dv = sub.add_parser("develop", help="用「本色」处理一张照片（只写到 --out，原图不动）")
    dv.add_argument("input")
    dv.add_argument("--out", required=True)
    dv.add_argument("--overwrite", action="store_true", help="允许覆盖原图文件夹以外的已有输出文件")
    dv.add_argument("--size", type=int, default=2400)

    a = ap.parse_args(argv)
    cfg = Config.load(a.data, a.model, a.accel, a.cpu)
    if a.cmd == "serve":
        from .server import serve
        serve(cfg, a.profile, a.port)
        return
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
            if a.out and Path(a.out).exists():
                sys.exit("输出文件已存在，请选择其他文件名")
            try:
                run(cat, cfg, a.out)
            except FileExistsError:
                sys.exit("输出文件已存在，请选择其他文件名")
        elif a.cmd == "report":
            from .report import taste_report
            taste_report(cat, cfg)
        elif a.cmd == "curve":
            from .evaluate import learning_curve
            learning_curve(cat, cfg)
        elif a.cmd == "benshe-learn":
            if a.scene:
                from .benshe_learn import scene_run
                scene_run(cat, cfg, a.n, a.profile)
            else:
                from .benshe_learn import run as bl_run
                bl_run(cat, cfg, a.n)
        elif a.cmd == "new-project":
            from .server import App
            from .projects import shoot_date_name
            app = App(cfg, a.profile)
            conds, args = ["1"], []
            if a.tag:
                conds.append("s.tag=?"); args.append(a.tag)
            if a.day:
                conds.append("substr(s.shot_time,1,10)=?"); args.append(a.day)
            name = a.name
            if a.by_shoot_date and not name:
                ts = [r[0] for r in cat.db.execute(
                    f"SELECT shot_time FROM shots s WHERE {' AND '.join(conds)}", args)]
                name = shoot_date_name(ts)
            try:
                rec = app.create_project(" AND ".join(conds), tuple(args), name, a.tag or "")
            finally:
                app.cat.close()
            if rec["shots"]:
                print(f"项目「{rec['name']}」：{len(rec['shots'])} 张，推荐 {len(rec['selected'])} 张")
            else:
                print(f"项目「{rec['name']}」没有符合条件的照片，请检查日期或来源标签。")
        elif a.cmd == "train":
            from .evaluate import load_dataset
            import numpy as np
            from .prefs import Head, Profile
            rows, parts, y, gid = load_dataset(cat)
            prof = Profile(cfg.profiles, a.profile)
            keep = np.array([r["tag"] != a.exclude_tag for r in rows])
            h = Head().fit(parts, y, gid, sample=np.flatnonzero(keep))
            h.meta["excluded_tag"] = a.exclude_tag
            prof.save_head(h, None, activate=True)
            print(f"已用 {int(keep.sum())} 张历史照片（留下 {int(y[keep].sum())} 张）训练档案「{a.profile}」的偏好头"
                  + (f"，排除了「{a.exclude_tag}」" if a.exclude_tag else ""))
        elif a.cmd == "develop":
            from .benshe import develop
            from .exportfiles import atomic_output
            out = Path(a.out)
            original = Path(a.input)
            # 同一文件还可能通过不同大小写或硬链接访问。
            if out.resolve() == original.resolve() or (out.exists() and original.exists() and out.samefile(original)):
                sys.exit("输出路径不能和原图相同")
            if (out.parent.resolve() in (original.parent.resolve(), original.resolve().parent)
                    or (out.parent.exists() and out.parent.samefile(original.parent))):
                sys.exit("请把处理后的照片保存到原图所在文件夹以外的地方")
            from .exporter import _check_folders
            try:
                _check_folders(cat, {out.parent.resolve()})
            except ValueError as e:
                sys.exit(str(e))
            if out.exists() and not a.overwrite:
                sys.exit("输出文件已存在，如需覆盖请加 --overwrite")
            im, p, raw = develop(a.input, size=a.size)
            try:
                with atomic_output(out, out.suffix, overwrite=a.overwrite) as tmp:
                    im.save(tmp, quality=95)
            except FileExistsError:
                sys.exit("输出文件已存在，如需覆盖请加 --overwrite")
            print(f"{'RAW' if raw else 'JPEG'} -> {out}  {p}")
    finally:
        cat.close()


if __name__ == "__main__":
    main()
