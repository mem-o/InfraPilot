import unittest

from ui.window_navigation import close_window_and_focus_parent


class FakeWindow:
    def __init__(self):
        self.destroyed = False
        self.deiconified = False
        self.lifted = False
        self.focused = False
        self.topmost_values = []
        self.after_calls = []
        self.exists = True

    def winfo_exists(self):
        return self.exists

    def destroy(self):
        self.destroyed = True
        self.exists = False

    def deiconify(self):
        self.deiconified = True

    def lift(self):
        self.lifted = True

    def focus_force(self):
        self.focused = True

    def attributes(self, key, value):
        if key == "-topmost":
            self.topmost_values.append(value)

    def after(self, delay, callback):
        self.after_calls.append(delay)
        callback()


class WindowNavigationTests(unittest.TestCase):
    def test_close_window_and_focus_parent_promotes_parent_after_child_destroy(self):
        child = FakeWindow()
        parent = FakeWindow()

        close_window_and_focus_parent(child, parent)

        self.assertTrue(child.destroyed)
        self.assertTrue(parent.deiconified)
        self.assertTrue(parent.lifted)
        self.assertTrue(parent.focused)
        self.assertEqual(parent.topmost_values, [True, False])

    def test_close_window_without_parent_only_destroys_child(self):
        child = FakeWindow()

        close_window_and_focus_parent(child, None)

        self.assertTrue(child.destroyed)


if __name__ == "__main__":
    unittest.main()
