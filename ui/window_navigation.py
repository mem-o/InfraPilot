import tkinter as tk


def focus_parent_window(parent_window, *, topmost_ms=180):
    if parent_window is None:
        return
    try:
        if not parent_window.winfo_exists():
            return
        parent_window.deiconify()
        parent_window.lift()
        parent_window.focus_force()
        parent_window.attributes("-topmost", True)
        parent_window.after(topmost_ms, lambda: _clear_topmost(parent_window))
    except tk.TclError:
        return


def close_window_and_focus_parent(window, parent_window=None):
    try:
        if window is not None and window.winfo_exists():
            window.destroy()
    except tk.TclError:
        pass
    focus_parent_window(parent_window)


def _clear_topmost(window):
    try:
        if window.winfo_exists():
            window.attributes("-topmost", False)
    except tk.TclError:
        return
