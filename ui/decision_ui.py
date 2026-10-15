import tkinter as tk
from tkinter import messagebox, ttk

import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

from services.app_context import AppContext
from services.ai_analysis import build_analysis_snapshot
from services.decision_support import generate_maintenance_plans
from services.dispatch_order import DEFAULT_DISPATCH_ORDER_DIR
from services.decision_execution import issue_plan
from services.infra.repository import InfraRepository
from services.infra.contracts import content_hash
from services.detection_service import localize_label
from services.storage import SETTING_MONTHLY_BUDGET, SETTING_RISK_THRESHOLD
from ui.ui_kit import UiManager
from ui.window_navigation import close_window_and_focus_parent


plt.rcParams["font.sans-serif"] = ["SimHei", "Microsoft YaHei", "Noto Sans CJK SC", "Noto Sans CJK JP", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False


class DecisionMakerApp:
    def __init__(self, parent_app=None):
        self.parent_app = parent_app
        self.decisionUI = None
        self.tree = None
        self.trend_figure = None
        self.trend_canvas = None
        self.warn_label = None
        self.plan_title_label = None
        self.action_intro = None
        self.approve_button = None
        self.action_buttons = []
        self.info_badges = []
        self._standalone_ui_manager = None
        self._standalone_context = None
        self._plan_records = {}
        self._plan_snapshot = None
        self._plan_operation_ids = {}
        self._ai_analysis_window = None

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

    def openDecisionWindow(self):
        if self.decisionUI is not None and self.decisionUI.winfo_exists():
            self.decisionUI.lift()
            self.decisionUI.focus_force()
            self.refresh_dashboard()
            return

        owner = self.parent_app.root if self.parent_app is not None else tk._default_root
        ui_manager = self._get_ui_manager()
        self.decisionUI = ui_manager.create_window(
            owner,
            "决策者仪表盘（决策场景）",
            base_size=(1200, 800),
            min_size=(980, 720),
            resizable=True,
        )
        self.decisionUI.protocol("WM_DELETE_WINDOW", self._close_window)
        self.decisionUI.lift()
        self.decisionUI.focus_force()

        colors = ui_manager.colors
        fonts = ui_manager.fonts_for(self.decisionUI)
        self.info_badges = []
        self.action_buttons = []

        self.decisionUI.grid_rowconfigure(1, weight=1)
        self.decisionUI.grid_columnconfigure(0, weight=1)

        top_frame = tk.Frame(self.decisionUI, bg=colors["bg"])
        top_frame.grid(row=0, column=0, sticky="ew", padx=24, pady=(24, 14))
        top_frame.grid_columnconfigure(0, weight=1)

        alert_card = tk.Frame(top_frame, **ui_manager.card_style("emphasis", "warning"))
        alert_card.grid(row=0, column=0, sticky="ew", padx=(0, 14))
        alert_card.grid_columnconfigure(0, weight=1)

        tk.Frame(alert_card, bg=ui_manager._tone("warning")["border"], height=4).grid(row=0, column=0, sticky="ew")

        alert_head = tk.Frame(alert_card, bg=colors["surface"])
        alert_head.grid(row=1, column=0, sticky="ew", padx=18, pady=(14, 8))
        alert_head.grid_columnconfigure(1, weight=1)

        alert_title = tk.Label(
            alert_head,
            text="告警总线",
            bg=colors["surface"],
            fg=colors["warning"],
            font=fonts["small_bold"],
            anchor="w",
        )
        alert_title.grid(row=0, column=0, sticky="w")

        self.warn_label = tk.Label(
            alert_card,
            text="正在加载告警数据...",
            bg=colors["surface"],
            fg=colors["danger"],
            font=fonts["body_bold"],
            justify="left",
            anchor="w",
        )
        self.warn_label.grid(row=2, column=0, sticky="ew", padx=18, pady=(0, 16))

        back_button = tk.Button(
            top_frame,
            text="返回主界面",
            command=self._close_window,
            font=fonts["button"],
        )
        ui_manager.style_button(back_button, "neutral", "ghost")
        back_button.grid(row=0, column=1, sticky="e")

        content = tk.Frame(self.decisionUI, bg=colors["bg"])
        content.grid(row=1, column=0, sticky="nsew", padx=24, pady=(0, 24))
        content.grid_rowconfigure(1, weight=1)
        content.grid_columnconfigure(0, weight=1)

        plan_card = self._build_card(
            content,
            "养护方案对比",
            fonts,
            colors,
            ui_manager,
            tone="primary",
            chips=[("方案矩阵", "primary")],
        )
        plan_card.grid(row=0, column=0, sticky="nsew", pady=(0, 16))
        plan_card.grid_rowconfigure(1, weight=1)
        plan_card.grid_columnconfigure(0, weight=1)

        plan_body = tk.Frame(plan_card, bg=colors["surface"])
        plan_body.grid(row=1, column=0, sticky="nsew", padx=18, pady=(0, 18))
        plan_body.grid_rowconfigure(0, weight=1)
        plan_body.grid_columnconfigure(0, weight=1)

        columns = ("方案编号", "方案名称", "预计成本(万)", "风险降低率(%)", "主导病害", "优先级")
        self.tree = ttk.Treeview(plan_body, columns=columns, show="headings")
        for column in columns:
            self.tree.heading(column, text=column, anchor="center")
            self.tree.column(column, anchor="center")

        table_scrollbar = ttk.Scrollbar(plan_body, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=table_scrollbar.set)

        self.tree.grid(row=0, column=0, sticky="nsew")
        table_scrollbar.grid(row=0, column=1, sticky="ns", padx=(10, 0))
        ui_manager.apply_table_style(self.tree, [1.1, 1.4, 1.0, 1.2, 1.4, 0.8])

        bottom_frame = tk.Frame(content, bg=colors["bg"])
        bottom_frame.grid(row=1, column=0, sticky="nsew")
        bottom_frame.grid_rowconfigure(0, weight=1)
        bottom_frame.grid_columnconfigure(0, weight=2)
        bottom_frame.grid_columnconfigure(1, weight=1)

        trend_card = self._build_card(
            bottom_frame,
            "最近 7 天风险趋势",
            fonts,
            colors,
            ui_manager,
            tone="primary",
            chips=[("趋势", "primary"), ("近七天", "neutral")],
        )
        trend_card.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        trend_card.grid_rowconfigure(1, weight=1)
        trend_card.grid_columnconfigure(0, weight=1)

        self.trend_figure = plt.Figure(figsize=(7, 3.6), dpi=100)
        trend_host = tk.Frame(trend_card, bg=colors["surface"])
        trend_host.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 14))
        trend_host.grid_rowconfigure(0, weight=1)
        trend_host.grid_columnconfigure(0, weight=1)

        self.trend_canvas = FigureCanvasTkAgg(self.trend_figure, trend_host)
        self.trend_canvas.get_tk_widget().grid(row=0, column=0, sticky="nsew")

        action_card = self._build_card(
            bottom_frame,
            "决策操作控制台",
            fonts,
            colors,
            ui_manager,
            tone="warning",
            chips=[("操作台", "warning")],
        )
        action_card.grid(row=0, column=1, sticky="nsew")
        action_card.grid_rowconfigure(1, weight=1)
        action_card.grid_columnconfigure(0, weight=1)

        action_body = tk.Frame(action_card, bg=colors["surface"])
        action_body.grid(row=1, column=0, sticky="nsew", padx=18, pady=(0, 18))
        action_body.grid_columnconfigure(0, weight=1)
        action_body.grid_rowconfigure(2, weight=1)

        self.action_intro = tk.Label(
            action_body,
            text="正在加载预算与风险阈值...",
            bg=colors["surface"],
            fg=colors["muted"],
            font=fonts["body"],
            justify="left",
            anchor="w",
        )
        self.action_intro.grid(row=0, column=0, sticky="ew", pady=(6, 18))

        self.approve_button = tk.Button(
            action_body,
            text="批准方案并下发",
            font=fonts["button"],
            command=self.decisionApprovePlan,
        )
        ui_manager.style_button(self.approve_button, "success", "solid")
        self.approve_button.grid(row=1, column=0, sticky="ew", pady=(0, 14))

        ai_button = tk.Button(
            action_body, text="DeepSeek 养护分析", font=fonts["button"], command=self._open_ai_analysis,
        )
        ui_manager.style_button(ai_button, "primary", "soft")
        ai_button.grid(row=2, column=0, sticky="new", pady=(0, 14))
        self.action_buttons = [back_button, self.approve_button, ai_button]

        def refresh_chart(zoom):
            ui_manager.apply_chart_style(self.trend_figure, zoom)
            self.trend_canvas.draw_idle()

        ui_manager.register_scalable(
            self.decisionUI,
            figure_callbacks=[refresh_chart],
            treeviews=[self.tree],
            apply_callback=self._apply_dynamic_scale,
        )
        self.refresh_dashboard()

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
        if title == "养护方案对比":
            self.plan_title_label = header

        ui_manager.bind_hover(card, tone, related_widgets=[header_row, header])
        return card

    def _close_window(self):
        if self.decisionUI is None:
            return
        parent_window = self.parent_app.root if self.parent_app is not None else None
        close_window_and_focus_parent(self.decisionUI, parent_window)
        self.decisionUI = None

    def _apply_dynamic_scale(self, zoom: float):
        if self.warn_label is not None:
            self.warn_label.config(wraplength=max(460, int(self.decisionUI.winfo_width() * 0.58)))
        pad_x = self._get_ui_manager().space(zoom, 18, 12)
        pad_y = self._get_ui_manager().space(zoom, 12, 9)
        for button in self.action_buttons:
            button.config(padx=pad_x, pady=pad_y)

    def refresh_dashboard(self):
        if self.decisionUI is None or not self.decisionUI.winfo_exists():
            return

        context = self._get_context()
        colors = self._get_ui_manager().colors
        self._plan_snapshot = context.storage.decision_snapshot()
        settings = self._plan_snapshot["settings"]
        monthly_budget = settings[SETTING_MONTHLY_BUDGET]
        risk_threshold = settings[SETTING_RISK_THRESHOLD]

        pending_inspections = self._plan_snapshot["inspections"]
        recent_alerts = pending_inspections[:3]
        if not recent_alerts:
            self.warn_label.config(text="当前无待处理检测记录。", fg=colors["muted"])
        else:
            lines = []
            high_attention = False
            for item in recent_alerts:
                if item["severity_level"] == "高" or int(item["severity_score"]) >= risk_threshold:
                    level_text = "高危"
                    high_attention = True
                elif item["severity_level"] == "中":
                    level_text = "中危"
                else:
                    level_text = "低危"
                lines.append(
                    f"{level_text}：{item['scene_type']} / {item['file_name']} / {localize_label(item['dominant_label'])} / 风险分 {item['severity_score']}"
                )
            self.warn_label.config(text=" | ".join(lines), fg=colors["danger"] if high_attention else colors["warning"])

        if self.plan_title_label is not None:
            self.plan_title_label.config(text=f"养护方案对比（月度预算：{monthly_budget} 万）")
        if self.action_intro is not None:
            self.action_intro.config(
                text=(
                    f"基于最近 30 天待处理检测记录生成本地方案。\n"
                    f"当前月度预算：{monthly_budget} 万 | 风险关注阈值：{risk_threshold} 分。"
                )
            )

        plan_rows = generate_maintenance_plans(pending_inspections, monthly_budget)
        self._plan_records = {item["plan_id"]: item for item in plan_rows if item["plan_id"] != "无方案"}
        # Stable per displayed action, including restart after a failed export.
        self._plan_operation_ids = {plan_id: "legacy-dispatch:" + content_hash({
            "target_hash": self._plan_snapshot["target_hash"], "plan": plan,
            "output_dir": str(DEFAULT_DISPATCH_ORDER_DIR.resolve()),
        }) for plan_id, plan in self._plan_records.items()}

        for item in self.tree.get_children():
            self.tree.delete(item)
        for row in plan_rows:
            self.tree.insert(
                "",
                "end",
                values=(
                    row["plan_id"],
                    row["plan_name"],
                    row["estimated_cost"],
                    row["risk_reduction"],
                    row["dominant_label"],
                    row["priority"],
                ),
            )

        if plan_rows and plan_rows[0]["plan_id"] == "无方案":
            self.approve_button.config(state=tk.DISABLED)
        else:
            self.approve_button.config(state=tk.NORMAL)

        trend_payload = context.storage.get_daily_max_severity(days=7)
        self._render_trend_chart(trend_payload, risk_threshold)

    def _render_trend_chart(self, trend_payload, risk_threshold):
        colors = self._get_ui_manager().colors
        self.trend_figure.clear()
        axis = self.trend_figure.add_subplot(111)

        if trend_payload["has_records"]:
            labels = [item["label"] for item in trend_payload["points"]]
            values = [item["max_severity"] for item in trend_payload["points"]]
            axis.plot(labels, values, color=colors["danger"], marker="o")
            axis.set_title("最近 7 天每日最高风险分")
            axis.set_xlabel("日期")
            axis.set_ylabel("风险分")
            axis.axhline(
                y=risk_threshold,
                color=colors["warning"],
                linestyle="--",
                linewidth=1.5,
                label="关注阈值",
            )
            axis.set_ylim(0, max(100, max(values + [risk_threshold]) + 10))
            axis.legend()
        else:
            axis.axis("off")
            axis.text(0.5, 0.5, "最近 7 天暂无检测数据", ha="center", va="center", color=colors["muted"])

        self._get_ui_manager().apply_chart_style(self.trend_figure, self._get_ui_manager().current_zoom(self.decisionUI))
        self.trend_canvas.draw_idle()

    def decisionApprovePlan(self):
        selected_item = self.tree.selection()
        if not selected_item:
            messagebox.showwarning("提示", "请先在上方表格中选中一个可执行方案。", parent=self.decisionUI)
            return

        values = self.tree.item(selected_item[0], "values")
        plan_id = values[0]
        plan = self._plan_records.get(plan_id)
        if plan is None or not plan.get("linked_inspection_ids"):
            messagebox.showwarning("提示", "当前没有可下发的本地方案。", parent=self.decisionUI)
            return

        context = self._get_context()
        if self._plan_snapshot is None:
            self.refresh_dashboard()
            return
        if self._plan_snapshot["needs_migration"]:
            if not messagebox.askyesno(
                "业务数据库升级",
                "首次下发需要增加事务与恢复记录。将先备份，再验证并升级数据库，保留历史记录。升级后方案会刷新，请重新确认下发。是否继续？",
                parent=self.decisionUI,
            ):
                return
            try:
                migration = InfraRepository(context.storage.db_path).migrate()
            except Exception as exc:
                messagebox.showerror("升级失败", str(exc), parent=self.decisionUI)
                return
            self.refresh_dashboard()
            messagebox.showinfo("升级完成", f"已备份：{migration.backup_path}\n方案已刷新，请重新选择并确认下发。", parent=self.decisionUI)
            return
        if not messagebox.askyesno(
            "确认下发",
            f"确认批准 {plan['plan_id']} {plan['plan_name']}？\n预计成本：{plan['estimated_cost']} 万。\n关联检测记录：{len(plan['linked_inspection_ids'])} 条。",
            parent=self.decisionUI,
        ):
            return
        linked_inspections = self._linked_inspections_for_plan(plan)
        try:
            receipt = issue_plan(
                context.storage, plan, linked_inspections, DEFAULT_DISPATCH_ORDER_DIR,
                operation_id=self._plan_operation_ids[plan_id],
                expected_hash=self._plan_snapshot["target_hash"],
            )
        except Exception as exc:
            messagebox.showerror("下发失败", f"下发未完成：{exc}", parent=self.decisionUI)
            if isinstance(exc, ValueError):
                self.refresh_dashboard()
            return
        if receipt["state"] != "committed":
            messagebox.showerror("下发待核对", receipt.get("reason", "请核对恢复记录和下发单，再处理该方案。"), parent=self.decisionUI)
            return
        decision = receipt["decision"]
        affected_count = receipt["affected_count"]

        messagebox.showinfo(
            "批准成功",
            (
                f"方案 {plan['plan_id']} 已完成本地下发。\n"
                f"本地决策编号：{decision['id']}\n"
                f"已更新检测记录：{affected_count} 条\n"
                f"TXT下发单：{decision['dispatch_text_path']}\n"
                f"CSV下发单：{decision['dispatch_csv_path']}"
            ),
            parent=self.decisionUI,
        )
        self.refresh_dashboard()

    def _open_ai_analysis(self):
        if self._ai_analysis_window is not None and self._ai_analysis_window.window.winfo_exists():
            self._ai_analysis_window.window.lift()
            self._ai_analysis_window.window.focus_force()
            return
        from ui.ai_assistant import AIAnalysisWindow

        self._ai_analysis_window = AIAnalysisWindow(
            self.decisionUI, self._get_context(), self._get_ui_manager(), self._create_ai_snapshot,
        )

    def _create_ai_snapshot(self):
        context = self._get_context()
        settings = context.storage.get_settings_snapshot()
        inspections = context.storage.list_inspections(days=30, status="new")
        budget = settings[SETTING_MONTHLY_BUDGET]
        return build_analysis_snapshot(
            inspections, generate_maintenance_plans(inspections, budget),
            budget, settings[SETTING_RISK_THRESHOLD],
        )

    def _linked_inspections_for_plan(self, plan):
        linked_ids = set(plan.get("linked_inspection_ids", []))
        if not linked_ids:
            return []
        return [
            item
            for item in (self._plan_snapshot or {}).get("inspections", [])
            if item.get("id") in linked_ids
        ]


if __name__ == "__main__":
    root = tk.Tk()
    root.withdraw()
    app = DecisionMakerApp()
    app.openDecisionWindow()
    root.mainloop()
