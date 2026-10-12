from pathlib import Path
import tkinter as tk

try:
    from tkinterdnd2 import COPY, DND_FILES
    from tkinterdnd2.TkinterDnD import _require as require_tkdnd

    HAS_FILE_DND = True
except ImportError:
    COPY = "copy"
    DND_FILES = "DND_Files"
    HAS_FILE_DND = False


def enable_file_drop(window: tk.Misc) -> bool:
    if not HAS_FILE_DND:
        return False
    try:
        require_tkdnd(window)
        return True
    except Exception:
        return False


def extract_drop_path(window: tk.Misc, data: str, allowed_suffixes=()) -> str | None:
    if not data:
        return None

    try:
        raw_paths = list(window.tk.splitlist(data))
    except tk.TclError:
        raw_paths = [data]

    normalized_suffixes = {suffix.lower() for suffix in allowed_suffixes}
    for item in raw_paths:
        path = Path(item.strip())
        if not path.is_file():
            continue
        if normalized_suffixes and path.suffix.lower() not in normalized_suffixes:
            continue
        return str(path)
    return None


def bind_file_drop(
    window: tk.Misc,
    widgets,
    allowed_suffixes,
    on_file,
    on_invalid=None,
    on_enter=None,
    on_leave=None,
) -> bool:
    if not enable_file_drop(window):
        return False

    def handle_enter(_event):
        if on_enter:
            on_enter()
        return COPY

    def handle_leave(_event):
        if on_leave:
            on_leave()
        return COPY

    def handle_drop(event):
        if on_leave:
            on_leave()
        path = extract_drop_path(window, event.data, allowed_suffixes)
        if path is None:
            if on_invalid:
                on_invalid()
            return COPY
        on_file(path)
        return COPY

    for widget in widgets:
        widget.drop_target_register(DND_FILES)
        widget.dnd_bind("<<DropEnter>>", handle_enter, add="+")
        widget.dnd_bind("<<DropLeave>>", handle_leave, add="+")
        widget.dnd_bind("<<Drop>>", handle_drop, add="+")
    return True
