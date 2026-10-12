import threading
import time
import unittest

from modules.ui_async import run_async_task


class FakeWidget:
    def __init__(self):
        self.callbacks = []

    def after(self, _delay, callback):
        self.callbacks.append(callback)


class UiAsyncTests(unittest.TestCase):
    def test_error_callback_receives_background_exception_after_except_scope_exits(self):
        widget = FakeWidget()
        received = []
        scheduled = threading.Event()

        original_after = widget.after

        def after(delay, callback):
            original_after(delay, callback)
            scheduled.set()

        widget.after = after

        def task():
            raise RuntimeError("boom")

        run_async_task(widget, task, on_error=lambda exc, _tb: received.append(str(exc)))

        self.assertTrue(scheduled.wait(timeout=2))
        time.sleep(0.05)
        widget.callbacks[0]()

        self.assertEqual(received, ["boom"])


if __name__ == "__main__":
    unittest.main()
