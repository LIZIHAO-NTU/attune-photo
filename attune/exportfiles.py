"""导出时在目标目录写独立的临时文件，成功后再替换。"""
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4


@contextmanager
def atomic_output(path: Path, suffix: str = ".tmp", *, overwrite: bool = True):
    # 不用 tempfile：它在 Mac / Linux 上建的文件只有自己能读，改名后成片也会这样。
    tmp = path.with_name(f"tmp{uuid4().hex}{suffix}")
    tmp.open("x").close()
    try:
        yield tmp
        if not overwrite:
            # 写临时文件期间，另一个任务也可能刚好完成了同名输出。
            path.open("x").close()
        try:
            tmp.replace(path)
        except OSError:
            if not overwrite:
                path.unlink(missing_ok=True)
            raise
    finally:
        tmp.unlink(missing_ok=True)
