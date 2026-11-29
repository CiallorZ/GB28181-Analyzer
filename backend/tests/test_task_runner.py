#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""任务运行器：真实排队、取消与槽位回收。"""
from __future__ import annotations

import threading
import time

from app.services.task_runner import TaskRunner


def test_runner_executes_submitted_task():
    runner = TaskRunner(max_workers=2)
    try:
        done = threading.Event()
        seen = []
        runner.submit(1, lambda tid: (seen.append(tid), done.set()), None)
        assert done.wait(5)
        assert seen == [1]
    finally:
        runner.shutdown(wait=True)


def test_runner_queues_beyond_worker_limit():
    """超过并发上限的任务排队等待，而不是被拒绝。"""
    runner = TaskRunner(max_workers=1)
    try:
        release = threading.Event()
        first_started = threading.Event()
        started = []

        def job(tid):
            started.append(tid)
            if tid == 1:
                first_started.set()
                release.wait(5)

        runner.submit(1, job, None)
        assert first_started.wait(5)
        runner.submit(2, job, None)
        # 第二个任务在排队，尚未执行
        time.sleep(0.2)
        assert started == [1]
        assert runner.queued_count() == 1
        assert runner.active_count() == 1

        release.set()
        for _ in range(50):
            if 2 in started:
                break
            time.sleep(0.05)
        assert 2 in started
    finally:
        runner.shutdown(wait=True)


def test_runner_rejects_when_queue_full():
    runner = TaskRunner(max_workers=1)
    try:
        release = threading.Event()
        runner.submit(1, lambda _t: release.wait(5), None)
        accepted = 0
        for i in range(2, 40):
            if runner.submit(i, lambda _t: None, None):
                accepted += 1
        # 队列有界，超出后拒绝而不是无限堆积
        assert accepted < 38
    finally:
        release.set()
        runner.shutdown(wait=True)


def test_runner_cancels_queued_task():
    """还没执行的任务可以被真正取消，不会稍后启动。"""
    runner = TaskRunner(max_workers=1)
    try:
        release = threading.Event()
        started = []
        runner.submit(1, lambda _t: (started.append(1), release.wait(5)), None)
        time.sleep(0.1)

        ran = threading.Event()
        runner.submit(2, lambda _t: ran.set(), None)
        assert runner.cancel(2)
        release.set()
        for _ in range(50):
            if not runner.is_running(2):
                break
            time.sleep(0.05)
        assert not ran.is_set()
    finally:
        release.set()
        runner.shutdown(wait=True)


def test_runner_releases_slot_after_worker_dies():
    """工作线程异常退出不能永久占用并发名额。"""
    runner = TaskRunner(max_workers=1)
    try:
        def boom(_tid):
            raise RuntimeError('worker died')

        runner.submit(1, boom, None)
        for _ in range(100):
            if runner.pending_count() == 0:
                break
            time.sleep(0.05)
        assert runner.pending_count() == 0
        assert runner.active_count() == 0
        # 名额已释放，可以继续接新任务
        done = threading.Event()
        runner.submit(2, lambda _t: done.set(), None)
        assert done.wait(5)
    finally:
        runner.shutdown(wait=True)


def test_runner_rejects_duplicate_task_id():
    runner = TaskRunner(max_workers=2)
    try:
        release = threading.Event()
        assert runner.submit(7, lambda _t: release.wait(5), None)
        assert not runner.submit(7, lambda _t: None, None)
    finally:
        release.set()
        runner.shutdown(wait=True)


def test_runner_cancel_running_task_calls_control():
    runner = TaskRunner(max_workers=1)
    try:
        class FakeControl:
            def __init__(self):
                self.cancelled = False

            def cancel(self):
                self.cancelled = True

        control = FakeControl()
        release = threading.Event()
        runner.submit(1, lambda _t: release.wait(5), control)
        time.sleep(0.1)
        assert runner.cancel(1)
        assert control.cancelled
    finally:
        release.set()
        runner.shutdown(wait=True)


def test_runner_cancel_queued_tasks_frees_capacity_immediately():
    """P0 走查复现：单 worker 跑 1 个任务，另 7 个排队任务全部取消后，
    无需等运行任务结束即可提交新任务与重试已取消任务。

    回归点：取消成功的 Future 不执行 _run，原有清理逻辑跑不到，
    登记会一直占着 QUEUE_LIMIT 与 task_id，导致新提交与重试都失败。
    """
    runner = TaskRunner(max_workers=1)
    try:
        release = threading.Event()
        first_started = threading.Event()
        ran = []

        def job(tid):
            ran.append(tid)
            if tid == 1:
                first_started.set()
                release.wait(10)

        assert runner.submit(1, job, None)
        assert first_started.wait(5)
        for tid in range(2, 9):
            assert runner.submit(tid, job, None), '排队任务 #%d 未被接受' % tid
        assert runner.pending_count() == 8
        assert runner.queued_count() == 7

        for tid in range(2, 9):
            assert runner.cancel(tid)
        # 取消立即释放登记，不等运行任务结束
        assert runner.pending_count() == 1
        assert runner.queued_count() == 0
        assert runner.active_count() == 1
        for tid in range(2, 9):
            assert not runner.is_running(tid)

        # 新任务与重试已取消任务都立即被接受
        assert runner.submit(9, job, None)
        assert runner.submit(2, job, None)
        assert runner.pending_count() == 3
        assert runner.queued_count() == 2

        release.set()
        for _ in range(100):
            if 9 in ran and 2 in ran:
                break
            time.sleep(0.05)
        assert 9 in ran and 2 in ran, '新任务/重试任务未执行：%s' % ran
        # 被取消且未重试的任务始终没有执行
        assert ran.count(3) == 0
    finally:
        release.set()
        runner.shutdown(wait=True)


def test_runner_double_cancel_is_idempotent():
    """重复取消不报错、不污染登记，取消后仍可重提交同一任务。"""
    runner = TaskRunner(max_workers=1)
    try:
        release = threading.Event()
        runner.submit(1, lambda _t: release.wait(5), None)
        time.sleep(0.1)
        runner.submit(2, lambda _t: None, None)
        assert runner.cancel(2)
        assert not runner.cancel(2)
        assert runner.pending_count() == 1
        assert runner.submit(2, lambda _t: None, None)
        assert runner.pending_count() == 2
    finally:
        release.set()
        runner.shutdown(wait=True)


def test_runner_stale_release_does_not_remove_resubmitted_task():
    """旧 Future 的清理回调若在同一 task_id 重提交后才跑到，
    身份核对必须拦住它，不能误删新任务的登记。"""
    runner = TaskRunner(max_workers=1)
    try:
        release = threading.Event()
        first_started = threading.Event()
        ran = []

        def job(tid):
            ran.append(tid)
            if tid == 1:
                first_started.set()
                release.wait(10)

        runner.submit(1, job, None)
        assert first_started.wait(5)
        runner.submit(2, job, None)
        with runner._lock:
            old_future = runner._pending[2]
        assert runner.cancel(2)
        assert not runner.is_running(2)
        assert runner.submit(2, job, None)
        # 模拟旧回调迟到：拿着旧 Future 身份来释放，必须被拦住。
        runner._release(2, old_future)
        assert runner.is_running(2)
        assert runner.pending_count() == 2

        release.set()
        for _ in range(100):
            if 2 in ran:
                break
            time.sleep(0.05)
        assert 2 in ran
    finally:
        release.set()
        runner.shutdown(wait=True)


def test_runner_submit_instant_fn_repeatedly_never_deadlocks():
    """B1 回归：submit 持锁挂 add_done_callback 会死锁。

    瞬间返回的函数让 Future 在 add_done_callback 执行前就已完成，
    CPython 会在调用线程内同步触发回调；回调 _release 取同一把
    threading.Lock（不可重入），持锁挂回调即死锁，且当时还占着
    tasks.py 的 _run_lock，整个分析子系统会被 wedged。
    修法：回调移出锁外（登记仍在锁内完成，身份核对继续保护）。
    向空闲池反复提交/取消瞬间返回的函数 200 次，断言 submit
    始终返回且 pending_count 归零；两种释放路径（完成回调与
    取消释放）都走一遍，取消后仍可重提交。
    """
    runner = TaskRunner(max_workers=2)
    try:
        submitted = 0
        for i in range(200):
            # 队列有界：紧循环提交跑赢 2 个 worker 时 submit 合法返回
            # False（不是死锁也不是泄漏），等一会儿再重试同一任务；
            # 重点是每次成功提交都不死锁、最终登记归零。
            for _ in range(100):
                if runner.submit(i, lambda _t: None, None):
                    submitted += 1
                    break
                time.sleep(0.01)
            else:
                raise AssertionError('第 %d 次提交 1 秒内始终被拒' % i)
            if i % 2 == 0:
                runner.cancel(i)
        assert submitted == 200
        for _ in range(100):
            if runner.pending_count() == 0:
                break
            time.sleep(0.05)
        assert runner.pending_count() == 0
        # 取消后仍可重提交同一任务，登记没有泄漏
        assert runner.submit(0, lambda _t: None, None)
        for _ in range(100):
            if runner.pending_count() == 0:
                break
            time.sleep(0.05)
        assert runner.pending_count() == 0
    finally:
        runner.shutdown(wait=True)
