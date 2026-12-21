"""把谷歌官方 SigLIP（Apache-2.0）的图像部分导出成 ONNX，只输出图像特征，不含任何打分。

只有开发时才需要运行，请放在单独的 Python 环境里（不是软件的运行依赖）：
  pip install torch transformers onnx onnxscript onnxruntime
  python tools/export_siglip.py <google/siglip-so400m-patch14-384 的本地文件夹> <输出文件.onnx> [--int8 | --fp16]

来源：https://huggingface.co/google/siglip-so400m-patch14-384
输入：input [N,3,384,384]，像素值缩放到 -1..1；输出：embedding [N,1152]（未归一化）。
"""
import argparse
from pathlib import Path

import torch
from transformers import SiglipVisionModel


class Features(torch.nn.Module):
    def __init__(self, model, half):
        super().__init__()
        self.model, self.half = model, half

    def forward(self, x):
        y = self.model(pixel_values=x.half() if self.half else x).pooler_output
        return y.float()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("src")
    p.add_argument("dst", type=Path)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--int8", action="store_true", help="8 位压缩（约四分之一大小）")
    g.add_argument("--fp16", action="store_true", help="半精度（约一半大小）")
    a = p.parse_args()
    m = SiglipVisionModel.from_pretrained(a.src, attn_implementation="eager",
                                          torch_dtype=torch.float16 if a.fp16 else torch.float32).eval()
    size = m.config.image_size
    out = a.dst.with_suffix(".tmp.onnx") if a.int8 else a.dst
    with torch.no_grad():
        torch.onnx.export(Features(m, a.fp16), (torch.zeros(1, 3, size, size),), str(out), dynamo=False,
                          input_names=["input"], output_names=["embedding"], opset_version=17,
                          dynamic_axes={"input": {0: "batch"}, "embedding": {0: "batch"}})
    if a.int8:
        from onnxruntime.quantization import QuantType, quantize_dynamic
        quantize_dynamic(str(out), str(a.dst), weight_type=QuantType.QInt8, per_channel=True,
                         op_types_to_quantize=["MatMul", "Gemm"])
        out.unlink()
    print(f"{a.dst}  {a.dst.stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
