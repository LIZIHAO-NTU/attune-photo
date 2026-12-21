"""后台任务共用的线程和结束时间。"""
from contextvars import copy_context
import threading
import time


# 全景 / HDR / 景深合成要按原尺寸读好几张，一次只做一个，免得两个同时跑把内存吃光；后来的在「排队中」等
HEAVY = threading.Lock()


class Job:
    def __init__(self):
        self.finished_at = None
        self.thread = threading.Thread(target=copy_context().run, args=(self._execute,), daemon=True)

    def start(self):
        self.thread.start()
        return self

    def _execute(self):
        try:
            self._run()
        finally:
            # 长任务从结束时算保留时间，出错的任务也一样。
            self.finished_at = time.monotonic()
