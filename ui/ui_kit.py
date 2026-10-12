import tkinter as tk
from dataclasses import dataclass, field
from tkinter import font as tkfont
from tkinter import ttk
from typing import Callable, Dict, Iterable, Optional


@dataclass
class WindowScaleContext:
    window: tk.Misc
    base_size: tuple[int, int]
    min_size: tuple[int, int]
    fonts: Dict[str, tkfont.Font]
    manual_zoom: float = 1.0
    zoom: float = 1.0
    resize_after_id: Optional[str] = None
    promotion_after_id: Optional[str] = None
    figure_callbacks: list[Callable[[float], None]] = field(default_factory=list)
    treeviews: list[ttk.Treeview] = field(default_factory=list)
    apply_callback: Optional[Callable[[float], None]] = None


class UiManager:
    def __init__(self, root: tk.Misc):
        self.root = root
        self.style = ttk.Style()
        self.colors = {
            "bg": "#EEF6FF",
            "bg_alt": "#E9F4FF",
            "panel": "#F5FAFF",
            "surface": "#FFFFFF",
            "surface_alt": "#F7FBFF",
            "primary": "#3A86FF",
            "primary_dark": "#256DFF",
            "glow": "#4FD1FF",
            "success": "#1FA97A",
            "warning": "#FF9F43",
            "danger": "#E75F72",
            "ink": "#102033",
            "ink_soft": "#29405E",
            "muted": "#5F7390",
            "border": "#D6E6F8",
            "border_strong": "#B8D5F2",
            "grid": "#DCEAF7",
            "shadow": "#DCEBFA",
            "selection": "#D8F4FF",
            "selection_border": "#91D8FF",
        }
        self.zoom_min = 0.85
        self.zoom_max = 2.0
        self.default_window_scale = 1.48
        self.base_tk_scaling = 1.28
        self.startup_topmost_ms = 900
        self._contexts: dict[tk.Misc, WindowScaleContext] = {}
        installed_fonts = set(tkfont.families(root))
        chinese_font = next((name for name in (
            "Microsoft YaHei UI", "Microsoft YaHei", "Noto Sans CJK SC",
            "Noto Sans CJK JP", "PingFang SC", "SimHei", "WenQuanYi Zen Hei",
        ) if name in installed_fonts), "TkDefaultFont")
        mono_font = next((name for name in (
            "Consolas", "Noto Sans Mono CJK SC", "Noto Sans Mono CJK JP",
        ) if name in installed_fonts), chinese_font)
        self._font_specs = {
            "hero": {"family": chinese_font, "size": 32, "weight": "bold", "min": 26},
            "title": {"family": chinese_font, "size": 22, "weight": "bold", "min": 19},
            "subtitle": {"family": chinese_font, "size": 16, "weight": "bold", "min": 14},
            "section": {"family": chinese_font, "size": 13, "weight": "bold", "min": 12},
            "body": {"family": chinese_font, "size": 12, "weight": "normal", "min": 11},
            "body_bold": {"family": chinese_font, "size": 12, "weight": "bold", "min": 11},
            "button": {"family": chinese_font, "size": 13, "weight": "bold", "min": 12},
            "small": {"family": chinese_font, "size": 11, "weight": "normal", "min": 10},
            "small_bold": {"family": chinese_font, "size": 11, "weight": "bold", "min": 10},
            "mono": {"family": mono_font, "size": 12, "weight": "normal", "min": 11},
        }

        try:
            self.root.tk.call("tk", "scaling", self.base_tk_scaling)
        except tk.TclError:
            pass

        self.style.theme_use(self.style.theme_use())
        self.style.configure("Treeview", borderwidth=0, relief="flat")
        self.style.configure("Treeview.Heading", relief="flat")

    def setup_root(self, title: str, base_size: tuple[int, int], min_size: tuple[int, int]) -> tk.Misc:
        self._prepare_window(self.root, title, base_size, min_size, resizable=True)
        return self.root

    def create_window(
        self,
        parent: tk.Misc,
        title: str,
        base_size: tuple[int, int],
        min_size: tuple[int, int],
        resizable: bool = True,
    ) -> tk.Toplevel:
        window = tk.Toplevel(parent)
        self._prepare_window(window, title, base_size, min_size, resizable=resizable)
        return window

    def register_scalable(
        self,
        window: tk.Misc,
        figure_callbacks: Optional[Iterable[Callable[[float], None]]] = None,
        treeviews: Optional[Iterable[ttk.Treeview]] = None,
        apply_callback: Optional[Callable[[float], None]] = None,
    ) -> None:
        context = self._contexts[window]
        context.figure_callbacks = list(figure_callbacks or [])
        context.treeviews = list(treeviews or [])
        context.apply_callback = apply_callback
        self._apply_window_scale(window)

    def font(self, window: tk.Misc, token: str) -> tkfont.Font:
        return self._contexts[window].fonts[token]

    def fonts_for(self, window: tk.Misc) -> Dict[str, tkfont.Font]:
        return self._contexts[window].fonts

    def current_zoom(self, window: tk.Misc) -> float:
        return self._contexts[window].zoom

    def space(self, zoom_or_window, base_value: int, min_value: Optional[int] = None) -> int:
        zoom = zoom_or_window if isinstance(zoom_or_window, (float, int)) else self.current_zoom(zoom_or_window)
        computed = int(round(base_value * float(zoom)))
        if min_value is None:
            min_value = max(2, int(base_value * 0.7))
        return max(min_value, computed)

    def button_style(self, kind: str, variant: str = "solid") -> dict[str, str]:
        tone = self._tone(kind)
        if variant == "soft":
            return {
                "bg": tone["soft_bg"],
                "fg": tone["text"],
                "activebackground": tone["soft_hover"],
                "activeforeground": tone["text"],
                "highlightbackground": tone["soft_border"],
                "highlightcolor": tone["soft_border"],
                "highlightthickness": 1,
                "bd": 0,
                "relief": tk.FLAT,
                "hoverbackground": tone["soft_hover"],
                "hoverforeground": tone["text"],
                "hoverhighlight": tone["border"],
            }

        if variant == "ghost":
            return {
                "bg": self.colors["surface"],
                "fg": tone["text"],
                "activebackground": self.colors["panel"],
                "activeforeground": tone["text"],
                "highlightbackground": self.colors["border"],
                "highlightcolor": tone["soft_border"],
                "highlightthickness": 1,
                "bd": 0,
                "relief": tk.FLAT,
                "hoverbackground": tone["ghost_hover"],
                "hoverforeground": tone["text"],
                "hoverhighlight": tone["soft_border"],
            }

        return {
            "bg": tone["solid"],
            "fg": "#FFFFFF",
            "activebackground": tone["active"],
            "activeforeground": "#FFFFFF",
            "highlightbackground": tone["border"],
            "highlightcolor": tone["border"],
            "highlightthickness": 1,
            "bd": 0,
            "relief": tk.FLAT,
            "hoverbackground": tone["hover"],
            "hoverforeground": "#FFFFFF",
            "hoverhighlight": tone["glow"],
        }

    def style_button(self, button: tk.Button, kind: str = "primary", variant: str = "solid", bind_hover: bool = True):
        style = self.button_style(kind, variant)
        button.configure(**self._strip_hover(style), cursor="hand2")
        setattr(button, "_ui_button_style", style)
        setattr(button, "_ui_button_kind", kind)
        setattr(button, "_ui_button_variant", variant)
        if bind_hover:
            self._bind_button_hover(button)
        return button

    def card_style(self, variant: str = "default", tone: str = "primary") -> dict[str, str]:
        tone_map = self._tone(tone)
        styles = {
            "default": {
                "bg": self.colors["surface"],
                "highlightbackground": self.colors["border"],
                "highlightthickness": 1,
                "bd": 0,
            },
            "emphasis": {
                "bg": self.colors["surface"],
                "highlightbackground": tone_map["soft_border"],
                "highlightthickness": 1,
                "bd": 0,
            },
            "info": {
                "bg": self.colors["surface_alt"],
                "highlightbackground": tone_map["soft_border"],
                "highlightthickness": 1,
                "bd": 0,
            },
            "shell": {
                "bg": self.colors["panel"],
                "highlightbackground": self.colors["border_strong"],
                "highlightthickness": 1,
                "bd": 0,
            },
        }
        return styles[variant]

    def badge_style(self, kind: str = "primary", variant: str = "soft") -> dict[str, str]:
        tone = self._tone(kind)
        if variant == "outline":
            return {
                "bg": self.colors["surface"],
                "fg": tone["text"],
                "highlightbackground": tone["soft_border"],
                "highlightthickness": 1,
                "bd": 0,
            }
        return {
            "bg": tone["soft_bg"],
            "fg": tone["text"],
            "highlightbackground": tone["soft_border"],
            "highlightthickness": 1,
            "bd": 0,
        }

    def create_badge(
        self,
        parent: tk.Misc,
        text: str = "",
        kind: str = "primary",
        variant: str = "soft",
        font=None,
        padx: int = 10,
        pady: int = 4,
        anchor: str = "center",
        **kwargs,
    ) -> tk.Label:
        badge = tk.Label(parent, text=text, font=font, anchor=anchor, **self.badge_style(kind, variant), **kwargs)
        badge.configure(padx=padx, pady=pady)
        return badge

    def style_entry(self, entry: tk.Entry) -> tk.Entry:
        entry.configure(
            bg=self.colors["surface_alt"],
            fg=self.colors["ink"],
            relief=tk.FLAT,
            highlightbackground=self.colors["border"],
            highlightcolor=self.colors["primary"],
            highlightthickness=1,
            insertbackground=self.colors["ink"],
            bd=0,
        )

        def on_focus_in(_event):
            try:
                entry.configure(highlightbackground=self.colors["primary"])
            except tk.TclError:
                return

        def on_focus_out(_event):
            try:
                entry.configure(highlightbackground=self.colors["border"])
            except tk.TclError:
                return

        entry.bind("<FocusIn>", on_focus_in, add="+")
        entry.bind("<FocusOut>", on_focus_out, add="+")
        return entry

    def bind_hover(
        self,
        widget: tk.Misc,
        tone: str = "primary",
        hover_kind: str = "card",
        related_widgets: Optional[Iterable[tk.Misc]] = None,
    ) -> None:
        related = list(related_widgets or [])
        if getattr(widget, "_ui_card_hover_bound", False):
            return

        tone_map = self._tone(tone)
        base_widget_bg = self._safe_cget(widget, "bg")
        base_widget_border = self._safe_cget(widget, "highlightbackground")
        related_bg = {item: self._safe_cget(item, "bg") for item in related}

        hover_bg = self.colors["surface_alt"] if hover_kind == "card" else tone_map["soft_bg"]
        hover_border = tone_map["soft_border"]

        def enter(_event=None):
            self._safe_config(widget, bg=hover_bg, highlightbackground=hover_border)
            for item in related:
                if related_bg[item] is not None:
                    self._safe_config(item, bg=hover_bg)

        def leave(_event=None):
            if base_widget_bg is not None:
                self._safe_config(widget, bg=base_widget_bg)
            if base_widget_border is not None:
                self._safe_config(widget, highlightbackground=base_widget_border)
            for item in related:
                if related_bg[item] is not None:
                    self._safe_config(item, bg=related_bg[item])

        for item in [widget, *related]:
            item.bind("<Enter>", enter, add="+")
            item.bind("<Leave>", leave, add="+")

        setattr(widget, "_ui_card_hover_bound", True)

    def apply_chart_style(self, fig, zoom: float) -> None:
        fig.patch.set_facecolor(self.colors["surface"])
        title_size = max(12, int(14 * zoom))
        label_size = max(10, int(11 * zoom))
        tick_size = max(9, int(10 * zoom))
        note_size = max(10, int(11 * zoom))
        marker_size = max(4, int(5 * zoom))
        line_width = max(1.4, round(2.0 * zoom, 2))

        for ax in fig.axes:
            ax.set_facecolor(self.colors["surface_alt"])

            if ax.axison:
                ax.title.set_fontsize(title_size)
                ax.title.set_color(self.colors["ink"])
                ax.xaxis.label.set_fontsize(label_size)
                ax.yaxis.label.set_fontsize(label_size)
                ax.xaxis.label.set_color(self.colors["ink_soft"])
                ax.yaxis.label.set_color(self.colors["ink_soft"])
                ax.tick_params(axis="both", colors=self.colors["muted"], labelsize=tick_size)
                for spine in ax.spines.values():
                    spine.set_color(self.colors["border_strong"])
                ax.grid(True, linestyle="--", linewidth=max(0.7, zoom * 0.8), color=self.colors["grid"], alpha=0.95)
            else:
                for spine in ax.spines.values():
                    spine.set_visible(False)

            for line in ax.lines:
                color = line.get_color()
                if color in {"b", "#1f77b4", "#0000ff"}:
                    line.set_color(self.colors["primary"])
                line.set_linewidth(line_width)
                line.set_alpha(0.95)
                line.set_markersize(marker_size)
                if line.get_marker() not in (None, "", "None"):
                    line.set_markeredgecolor(self.colors["glow"])
                    line.set_markeredgewidth(1.0)

            for text in ax.texts:
                text.set_fontsize(note_size)
                text.set_color(self.colors["ink_soft"])

            legend = ax.get_legend()
            if legend:
                legend.get_frame().set_facecolor(self.colors["surface"])
                legend.get_frame().set_edgecolor(self.colors["border"])
                legend.get_frame().set_alpha(0.98)
                for text in legend.get_texts():
                    text.set_fontsize(tick_size)
                    text.set_color(self.colors["ink_soft"])

        try:
            fig.tight_layout(pad=max(1.15, 1.25 * zoom))
        except Exception:
            pass

    def apply_table_style(
        self,
        tree: ttk.Treeview,
        width_ratios: Optional[Iterable[float]],
        zoom: Optional[float] = None,
    ) -> None:
        if width_ratios is not None:
            setattr(tree, "_ui_width_ratios", list(width_ratios))

        ratios = getattr(tree, "_ui_width_ratios", None)
        window = tree.winfo_toplevel()
        context = self._contexts.get(window)
        if context is None:
            return

        zoom = zoom or context.zoom
        style_name = getattr(tree, "_ui_style_name", f"UiTreeview{abs(id(tree))}.Treeview")
        setattr(tree, "_ui_style_name", style_name)

        self.style.configure(
            style_name,
            background=self.colors["surface_alt"],
            fieldbackground=self.colors["surface_alt"],
            foreground=self.colors["ink"],
            bordercolor=self.colors["border"],
            rowheight=max(30, int(32 * zoom)),
            font=context.fonts["body"],
        )
        self.style.map(
            style_name,
            background=[("selected", self.colors["primary"])],
            foreground=[("selected", "#FFFFFF")],
        )
        self.style.configure(
            f"{style_name}.Heading",
            background=self.colors["panel"],
            foreground=self.colors["ink"],
            bordercolor=self.colors["border"],
            font=context.fonts["body_bold"],
            padding=(max(8, int(10 * zoom)), max(8, int(9 * zoom))),
        )
        tree.configure(style=style_name)
        tree.tag_configure("__ui_hover__", background=self.colors["selection"], foreground=self.colors["ink"])
        self._enable_tree_hover(tree)

        columns = tree["columns"]
        if not columns or not ratios:
            return

        available_width = max(tree.winfo_width(), tree.master.winfo_width()) - 8
        if available_width <= 0:
            return

        total_ratio = float(sum(ratios)) if sum(ratios) else float(len(columns))
        for idx, column in enumerate(columns):
            ratio = ratios[idx] if idx < len(ratios) else 1.0
            width = max(70, int(available_width * ratio / total_ratio))
            tree.column(column, width=width, minwidth=max(60, int(width * 0.55)), stretch=True)

    def _prepare_window(
        self,
        window: tk.Misc,
        title: str,
        base_size: tuple[int, int],
        min_size: tuple[int, int],
        resizable: bool,
    ) -> None:
        window.title(title)
        window.configure(bg=self.colors["bg"])

        geometry = self._compute_geometry(window, base_size)
        window.geometry(geometry)
        window.minsize(*min_size)
        window.resizable(resizable, resizable)
        if window not in self._contexts:
            fonts = self._create_window_fonts(window)
            self._contexts[window] = WindowScaleContext(
                window=window,
                base_size=base_size,
                min_size=min_size,
                fonts=fonts,
            )
            self._bind_window_scaling(window)
            window.bind("<Destroy>", lambda event, target=window: self._cleanup_window(event, target), add="+")
        else:
            context = self._contexts[window]
            context.base_size = base_size
            context.min_size = min_size
        self._promote_window_on_open(window)

    def _promote_window_on_open(self, window: tk.Misc) -> None:
        context = self._contexts[window]

        def enable_topmost():
            context.promotion_after_id = None
            if not window.winfo_exists():
                return
            try:
                window.lift()
                window.focus_force()
                window.attributes("-topmost", True)
            except tk.TclError:
                return
            context.promotion_after_id = window.after(self.startup_topmost_ms, disable_topmost)

        def disable_topmost():
            context.promotion_after_id = None
            if not window.winfo_exists():
                return
            try:
                window.attributes("-topmost", False)
            except tk.TclError:
                return

        if context.promotion_after_id is not None:
            window.after_cancel(context.promotion_after_id)
        context.promotion_after_id = window.after(80, enable_topmost)

    def _create_window_fonts(self, window: tk.Misc) -> Dict[str, tkfont.Font]:
        suffix = abs(id(window))
        fonts: Dict[str, tkfont.Font] = {}
        for token, spec in self._font_specs.items():
            font_name = f"Ui{token.title().replace('_', '')}{suffix}"
            fonts[token] = tkfont.Font(
                root=self.root,
                name=font_name,
                family=spec["family"],
                size=spec["size"],
                weight=spec["weight"],
            )
        return fonts

    def _bind_window_scaling(self, window: tk.Misc) -> None:
        window.bind("<Configure>", lambda event, target=window: self._on_configure(event, target), add="+")
        window.bind("<Control-MouseWheel>", lambda _event, target=window: self._adjust_zoom(target, 0.1), add="+")
        window.bind("<Control-plus>", lambda _event, target=window: self._adjust_zoom(target, 0.1), add="+")
        window.bind("<Control-equal>", lambda _event, target=window: self._adjust_zoom(target, 0.1), add="+")
        window.bind("<Control-minus>", lambda _event, target=window: self._adjust_zoom(target, -0.1), add="+")
        window.bind("<Control-0>", lambda _event, target=window: self._reset_zoom(target), add="+")

    def _on_configure(self, event, window: tk.Misc) -> None:
        if event.widget is not window:
            return
        context = self._contexts.get(window)
        if context is None:
            return
        if context.resize_after_id:
            window.after_cancel(context.resize_after_id)
        context.resize_after_id = window.after(80, lambda target=window: self._apply_window_scale(target))

    def _adjust_zoom(self, window: tk.Misc, delta: float) -> str:
        context = self._contexts.get(window)
        if context is None:
            return "break"
        context.manual_zoom = max(self.zoom_min, min(self.zoom_max, round(context.manual_zoom + delta, 2)))
        self._apply_window_scale(window)
        return "break"

    def _reset_zoom(self, window: tk.Misc) -> str:
        context = self._contexts.get(window)
        if context is None:
            return "break"
        context.manual_zoom = 1.0
        self._apply_window_scale(window)
        return "break"

    def _apply_window_scale(self, window: tk.Misc) -> None:
        context = self._contexts.get(window)
        if context is None or not window.winfo_exists():
            return

        width = max(window.winfo_width(), context.base_size[0])
        height = max(window.winfo_height(), context.base_size[1])
        auto_zoom = min(width / context.base_size[0], height / context.base_size[1])
        zoom = max(self.zoom_min, min(self.zoom_max, auto_zoom * context.manual_zoom))
        context.zoom = zoom
        if context.resize_after_id is not None:
            try:
                window.after_cancel(context.resize_after_id)
            except tk.TclError:
                pass
        context.resize_after_id = None

        for token, spec in self._font_specs.items():
            scaled_size = max(spec["min"], int(round(spec["size"] * zoom)))
            context.fonts[token].configure(size=scaled_size)

        if context.apply_callback:
            context.apply_callback(zoom)

        for figure_callback in context.figure_callbacks:
            figure_callback(zoom)

        for tree in context.treeviews:
            self.apply_table_style(tree, getattr(tree, "_ui_width_ratios", None), zoom=zoom)

    def _compute_geometry(self, window: tk.Misc, base_size: tuple[int, int]) -> str:
        screen_width = window.winfo_screenwidth()
        screen_height = window.winfo_screenheight()
        max_width = int(screen_width * 0.92)
        max_height = int(screen_height * 0.90)
        target_width = min(max_width, int(base_size[0] * self.default_window_scale))
        target_height = min(max_height, int(base_size[1] * self.default_window_scale))
        pos_x = max(24, (screen_width - target_width) // 2)
        pos_y = max(24, (screen_height - target_height) // 3)
        return f"{target_width}x{target_height}+{pos_x}+{pos_y}"

    def _cleanup_window(self, event, window: tk.Misc) -> None:
        if event.widget is not window:
            return
        context = self._contexts.pop(window, None)
        if context is None:
            return
        for after_id in (context.promotion_after_id, context.resize_after_id):
            if after_id is not None:
                try:
                    window.after_cancel(after_id)
                except tk.TclError:
                    pass

    def _tone(self, kind: str) -> dict[str, str]:
        palette = {
            "primary": {
                "solid": self.colors["primary"],
                "active": self.colors["primary_dark"],
                "hover": "#2F7BFF",
                "soft_bg": "#E8F2FF",
                "soft_hover": "#D9EAFF",
                "text": "#2B70E8",
                "soft_border": "#BAD7FF",
                "border": "#87B9FF",
                "glow": self.colors["glow"],
                "ghost_hover": "#F0F7FF",
            },
            "success": {
                "solid": self.colors["success"],
                "active": "#148961",
                "hover": "#199B70",
                "soft_bg": "#EAFBF6",
                "soft_hover": "#D8F4EB",
                "text": "#178663",
                "soft_border": "#BDEBDD",
                "border": "#7ED1B1",
                "glow": "#6EEBC6",
                "ghost_hover": "#F2FDFA",
            },
            "warning": {
                "solid": self.colors["warning"],
                "active": "#E38B2C",
                "hover": "#F39A3F",
                "soft_bg": "#FFF4E8",
                "soft_hover": "#FFE9D2",
                "text": "#D77A18",
                "soft_border": "#FFD6A9",
                "border": "#FFBF73",
                "glow": "#FFD191",
                "ghost_hover": "#FFF9F2",
            },
            "danger": {
                "solid": self.colors["danger"],
                "active": "#D84A5F",
                "hover": "#DE5568",
                "soft_bg": "#FFF0F3",
                "soft_hover": "#FFE3E8",
                "text": "#CB485B",
                "soft_border": "#F6C2CB",
                "border": "#EF8B9A",
                "glow": "#FFB4C0",
                "ghost_hover": "#FFF7F8",
            },
            "neutral": {
                "solid": "#6F88AA",
                "active": "#5D7697",
                "hover": "#6881A3",
                "soft_bg": "#F2F8FF",
                "soft_hover": "#E8F1FF",
                "text": "#3B618A",
                "soft_border": "#C9DCF3",
                "border": "#AFC7E4",
                "glow": "#D5E6FA",
                "ghost_hover": "#F7FBFF",
            },
        }
        return palette.get(kind, palette["primary"])

    def _strip_hover(self, style: dict[str, str]) -> dict[str, str]:
        return {key: value for key, value in style.items() if not key.startswith("hover")}

    def _bind_button_hover(self, button: tk.Button) -> None:
        if getattr(button, "_ui_button_hover_bound", False):
            return

        def enter(_event=None):
            style = getattr(button, "_ui_button_style", None)
            if not style:
                return
            self._safe_config(
                button,
                bg=style["hoverbackground"],
                fg=style["hoverforeground"],
                highlightbackground=style["hoverhighlight"],
            )

        def leave(_event=None):
            style = getattr(button, "_ui_button_style", None)
            if not style:
                return
            self._safe_config(
                button,
                bg=style["bg"],
                fg=style["fg"],
                highlightbackground=style["highlightbackground"],
            )

        button.bind("<Enter>", enter, add="+")
        button.bind("<Leave>", leave, add="+")
        setattr(button, "_ui_button_hover_bound", True)

    def _enable_tree_hover(self, tree: ttk.Treeview) -> None:
        if getattr(tree, "_ui_hover_enabled", False):
            return

        def clear_hover():
            previous = getattr(tree, "_ui_hover_row", "")
            previous_tags = getattr(tree, "_ui_hover_prev_tags", ())
            if previous:
                try:
                    tree.item(previous, tags=previous_tags)
                except tk.TclError:
                    pass
            setattr(tree, "_ui_hover_row", "")
            setattr(tree, "_ui_hover_prev_tags", ())

        def on_motion(event):
            row = tree.identify_row(event.y)
            previous = getattr(tree, "_ui_hover_row", "")
            if row == previous:
                return
            clear_hover()
            if row:
                tags = tree.item(row, "tags")
                setattr(tree, "_ui_hover_row", row)
                setattr(tree, "_ui_hover_prev_tags", tags)
                if "__ui_hover__" not in tags:
                    tree.item(row, tags=tuple(tags) + ("__ui_hover__",))

        tree.bind("<Motion>", on_motion, add="+")
        tree.bind("<Leave>", lambda _event: clear_hover(), add="+")
        setattr(tree, "_ui_hover_enabled", True)

    @staticmethod
    def _safe_cget(widget: tk.Misc, option: str):
        try:
            return widget.cget(option)
        except tk.TclError:
            return None

    @staticmethod
    def _safe_config(widget: tk.Misc, **kwargs):
        valid = {}
        for key, value in kwargs.items():
            try:
                widget.config(**{key: value})
                valid[key] = value
            except tk.TclError:
                continue
        if valid:
            widget.configure(**valid)
