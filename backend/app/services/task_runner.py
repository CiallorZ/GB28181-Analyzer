#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""任务运行器：把"并发上限"从计数器变成真实队列。

之前的做法是"字典 + 锁 + 裸线程"：超过 `MAX_CONCURRENT_TASKS` 直接返回
429，任务状态写成「排队中」但线程立刻启动——排队状态其实是假的；
而且工作线程若异常退出（原生崩溃、os._exit），并发槽位会永久泄漏，
用户只能看到任务一直「分析中」。

这里用固定大小的线程池 + 提交队列：
  - 提交即入队，池有空位时真正开始，状态从「排队中」变为「分析中」；
  - 池满时任务安静排队，不再直接拒绝（队列有界，超出才报错）；
  - 槽位由线程池管理，工作线程意外退出不会泄漏名额。

对外接口与旧实现保持一致：submit / cancel / is_running / active_count。
"""
from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor

from ..core.config import settings

log = logging.getLogger('gb28181.runner')

# 队列上限：在 MAX_CONCURRENT_TASKS 之外再留一些待处理名额，
# 避免用户连续点几十次分析把内存里的任务堆满。
QUEUE_LIMIT = max(4, settings.MAX_CONCURRENT_TASKS * 4)


class TaskRunner:
    """固定大小的分析线程池，带有界等待队列。"""

    def __init__(self, max_workers: int | None = None):
        self.max_workers = max(1, int(max_workers or settings.MAX_CONCURRENT_TASKS))
        self._executor = ThreadPoolExecutor(
            max_workers=self.max_workers, thread_name_prefix='analysis')
        self._lock = threading.Lock()
        self._pending = {}       # task_id -> Future
        self._controls = {}      # task_id -> Control
        self._cancelled = set()

    # ---------- 提交 ----------
    def submit(self, task_id: int, fn, control) -> bool:
        """把任务放进队列。fn 会被调用为 fn(task_id)。

        返回 False 表示队列已满。
        """
        with self._lock:
            if task_id in self._pending:
                return False
            if len(self._pending) >= QUEUE_LIMIT:
                return False
            self._controls[task_id] = control
            future = self._executor.submit(self._run, task_id, fn)
            self._pending[task_id] = future
            return True

    def _run(self, task_id: int, fn):
        try:
            fn(task_id)
        except Exception:
            # worker 自身已经兜底写失败状态；这里只保证不吞掉异常信息。
            log.exception('任务 #%s 运行器异常', task_id)
        finally:
            # 无论 worker 正常结束、异常还是被强杀，都释放槽位与登记，
            # 避免并发名额泄漏。
            with self._lock:
                self._pending.pop(task_id, None)
                self._controls.pop(task_id, None)
                self._cancelled.discard(task_id)

    # ---------- 查询 ----------
    def is_running(self, task_id: int) -> bool:
        with self._lock:
            return task_id in self._pending

    def control(self, task_id: int):
        with self._lock:
            return self._controls.get(task_id)

    def active_count(self) -> int:
        """正在执行的任务数（不含排队等待的）。"""
        with self._lock:
            running = 0
            for future in self._pending.values():
                if future.running():
                    running += 1
            return running

    def queued_count(self) -> int:
        with self._lock:
            queued = 0
            for future in self._pending.values():
                if not future.running() and not future.done():
                    queued += 1
            return queued

    def pending_count(self) -> int:
        with self._lock:
            return len(self._pending)

    # ---------- 取消 ----------
    def cancel(self, task_id: int) -> bool:
        """取消排队中或运行中的任务。"""
        with self._lock:
            control = self._controls.get(task_id)
            future = self._pending.get(task_id)
            self._cancelled.add(task_id)
        if control is not None:
            control.cancel()
        if future is not None:
            # 还没开始的任务直接取消 Future，池不会再去执行它。
            future.cancel()
            return True
        return control is not None

    def shutdown(self, wait: bool = False):
        self._executor.shutdown(wait=wait, cancel_futures=True)


# 进程级单例：分析服务在单进程内共享一个运行器。
runner = TaskRunner()
