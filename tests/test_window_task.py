import threading
import time
import unittest

from modules.window_task import WindowTaskRunner


class FakeWindow:
    def __init__(self):
        self.exists = True
        self.pending = []
        self.handlers = []

    def after(self, _delay, callback):
        self.pending.append(callback)
        return callback

    def after_cancel(self, callback):
        self.pending.remove(callback)

    def bind(self, _event, callback, add=None):
        self.handlers.append(callback)

    def winfo_exists(self):
        return self.exists

    def destroy(self):
        self.exists = False
        for handler in self.handlers:
            handler(type("Event", (), {"widget": self})())

    def pump(self):
        callbacks, self.pending = self.pending, []
        for callback in callbacks:
            callback()


class WindowTaskTests(unittest.TestCase):
    def test_result_is_delivered_on_poll_and_duplicate_work_is_rejected(self):
        window = FakeWindow()
        runner = WindowTaskRunner(window)
        release = threading.Event()
        delivered = []
        self.assertTrue(runner.run(lambda: (release.wait(2), "ready")[1], delivered.append))
        self.assertFalse(runner.run(lambda: "duplicate", delivered.append))
        release.set()
        deadline = time.time() + 2
        while time.time() < deadline and not delivered:
            window.pump()
            time.sleep(0.005)
        self.assertEqual(delivered, ["ready"])
        self.assertFalse(runner.busy)

    def test_close_drops_late_worker_result_and_stops_polling(self):
        window = FakeWindow()
        runner = WindowTaskRunner(window)
        release = threading.Event()
        delivered = []
        runner.run(lambda: (release.wait(2), "late")[1], delivered.append)
        window.destroy()
        release.set()
        time.sleep(0.02)
        window.pump()
        self.assertEqual(delivered, [])
        self.assertEqual(window.pending, [])

    def test_worker_error_is_delivered_without_raw_traceback(self):
        window = FakeWindow()
        runner = WindowTaskRunner(window)
        errors = []

        def fail():
            raise ValueError("failure")

        runner.run(fail, lambda _: None, errors.append)
        deadline = time.time() + 2
        while time.time() < deadline and not errors:
            window.pump()
            time.sleep(0.005)
        self.assertEqual(str(errors[0]), "failure")


if __name__ == "__main__":
    unittest.main()
