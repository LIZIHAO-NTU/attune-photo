"""导出时在目标目录写独立的临时文件，成功后再替换。"""
import os
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4


def keep_broken(path: Path):
    """要重写一个读不出来的文件之前，先把坏的换个名字留在旁边。"""
    for n in range(1, 100):
        to = path.with_name(path.name + ".broken" + (str(n) if n > 1 else ""))
        if not to.exists():
            os.replace(path, to)
            return


def write_text(tmp: Path, path: Path, text: str):
    """先写临时文件并确认落到磁盘，再换名：断电时留下的要么是旧的，要么是新的，不会是半个。"""
    with tmp.open("w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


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
