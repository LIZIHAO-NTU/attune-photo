"""后台任务共用的线程、取消和结束时间。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import copy_context
import threading
import time

from .download import Cancelled


# 全景 / HDR / 景深合成要按原尺寸读好几张，一次只做一个，免得两个同时跑把内存吃光；后来的在「排队中」等
HEAVY = threading.Lock()


@contextmanager
def pool(workers):
    """线程池。中途出错或取消时，还没开始的那些不再做，不用等它们全部跑完。"""
    with ThreadPoolExecutor(workers) as ex:
        try:
            yield ex
        except BaseException:
            ex.shutdown(wait=False, cancel_futures=True)
            raise


class Job:
    cancelled = False
    final = False              # 已经在写最后的结果，不能再取消

    def __init__(self):
        self.finished_at = None
        self.thread = threading.Thread(target=copy_context().run, args=(self._execute,), daemon=True)

    def cancel(self):
        """只做个记号，任务走到下一步时自己停下来，不会停在写了一半的地方。"""
        if not self.final:
            self.cancelled = True

    def check_cancel(self):
        if self.cancelled:
            raise Cancelled()

    def tick(self, **state):
        """先看有没有被取消，再更新进度。"""
        self.check_cancel()
        self.state.update(**state)

    @contextmanager
    def heavy(self):
        """排队等 HEAVY，等的时候也能取消。"""
        while not HEAVY.acquire(timeout=0.3):
            self.check_cancel()
        try:
            self.check_cancel()
            yield
        finally:
            HEAVY.release()

    def start(self):
        self.thread.start()
        return self

    def _execute(self):
        try:
            self._run()
        finally:
            # 长任务从结束时算保留时间，出错的任务也一样。
            self.finished_at = time.monotonic()
