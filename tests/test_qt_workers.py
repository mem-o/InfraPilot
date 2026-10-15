"""Exercise task lifecycle with real threads and a real Qt event loop."""

import threading
import time
import unittest

from PySide6.QtCore import QEvent, QObject, QThread
from PySide6.QtGui import QGuiApplication

from ui_qt.workers import TaskRunner


class TaskRunnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        self.runner_class = TaskRunner
        self.runners = []
        self.releases = []
        self.runner = self.make_runner()
        self.successes = []
        self.failures = []
        self.updates = []
        self.signal_threads = []
        self.connect(self.runner)

    def tearDown(self):
        for event in getattr(self, "releases", []):
            event.set()
        for runner in getattr(self, "runners", []):
            runner.close(wait=True)
        self.app.processEvents()

    def make_runner(self, **kwargs):
        runner = self.runner_class(**kwargs)
        self.runners.append(runner)
        return runner

    def connect(self, runner):
        runner.succeeded.connect(self.record_success)
        runner.failed.connect(self.record_failure)
        runner.progress.connect(self.record_progress)

    def gate(self):
        event = threading.Event()
        self.releases.append(event)
        return event

    def record_success(self, task_id, result):
        self.signal_threads.append(QThread.currentThread())
        self.successes.append((task_id, result))

    def record_failure(self, task_id, message):
        self.signal_threads.append(QThread.currentThread())
        self.failures.append((task_id, message))

    def record_progress(self, task_id, value):
        self.signal_threads.append(QThread.currentThread())
        self.updates.append((task_id, value))

    def until(self, predicate):
        deadline = time.monotonic() + 3
        while not predicate() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.001)
        self.assertTrue(predicate(), "Timed out waiting for task lifecycle event")

    def drain(self):
        deadline = time.monotonic() + 0.05
        while time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.001)

    def test_work_runs_in_background_and_success_and_progress_on_ui_thread(self):
        ui_thread_id = threading.get_ident()

        def work(payload, cancel_event, progress):
            progress(25)
            return {"value": payload["value"], "thread": threading.get_ident()}

        self.runner.start("analysis", work, {"value": 7})
        self.until(lambda: bool(self.successes))
        self.assertEqual(self.successes[0][0], "analysis")
        self.assertEqual(self.successes[0][1]["value"], 7)
        self.assertNotEqual(self.successes[0][1]["thread"], ui_thread_id)
        self.assertEqual(self.updates, [("analysis", 25)])
        self.assertTrue(all(t == self.app.thread() for t in self.signal_threads))

    def test_failure_reports_type_on_ui_thread_without_exception_payload(self):
        def fail(payload, cancel_event, progress):
            raise ValueError("password=private-value: " + repr(payload))

        self.runner.start("read", fail, {"secret": "private-input"})
        self.until(lambda: bool(self.failures))
        self.assertEqual(self.failures, [("read", "任务执行失败（ValueError）")])
        self.assertEqual(self.successes, [])
        self.assertEqual(self.signal_threads, [self.app.thread()])

    def test_input_is_deep_copied_when_submitted_even_while_queued(self):
        entered = threading.Event()
        release = self.gate()

        def block(payload, cancel_event, progress):
            entered.set()
            release.wait(3)

        self.runner.start("block", block, {})
        self.assertTrue(entered.wait(3))
        payload = {"rows": [{"value": 1}]}
        self.runner.start("snapshot", lambda data, *_: data, payload)
        payload["rows"][0]["value"] = 99
        release.set()
        self.until(lambda: any(task_id == "snapshot" for task_id, _ in self.successes))
        self.assertIn(("snapshot", {"rows": [{"value": 1}]}), self.successes)

    def test_cancel_sets_running_event_and_drops_queued_and_late_messages(self):
        entered = threading.Event()
        release = self.gate()
        finished = threading.Event()
        cancellation = []

        def work(payload, cancel_event, progress):
            progress(10)
            entered.set()
            release.wait(3)
            cancellation.append(cancel_event.is_set())
            progress(90)
            finished.set()
            return "late"

        self.runner.start("cancel", work, {})
        self.assertTrue(entered.wait(3))
        self.runner.cancel("cancel")
        release.set()
        self.assertTrue(finished.wait(3))
        self.drain()
        self.assertEqual(cancellation, [True])
        self.assertEqual(self.successes + self.failures + self.updates, [])

    def test_cancelled_task_failure_is_not_delivered(self):
        entered = threading.Event()
        release = self.gate()

        def fail(payload, cancel_event, progress):
            entered.set()
            release.wait(3)
            raise ValueError("late failure")

        self.runner.start("cancel", fail, {})
        self.assertTrue(entered.wait(3))
        self.runner.cancel("cancel")
        release.set()
        self.runner.start("barrier", lambda *_: "finished", {})
        self.until(lambda: bool(self.successes))
        self.assertEqual(self.successes, [("barrier", "finished")])
        self.assertEqual(self.failures, [])

    def test_cancelled_queued_task_never_starts(self):
        entered = threading.Event()
        release = self.gate()
        queued_started = threading.Event()

        def block(payload, cancel_event, progress):
            entered.set()
            release.wait(3)

        self.runner.start("block", block, {})
        self.assertTrue(entered.wait(3))
        self.runner.start("queued", lambda *_: queued_started.set(), {})
        self.runner.cancel("queued")
        self.runner.start("barrier", lambda *_: "finished", {})
        release.set()
        self.until(lambda: ("barrier", "finished") in self.successes)
        self.assertFalse(queued_started.is_set())

    def test_restarting_same_id_drops_old_generation_without_cancelling_new(self):
        runner = self.make_runner(max_workers=2)
        self.connect(runner)
        entered = threading.Event()
        old_release = self.gate()
        new_release = self.gate()
        old_finished = threading.Event()

        def old(payload, cancel_event, progress):
            progress(1)
            entered.set()
            old_release.wait(3)
            progress(2)
            old_finished.set()
            return "old"

        def new(payload, cancel_event, progress):
            new_release.wait(3)
            progress(99)
            return ("new", cancel_event.is_set())

        runner.start("same", old, {})
        self.assertTrue(entered.wait(3))
        runner.start("same", new, {})
        old_release.set()
        self.assertTrue(old_finished.wait(3))
        self.drain()
        self.assertEqual(self.successes + self.failures + self.updates, [])
        new_release.set()
        self.until(lambda: bool(self.successes))
        self.assertEqual(self.successes, [("same", ("new", False))])
        self.assertEqual(self.updates, [("same", 99)])

    def test_completed_old_generation_queued_before_restart_is_ignored(self):
        finished = threading.Event()

        def old(payload, cancel_event, progress):
            progress(1)
            return "old"

        self.runner.start("same", old, {})
        # A later task entering the single-worker pool proves the earlier
        # terminal message is already enqueued, without pumping UI delivery.
        self.runner.start("barrier", lambda *_: finished.set(), {})
        self.assertTrue(finished.wait(3))
        self.runner.cancel("barrier")
        self.runner.start("same", lambda *_: "new", {})
        self.until(lambda: bool(self.successes))
        self.assertEqual(self.successes, [("same", "new")])
        self.assertEqual(self.updates, [])

    def test_close_is_nonblocking_cancels_queue_and_drops_late_events(self):
        entered = threading.Event()
        release = self.gate()
        finished = threading.Event()
        queued_started = threading.Event()
        cancellation = []

        def work(payload, cancel_event, progress):
            progress(1)
            entered.set()
            release.wait(3)
            cancellation.append(cancel_event.is_set())
            progress(2)
            finished.set()
            return "late"

        self.runner.start("running", work, {})
        self.assertTrue(entered.wait(3))
        self.runner.start("queued", lambda *_: queued_started.set(), {})
        started_close = time.monotonic()
        self.runner.close()
        self.assertLess(time.monotonic() - started_close, 0.5)
        self.assertFalse(finished.is_set(), "close must not force-stop running work")
        release.set()
        self.runner.close(wait=True)
        self.drain()
        self.assertEqual(cancellation, [True])
        self.assertFalse(queued_started.is_set())
        self.assertEqual(self.successes + self.failures + self.updates, [])

    def test_close_wait_reclaims_worker_threads_and_is_idempotent(self):
        threads = []
        self.runner.start("thread", lambda *_: threads.append(threading.current_thread()), {})
        self.until(lambda: bool(self.successes))
        self.runner.close(wait=True)
        self.runner.close(wait=True)
        self.assertTrue(threads)
        self.assertTrue(all(not thread.is_alive() for thread in threads))

    def test_close_prevents_queue_start_while_running_task_observes_cancellation(self):
        entered = threading.Event()
        started = []

        def running(payload, cancel_event, progress):
            entered.set()
            cancel_event.wait(3)

        self.runner.start("running", running, {})
        self.assertTrue(entered.wait(3))
        # The first worker exits as soon as close sets its event. Enough real
        # queued tasks expose dispatch racing with per-future cancellation.
        for i in range(10000):
            self.runner.start(str(i), lambda *_: started.append(True), {})
        self.runner.close(wait=True)
        self.assertEqual(started, [])

    def test_closed_runner_rejects_new_work(self):
        self.runner.close()
        with self.assertRaisesRegex(RuntimeError, "closed"):
            self.runner.start("new", lambda *_: "unexpected", {})
        self.runner.cancel("unknown")

    def test_parent_destruction_cancels_running_work_without_late_qt_access(self):
        parent = QObject()
        runner = self.runner_class(parent=parent)
        runner.succeeded.connect(self.record_success)
        entered = threading.Event()
        release = self.gate()
        finished = threading.Event()
        cancellation = []

        def work(payload, cancel_event, progress):
            entered.set()
            release.wait(3)
            cancellation.append(cancel_event.is_set())
            progress(2)
            finished.set()
            return "late"

        runner.start("destroy", work, {})
        self.assertTrue(entered.wait(3))
        parent.deleteLater()
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        release.set()
        self.assertTrue(finished.wait(3))
        self.drain()
        self.assertEqual(cancellation, [True])
        self.assertEqual(self.successes, [])

    def test_cancel_in_progress_callback_drops_remaining_events_in_same_poll(self):
        finished = threading.Event()

        def work(payload, cancel_event, progress):
            progress(1)
            progress(2)
            finished.set()
            return "late"

        self.runner.progress.connect(lambda task_id, _: self.runner.cancel(task_id))
        self.runner.start("cancel", work, {})
        self.assertTrue(finished.wait(3))
        self.until(lambda: bool(self.updates))
        self.drain()
        self.assertEqual(self.updates, [("cancel", 1)])
        self.assertEqual(self.successes + self.failures, [])

    def test_close_in_progress_callback_drops_other_tasks_in_same_poll(self):
        finished = threading.Event()

        def work(payload, cancel_event, progress):
            progress(1)
            progress(2)
            return "late"

        self.runner.progress.connect(lambda *_: self.runner.close())
        self.runner.start("close", work, {})
        self.runner.start("other", lambda *_: finished.set(), {})
        self.assertTrue(finished.wait(3))
        self.until(lambda: bool(self.updates))
        self.drain()
        self.assertEqual(self.updates, [("close", 1)])
        self.assertEqual(self.successes + self.failures, [])

    def test_public_lifecycle_methods_reject_worker_thread_calls(self):
        errors = []

        def misuse():
            for action in (
                lambda: self.runner.start("wrong", lambda *_: None, {}),
                lambda: self.runner.cancel("wrong"),
                self.runner.close,
            ):
                try:
                    action()
                except RuntimeError as error:
                    errors.append(str(error))

        thread = threading.Thread(target=misuse)
        thread.start()
        thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(errors), 3)
        self.assertTrue(all("UI thread" in error for error in errors))

    def test_success_callback_can_restart_same_id(self):
        def restart(task_id, result):
            if result == "first":
                self.runner.start(task_id, lambda *_: "second", {})

        self.runner.succeeded.connect(restart)
        self.runner.start("same", lambda *_: "first", {})
        self.until(lambda: len(self.successes) == 2)
        self.assertEqual(self.successes, [("same", "first"), ("same", "second")])


if __name__ == "__main__":
    unittest.main()
