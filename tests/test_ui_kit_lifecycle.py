import time
import tkinter as tk
import unittest

from ui.ui_kit import UiManager


class UiKitLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.ui = UiManager(self.root)

    def tearDown(self):
        self.root.destroy()

    def test_destroy_cancels_pending_promotion_and_resize_callbacks(self):
        window = self.ui.create_window(self.root, "probe", (320, 220), (220, 150))
        self.root.update_idletasks()
        window.event_generate("<Configure>")
        pending = set(self.root.tk.call("after", "info"))
        self.assertTrue(pending)
        window.destroy()
        self.assertFalse(pending & set(self.root.tk.call("after", "info")))

    def test_destroy_cancels_pending_demote_callback_after_promotion(self):
        window = self.ui.create_window(self.root, "probe", (320, 220), (220, 150))
        self.ui.startup_topmost_ms = 1000
        deadline = time.time() + 0.5
        while time.time() < deadline and not window.attributes("-topmost"):
            self.root.update()
            time.sleep(0.01)
        self.assertTrue(window.attributes("-topmost"))
        pending = set(self.root.tk.call("after", "info"))
        self.assertTrue(pending)
        window.destroy()
        self.assertFalse(pending & set(self.root.tk.call("after", "info")))

    def test_synchronous_zoom_does_not_orphan_pending_resize(self):
        window = self.ui.create_window(self.root, "probe", (320, 220), (220, 150))
        self.root.update_idletasks()
        window.event_generate("<Configure>")
        context = self.ui._contexts[window]
        resize_id = context.resize_after_id
        self.assertIsNotNone(resize_id)
        self.ui._adjust_zoom(window, 0.1)
        window.destroy()
        self.assertNotIn(resize_id, self.root.tk.call("after", "info"))


if __name__ == "__main__":
    unittest.main()
