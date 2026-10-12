import logging
import threading
import tkinter as tk
import traceback
from typing import Any, Callable, Optional


LOGGER = logging.getLogger(__name__)


def set_button_busy(
    button: tk.Button,
    is_busy: bool,
    busy_text: Optional[str] = None,
    idle_text: Optional[str] = None,
) -> None:
    if not hasattr(button, "_idle_text"):
        setattr(button, "_idle_text", button.cget("text"))

    current_idle_text = idle_text or getattr(button, "_idle_text")
    if current_idle_text:
        setattr(button, "_idle_text", current_idle_text)

    if is_busy:
        button.config(state=tk.DISABLED)
        if busy_text:
            button.config(text=busy_text)
    else:
        button.config(state=tk.NORMAL)
        button.config(text=getattr(button, "_idle_text"))


def _safe_after(widget: tk.Misc, callback: Callable[[], None]) -> None:
    try:
        widget.after(0, callback)
    except tk.TclError:
        LOGGER.debug("Tk widget destroyed before callback dispatch.")


def run_async_task(
    owner_widget: tk.Misc,
    task: Callable[[], Any],
    on_success: Optional[Callable[[Any], None]] = None,
    on_error: Optional[Callable[[Exception, str], None]] = None,
    on_finally: Optional[Callable[[], None]] = None,
) -> None:
    def _runner() -> None:
        try:
            result = task()
        except Exception as exc:
            tb = traceback.format_exc()
            LOGGER.error("Background task failed: %s", tb)
            if on_error:
                _safe_after(owner_widget, lambda exc=exc, tb=tb: on_error(exc, tb))
        else:
            if on_success:
                _safe_after(owner_widget, lambda: on_success(result))
        finally:
            if on_finally:
                _safe_after(owner_widget, on_finally)

    thread = threading.Thread(target=_runner, daemon=True)
    thread.start()
