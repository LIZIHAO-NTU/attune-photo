# -*- mode: python ; coding: utf-8 -*-
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_dynamic_libs

here = Path(SPECPATH)
sys.path.insert(0, str(here))
from bundle import ROOT, collect_data, excluded

work = ROOT / "build" / "windows"
work.mkdir(parents=True, exist_ok=True)
a = Analysis(
    [str(here / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=collect_dynamic_libs("rawpy") + collect_dynamic_libs("onnxruntime"),
    datas=collect_data(work),
    hiddenimports=["cv2", "rawpy._rawpy", "onnxruntime.capi.onnxruntime_pybind11_state",
                   "webview", "webview.platforms.edgechromium", "webview.platforms.winforms", "clr"],
    excludes=["torch", "transformers", "onnxruntime.datasets", "onnxruntime.training"],
)

# cv2 的钩子也会添加 DLL，必须在分析结束后过滤两张表。
a.binaries = [item for item in a.binaries if not excluded(item[0])]
a.datas = [item for item in a.datas if not excluded(item[0])]

pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="AttunePhoto",
    icon=str(ROOT / "assets/icon/attune.ico"),
    console=False, strip=False, upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="AttunePhoto", strip=False, upx=False)
