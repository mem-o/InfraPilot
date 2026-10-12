import tkinter as tk
from tkinter import messagebox, ttk

from app_config import DEFAULT_MONTHLY_BUDGET, DEFAULT_RISK_THRESHOLD
from services.app_context import AppContext
from services.storage import SETTING_MONTHLY_BUDGET, SETTING_RISK_THRESHOLD
from ui.ui_kit import UiManager
from ui.window_navigation import close_window_and_focus_parent


class AdminConsoleApp:
    def __init__(self, parent_app=None):
        self.parent_app = parent_app
        self.adminUI = None
        self.adminCapabilityTable = None
        self.adminBudget = None
        self.adminThreshold = None
        self.adminStatusTable = None
        self._standalone_ui_manager = None
        self._standalone_context = None
        self._buttons = []
        self._notes = []
        self._badges = []
        self._status_job = None
        self._ai_settings_dialog = None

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

    def openAdminWindow(self):
        if self.adminUI is not None and self.adminUI.winfo_exists():
            self.adminUI.lift()
            self.adminUI.focus_force()
            return

        owner = self.parent_app.root if self.parent_app is not None else tk._default_root
        ui_manager = self._get_ui_manager()
        self.adminUI = ui_manager.create_window(
            owner,
            "管理员控制台（系统配置）",
            base_size=(1200, 820),
            min_size=(1020, 760),
            resizable=True,
        )
        self.adminUI.protocol("WM_DELETE_WINDOW", self._close_window)
        self.adminUI.lift()
        self.adminUI.focus_force()

        colors = ui_manager.colors
        fonts = ui_manager.fonts_for(self.adminUI)

        self._buttons = []
        self._notes = []
        self._badges = []

        self.adminUI.grid_rowconfigure(1, weight=1)
        self.adminUI.grid_columnconfigure(0, weight=1)

        header = tk.Frame(self.adminUI, bg=colors["bg"])
        header.grid(row=0, column=0, sticky="ew", padx=24, pady=(24, 14))
        header.grid_columnconfigure(0, weight=1)

        title_box = tk.Frame(header, bg=colors["bg"])
        title_box.grid(row=0, column=0, sticky="w")

        tk.Label(
            title_box,
            text="系统管理与配置",
            bg=colors["bg"],
            fg=colors["ink"],
            font=fonts["hero"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w")
        tk.Label(
            title_box,
            text="统一管理本地能力清单、预算阈值与运行状态。",
            bg=colors["bg"],
            fg=colors["muted"],
            font=fonts["body"],
            anchor="w",
        ).grid(row=1, column=0, sticky="w", pady=(6, 0))

        back_button = tk.Button(
            header,
            text="返回主界面",
            command=self._close_window,
            font=fonts["button"],
        )
        ui_manager.style_button(back_button, "neutral", "ghost")
        back_button.grid(row=0, column=2, sticky="e")
        self._buttons = [back_button]

        ai_settings_button = tk.Button(
            header, text="DeepSeek 设置", command=self._open_ai_settings, font=fonts["button"],
        )
        ui_manager.style_button(ai_settings_button, "primary", "soft")
        ai_settings_button.grid(row=0, column=1, sticky="e", padx=(12, 12))
        self._buttons.append(ai_settings_button)

        content = tk.Frame(self.adminUI, bg=colors["bg"])
        content.grid(row=1, column=0, sticky="nsew", padx=24, pady=(0, 24))
        content.grid_columnconfigure(0, weight=1)
        content.grid_rowconfigure(1, weight=1)
        content.grid_rowconfigure(2, weight=1)

        top_row = tk.Frame(content, bg=colors["bg"])
        top_row.grid(row=0, column=0, sticky="nsew", pady=(0, 16))
        top_row.grid_columnconfigure(0, weight=1)
        top_row.grid_columnconfigure(1, weight=1)
        top_row.grid_rowconfigure(0, weight=1)

        capability_card = self._build_card(
            top_row,
            "本地能力清单",
            fonts,
            colors,
            ui_manager,
            "primary",
            [("能力清单", "primary")],
        )
        capability_card.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        capability_card.grid_rowconfigure(1, weight=1)
        capability_card.grid_columnconfigure(0, weight=1)

        capability_body = tk.Frame(capability_card, bg=colors["surface"])
        capability_body.grid(row=1, column=0, sticky="nsew", padx=18, pady=(0, 18))
        capability_body.grid_rowconfigure(0, weight=1)
        capability_body.grid_columnconfigure(0, weight=1)

        capability_cols = ("序号", "能力", "状态", "方式", "说明")
        self.adminCapabilityTable = ttk.Treeview(capability_body, columns=capability_cols, show="headings")
        for column in capability_cols:
            heading = "" if column == "序号" else column
            anchor = "center" if column in {"序号", "状态"} else "w"
            self.adminCapabilityTable.heading(column, text=heading, anchor="center")
            self.adminCapabilityTable.column(column, anchor=anchor)
        self.adminCapabilityTable.grid(row=0, column=0, sticky="nsew")
        ui_manager.apply_table_style(self.adminCapabilityTable, [0.5, 1.4, 0.9, 1.2, 2.2])

        config_card = self._build_card(
            top_row,
            "本地参数配置",
            fonts,
            colors,
            ui_manager,
            "primary",
            [("参数配置", "neutral")],
        )
        config_card.grid(row=0, column=1, sticky="nsew", padx=(10, 0))
        config_card.grid_rowconfigure(1, weight=1)
        config_card.grid_columnconfigure(0, weight=1)

        config_body = tk.Frame(config_card, bg=colors["surface"])
        config_body.grid(row=1, column=0, sticky="nsew", padx=18, pady=(0, 18))
        config_body.grid_columnconfigure(0, weight=1)
        config_body.grid_columnconfigure(1, weight=1)

        self._build_form_row(
            config_body,
            row=0,
            label_text="月度养护预算（万元）",
            initial_value=str(DEFAULT_MONTHLY_BUDGET),
            save_command=self.adminSaveBudget,
            entry_attr="adminBudget",
            fonts=fonts,
            colors=colors,
            ui_manager=ui_manager,
        )
        self._build_form_row(
            config_body,
            row=1,
            label_text="风险关注阈值（分）",
            initial_value=str(DEFAULT_RISK_THRESHOLD),
            save_command=self.adminSaveThreshold,
            entry_attr="adminThreshold",
            fonts=fonts,
            colors=colors,
            ui_manager=ui_manager,
        )

        scope_card = self._build_card(
            content,
            "当前版本范围",
            fonts,
            colors,
            ui_manager,
            "warning",
            [("本地模式", "warning")],
        )
        scope_card.grid(row=1, column=0, sticky="nsew", pady=(0, 16))
        scope_card.grid_rowconfigure(1, weight=1)
        scope_card.grid_columnconfigure(0, weight=1)

        scope_body = tk.Frame(scope_card, bg=colors["surface"])
        scope_body.grid(row=1, column=0, sticky="nsew", padx=18, pady=(0, 18))
        scope_body.grid_columnconfigure(0, weight=1)

        notes_host = tk.Frame(
            scope_body,
            bg=colors["surface_alt"],
            highlightbackground=colors["border"],
            highlightthickness=1,
            bd=0,
        )
        notes_host.grid(row=0, column=0, sticky="nsew")
        notes_host.grid_columnconfigure(0, weight=1)

        notes = [
            "当前版本仅支持单机本地业务流，不接外部审批系统。",
            "角色、用户、数据权限和插件生命周期管理未纳入本期实现。",
            "预算和风险阈值会直接影响决策页的方案过滤与风险关注提示。",
        ]
        for idx, note in enumerate(notes):
            label = tk.Label(
                notes_host,
                text=f"• {note}",
                bg=colors["surface_alt"],
                fg=colors["muted"],
                font=fonts["body"],
                anchor="w",
                justify="left",
            )
            label.grid(row=idx, column=0, sticky="ew", padx=18, pady=(16 if idx == 0 else 8, 0))
            self._notes.append(label)

        status_card = self._build_card(
            content,
            "系统运行状态",
            fonts,
            colors,
            ui_manager,
            "success",
            [("运行状态", "success")],
        )
        status_card.grid(row=2, column=0, sticky="nsew")
        status_card.grid_rowconfigure(1, weight=1)
        status_card.grid_columnconfigure(0, weight=1)

        status_body = tk.Frame(status_card, bg=colors["surface"])
        status_body.grid(row=1, column=0, sticky="nsew", padx=18, pady=(0, 18))
        status_body.grid_rowconfigure(0, weight=1)
        status_body.grid_columnconfigure(0, weight=1)

        status_cols = ("序号", "监控项", "状态", "数值", "最后更新")
        self.adminStatusTable = ttk.Treeview(status_body, columns=status_cols, show="headings")
        for column in status_cols:
            heading = "" if column == "序号" else column
            anchor = "center" if column == "序号" else "w"
            self.adminStatusTable.heading(column, text=heading, anchor="center")
            self.adminStatusTable.column(column, anchor=anchor)

        status_scrollbar = ttk.Scrollbar(status_body, orient="vertical", command=self.adminStatusTable.yview)
        self.adminStatusTable.configure(yscrollcommand=status_scrollbar.set)
        self.adminStatusTable.grid(row=0, column=0, sticky="nsew")
        status_scrollbar.grid(row=0, column=1, sticky="ns", padx=(10, 0))
        ui_manager.apply_table_style(self.adminStatusTable, [0.5, 1.8, 1.0, 1.6, 2.0])

        ui_manager.register_scalable(
            self.adminUI,
            treeviews=[self.adminCapabilityTable, self.adminStatusTable],
            apply_callback=self._apply_dynamic_scale,
        )

        self._populate_capabilities()
        self._load_settings()
        self._refresh_status_table(schedule_next=True)

    def _build_card(self, parent, title, fonts, colors, ui_manager, tone="primary", chips=None):
        card = tk.Frame(parent, **ui_manager.card_style("default", tone))
        card.grid_columnconfigure(0, weight=1)

        tk.Frame(card, bg=ui_manager._tone(tone)["border"], height=4).grid(row=0, column=0, sticky="ew")

        header_row = tk.Frame(card, bg=colors["surface"])
        header_row.grid(row=1, column=0, sticky="ew", padx=18, pady=(14, 12))
        header_row.grid_columnconfigure(0, weight=1)

        header = tk.Label(
            header_row,
            text=title,
            bg=colors["surface"],
            fg=colors["ink"],
            font=fonts["subtitle"],
            anchor="w",
        )
        header.grid(row=0, column=0, sticky="w")

        ui_manager.bind_hover(card, tone, related_widgets=[header_row, header])
        return card

    def _build_form_row(
        self,
        parent,
        row,
        label_text,
        initial_value,
        save_command,
        entry_attr,
        fonts,
        colors,
        ui_manager,
    ):
        row_frame = tk.Frame(parent, bg=colors["surface"])
        row_frame.grid(row=row, column=0, sticky="ew", pady=(8 if row == 0 else 16, 0))
        row_frame.grid_columnconfigure(1, weight=1)

        label = tk.Label(
            row_frame,
            text=label_text,
            bg=colors["surface"],
            fg=colors["ink"],
            font=fonts["section"],
            anchor="w",
        )
        label.grid(row=0, column=0, sticky="w")

        value_row = tk.Frame(row_frame, bg=colors["surface"])
        value_row.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        value_row.grid_columnconfigure(0, weight=1)

        entry = tk.Entry(value_row, font=fonts["body"])
        ui_manager.style_entry(entry)
        entry.insert(0, initial_value)
        entry.grid(row=0, column=0, sticky="ew")
        setattr(self, entry_attr, entry)

        save_button = tk.Button(
            value_row,
            text="保存配置",
            command=save_command,
            font=fonts["button"],
        )
        ui_manager.style_button(save_button, "primary", "soft")
        save_button.grid(row=0, column=1, sticky="ew", padx=(12, 0))
        self._buttons.append(save_button)

    def _populate_capabilities(self):
        context = self._get_context()
        detection_service = context.detection_service
        capabilities = [
            (
                1,
                "道路识别",
                "已接入",
                "图像检测模型",
                "本地道路模型已配置",
            ),
            (
                2,
                "桥梁识别",
                "已接入",
                "图像检测模型",
                "本地桥梁模型已配置",
            ),
            (
                3,
                "索力识别",
                "已接入",
                "视觉跟踪 + 频谱分解",
                "视频点选、轨迹跟踪与频谱分析",
            ),
            (
                4,
                "隧道识别",
                "未接入",
                "-",
                "当前单机版未接入",
            ),
        ]

        for item in self.adminCapabilityTable.get_children():
            self.adminCapabilityTable.delete(item)
        for row in capabilities:
            self.adminCapabilityTable.insert("", "end", values=row)

    def _load_settings(self):
        settings = self._get_context().storage.get_settings_snapshot()
        self.adminBudget.delete(0, tk.END)
        self.adminBudget.insert(0, str(settings[SETTING_MONTHLY_BUDGET]))
        self.adminThreshold.delete(0, tk.END)
        self.adminThreshold.insert(0, str(settings[SETTING_RISK_THRESHOLD]))

    def _refresh_status_table(self, schedule_next=False):
        if self.adminUI is None or not self.adminUI.winfo_exists():
            return

        rows = self._get_context().status_service.get_status_snapshot()
        for item in self.adminStatusTable.get_children():
            self.adminStatusTable.delete(item)
        for idx, row in enumerate(rows, start=1):
            self.adminStatusTable.insert(
                "",
                "end",
                values=(idx, row["name"], row["status"], row["value"], row["updated_at"]),
            )

        if schedule_next:
            if self._status_job is not None:
                self.adminUI.after_cancel(self._status_job)
            self._status_job = self.adminUI.after(10000, lambda: self._refresh_status_table(schedule_next=True))

    def _close_window(self):
        if self.adminUI is None:
            return
        if self._status_job is not None and self.adminUI.winfo_exists():
            self.adminUI.after_cancel(self._status_job)
            self._status_job = None
        parent_window = self.parent_app.root if self.parent_app is not None else None
        close_window_and_focus_parent(self.adminUI, parent_window)
        self.adminUI = None

    def _apply_dynamic_scale(self, zoom: float):
        pad_x = self._get_ui_manager().space(zoom, 16, 10)
        pad_y = self._get_ui_manager().space(zoom, 12, 8)
        wraplength = max(480, int(self.adminUI.winfo_width() * 0.72))

        for button in self._buttons:
            button.config(padx=pad_x, pady=pad_y)
        for label in self._notes:
            label.config(wraplength=wraplength)

    def _open_ai_settings(self):
        if self._ai_settings_dialog is not None and self._ai_settings_dialog.window.winfo_exists():
            self._ai_settings_dialog.window.lift()
            self._ai_settings_dialog.window.focus_force()
            return
        from ui.ai_assistant import DeepSeekSettingsDialog

        self._ai_settings_dialog = DeepSeekSettingsDialog(
            self.adminUI, self._get_context(), self._get_ui_manager(),
        )

    def adminSaveBudget(self):
        value = self.adminBudget.get().strip()
        try:
            budget = int(value)
        except ValueError:
            messagebox.showerror("配置错误", "月度养护预算必须是正整数。", parent=self.adminUI)
            return
        if budget <= 0:
            messagebox.showerror("配置错误", "月度养护预算必须大于 0。", parent=self.adminUI)
            return

        self._get_context().storage.set_setting(SETTING_MONTHLY_BUDGET, budget)
        messagebox.showinfo("保存成功", f"月度养护预算已更新为：{budget} 万元", parent=self.adminUI)

    def adminSaveThreshold(self):
        value = self.adminThreshold.get().strip()
        try:
            threshold = int(value)
        except ValueError:
            messagebox.showerror("配置错误", "风险关注阈值必须是 1 到 100 之间的整数。", parent=self.adminUI)
            return
        if not 1 <= threshold <= 100:
            messagebox.showerror("配置错误", "风险关注阈值必须在 1 到 100 之间。", parent=self.adminUI)
            return

        self._get_context().storage.set_setting(SETTING_RISK_THRESHOLD, threshold)
        messagebox.showinfo("保存成功", f"风险关注阈值已更新为：{threshold} 分", parent=self.adminUI)


if __name__ == "__main__":
    root = tk.Tk()
    root.withdraw()
    app = AdminConsoleApp()
    app.openAdminWindow()
    root.mainloop()
