"""拖入导入：一批文件和文件夹 → 扫描单元；桌面窗口把拖入路径交给页面。"""
import sys
import types
from pathlib import Path
from unittest.mock import patch

from PIL import Image


def _jpg(p: Path):
    p.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (32, 24), (120, 90, 60)).save(p)
    return p


def test_check_items(tmp):
    from attune.importer import check_items
    trip = tmp / "trip"
    a, b = _jpg(trip / "A.JPG"), _jpg(trip / "B.jpg")
    (trip / "A.NEF").write_bytes(b"raw")
    other = tmp / "other"
    c = _jpg(other / "sub" / "C.jpg")
    units = check_items([str(a), str(b), str(other)])
    assert (other, None) in units
    assert (trip, frozenset({"a", "b"})) in units
    # 文件已经在拖进来的文件夹里：不重复
    assert check_items([str(other), str(c)]) == [(other, None)]
    for bad in ([], "x", [str(tmp / "missing.jpg")]):
        try:
            check_items(bad)
            raise AssertionError(bad)
        except ValueError:
            pass


def test_scan_only_dropped_files(tmp):
    from attune.catalog import Catalog
    from attune.scan import scan
    trip = tmp / "trip"
    _jpg(trip / "A.jpg"), _jpg(trip / "B.jpg"), _jpg(trip / "deeper" / "D.jpg")
    cat = Catalog(tmp / "c.sqlite")
    keys = []
    scan(cat, trip, "import", skip=lambda p: p.stem.lower() not in {"a"}, recursive=False, log=lambda *a: None,
         readable_keys=keys)
    assert len(keys) == 1 and "a" in keys[0].lower()
    cat.close()


def test_native_window_hands_drop_paths_to_page(tmp):
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "packaging" / "windows"))
    try:
        import launcher
    finally:
        sys.path.pop(0)

    class Hook(list):
        def __iadd__(self, f):
            self.append(f)
            return self

    class Window:
        def __init__(self):
            self.events = types.SimpleNamespace(**{k: Hook() for k in ("loaded", "closing", "minimized", "restored", "maximized")})
            self.js = []
            self.dom = types.SimpleNamespace(document=types.SimpleNamespace(events=types.SimpleNamespace(drop=Hook())))

        def evaluate_js(self, code):
            self.js.append(code)

        def expose(self, *functions):
            self.api = {f.__name__: f for f in functions}

    win = Window()
    started = {}
    fake = types.ModuleType("webview")
    fake.create_window = lambda *a, **k: win
    fake.start = lambda **k: started.update(k)
    dom = types.ModuleType("webview.dom")
    dom.DOMEventHandler = lambda cb, **k: cb
    with patch.dict(sys.modules, {"webview": fake, "webview.dom": dom}):
        assert launcher.native_window("http://127.0.0.1:1/", tmp, "edgechromium") is True
    assert started["private_mode"] is False and Path(started["storage_path"]).is_dir()
    win.events.loaded[0]()                                    # 页面加载完挂上拖入
    drop = win.dom.document.events.drop[0]
    drop({"dataTransfer": {"files": [{"name": "A.jpg", "pywebviewFullPath": r"D:\trip\A.jpg"}, {"name": "x"}]}})
    assert win.js == ['window.attuneDrop && window.attuneDrop(["D:\\\\trip\\\\A.jpg"])']

    broken = types.ModuleType("webview")
    broken.create_window = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no WebView2"))
    with patch.dict(sys.modules, {"webview": broken, "webview.dom": dom}):
        assert launcher.native_window("http://127.0.0.1:1/", tmp) is False
