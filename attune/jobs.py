"""后台任务共用的线程和结束时间。"""
from contextvars import copy_context
import threading
import time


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
