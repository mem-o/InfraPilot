import os
import tkinter as tk
from tkinter import filedialog, messagebox

import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from PIL import Image

from app_config import ROAD_DISPLAY_CONF, get_road_model_path
from modules.dnd_utils import bind_file_drop, HAS_FILE_DND
from modules.ui_async import run_async_task, set_button_busy
from services.detection_service import DetectionService
from ui.ui_kit import UiManager
from ui.window_navigation import close_window_and_focus_parent


plt.rcParams["font.sans-serif"] = ["SimHei", "Microsoft YaHei", "Noto Sans CJK SC", "Noto Sans CJK JP", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".bmp")
IMAGE_FILE_TYPES = [("图像文件", "*.jpg *.png *.jpeg *.bmp")]


class RoadDiseaseDetector:
    @staticmethod
    def _resolve_ui_manager(parent_window, ui_manager):
        if ui_manager is not None:
            return ui_manager
        owner = parent_window if parent_window is not None else (tk._default_root if tk._default_root is not None else tk.Tk())
        return UiManager(owner)

    @staticmethod
    def openDetector(parent_window, ui_manager=None, detection_service=None):
        ui_manager = RoadDiseaseDetector._resolve_ui_manager(parent_window, ui_manager)
        detection_service = detection_service or DetectionService()
        owner = parent_window if parent_window is not None else tk._default_root
        window = ui_manager.create_window(
            owner,
            "智慧工程 - 道路病害识别系统",
            base_size=(1100, 760),
            min_size=(900, 680),
            resizable=True,
        )
        window.lift()
        window.focus_force()
        window.protocol("WM_DELETE_WINDOW", lambda: close_window_and_focus_parent(window, parent_window))

        colors = ui_manager.colors
        fonts = ui_manager.fonts_for(window)
        model_candidate = "已配置" if get_road_model_path() else "未配置"

        window.grid_rowconfigure(0, weight=1)
        window.grid_columnconfigure(0, weight=4, uniform="road-layout")
        window.grid_columnconfigure(1, weight=5, uniform="road-layout")

        control_panel = tk.Frame(window, bg=colors["surface"], highlightbackground=colors["border"], highlightthickness=1, bd=0)
        control_panel.grid(row=0, column=0, sticky="nsew", padx=(24, 12), pady=24)
        control_panel.grid_columnconfigure(0, weight=1)
        control_panel.grid_rowconfigure(6, weight=1)

        view_panel = tk.Frame(window, bg=colors["surface"], highlightbackground=colors["border"], highlightthickness=1, bd=0)
        view_panel.grid(row=0, column=1, sticky="nsew", padx=(12, 24), pady=24)
        view_panel.grid_rowconfigure(2, weight=1)
        view_panel.grid_columnconfigure(0, weight=1)

        tk.Frame(control_panel, bg=ui_manager._tone("success")["border"], height=4).grid(row=0, column=0, sticky="ew")

        head_row = tk.Frame(control_panel, bg=colors["surface"])
        head_row.grid(row=1, column=0, sticky="ew", padx=20, pady=(18, 10))
        tk.Label(
            head_row,
            text="道路病害识别",
            bg=colors["surface"],
            fg=colors["ink"],
            font=fonts["hero"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w")
        info_label = tk.Label(
            control_panel,
            text="导入道路巡检图像后，执行裂缝、坑槽、破损与修补痕迹识别。",
            bg=colors["surface"],
            fg=colors["muted"],
            font=fonts["body"],
            anchor="w",
            justify="left",
        )
        info_label.grid(row=2, column=0, sticky="ew", padx=20)

        state = {"img_path": None}
        status_var = tk.StringVar(value="状态：就绪")

        def load_image(path):
            if path:
                state["img_path"] = path
                try:
                    img = Image.open(path)
                    ax.clear()
                    ax.imshow(img)
                    ax.axis("off")
                    canvas.draw()
                    status_var.set("状态：图像已载入")
                except (OSError, ValueError) as exc:
                    messagebox.showerror("错误", f"无法读取道路图片: {exc}", parent=window)
                    status_var.set("状态：图像读取失败")

            window.lift()
            window.focus_force()

        def import_img():
            selected_path = filedialog.askopenfilename(
                parent=window,
                title="选择道路检测照片",
                filetypes=IMAGE_FILE_TYPES,
            )
            load_image(str(selected_path) if selected_path else "")

        def run_detect():
            if not state["img_path"]:
                messagebox.showwarning("提示", "请先导入待检测道路图像", parent=window)
                return

            status_var.set("状态：正在识别，请稍候...")
            set_button_busy(detect_btn, True, busy_text="识别中...")

            def detect_task():
                return detection_service.run_detection("road", state["img_path"])

            def on_success(payload):
                ax.clear()
                ax.imshow(payload["annotated_image"])
                ax.axis("off")
                canvas.draw()

                status_var.set("状态：检测完成，结果已生成")
                messagebox.showinfo(
                    "检测结果",
                    (
                        f"道路病害分析完成！\n"
                        f"共发现 {payload['defect_count']} 处疑似道路病害。\n"
                        f"主导病害：{payload['dominant_label']} | 风险等级：{payload['severity_level']}"
                    ),
                    parent=window,
                )

            def on_error(exc, _tb):
                status_var.set("状态：检测失败")
                messagebox.showerror("推理失败", f"道路病害识别出错: {exc}", parent=window)

            def on_finally():
                set_button_busy(detect_btn, False)

            run_async_task(window, detect_task, on_success=on_success, on_error=on_error, on_finally=on_finally)

        import_btn = tk.Button(
            control_panel,
            text="导入道路图像",
            font=fonts["button"],
            command=import_img,
        )
        ui_manager.style_button(import_btn, "primary", "solid")
        import_btn.grid(row=3, column=0, sticky="ew", padx=20, pady=(20, 12))

        detect_btn = tk.Button(
            control_panel,
            text="开始道路识别",
            font=fonts["button"],
            command=run_detect,
        )
        ui_manager.style_button(detect_btn, "success", "soft")
        detect_btn.grid(row=4, column=0, sticky="ew", padx=20)

        status_label = ui_manager.create_badge(
            control_panel,
            textvariable=status_var,
            kind="primary",
            variant="soft",
            font=fonts["small_bold"],
            padx=12,
            pady=5,
            anchor="w",
        )
        status_label.grid(row=5, column=0, sticky="w", padx=20, pady=(14, 12))

        params_card = tk.Frame(control_panel, **ui_manager.card_style("info", "primary"))
        params_card.grid(row=6, column=0, sticky="nsew", padx=20, pady=(8, 14))
        params_card.grid_columnconfigure(0, weight=1)
        params_label = tk.Label(
            params_card,
            text=(
                "[系统参数]\n"
                f"本地模型:\n{model_candidate}\n"
                f"检测置信度: {ROAD_DISPLAY_CONF:.2f}\n\n"
                "适用范围:\n"
                "路面裂缝、坑槽、破损、修补痕迹。"
            ),
            bg=colors["surface_alt"],
            fg=colors["muted"],
            font=fonts["body"],
            anchor="nw",
            justify="left",
        )
        params_label.grid(row=0, column=0, sticky="nsew", padx=16, pady=16)

        close_btn = tk.Button(
            control_panel,
            text="返回上一页",
            command=lambda: close_window_and_focus_parent(window, parent_window),
            font=fonts["button"],
        )
        ui_manager.style_button(close_btn, "neutral", "ghost")
        close_btn.grid(row=7, column=0, sticky="ew", padx=20, pady=(0, 20))

        tk.Frame(view_panel, bg=colors["glow"], height=4).grid(row=0, column=0, sticky="ew")
        view_head = tk.Frame(view_panel, bg=colors["surface"])
        view_head.grid(row=1, column=0, sticky="ew", padx=18, pady=(16, 10))
        view_head.grid_columnconfigure(0, weight=1)
        tk.Label(
            view_head,
            text="道路病害分析视窗",
            bg=colors["surface"],
            fg=colors["ink"],
            font=fonts["subtitle"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w")
        fig = plt.Figure(figsize=(7.4, 5.8), dpi=100)
        ax = fig.add_subplot(111)
        ax.axis("off")
        ax.text(0.5, 0.5, "请拖拽道路图像到此处\n或点击左侧按钮导入", ha="center", va="center")

        canvas_host = tk.Frame(view_panel, bg=colors["surface"])
        canvas_host.grid(row=2, column=0, sticky="nsew", padx=14, pady=(0, 14))
        canvas_host.grid_rowconfigure(0, weight=1)
        canvas_host.grid_columnconfigure(0, weight=1)

        canvas = FigureCanvasTkAgg(fig, canvas_host)
        canvas_widget = canvas.get_tk_widget()
        canvas_widget.grid(row=0, column=0, sticky="nsew")

        def set_drop_highlight(active):
            highlight = colors["primary"] if active else colors["border"]
            panel_bg = colors["bg_alt"] if active else colors["surface"]
            view_panel.configure(highlightbackground=highlight)
            canvas_host.configure(bg=panel_bg)

        def on_invalid_drop():
            messagebox.showwarning("提示", "请拖入图片文件。", parent=window)

        bind_file_drop(
            window,
            [canvas_host, canvas_widget],
            IMAGE_SUFFIXES,
            load_image,
            on_invalid=on_invalid_drop,
            on_enter=lambda: set_drop_highlight(True),
            on_leave=lambda: set_drop_highlight(False),
        )

        action_buttons = [import_btn, detect_btn, close_btn]

        def refresh_chart(zoom):
            ui_manager.apply_chart_style(fig, zoom)
            canvas.draw_idle()

        def apply_scale(zoom):
            info_label.config(wraplength=max(240, int(window.winfo_width() * 0.16)))
            params_label.config(wraplength=max(260, int(control_panel.winfo_width() * 0.82)))
            pad_x = ui_manager.space(zoom, 16, 10)
            pad_y = ui_manager.space(zoom, 12, 8)
            for button in action_buttons:
                button.config(padx=pad_x, pady=pad_y)

        ui_manager.register_scalable(window, figure_callbacks=[refresh_chart], apply_callback=apply_scale)


if __name__ == "__main__":
    root = tk.Tk()
    root.title("主系统")
    root.geometry("300x200")
    ui_manager = UiManager(root)
    tk.Button(root, text="打开道路识别系统", command=lambda: RoadDiseaseDetector.openDetector(root, ui_manager)).pack(pady=50)
    root.mainloop()
