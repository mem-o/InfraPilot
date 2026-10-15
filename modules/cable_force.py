import os
import tkinter as tk
from tkinter import ttk
from tkinter import filedialog, messagebox

import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

from modules.ui_async import run_async_task, set_button_busy
from ui.ui_kit import UiManager
from ui.window_navigation import close_window_and_focus_parent

plt.rcParams["font.sans-serif"] = ["SimHei", "Microsoft YaHei", "Microsoft YaHei UI", "Noto Sans CJK SC", "Noto Sans CJK JP", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

# Compatibility names remain available to the legacy Tk adapter.
from services.cable_analysis import (
    CableAnalysisCore, HAS_EMD, POINT_SELECT_WINDOW, TRACK_WINDOW,
    TrackingResult, WINDOW_FONT_CANDIDATES,
)


class CableForceAnalyzer(CableAnalysisCore):
    """
    索力识别分析器
    - 保留现有分析流程与 OpenCV 交互
    - UI 改为响应式布局，支持窗口拉伸与统一缩放
    """

    def __init__(self):
        self.video_path = ""
        self.root = None
        self.parent_window = None
        self.ui_manager = None
        self.fig_canvas = None
        self.axes = []
        self.result_text = None
        self.framerate_entry = None
        self.samplerate_entry = None
        self.max_err_entry = None
        self.block_size_entry = None
        self.select_btn = None
        self.analyze_btn = None
        self.status_var = None
        self.progress_var = None
        self.progress_text_var = None
        self.toolbar_buttons = []
        self._badges = []

    @staticmethod
    def _resolve_ui_manager(parent_window, ui_manager):
        if ui_manager is not None:
            return ui_manager
        owner = parent_window if parent_window is not None else (tk._default_root if tk._default_root is not None else tk.Tk())
        return UiManager(owner)

    @staticmethod
    def openAnalyzer(parent_window=None, ui_manager=None):
        app = CableForceAnalyzer()
        app.parent_window = parent_window
        app.ui_manager = CableForceAnalyzer._resolve_ui_manager(parent_window, ui_manager)
        app.create_cable_force_app("工程师", "索力识别")

    def create_cable_force_app(self, role_name, function_name):
        owner = self.parent_window if self.parent_window is not None else tk._default_root
        self.root = self.ui_manager.create_window(
            owner,
            f"{role_name} - {function_name}",
            base_size=(1380, 920),
            min_size=(1140, 800),
            resizable=True,
        )
        self.root.lift()
        self.root.focus_force()
        self.root.protocol("WM_DELETE_WINDOW", lambda: close_window_and_focus_parent(self.root, self.parent_window))

        colors = self.ui_manager.colors
        fonts = self.ui_manager.fonts_for(self.root)

        self.root.grid_rowconfigure(1, weight=1)
        self.root.grid_columnconfigure(0, weight=1)

        header = tk.Frame(self.root, bg=colors["bg"])
        header.grid(row=0, column=0, sticky="ew", padx=24, pady=(24, 14))
        header.grid_columnconfigure(0, weight=1)

        title_group = tk.Frame(header, bg=colors["bg"])
        title_group.grid(row=0, column=0, sticky="w")
        tk.Label(
            title_group,
            text=f"{role_name} - {function_name}",
            bg=colors["bg"],
            fg=colors["ink"],
            font=fonts["hero"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w")
        tk.Label(
            title_group,
            text="视频点选、轨迹跟踪、分解与频谱分析统一展示。",
            bg=colors["bg"],
            fg=colors["muted"],
            font=fonts["body"],
            anchor="w",
        ).grid(row=1, column=0, sticky="w", pady=(6, 0))

        close_btn = tk.Button(
            header,
            text="返回上一页",
            command=lambda: close_window_and_focus_parent(self.root, self.parent_window),
            font=fonts["button"],
        )
        self.ui_manager.style_button(close_btn, "neutral", "ghost")
        close_btn.grid(row=0, column=2, sticky="e")
        self.toolbar_buttons = [close_btn]

        workspace = tk.Frame(self.root, bg=colors["bg"])
        workspace.grid(row=1, column=0, sticky="nsew", padx=24, pady=(0, 24))
        workspace.grid_rowconfigure(0, weight=4)
        workspace.grid_rowconfigure(1, weight=2)
        workspace.grid_columnconfigure(0, weight=1)

        chart_card = self._build_card(workspace, "分解频谱分析图", fonts, colors, self.ui_manager, "primary", [("频谱视图", "primary")])
        chart_card.grid(row=0, column=0, sticky="nsew", pady=(0, 14))
        chart_card.grid_rowconfigure(1, weight=1)
        chart_card.grid_columnconfigure(0, weight=1)

        chart_host = tk.Frame(chart_card, bg=colors["surface"])
        chart_host.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 10))
        chart_host.grid_rowconfigure(0, weight=1)
        chart_host.grid_columnconfigure(0, weight=1)

        self.figure = plt.Figure(figsize=(11.4, 6.5), dpi=100)
        self.fig_canvas = FigureCanvasTkAgg(self.figure, chart_host)
        canvas_widget = self.fig_canvas.get_tk_widget()
        canvas_widget.grid(row=0, column=0, sticky="nsew", padx=4, pady=(4, 4))
        canvas_widget.configure(bg=colors["surface"], highlightthickness=0, bd=0)

        self.axes = []
        for idx in range(4):
            ax = self.figure.add_subplot(2, 2, idx + 1)
            ax.set_title(f"分量 {idx + 1}", pad=16)
            ax.set_xlabel("频率", labelpad=6)
            ax.set_ylabel("幅值", labelpad=6)
            self.axes.append(ax)
        self._apply_chart_layout()

        bottom_split = tk.Frame(workspace, bg=colors["bg"])
        bottom_split.grid(row=1, column=0, sticky="nsew")
        bottom_split.grid_rowconfigure(0, weight=1)
        bottom_split.grid_columnconfigure(0, weight=1)
        bottom_split.grid_columnconfigure(1, weight=2)

        params_card = self._build_card(bottom_split, "参数设置", fonts, colors, self.ui_manager, "warning", [("参数面板", "warning")])
        params_card.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        params_card.grid_rowconfigure(1, weight=1)
        params_card.grid_columnconfigure(0, weight=1)

        params_body = tk.Frame(params_card, bg=colors["surface"])
        params_body.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 16))
        params_body.grid_columnconfigure(1, weight=1)
        params_body.grid_rowconfigure(5, weight=1)

        self.status_var = tk.StringVar(value="状态：就绪")
        status_badge = self.ui_manager.create_badge(
            params_body,
            textvariable=self.status_var,
            kind="primary",
            variant="soft",
            font=fonts["small_bold"],
            padx=12,
            pady=5,
            anchor="w",
        )
        status_badge.grid(row=0, column=0, columnspan=2, sticky="w", pady=(4, 16))
        self._badges.append(status_badge)

        form_fields = [
            ("块大小", "block_size_entry", "91"),
            ("最大双向误差", "max_err_entry", "3"),
            ("采样频率（次/秒）", "samplerate_entry", "30"),
            ("视频帧率（帧/秒）", "framerate_entry", "30"),
        ]
        for idx, (label_text, attr_name, default_value) in enumerate(form_fields, start=1):
            tk.Label(
                params_body,
                text=label_text,
                bg=colors["surface"],
                fg=colors["ink"],
                font=fonts["body_bold"],
                anchor="w",
            ).grid(row=idx, column=0, sticky="w", pady=8)
            entry = tk.Entry(params_body, font=fonts["body"])
            self.ui_manager.style_entry(entry)
            entry.insert(0, default_value)
            entry.grid(row=idx, column=1, sticky="ew", pady=8)
            setattr(self, attr_name, entry)

        button_row = tk.Frame(params_body, bg=colors["surface"])
        button_row.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(18, 8))
        button_row.grid_columnconfigure(0, weight=1)
        button_row.grid_columnconfigure(1, weight=1)

        self.select_btn = tk.Button(
            button_row,
            text="选择视频",
            font=fonts["button"],
            command=self.select_video,
        )
        self.ui_manager.style_button(self.select_btn, "primary", "solid")
        self.select_btn.grid(row=0, column=0, sticky="ew", padx=(0, 8))

        self.analyze_btn = tk.Button(
            button_row,
            text="开始分析",
            font=fonts["button"],
            command=self.start_full_analysis,
        )
        self.ui_manager.style_button(self.analyze_btn, "success", "soft")
        self.analyze_btn.grid(row=0, column=1, sticky="ew", padx=(8, 0))
        self.toolbar_buttons.extend([self.select_btn, self.analyze_btn])

        self.progress_var = tk.DoubleVar(value=0)
        self.progress_text_var = tk.StringVar(value="进度：等待分析")

        progress_row = tk.Frame(params_body, bg=colors["surface"])
        progress_row.grid(row=6, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        progress_row.grid_columnconfigure(0, weight=1)

        tk.Label(
            progress_row,
            textvariable=self.progress_text_var,
            bg=colors["surface"],
            fg=colors["muted"],
            font=fonts["small_bold"],
            anchor="w",
        ).grid(row=0, column=0, sticky="ew", pady=(0, 6))

        self.progress_bar = ttk.Progressbar(
            progress_row,
            orient="horizontal",
            mode="determinate",
            maximum=100,
            variable=self.progress_var,
        )
        self.progress_bar.grid(row=1, column=0, sticky="ew")

        result_card = self._build_card(bottom_split, "结果分析", fonts, colors, self.ui_manager, "success", [("结果输出", "success")])
        result_card.grid(row=0, column=1, sticky="nsew", padx=(10, 0))
        result_card.grid_rowconfigure(1, weight=1)
        result_card.grid_columnconfigure(0, weight=1)

        self.result_text = tk.Text(
            result_card,
            font=fonts["mono"],
            bg=colors["surface_alt"],
            fg=colors["ink"],
            relief=tk.FLAT,
            bd=0,
            highlightbackground=colors["border"],
            highlightthickness=1,
            insertbackground=colors["ink"],
        )
        self.result_text.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 16))
        self.result_text.insert(tk.END, "等待分析...\n")

        def refresh_chart(zoom):
            self.ui_manager.apply_chart_style(self.figure, zoom)
            self._apply_chart_layout()
            self.fig_canvas.draw_idle()

        def apply_scale(zoom):
            pad_x = self.ui_manager.space(zoom, 16, 10)
            pad_y = self.ui_manager.space(zoom, 12, 8)
            for button in self.toolbar_buttons:
                button.config(padx=pad_x, pady=pad_y)

        self.ui_manager.register_scalable(self.root, figure_callbacks=[refresh_chart], apply_callback=apply_scale)

    def _apply_chart_layout(self):
        for ax in self.axes:
            ax.title.set_y(1.05)
            ax.xaxis.labelpad = 6
            ax.yaxis.labelpad = 6
        self.figure.subplots_adjust(left=0.065, right=0.987, top=0.90, bottom=0.11, wspace=0.16, hspace=1.20)

    def _build_card(self, parent, title, fonts, colors, ui_manager, tone="primary", chips=None):
        card = tk.Frame(parent, **ui_manager.card_style("default", tone))
        card.grid_columnconfigure(0, weight=1)
        tk.Frame(card, bg=ui_manager._tone(tone)["border"], height=4).grid(row=0, column=0, sticky="ew")
        header_row = tk.Frame(card, bg=colors["surface"])
        header_row.grid(row=1, column=0, sticky="ew", padx=16, pady=(14, 12))
        header_row.grid_columnconfigure(0, weight=1)
        title_label = tk.Label(
            header_row,
            text=title,
            bg=colors["surface"],
            fg=colors["ink"],
            font=fonts["subtitle"],
            anchor="w",
        )
        title_label.grid(row=0, column=0, sticky="w")
        ui_manager.bind_hover(card, tone, related_widgets=[header_row, title_label])
        return card

    def select_video(self):
        filename = filedialog.askopenfilename(
            parent=self.root,
            filetypes=[("视频文件", "*.mp4 *.avi *.mov *.mkv"), ("所有文件", "*.*")],
        )

        self.root.lift()
        self.root.focus_force()

        if filename:
            self.video_path = filename
            self.log_result(f"已选择: {os.path.basename(filename)}", clear=True)

    def start_full_analysis(self):
        if not self.video_path:
            messagebox.showinfo("提示", "请先选择视频文件！", parent=self.root)
            return

        try:
            sample_rate = float(self.samplerate_entry.get())
            video_fps = float(self.framerate_entry.get())
            block_size = int(self.block_size_entry.get())
            if sample_rate <= 0:
                raise ValueError("采样频率必须大于 0")
            if video_fps <= 0:
                raise ValueError("视频帧率必须大于 0")
            if block_size <= 0:
                raise ValueError("块大小必须大于 0")
        except ValueError as exc:
            messagebox.showerror("参数错误", f"参数无效: {exc}", parent=self.root)
            return

        self.log_result(">>> 请在弹出的窗口中直接点击索力点...")
        self.status_var.set("状态：等待索力点选取")
        self._set_progress(0, "进度：等待点选索力点")
        self._set_analysis_busy(True, analyze_text="点选中...", select_text="处理中...")
        self._run_tracking_async(self.video_path, block_size, video_fps, sample_rate)

    def _run_tracking_async(self, video_path, block_size, video_fps, sample_rate):
        def tracking_task():
            return self.track_points(
                video_path,
                block_size,
                video_fps,
                sample_rate,
                progress_callback=lambda percent, text: self._queue_progress(percent, text),
            )

        def on_success(tracking_result):
            self._handle_tracking_result(tracking_result, sample_rate)

        def on_error(exc, _tb):
            self._set_analysis_busy(False)
            self.log_result(f"发生错误: {exc}")
            self.status_var.set("状态：分析失败")
            messagebox.showerror("分析失败", str(exc), parent=self.root)

        run_async_task(self.root, tracking_task, on_success=on_success, on_error=on_error)

    def _handle_tracking_result(self, tracking_result, sample_rate):
        if tracking_result.status == "cancelled":
            self._set_analysis_busy(False)
            self.log_result(tracking_result.message or "已取消索力点选取。")
            self.status_var.set("状态：已取消")
            return

        data = tracking_result.points
        if data is None or len(data) < 10:
            self._set_analysis_busy(False)
            self.log_result("发生错误: 追踪样本点不足，无法完成频谱分析。")
            self.status_var.set("状态：分析失败")
            messagebox.showerror("分析失败", "追踪样本点不足，无法完成频谱分析。", parent=self.root)
            return

        self.log_result(f"追踪完成，共获取 {len(data)} 个样本点。")
        self.status_var.set("状态：正在进行频谱分析...")
        self._set_progress(90, "进度：正在进行频谱分析")
        self._run_signal_analysis_async(data, tracking_result.sample_rate or sample_rate)

    def _run_signal_analysis_async(self, data, sample_rate):
        def analysis_task():
            imfs, freqs = self.analyze_signal(data, sample_rate)
            return {
                "sample_count": len(data),
                "imfs": imfs,
                "freqs": freqs,
                "sample_rate": sample_rate,
            }

        def on_success(payload):
            self.log_result("正在进行分解和频谱分析...")
            self.log_result("-" * 30)
            self.log_result("分析结果（主要频率）:")
            for i, freq in enumerate(payload["freqs"]):
                if freq > 0:
                    label = f"分量 {i + 1}" if HAS_EMD else ("原始信号" if i == 0 else "空")
                    self.log_result(f"{label}: {freq:.3f} 次/秒")
            self.plot_results(payload["imfs"], payload["sample_rate"])
            self.status_var.set("状态：分析完成")
            self._set_progress(100, "进度：分析完成")

        def on_error(exc, _tb):
            self.log_result(f"发生错误: {exc}")
            self.status_var.set("状态：分析失败")
            self._set_progress(0, "进度：分析失败")
            messagebox.showerror("分析失败", str(exc), parent=self.root)

        def on_finally():
            self._set_analysis_busy(False)

        run_async_task(self.root, analysis_task, on_success=on_success, on_error=on_error, on_finally=on_finally)

    def _set_analysis_busy(self, is_busy, analyze_text=None, select_text=None):
        set_button_busy(self.analyze_btn, is_busy, busy_text=analyze_text)
        set_button_busy(self.select_btn, is_busy, busy_text=select_text)

    def _set_progress(self, percent, text):
        clamped = max(0, min(100, float(percent)))
        if self.progress_var is not None:
            self.progress_var.set(clamped)
        if self.progress_text_var is not None:
            self.progress_text_var.set(text)

    def _queue_progress(self, percent, text):
        try:
            self.root.after(0, lambda percent=percent, text=text: self._set_progress(percent, text))
        except tk.TclError:
            return

    def log_result(self, text, clear=False):
        if clear:
            self.result_text.delete(1.0, tk.END)
        self.result_text.insert(tk.END, text + "\n")
        self.result_text.see(tk.END)

    def plot_results(self, imfs, fs):
        self.plot_spectra(self.axes, imfs, fs)
        self._apply_chart_layout()
        self.fig_canvas.draw()
