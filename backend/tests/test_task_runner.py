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
