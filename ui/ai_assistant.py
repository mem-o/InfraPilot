"""Human initiated DeepSeek settings and read-only analysis views."""

import copy
import tkinter as tk
from tkinter import filedialog, ttk

from modules.window_task import WindowTaskRunner
from services.ai_analysis import AnalysisError, format_analysis_report
from services.deepseek_client import DeepSeekClient, DeepSeekConfig, DeepSeekError


def _button(parent, ui_manager, label, command, kind="primary", variant="solid"):
    button = tk.Button(parent, text=label, command=command,
                       font=ui_manager.font(parent.winfo_toplevel(), "button"), padx=12, pady=7)
    ui_manager.style_button(button, kind, variant)
    return button


class DeepSeekSettingsDialog:
    def __init__(self, parent, context, ui_manager):
        self.context = context
        self.ui_manager = ui_manager
        self.window = ui_manager.create_window(
            parent, "DeepSeek 设置", (640, 440), (560, 440), resizable=False,
        )
        self.task_runner = WindowTaskRunner(self.window)
        colors = ui_manager.colors
        fonts = ui_manager.fonts_for(self.window)
        config = context.ai_service.config
        self.key_var = tk.StringVar(value=config.api_key)
        self.model_var = tk.StringVar(value=config.model)
        self.status_var = tk.StringVar(value="密钥仅在本次运行中使用；连接测试会发送一次小额计费请求。")

        body = tk.Frame(self.window, **ui_manager.card_style("default"))
        body.pack(fill="both", expand=True, padx=22, pady=22)
        body.grid_columnconfigure(0, weight=1)
        tk.Label(body, text="DeepSeek 连接设置", bg=colors["surface"], fg=colors["ink"],
                 font=fonts["title"]).grid(row=0, column=0, sticky="w", padx=20, pady=(18, 12))
        tk.Label(body, text="API 密钥（仅当前会话；也可设置 DEEPSEEK_API_KEY 环境变量）",
                 bg=colors["surface"], fg=colors["muted"], font=fonts["small"]).grid(
                     row=1, column=0, sticky="w", padx=20)
        self.key_entry = tk.Entry(body, textvariable=self.key_var, show="•", font=fonts["body"])
        ui_manager.style_entry(self.key_entry)
        self.key_entry.grid(row=2, column=0, sticky="ew", padx=20, pady=(5, 14), ipady=7)
        tk.Label(body, text="模型（可输入其他模型名称）", bg=colors["surface"],
                 fg=colors["muted"], font=fonts["small"]).grid(row=3, column=0, sticky="w", padx=20)
        self.model_entry = ttk.Combobox(body, textvariable=self.model_var,
                                         values=("deepseek-flash", "deepseek-v4-pro"), state="normal",
                                         font=fonts["body"])
        self.model_entry.grid(row=4, column=0, sticky="ew", padx=20, pady=(5, 14), ipady=5)
        actions = tk.Frame(body, bg=colors["surface"])
        actions.grid(row=5, column=0, sticky="w", padx=20)
        self.apply_button = _button(actions, ui_manager, "应用设置", self.apply)
        self.apply_button.pack(side="left", padx=(0, 10))
        self.test_button = _button(actions, ui_manager, "测试连接", self.test_connection, "neutral", "soft")
        self.test_button.pack(side="left")
        self.status_label = tk.Label(body, textvariable=self.status_var, bg=colors["surface"], fg=colors["muted"],
                 font=fonts["small"], wraplength=500, justify="left", anchor="w")
        self.status_label.grid(
                     row=6, column=0, sticky="ew", padx=20, pady=(16, 18))
        ui_manager.register_scalable(self.window,
                                     apply_callback=lambda zoom: self.status_label.configure(
                                         wraplength=max(360, int(self.window.winfo_width() - 100))))

    def _form_config(self):
        old = self.context.ai_service.config
        return DeepSeekConfig(api_key=self.key_var.get().strip(), model=self.model_var.get().strip(),
                              timeout=old.timeout, max_tokens=old.max_tokens)

    def apply(self):
        if self.task_runner.busy:
            return
        config = self._form_config()
        try:
            self.context.ai_service.configure(config.api_key, config.model)
            self.context.storage.set_setting("deepseek_model", config.model)
        except (ValueError, DeepSeekError):
            self.status_var.set("设置无效，请检查模型名称与密钥。")
        except Exception:
            self.status_var.set("设置已应用到当前会话，但模型保存失败，请检查本地数据库。")
        else:
            self.status_var.set("设置已应用；密钥仅保留在当前会话。" if config.api_key
                                else "模型已应用；当前会话没有 API 密钥，生成分析前请填写密钥。")

    def test_connection(self):
        if self.task_runner.busy:
            return
        config = self._form_config()
        if not config.api_key or not config.model:
            self.status_var.set("请填写 API 密钥和模型名称后再测试。")
            return
        self.status_var.set("正在测试连接；此操作会产生一次小额 API 费用…")
        self.test_button.configure(state="disabled")
        self.apply_button.configure(state="disabled")
        self.task_runner.run(lambda: DeepSeekClient(config).test_connection(),
                             self._test_success, self._test_error)

    def _test_success(self, model):
        self.test_button.configure(state="normal")
        self.apply_button.configure(state="normal")
        self.status_var.set(f"连接成功，服务模型：{model}。")

    def _test_error(self, error):
        self.test_button.configure(state="normal")
        self.apply_button.configure(state="normal")
        self.status_var.set(str(error) if isinstance(error, DeepSeekError)
                            else "连接测试失败，请检查网络和设置后重试。")


class AIAnalysisWindow:
    def __init__(self, parent, context, ui_manager, snapshot_provider):
        self.context = context
        self.ui_manager = ui_manager
        self.snapshot_provider = snapshot_provider
        self.window = ui_manager.create_window(
            parent, "DeepSeek AI 分析", (1000, 730), (760, 560), resizable=True,
        )
        self.task_runner = WindowTaskRunner(self.window)
        self.settings_dialog = None
        self.current_record = None
        self._report_text = ""
        colors = ui_manager.colors
        fonts = ui_manager.fonts_for(self.window)
        self.status_var = tk.StringVar(value="AI 建议仅供人工复核，不会修改检测记录或审批状态。")
        self.freshness_var = tk.StringVar(value="")
        self.count_var = tk.StringVar(value="")

        outer = tk.Frame(self.window, bg=colors["bg"])
        outer.pack(fill="both", expand=True, padx=22, pady=22)
        outer.grid_columnconfigure(0, weight=1)
        outer.grid_rowconfigure(2, weight=1)
        head = tk.Frame(outer, bg=colors["bg"])
        head.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        head.grid_columnconfigure(0, weight=1)
        tk.Label(head, text="DeepSeek 辅助分析", bg=colors["bg"], fg=colors["ink"],
                 font=fonts["title"]).grid(row=0, column=0, sticky="w")
        tk.Label(head, text="仅发送业务摘要，不上传图片。AI 建议需要人工核实。",
                 bg=colors["bg"], fg=colors["muted"], font=fonts["small"]).grid(
                     row=1, column=0, sticky="w", pady=(5, 0))
        actions = tk.Frame(outer, bg=colors["bg"])
        actions.grid(row=1, column=0, sticky="ew", pady=(0, 14))
        self.generate_button = _button(actions, ui_manager, "生成 AI 分析", self.generate)
        self.generate_button.pack(side="left", padx=(0, 9))
        self.history_button = _button(actions, ui_manager, "读取上次分析", self.load_last, "neutral", "soft")
        self.history_button.pack(side="left", padx=(0, 9))
        _button(actions, ui_manager, "DeepSeek 设置", self.open_settings, "neutral", "soft").pack(
            side="left", padx=(0, 9))
        _button(actions, ui_manager, "导出 TXT", self.export_txt, "neutral", "ghost").pack(side="left")
        report_frame = tk.Frame(outer, **ui_manager.card_style("default"))
        report_frame.grid(row=2, column=0, sticky="nsew")
        report_frame.grid_columnconfigure(0, weight=1)
        report_frame.grid_rowconfigure(0, weight=1)
        self.report = tk.Text(report_frame, wrap="word", state="disabled", bg=colors["surface"],
                              fg=colors["ink"], font=fonts["body"], relief="flat", padx=18, pady=18)
        scroll = ttk.Scrollbar(report_frame, orient="vertical", command=self.report.yview)
        self.report.configure(yscrollcommand=scroll.set)
        self.report.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        tk.Label(outer, textvariable=self.count_var, bg=colors["bg"], fg=colors["muted"],
                 font=fonts["small"], anchor="w").grid(row=3, column=0, sticky="ew", pady=(10, 2))
        tk.Label(outer, textvariable=self.status_var, bg=colors["bg"], fg=colors["ink_soft"],
                 font=fonts["small"], anchor="w", wraplength=900, justify="left").grid(
                     row=4, column=0, sticky="ew")
        tk.Label(outer, textvariable=self.freshness_var, bg=colors["bg"], fg=colors["warning"],
                 font=fonts["small"], anchor="w", wraplength=900, justify="left").grid(
                     row=5, column=0, sticky="ew")
        self.window.bind("<FocusIn>", self._on_focus, add="+")
        ui_manager.register_scalable(self.window)
        self._show_current_counts()
        self.load_last()

    def _show_current_counts(self):
        try:
            snapshot = self.snapshot_provider()
        except Exception:
            self.count_var.set("当前业务摘要读取失败")
            return
        self.count_var.set(self._counts(snapshot))

    @staticmethod
    def _counts(snapshot):
        return (f"检测记录共 {snapshot.get('total_records', 0)} 条；"
                f"发送 {len(snapshot.get('inspections', []))} 条摘要；"
                f"省略 {snapshot.get('omitted_records', 0)} 条；"
                f"候选方案 {len(snapshot.get('plans', []))} 项。")

    def open_settings(self):
        if self.settings_dialog and self.settings_dialog.window.winfo_exists():
            self.settings_dialog.window.lift()
            return
        self.settings_dialog = DeepSeekSettingsDialog(self.window, self.context, self.ui_manager)

    def generate(self):
        if self.task_runner.busy:
            return
        try:
            snapshot = copy.deepcopy(self.snapshot_provider())
        except Exception:
            self.status_var.set("无法读取当前业务摘要，请稍后重试。")
            return
        self.count_var.set(self._counts(snapshot))
        if not snapshot.get("total_records") or not snapshot.get("inspections"):
            self.status_var.set("当前没有可分析的检测记录，不会发送 API 请求。")
            return
        config = self.context.ai_service.config
        if not config.api_key:
            self.status_var.set("请先在 DeepSeek 设置中配置 API 密钥。")
            return
        self.status_var.set("正在向 DeepSeek 发送业务摘要（不上传图片）；请稍候…")
        self._set_busy(True)
        self.task_runner.run(lambda: self.context.ai_service.analyze(snapshot, config=config),
                             lambda result: self._generation_success(snapshot, result), self._generation_error)

    def _set_busy(self, busy):
        state = "disabled" if busy else "normal"
        self.generate_button.configure(state=state)
        self.history_button.configure(state=state)

    def _generation_success(self, snapshot, result):
        self._set_busy(False)
        try:
            record = self.context.storage.save_ai_analysis(snapshot, result)
            saved = True
        except Exception:
            record = {"snapshot": snapshot, **result}
            saved = False
        if not self._display_record(record):
            if not saved:
                self.status_var.set("分析未保存，且报告格式化失败；请手动重试。")
            return
        if not saved:
            self.status_var.set("分析已生成但未保存；请立即导出 TXT 或稍后重试。")
        else:
            self.status_var.set("分析已保存。")

    def _generation_error(self, error):
        self._set_busy(False)
        self.status_var.set(str(error) if isinstance(error, (DeepSeekError, AnalysisError))
                            else "AI 分析失败，请检查设置和网络后手动重试。")

    def _refresh_freshness(self):
        if not self.current_record:
            self.freshness_var.set("")
            return
        snapshot = self.current_record["snapshot"]
        try:
            changed = self.snapshot_provider().get("fingerprint") != snapshot.get("fingerprint")
        except Exception:
            self.freshness_var.set("无法核对当前数据，请人工确认分析时点。")
            return
        self.freshness_var.set("当前数据已变化，本报告基于生成时的历史快照。" if changed
                               else "报告快照与当前数据一致。")

    def _on_focus(self, event):
        if event.widget is self.window:
            self._refresh_freshness()

    def _display_record(self, record):
        try:
            report_text = format_analysis_report(record)
        except Exception:
            self.status_var.set("报告格式化失败，请稍后重试。")
            return False
        self.current_record = record
        self._report_text = report_text
        self.report.configure(state="normal")
        self.report.delete("1.0", "end")
        self.report.insert("1.0", report_text)
        self.report.configure(state="disabled")
        self.count_var.set(self._counts(record["snapshot"]))
        self._refresh_freshness()
        return True

    def load_last(self):
        if self.task_runner.busy:
            return
        try:
            records = self.context.storage.list_ai_analyses(limit=1)
        except Exception:
            self.status_var.set("读取历史分析失败，请检查本地数据库。")
            return
        if records:
            if self._display_record(records[0]):
                self.status_var.set("已读取上次分析。")
        else:
            self.status_var.set("暂无历史分析。点击“生成 AI 分析”后才会发送请求。")

    def export_txt(self):
        self._refresh_freshness()
        if not self._report_text:
            self.status_var.set("当前没有可导出的分析报告。")
            return
        path = filedialog.asksaveasfilename(parent=self.window, defaultextension=".txt",
                                             filetypes=[("文本文件", "*.txt")], title="导出 AI 分析")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as file:
                file.write(self._report_text)
        except OSError:
            self.status_var.set("导出失败，请选择可写入的位置。")
        else:
            self.status_var.set("报告已导出。")
