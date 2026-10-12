"""Deliver one background result to a live Tk window on its event loop."""

import queue
import threading
import tkinter as tk


class WindowTaskRunner:
    def __init__(self, window):
        self.window = window
        self.busy = False
        self._closed = False
        self._results = queue.Queue()
        self._after_id = None
        self._success = None
        self._error = None
        window.bind("<Destroy>", self._on_destroy, add="+")

    def run(self, task, on_success, on_error=None):
        """Start once; callbacks run only while this window still exists."""
        if self.busy or self._closed or not self.window.winfo_exists():
            return False
        self.busy = True
        self._success = on_success
        self._error = on_error

        def worker():
            try:
                result = (True, task())
            except Exception as exc:
                result = (False, exc)
            self._results.put(result)

        threading.Thread(target=worker, daemon=True).start()
        self._schedule()
        return True

    def _schedule(self):
        if not self._closed:
            self._after_id = self.window.after(40, self._poll)

    def _poll(self):
        self._after_id = None
        if self._closed or not self.window.winfo_exists():
            return
        try:
            succeeded, value = self._results.get_nowait()
        except queue.Empty:
            self._schedule()
            return
        self.busy = False
        callback = self._success if succeeded else self._error
        self._success = self._error = None
        if callback is not None:
            callback(value)

    def _on_destroy(self, event):
        if event.widget is not self.window:
            return
        self._closed = True
        self._success = self._error = None
        if self._after_id is not None:
            try:
                self.window.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None
