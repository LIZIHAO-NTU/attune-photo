"""不依赖 pytest 的简易测试入口：python tests/run.py"""
import pathlib
import sys
import tempfile
import traceback

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import test_core  # noqa: E402

fail = 0
for name in sorted(n for n in dir(test_core) if n.startswith("test_")):
    f = getattr(test_core, name)
    try:
        args = [pathlib.Path(tempfile.mkdtemp())] if f.__code__.co_argcount else []
        f(*args)
        print("PASS", name)
    except Exception:
        fail += 1
        print("FAIL", name)
        traceback.print_exc()
sys.exit(1 if fail else 0)
