"""不依赖 pytest 的简易测试入口：python tests/run.py"""
import importlib
import os
import pathlib
import sys
import tempfile
import traceback

here = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent))
sys.path.insert(0, str(here))

fail = 0
files = sorted(here.glob("test_*.py"), key=lambda p: (-p.stat().st_size, p.name))
if len(sys.argv) > 1:                      # python tests/run.py 1/3：分成几份同时跑
    k, n = map(int, sys.argv[1].split("/"))
    files = files[k - 1::n]
for mod_path in sorted(files):
    try:
        mod = importlib.import_module(mod_path.stem)
    except Exception:                      # 测试文件本身加载失败也要算失败，不能悄悄漏掉
        fail += 1
        print("FAIL", f"{mod_path.stem}（加载失败）")
        traceback.print_exc()
        continue
    for name in sorted(n for n in dir(mod) if n.startswith("test_")):
        f = getattr(mod, name)
        try:
            args = [pathlib.Path(tempfile.mkdtemp())] if f.__code__.co_argcount else []
            f(*args)
            print("PASS", f"{mod_path.stem}.{name}")
        except Exception:
            fail += 1
            print("FAIL", f"{mod_path.stem}.{name}")
            traceback.print_exc()
            if os.environ.get("GITHUB_ACTIONS"):      # 失败原因直接显示在构建页上，不用翻日志
                text = traceback.format_exc()[-1500:].replace("%", "%25").replace("\r", "").replace("\n", "%0A")
                print(f"::error title={mod_path.stem}.{name}::{text}")
sys.exit(1 if fail else 0)
