import csv
import datetime
import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

from app_config import CSV_EXPORT_ENCODING
from modules.ui_async import run_async_task, set_button_busy
from services.app_context import AppContext
from services.detection_service import localize_label
from ui.ui_kit import UiManager
from ui.window_navigation import close_window_and_focus_parent


plt.rcParams["font.sans-serif"] = ["SimHei", "Microsoft YaHei", "Noto Sans CJK SC", "Noto Sans CJK JP", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

IMAGE_FILE_TYPES = [("图像文件", "*.jpg *.png *.jpeg *.bmp")]


class InspectorApp:
    def __init__(self, parent_app=None):
        self.parent_app = parent_app
        self.inspectorUI = None
        self.preview_fig = None
        self.preview_canvas = None
        self.inspectorAxes = None
        self.resultText = None
        self.deviceTable = None
        self.status_label = None
        self.offline_switch = None
        self.toolbar_buttons = []
        self._standalone_ui_manager = None
        self._standalone_context = None
        self._badges = []
        self._device_items = {}

        self.is_offline = False
        self.last_collected_file = ""
        self.last_collected_path = ""
        self.scene_var = None

    def _get_context(self):
        if self.parent_app is not None and hasattr(self.parent_app, "context"):
            return self.parent_app.context
        if self._standalone_context is None:
            self._standalone_context = AppContext.create_default()
        return self._standalone_context

    def _get_ui_manager(self):
        if self.parent_app is not None:
            return self.parent_app.ui_manager

        if self._standalone_ui_manager is None:
            owner = tk._default_root if tk._default_root is not None else tk.Tk()
            self._standalone_ui_manager = UiManager(owner)
        return self._standalone_ui_manager

    def openInspectorWindow(self):
        if self.inspectorUI is not None and self.inspectorUI.winfo_exists():
            self.inspectorUI.lift()
            self.inspectorUI.focus_force()
            return

        owner = self.parent_app.root if self.parent_app is not None else tk._default_root
        ui_manager = self._get_ui_manager()
        self.inspectorUI = ui_manager.create_window(
            owner,
            "检测人员工作台（户外场景）",
            base_size=(1220, 840),
            min_size=(980, 720),
            resizable=True,
        )
        self.inspectorUI.protocol("WM_DELETE_WINDOW", self._close_window)
        self.inspectorUI.lift()
        self.inspectorUI.focus_force()

        colors = ui_manager.colors
        fonts = ui_manager.fonts_for(self.inspectorUI)

        self.inspectorUI.grid_rowconfigure(1, weight=1)
        self.inspectorUI.grid_columnconfigure(0, weight=1)

        header = tk.Frame(self.inspectorUI, bg=colors["bg"])
        header.grid(row=0, column=0, sticky="ew", padx=24, pady=(24, 14))
        header.grid_columnconfigure(0, weight=1)

        title_stack = tk.Frame(header, bg=colors["bg"])
        title_stack.grid(row=0, column=0, sticky="w")
        tk.Label(
            title_stack,
            text="检测人员工作台",
            bg=colors["bg"],
            fg=colors["ink"],
            font=fonts["hero"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w")
        tk.Label(
            title_stack,
            text="支持道路/桥梁图像采集、真实检测、同步标记与记录汇总导出。",
            bg=colors["bg"],
            fg=colors["muted"],
            font=fonts["body"],
            anchor="w",
        ).grid(row=1, column=0, sticky="w", pady=(6, 0))

        toolbar = tk.Frame(self.inspectorUI, **ui_manager.card_style("default"))
        toolbar.grid(row=1, column=0, sticky="nsew", padx=24, pady=(0, 24))
        toolbar.grid_rowconfigure(2, weight=1)
        toolbar.grid_columnconfigure(0, weight=1)

        tk.Frame(toolbar, bg=colors["glow"], height=4).grid(row=0, column=0, sticky="ew")

        top_panel = tk.Frame(toolbar, bg=colors["surface"])
        top_panel.grid(row=1, column=0, sticky="ew", padx=18, pady=(16, 14))
        top_panel.grid_columnconfigure(3, weight=1)

        toolbar_specs = [
            ("一键采集", "primary", self.inspectorCollect),
            ("一键检测", "success", self.inspectorDetect),
            ("记录导出", "neutral", self.inspectorExport),
        ]
        self.toolbar_buttons = []
        for idx, (text, kind, command) in enumerate(toolbar_specs):
            button = tk.Button(
                top_panel,
                text=text,
                command=command,
                font=fonts["button"],
            )
            ui_manager.style_button(button, kind, "solid" if kind != "neutral" else "soft")
            button.grid(row=0, column=idx, sticky="w", padx=(0, 10))
            self.toolbar_buttons.append(button)

        scene_frame = tk.Frame(top_panel, bg=colors["surface"])
        scene_frame.grid(row=0, column=3, sticky="w")
        tk.Label(
            scene_frame,
            text="识别场景",
            bg=colors["surface"],
            fg=colors["ink"],
            font=fonts["body_bold"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=(0, 10))

        self.scene_var = tk.StringVar(value="道路")
        for idx, scene in enumerate(["道路", "桥梁"], start=1):
            radio = tk.Radiobutton(
                scene_frame,
                text=scene,
                value=scene,
                variable=self.scene_var,
                command=self._handle_scene_change,
                bg=colors["surface"],
                fg=colors["ink"],
                activebackground=colors["surface"],
                activeforeground=colors["ink"],
                selectcolor=colors["surface"],
                font=fonts["body"],
            )
            radio.grid(row=0, column=idx, sticky="w", padx=(0, 12))

        self.offline_var = tk.IntVar()
        self.offline_switch = tk.Checkbutton(
            top_panel,
            text="离线模式",
            variable=self.offline_var,
            font=fonts["body"],
            bg=colors["surface"],
            fg=colors["ink"],
            activebackground=colors["surface"],
            activeforeground=colors["ink"],
            selectcolor=colors["surface"],
            command=self.toggleOffline,
        )
        self.offline_switch.grid(row=0, column=4, sticky="w", padx=(4, 14))

        self.status_label = ui_manager.create_badge(
            top_panel,
            "状态：同步中",
            "success",
            "soft",
            fonts["small_bold"],
            padx=12,
            pady=5,
            anchor="w",
        )
        self.status_label.grid(row=0, column=5, sticky="w")
        self._badges.append(self.status_label)

        back_button = tk.Button(
            top_panel,
            text="返回主界面",
            command=self._close_window,
            font=fonts["button"],
        )
        ui_manager.style_button(back_button, "neutral", "ghost")
        back_button.grid(row=0, column=6, sticky="e", padx=(14, 0))
        self.toolbar_buttons.append(back_button)

        content = tk.Frame(toolbar, bg=colors["surface"])
        content.grid(row=2, column=0, sticky="nsew", padx=18, pady=(0, 18))
        content.grid_rowconfigure(0, weight=3)
        content.grid_rowconfigure(1, weight=2)
        content.grid_columnconfigure(0, weight=1)

        preview_card = self._build_card(
            content,
            "实时预览（原图 / 标注结果）",
            fonts,
            colors,
            ui_manager,
            "primary",
            [("预览", "primary"), ("识别", "neutral")],
        )
        preview_card.grid(row=0, column=0, sticky="nsew", pady=(0, 14))
        preview_card.grid_rowconfigure(1, weight=1)
        preview_card.grid_columnconfigure(0, weight=1)

        preview_host = tk.Frame(preview_card, bg=colors["surface"])
        preview_host.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 14))
        preview_host.grid_rowconfigure(0, weight=1)
        preview_host.grid_columnconfigure(0, weight=1)

        self.preview_fig = plt.Figure(figsize=(9, 3.6), dpi=100)
        self.inspectorAxes = self.preview_fig.add_subplot(111)
        self._draw_preview_placeholder(colors["muted"])

        self.preview_canvas = FigureCanvasTkAgg(self.preview_fig, preview_host)
        self.preview_canvas.get_tk_widget().grid(row=0, column=0, sticky="nsew")

        bottom_split = tk.Frame(content, bg=colors["surface"])
        bottom_split.grid(row=1, column=0, sticky="nsew")
        bottom_split.grid_rowconfigure(0, weight=1)
        bottom_split.grid_columnconfigure(0, weight=1)
        bottom_split.grid_columnconfigure(1, weight=1)

        result_card = self._build_card(
            bottom_split,
            "检测结果日志",
            fonts,
            colors,
            ui_manager,
            "warning",
            [("日志", "warning")],
        )
        result_card.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        result_card.grid_rowconfigure(1, weight=1)
        result_card.grid_columnconfigure(0, weight=1)

        self.resultText = tk.Text(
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
        self.resultText.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 14))
        self.log("等待采集图像...")

        device_card = self._build_card(
            bottom_split,
            "工作台状态",
            fonts,
            colors,
            ui_manager,
            "success",
            [("状态", "success")],
        )
        device_card.grid(row=0, column=1, sticky="nsew", padx=(10, 0))
        device_card.grid_rowconfigure(1, weight=1)
        device_card.grid_columnconfigure(0, weight=1)

        device_host = tk.Frame(device_card, bg=colors["surface"])
        device_host.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 14))
        device_host.grid_rowconfigure(0, weight=1)
        device_host.grid_columnconfigure(0, weight=1)

        cols = ("序号", "设备项", "状态")
        self.deviceTable = ttk.Treeview(device_host, columns=cols, show="headings")
        for column in cols:
            anchor = "center" if column != "状态" else "w"
            self.deviceTable.heading(column, text=column, anchor="center")
            self.deviceTable.column(column, anchor=anchor)

        self.deviceTable.grid(row=0, column=0, sticky="nsew")
        ui_manager.apply_table_style(self.deviceTable, [0.6, 1.6, 2.0])
        self._populate_device_table()

        def refresh_chart(zoom):
            ui_manager.apply_chart_style(self.preview_fig, zoom)
            self.preview_canvas.draw_idle()

        ui_manager.register_scalable(
            self.inspectorUI,
            figure_callbacks=[refresh_chart],
            treeviews=[self.deviceTable],
            apply_callback=self._apply_dynamic_scale,
        )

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

    def _draw_preview_placeholder(self, color):
        self.inspectorAxes.clear()
        self.inspectorAxes.axis("off")
        self.inspectorAxes.text(
            0.5,
            0.5,
            "请选择道路或桥梁图像后开始检测",
            ha="center",
            va="center",
            color=color,
        )

    def _populate_device_table(self):
        self._device_items = {}
        rows = [
            (1, "采集设备", "本地工作站"),
            (2, "最近文件", "未采集"),
            (3, "识别场景", self.scene_var.get()),
            (4, "数据同步", "实时同步"),
        ]
        for item in self.deviceTable.get_children():
            self.deviceTable.delete(item)
        for index, name, value in rows:
            item_id = self.deviceTable.insert("", "end", values=(index, name, value))
            self._device_items[name] = item_id

    def _update_device_status(self, name, value):
        item_id = self._device_items.get(name)
        if not item_id:
            return
        current = self.deviceTable.item(item_id, "values")
        if current:
            self.deviceTable.item(item_id, values=(current[0], current[1], value))

    def _handle_scene_change(self):
        self._update_device_status("识别场景", self.scene_var.get())
        self.log(f"识别场景已切换为：{self.scene_var.get()}")

    def _close_window(self):
        if self.inspectorUI is None:
            return
        parent_window = self.parent_app.root if self.parent_app is not None else None
        close_window_and_focus_parent(self.inspectorUI, parent_window)
        self.inspectorUI = None

    def _apply_dynamic_scale(self, zoom: float):
        pad_x = self._get_ui_manager().space(zoom, 16, 10)
        pad_y = self._get_ui_manager().space(zoom, 11, 8)
        for button in self.toolbar_buttons:
            button.config(padx=pad_x, pady=pad_y)

    def inspectorCollect(self):
        file_path = filedialog.askopenfilename(
            title="选择采集图像",
            filetypes=IMAGE_FILE_TYPES,
            parent=self.inspectorUI,
        )
        if not file_path:
            return

        try:
            image = plt.imread(file_path)
        except (OSError, ValueError, SyntaxError) as exc:
            messagebox.showerror("采集失败", f"无法读取图像文件：{exc}", parent=self.inspectorUI)
            return

        self.inspectorAxes.clear()
        self.inspectorAxes.imshow(image)
        self.inspectorAxes.axis("off")
        self.inspectorAxes.set_title(f"采集图像预览：{os.path.basename(file_path)}")
        self.preview_canvas.draw()

        self.last_collected_path = file_path
        self.last_collected_file = os.path.basename(file_path)
        self._update_device_status("最近文件", self.last_collected_file)
        self._update_device_status("识别场景", self.scene_var.get())
        self.log(f"采集成功：{self.last_collected_file}")

    def inspectorDetect(self):
        if not self.last_collected_path:
            messagebox.showwarning("提示", "请先采集待检测图像。", parent=self.inspectorUI)
            return

        self.log("正在执行视觉检测...")
        detect_button = self.toolbar_buttons[1]
        collect_button = self.toolbar_buttons[0]
        set_button_busy(detect_button, True, busy_text="检测中...")
        set_button_busy(collect_button, True, busy_text="处理中...")

        def detect_task():
            return self._get_context().detection_service.run_detection(self.scene_var.get(), self.last_collected_path)

        def on_success(payload):
            self.inspectorAxes.clear()
            self.inspectorAxes.imshow(payload["annotated_image"])
            self.inspectorAxes.axis("off")
            self.inspectorAxes.set_title(
                f"{payload['scene_label']}检测结果：{payload['dominant_label']} / 风险{payload['severity_level']}",
                color=self._get_ui_manager().colors["danger"],
            )
            self.preview_canvas.draw()

            inspection = self._get_context().storage.save_inspection(
                {
                    "scene_type": payload["scene_label"],
                    "source_path": self.last_collected_path,
                    "file_name": self.last_collected_file,
                    "offline_mode": self.is_offline,
                    "defect_count": payload["defect_count"],
                    "max_confidence": payload["max_confidence"],
                    "avg_confidence": payload["avg_confidence"],
                    "severity_score": payload["severity_score"],
                    "severity_level": payload["severity_level"],
                    "dominant_label": payload["dominant_label"],
                    "labels_json": payload["label_counts"],
                    "status": "new",
                }
            )

            self.log(
                f"检测完成：{payload['scene_label']} | 缺陷 {payload['defect_count']} 处 | "
                f"主导病害 {payload['dominant_label']} | 风险分 {payload['severity_score']}"
            )
            self.log(f"检测记录已写入本地数据库：{inspection['id']}")
            messagebox.showinfo(
                "检测完成",
                (
                    f"检测完成，已保存本地记录。\n"
                    f"记录编号：{inspection['id']}\n"
                    f"主导病害：{payload['dominant_label']} | 风险等级：{payload['severity_level']}"
                ),
                parent=self.inspectorUI,
            )

        def on_error(exc, _tb):
            self.log(f"检测失败：{exc}")
            messagebox.showerror("检测失败", str(exc), parent=self.inspectorUI)

        def on_finally():
            set_button_busy(detect_button, False)
            set_button_busy(collect_button, False)

        run_async_task(self.inspectorUI, detect_task, on_success=on_success, on_error=on_error, on_finally=on_finally)

    def inspectorExport(self):
        path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            title="导出检测记录",
            filetypes=[("记录文件", "*.csv")],
            parent=self.inspectorUI,
        )
        if not path:
            return

        inspections = sorted(
            self._get_context().storage.list_inspections(limit=200),
            key=lambda item: item.get("created_at", ""),
            reverse=True,
        )

        try:
            with open(path, "w", newline="", encoding=CSV_EXPORT_ENCODING) as csvfile:
                writer = csv.writer(csvfile)
                writer.writerow(["导出时间", datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")])
                writer.writerow(["同步模式", "离线缓存" if self.is_offline else "实时同步"])
                writer.writerow(["最近采集文件", self.last_collected_file or "未采集"])
                writer.writerow(["当前识别场景", self.scene_var.get()])
                writer.writerow([])

                writer.writerow(["最近一次设备状态快照"])
                writer.writerow(["设备项", "状态"])
                for item in self.deviceTable.get_children():
                    values = self.deviceTable.item(item, "values")
                    if values and len(values) >= 3:
                        writer.writerow([values[1], values[2]])

                writer.writerow([])
                writer.writerow(["本地检测记录摘要"])
                writer.writerow(
                    [
                        "记录编号",
                        "检测时间",
                        "场景",
                        "文件名",
                        "缺陷数",
                        "风险等级",
                        "风险分",
                        "主导病害",
                        "状态",
                    ]
                )
                for row in inspections:
                    writer.writerow(
                        [
                            row.get("id", ""),
                            row.get("created_at", ""),
                            row.get("scene_type", ""),
                            row.get("file_name", ""),
                            row.get("defect_count", 0),
                            row.get("severity_level", ""),
                            row.get("severity_score", 0),
                            localize_label(row.get("dominant_label", "")),
                            self._display_status(row.get("status", "")),
                        ]
                    )

            self.log(f"检测记录已导出：{path}")
            messagebox.showinfo("导出成功", f"记录文件已导出至：\n{path}", parent=self.inspectorUI)
        except OSError as exc:
            messagebox.showerror("导出失败", f"写入记录文件失败: {exc}", parent=self.inspectorUI)

    def toggleOffline(self):
        if self.offline_var.get() == 1:
            self.is_offline = True
            self.status_label.config(text="状态：缓存中", **self._get_ui_manager().badge_style("danger", "soft"))
            self._update_device_status("数据同步", "离线缓存")
            self.log("已切换至离线模式，后续检测记录将标记为本地缓存。")
        else:
            self.is_offline = False
            self.status_label.config(text="状态：同步中", **self._get_ui_manager().badge_style("success", "soft"))
            self._update_device_status("数据同步", "实时同步")
            self.log("已切换至实时同步模式，后续检测记录将标记为实时同步。")

    @staticmethod
    def _display_status(status: str) -> str:
        return {
            "new": "待处理",
            "approved": "已批准",
        }.get(str(status), str(status))

    def log(self, msg):
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if self.resultText is None:
            return
        self.resultText.insert("end", f"[{timestamp}] {msg}\n")
        self.resultText.see("end")


if __name__ == "__main__":
    root = tk.Tk()
    root.withdraw()
    app = InspectorApp()
    app.openInspectorWindow()
    root.mainloop()
