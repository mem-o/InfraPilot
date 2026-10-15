"""Cooperative background tasks with UI-thread-only Qt signal delivery."""

from concurrent.futures import Future, ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass, field
from queue import Empty, SimpleQueue
from threading import Event, Lock
from typing import Callable

from PySide6.QtCore import QCoreApplication, QObject, QThread, QTimer, Signal, Slot


@dataclass
class _Task:
    # Each record is also a unique generation token, including for reused IDs.
    cancelled: Event = field(default_factory=Event)
    future: Future | None = None

    def cancel(self):
        self.cancelled.set()
        if self.future is not None:
            self.future.cancel()


class _Lifecycle:
    """Python-only state that can outlive a destroyed QObject safely."""

    def __init__(self, max_workers):
        self.executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="infrapilot-task"
        )
        self.active = {}
        self.futures = set()
        self._futures_lock = Lock()
        self.messages = SimpleQueue()
        self._closed = Event()

    @property
    def pending(self):
        with self._futures_lock:
            return bool(self.futures)

    def track(self, future):
        with self._futures_lock:
            self.futures.add(future)
        future.add_done_callback(self._finished)

    def _finished(self, future):
        with self._futures_lock:
            self.futures.discard(future)

    @property
    def closed(self):
        return self._closed.is_set()

    def close(self, *, wait=False):
        # Close the shared dispatch gate before cancelling the first running
        # task: that task may immediately finish and free a worker for the queue.
        self._closed.set()
        for task in self.active.values():
            task.cancel()
        self.active.clear()
        # Repeated shutdown(wait=True) can join after a nonblocking close.
        self.executor.shutdown(wait=wait, cancel_futures=True)
        while True:
            try:
                self.messages.get_nowait()
            except Empty:
                break


def _execute(task_id, task, fn, payload, state):
    """Never access a QObject from a worker, even after window destruction."""
    if state.closed or task.cancelled.is_set():
        return

    def progress(value):
        if not state.closed and not task.cancelled.is_set():
            state.messages.put((task_id, task, "progress", value))

    try:
        result = fn(payload, task.cancelled, progress)
    except Exception as error:
        # Exception text may contain input data or credentials. Controllers can
        # supply a user-facing explanation without exposing the raw payload.
        kind, result = "failed", f"任务执行失败（{type(error).__name__}）"
    else:
        kind = "succeeded"
    if not state.closed and not task.cancelled.is_set():
        state.messages.put((task_id, task, kind, result))


class TaskRunner(QObject):
    """Run ``fn(payload, cancel_event, progress_callback)`` off the UI thread.

    Construct and use the runner on the application's UI thread. Inputs are
    deep-copied synchronously at start. Reusing an ID cancels its previous
    generation; cancellation never terminates a running Python thread.

    ``close()`` stops delivery immediately without blocking the UI. Call
    ``close(wait=True)`` only when it is safe to wait for running functions to
    finish. Functions must check their cancellation event and use finite I/O
    timeouts; uncooperative work cannot be safely interrupted by this class.
    Parent destruction and application shutdown also initiate cancellation.
    """

    succeeded = Signal(str, object)
    failed = Signal(str, str)
    progress = Signal(str, object)

    def __init__(self, parent=None, *, max_workers=1):
        app = QCoreApplication.instance()
        if app is None or QThread.currentThread() != app.thread():
            raise RuntimeError("TaskRunner must be created on the UI thread")
        super().__init__(parent)
        self._state = state = _Lifecycle(max_workers)
        self._timer = QTimer(self)
        self._timer.setInterval(10)
        self._timer.timeout.connect(self._drain)
        # Capture only Python state: the runner may already be invalid when
        # destroyed is emitted, and no worker may retain its Qt wrapper.
        self.destroyed.connect(lambda _=None: state.close())
        app.aboutToQuit.connect(self.close)

    def _require_ui_thread(self):
        if QThread.currentThread() != self.thread():
            raise RuntimeError("TaskRunner must be used on the UI thread")

    def start(self, task_id: str, fn: Callable, payload: dict) -> None:
        self._require_ui_thread()
        if self._state.closed:
            raise RuntimeError("TaskRunner is closed")
        snapshot = deepcopy(payload)
        self.cancel(task_id)
        task = _Task()
        self._state.active[task_id] = task
        task.future = self._state.executor.submit(
            _execute, task_id, task, fn, snapshot, self._state
        )
        self._state.track(task.future)
        self._timer.start()

    def cancel(self, task_id: str) -> None:
        self._require_ui_thread()
        task = self._state.active.pop(task_id, None)
        if task is not None:
            task.cancel()
        if not self._state.active:
            self._timer.stop()

    @Slot()
    def close(self, *, wait=False) -> None:
        self._require_ui_thread()
        self._timer.stop()
        self._state.close(wait=wait)

    @Slot()
    def _drain(self):
        state = self._state
        # Bound each pass so frequent progress cannot monopolize the event loop.
        for _ in range(100):
            if state.closed:
                return
            try:
                task_id, task, kind, value = state.messages.get_nowait()
            except Empty:
                break
            if state.active.get(task_id) is not task or task.cancelled.is_set():
                continue
            if kind == "progress":
                self.progress.emit(task_id, value)
            else:
                # Remove first: a signal callback may restart this same ID.
                del state.active[task_id]
                if kind == "succeeded":
                    self.succeeded.emit(task_id, value)
                else:
                    self.failed.emit(task_id, value)
        # A callback can close or even destroy the runner during signal delivery.
        if not state.closed and not state.active:
            self._timer.stop()
