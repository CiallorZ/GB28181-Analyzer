"""Cancellation of the tools owned by one analysis, including media workers."""
import subprocess
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock


# 锁分工与获取顺序（顺序必须全局一致，否则会死锁）：
#
#   task_lock      —— 只保护「任务登记表 / 准入判断」这类短临界区，
#                     持有时间必须是毫秒级，绝不能包住文件 IO。
#   retention_lock —— 只保护「文件隔离（移动/删除）」这类慢操作，
#                     让清理动作彼此串行，但不阻塞任务准入。
#
# 约定：任何同时需要两把锁的代码，必须按 task_lock → retention_lock 的
# 顺序获取；反过来（先 retention_lock 再 task_lock）会形成 ABBA 死锁。
# 当前实现里两把锁从不嵌套持有（登记与慢操作是先后两段），
# 所以即便顺序写错也不会死锁，但顺序约定仍然要保留，避免以后嵌套时踩坑。
#
# 注意：task_lock 是不可重入的普通 Lock。已经持有 task_lock 的代码
# （例如 api/tasks.py 的 delete_task）绝不能再取它，否则自死锁。
task_lock = Lock()
active_tasks = {}
# 文件隔离（移动/删除）的专用锁：只让清理动作彼此串行，
# 不参与任务准入，因此一次 purge 不会把 analyze/cancel/delete 堵在门外。
retention_lock = Lock()
# 正在做文件清理的任务：保留策略搬移/删除文件期间登记在这里，
# analyze 准入时据此拒绝，避免分析线程去读一个正在被搬走的抓包文件。
purging_tasks = set()


@contextmanager
def purge_guard(task_id: int):
    """把任务标记为「清理中」，清理结束后撤销标记。

    只在 task_lock 内做一次登记（毫秒级），随后立即释放；
    调用方拿着这个上下文去做慢的文件操作（由 retention_lock 串行化），
    因此清理不会阻塞 analyze/cancel/delete 的准入。
    """
    with task_lock:
        purging_tasks.add(task_id)
    try:
        yield
    finally:
        with task_lock:
            purging_tasks.discard(task_id)


current = ContextVar('analysis_control', default=None)


class Cancelled(Exception):
    pass


class Control:
    def __init__(self):
        self.lock = Lock()
        self.cancelled = False
        self.processes = set()

    def cancel(self):
        with self.lock:
            self.cancelled = True
            for process in self.processes:
                if process.poll() is None:
                    process.kill()


def checkpoint():
    control = current.get()
    if control and control.cancelled:
        raise Cancelled()


@contextmanager
def track(process):
    control = current.get()
    try:
        if control:
            with control.lock:
                if control.cancelled:
                    process.kill()
                    raise Cancelled()
                control.processes.add(process)
        yield
        checkpoint()
    finally:
        if control:
            with control.lock:
                control.processes.discard(process)


def run(cmd, *, timeout, capture_output, **kwargs):
    """Like subprocess.run for this pipeline's captured, non-interactive commands."""
    if not current.get():
        return subprocess.run(cmd, timeout=timeout, capture_output=capture_output, **kwargs)
    checkpoint()
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs) as process:
        with track(process):
            try:
                out, err = process.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()
                raise
        return subprocess.CompletedProcess(cmd, process.returncode, out, err)

