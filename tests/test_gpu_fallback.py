"""显卡加速：有 DirectML 就先试显卡；显卡用不了（没有 DX12 显卡、驱动太旧）自动退回 CPU，不报错。"""
from types import SimpleNamespace
from unittest.mock import patch

import onnxruntime as ort


class _Session:
    def __init__(self, model, opt=None, providers=None):
        if "DmlExecutionProvider" in providers:
            raise RuntimeError("no DirectX 12 device")
        self.providers = providers

    def get_providers(self):
        return self.providers

    def get_outputs(self):
        return [SimpleNamespace(name="embedding")]

    def get_inputs(self):
        return [SimpleNamespace(name="input", shape=[1, 3, 384, 384])]


def test_embedder_falls_back_to_cpu():
    from attune.embed import Embedder
    with patch.object(ort, "get_available_providers", return_value=["DmlExecutionProvider", "CPUExecutionProvider"]), \
            patch.object(ort, "InferenceSession", _Session):
        e = Embedder("model.onnx")
    assert e.provider == "CPUExecutionProvider"


def test_ai_denoise_falls_back_to_cpu(tmp):
    import zipfile
    from attune import ai_denoise as A
    A.use(tmp)
    p = A.model_path()
    p.parent.mkdir(parents=True)
    with zipfile.ZipFile(p, "w") as z:
        z.writestr(f"{A.MODEL}/model_bayer.onnx", b"onnx")
    A._SESSIONS.clear()
    with patch.object(ort, "get_available_providers", return_value=["DmlExecutionProvider", "CPUExecutionProvider"]), \
            patch.object(ort, "InferenceSession", _Session):
        run = A._session()
    assert callable(run)
    A._SESSIONS.clear()
