import os
import tkinter as tk
from tkinter import ttk
from dataclasses import dataclass
from functools import lru_cache
from tkinter import filedialog, messagebox

import cv2
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from PIL import Image, ImageDraw, ImageFont
from scipy.fft import fft
from scipy.signal import find_peaks, savgol_filter

from modules.ui_async import run_async_task, set_button_busy
from ui.ui_kit import UiManager
from ui.window_navigation import close_window_and_focus_parent

plt.rcParams["font.sans-serif"] = ["SimHei", "Microsoft YaHei", "Microsoft YaHei UI", "Noto Sans CJK SC", "Noto Sans CJK JP", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

POINT_SELECT_WINDOW = "Cable Force Point Selection"
TRACK_WINDOW = "Cable Force Tracking"
WINDOW_FONT_CANDIDATES = ("msyh.ttc", "msyhbd.ttc", "simhei.ttf")


@dataclass(slots=True)
class TrackingResult:
    status: str
    points: np.ndarray | None = None
    sample_rate: float | None = None
    message: str = ""


try:
    from PyEMD import EMD

    HAS_EMD = True
except ImportError:
    HAS_EMD = False
    print("警告：未找到分解分析依赖库，系统将切换至多尺度滤波模式展示。")


class CableForceAnalyzer:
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

    @classmethod
    def track_points(cls, video_path, block_size, video_fps=None, sample_rate=None, progress_callback=None):
        cv2.destroyAllWindows()
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            raise RuntimeError("无法打开视频文件。")

        try:
            frame_step, effective_sample_rate = cls._resolve_tracking_sampling(video_fps, sample_rate)
            frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            last_progress = -1
            ret, first_frame = cap.read()
            if not ret:
                raise RuntimeError("无法读取视频首帧。")

            old_gray = cv2.cvtColor(first_frame, cv2.COLOR_BGR2GRAY)
            p0 = cls._select_initial_point(first_frame)
            if p0 is None:
                return TrackingResult(status="cancelled", message="已取消索力点选取。")

            cls._destroy_opencv_windows(POINT_SELECT_WINDOW)

            lk_params = dict(
                winSize=(block_size, block_size),
                maxLevel=3,
                criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.03),
            )

            data_points = []
            cv2.namedWindow(TRACK_WINDOW, cv2.WINDOW_NORMAL)
            cv2.resizeWindow(TRACK_WINDOW, 960, 540)

            while True:
                current_frame = int(cap.get(cv2.CAP_PROP_POS_FRAMES) or 0)
                frame = None
                ret = False
                for _ in range(frame_step):
                    ret, frame = cap.read()
                    if not ret:
                        break
                if not ret:
                    break

                if progress_callback is not None and frame_count > 1:
                    progress = 5 + int(min(80, (current_frame / frame_count) * 80))
                    if progress != last_progress:
                        progress_callback(progress, f"进度：正在跟踪视频 {progress}%")
                        last_progress = progress

                frame_gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                p1, st, _err = cv2.calcOpticalFlowPyrLK(old_gray, frame_gray, p0, None, **lk_params)

                if p1 is not None and st is not None and st[0][0] == 1:
                    p0 = p1
                    x, y = p1[0].ravel()
                    data_points.append([x, y])
                    cv2.circle(frame, (int(x), int(y)), 10, (0, 0, 255), -1)
                    cv2.circle(frame, (int(x), int(y)), 12, (255, 255, 255), 2)

                frame = cls._draw_fast_overlay_text(
                    frame,
                    "Press ESC or close the window to cancel",
                )
                cv2.imshow(TRACK_WINDOW, frame)

                key = cv2.waitKey(1) & 0xFF
                if key == 27:
                    return TrackingResult(status="cancelled", message="已取消索力跟踪。")
                if cls._window_closed(TRACK_WINDOW):
                    return TrackingResult(status="cancelled", message="已关闭索力跟踪窗口。")

                old_gray = frame_gray.copy()

            return TrackingResult(status="ok", points=np.array(data_points, dtype=np.float32), sample_rate=effective_sample_rate)
        finally:
            cap.release()
            cls._destroy_opencv_windows(POINT_SELECT_WINDOW, TRACK_WINDOW)

    @staticmethod
    def _resolve_tracking_sampling(video_fps, sample_rate):
        if video_fps is None or video_fps <= 0:
            return 1, sample_rate
        if sample_rate is None or sample_rate <= 0 or sample_rate >= video_fps:
            return 1, video_fps

        frame_step = max(1, int(round(video_fps / sample_rate)))
        return frame_step, video_fps / frame_step

    @classmethod
    def _select_initial_point(cls, first_frame):
        selected_point = None

        def on_mouse(event, x, y, flags, param):
            nonlocal selected_point
            if event == cv2.EVENT_LBUTTONDOWN:
                selected_point = np.array([[[x, y]]], dtype=np.float32)

        cv2.namedWindow(POINT_SELECT_WINDOW, cv2.WINDOW_NORMAL)
        cv2.resizeWindow(POINT_SELECT_WINDOW, 1080, 600)
        cv2.setMouseCallback(POINT_SELECT_WINDOW, on_mouse)

        while True:
            temp_img = first_frame.copy()
            temp_img = cls._draw_overlay_text(
                temp_img,
                "请点击索力点开始",
                "Click the cable point to start",
            )
            if selected_point is not None:
                x, y = selected_point[0][0]
                cv2.circle(temp_img, (int(x), int(y)), 10, (0, 0, 255), -1)
                cv2.circle(temp_img, (int(x), int(y)), 12, (255, 255, 255), 2)

            cv2.imshow(POINT_SELECT_WINDOW, temp_img)

            key = cv2.waitKey(20) & 0xFF
            if selected_point is not None:
                return selected_point
            if key == 27 or cls._window_closed(POINT_SELECT_WINDOW):
                return None

    @staticmethod
    def _destroy_opencv_windows(*window_names):
        if not window_names:
            cv2.destroyAllWindows()
            return
        for window_name in window_names:
            if not window_name:
                continue
            try:
                cv2.destroyWindow(window_name)
            except cv2.error:
                continue

    @staticmethod
    def _window_closed(window_name):
        try:
            return cv2.getWindowProperty(window_name, cv2.WND_PROP_VISIBLE) < 1
        except cv2.error:
            return True

    @staticmethod
    @lru_cache(maxsize=8)
    def _load_overlay_font(size):
        fonts_dir = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        for font_name in WINDOW_FONT_CANDIDATES:
            font_path = os.path.join(fonts_dir, font_name)
            if os.path.exists(font_path):
                try:
                    return ImageFont.truetype(font_path, size=size)
                except OSError:
                    continue

        for font_name in ("Microsoft YaHei UI", "Microsoft YaHei", "SimHei"):
            try:
                return ImageFont.truetype(font_name, size=size)
            except OSError:
                continue
        return None

    @classmethod
    def _draw_overlay_text(cls, frame, cn_text, fallback_text, origin=(26, 24), color=(72, 255, 96)):
        font = cls._load_overlay_font(30)
        if font is None:
            x, y = origin
            baseline_y = y + 28
            cv2.putText(frame, fallback_text, (x, baseline_y), cv2.FONT_HERSHEY_SIMPLEX, 0.9, color, 2, cv2.LINE_AA)
            return frame

        rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        image = Image.fromarray(rgb_frame)
        draw = ImageDraw.Draw(image)
        text_box = draw.textbbox((0, 0), cn_text, font=font)
        box_width = text_box[2] - text_box[0]
        box_height = text_box[3] - text_box[1]
        left, top = origin
        padding_x = 14
        padding_y = 10
        draw.rounded_rectangle(
            (
                left - padding_x,
                top - padding_y,
                left + box_width + padding_x,
                top + box_height + padding_y,
            ),
            radius=10,
            fill=(16, 32, 51),
        )
        draw.text((left, top), cn_text, font=font, fill=color)
        return cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)

    @staticmethod
    def _draw_fast_overlay_text(frame, text, origin=(26, 24), color=(72, 255, 96)):
        x, y = origin
        cv2.rectangle(frame, (x - 12, y - 12), (x + 500, y + 36), (16, 32, 51), -1)
        cv2.putText(frame, text, (x, y + 20), cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2, cv2.LINE_AA)
        return frame

    @staticmethod
    def analyze_signal(data, fs):
        y = data[:, 1]
        y = y - np.mean(y)
        imfs = np.zeros((4, len(y)))
        dom_freqs = [0] * 4

        if HAS_EMD:
            try:
                emd = EMD()
                calculated_imfs = emd.emd(y)
                if calculated_imfs is not None and calculated_imfs.shape[0] > 0:
                    count = min(4, calculated_imfs.shape[0])
                    imfs[:count, :] = calculated_imfs[:count, :]
                else:
                    imfs[0, :] = y
            except Exception:
                imfs[0, :] = y
        else:
            imfs[0, :] = y
            if len(y) > 31:
                imfs[1, :] = savgol_filter(y, 31, 3)
                imfs[2, :] = y - imfs[1, :]

        for i in range(4):
            sig = imfs[i, :]
            if np.all(sig == 0):
                continue
            length = len(sig)
            if length == 0:
                continue
            yf = fft(sig)
            xf = np.linspace(0.0, fs / 2.0, length // 2)
            psd = 2.0 / length * np.abs(yf[0:length // 2])
            peaks, _ = find_peaks(psd, height=np.max(psd) * 0.1 if np.max(psd) > 0 else 0)
            if len(peaks) > 0:
                best_peak = peaks[np.argmax(psd[peaks])]
                dom_freqs[i] = xf[best_peak]

        return imfs, dom_freqs

    def plot_results(self, imfs, fs):
        for i, ax in enumerate(self.axes):
            ax.clear()
            sig = imfs[i, :]
            title = f"分量 {i + 1}" if HAS_EMD else ("原始信号" if i == 0 else "无数据")
            ax.set_title(title, pad=16)
            ax.set_xlabel("频率", labelpad=6)
            ax.set_ylabel("幅值", labelpad=6)

            if np.all(sig == 0) or len(sig) == 0:
                continue

            length = len(sig)
            yf = fft(sig)
            xf = np.linspace(0.0, fs / 2.0, length // 2)
            psd = 2.0 / length * np.abs(yf[0:length // 2])
            ax.plot(xf, psd, "b-")

            peaks, _ = find_peaks(psd, height=np.max(psd) * 0.1 if np.max(psd) > 0 else 0)
            if len(peaks) > 0:
                best_peak = peaks[np.argmax(psd[peaks])]
                ax.plot(xf[best_peak], psd[best_peak], "ro")
                ax.text(xf[best_peak], psd[best_peak], f" {xf[best_peak]:.3f}次/秒", va="bottom")

        self._apply_chart_layout()
        self.fig_canvas.draw()
