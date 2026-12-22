"""用 Node 运行 0.2.1 发布版的前端回归场景。"""
from pathlib import Path
import shutil
import subprocess


def test_retest6_web():
    node = shutil.which("node")
    if node is None:
        print("SKIP test_retest6_web（需要本机已有的 Node.js 执行网页脚本）")
        return
    script = Path(__file__).with_name("retest6.js")
    result = subprocess.run([node, str(script)], capture_output=True, encoding="utf-8", timeout=60)
    assert result.returncode == 0, result.stderr
