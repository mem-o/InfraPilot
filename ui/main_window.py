import tkinter as tk

from services.app_context import AppContext
from ui.ui_kit import UiManager


class CivilEngineeringDetectionApp:
    def __init__(self, root, context=None):
        self.root = root
        self.context = context or AppContext.create_default()
        self.ui_manager = UiManager(root)
        self.ui_manager.setup_root(
            title="桥路慧检——基于视觉识别与振动频谱分析的土木设施智能检测平台",
            base_size=(1200, 860),
            min_size=(980, 720),
        )

        self.admin_app = None
        self.decision_app = None
        self.inspector_app = None

        self.role_desc_labels = []
        self.role_action_buttons = []
        self.role_cards = []
        self.status_badges = []
        self.role_floating_buttons = []

        self._create_main_components()
        self.ui_manager.register_scalable(self.root, apply_callback=self._apply_root_scale)

    def _create_main_components(self):
        colors = self.ui_manager.colors
        fonts = self.ui_manager.fonts_for(self.root)

        self.root.grid_rowconfigure(0, weight=1)
        self.root.grid_columnconfigure(0, weight=1)

        self.main_container = tk.Frame(self.root, bg=colors["bg"])
        self.main_container.grid(row=0, column=0, sticky="nsew")
        self.main_container.grid_rowconfigure(1, weight=1)
        self.main_container.grid_columnconfigure(0, weight=1)

        self.hero_shell = tk.Frame(self.main_container, bg=colors["shadow"])
        self.hero_shell.grid(row=0, column=0, sticky="ew", padx=26, pady=(24, 16))
        self.hero_shell.grid_columnconfigure(0, weight=1)

        self.hero_card = tk.Frame(self.hero_shell, **self.ui_manager.card_style("default"))
        self.hero_card.grid(row=0, column=0, sticky="ew", padx=(0, 4), pady=(0, 4))
        self.hero_card.grid_columnconfigure(0, weight=1)

        accent_bar = tk.Frame(self.hero_card, bg=colors["glow"], height=4)
        accent_bar.grid(row=0, column=0, sticky="ew")

        self.hero_title = tk.Label(
            self.hero_card,
            text="桥路慧检\n基于视觉识别与振动频谱分析的土木设施智能检测平台",
            bg=colors["surface"],
            fg=colors["ink"],
            font=fonts["hero"],
            anchor="w",
            justify="left",
        )
        self.hero_title.grid(row=1, column=0, sticky="ew", padx=22, pady=(18, 0))

        self.hero_subtitle = tk.Label(
            self.hero_card,
            text="面向道路、桥梁、索力与养护决策场景的一体化智能检测平台，集成视觉识别、频谱分析与业务工作区协同能力。",
            bg=colors["surface"],
            fg=colors["muted"],
            font=fonts["body"],
            justify="left",
            anchor="w",
        )
        self.hero_subtitle.grid(row=2, column=0, sticky="ew", padx=22, pady=(10, 16))

        divider = tk.Frame(self.hero_card, bg=colors["border"], height=1)
        divider.grid(row=3, column=0, sticky="ew", padx=22, pady=(0, 22))

        self.role_section = tk.Frame(self.main_container, bg=colors["bg"])
        self.role_section.grid(row=1, column=0, sticky="nsew", padx=26, pady=(0, 18))
        self.role_section.grid_rowconfigure(1, weight=1)
        self.role_section.grid_columnconfigure(0, weight=1)

        section_head = tk.Frame(self.role_section, bg=colors["bg"])
        section_head.grid(row=0, column=0, sticky="ew", pady=(2, 14))
        section_head.grid_columnconfigure(0, weight=1)

        self.section_title = tk.Label(
            section_head,
            text="工作入口总览",
            bg=colors["bg"],
            fg=colors["ink"],
            font=fonts["title"],
            anchor="w",
        )
        self.section_title.grid(row=0, column=0, sticky="w")

        self.role_grid = tk.Frame(self.role_section, bg=colors["bg"])
        self.role_grid.grid(row=1, column=0, sticky="nsew")
        for row in range(2):
            self.role_grid.grid_rowconfigure(row, weight=1, uniform="role-row")
        for col in range(2):
            self.role_grid.grid_columnconfigure(col, weight=1, uniform="role-col")

        cards = [
            ("01", "决策", "决策者仪表盘", "风险预警、方案对比与本地决策下发", "primary", self._open_decision_window),
            ("02", "管理", "管理员控制台", "本地能力清单、预算阈值设置与运行状态监控", "neutral", self._open_admin_window),
            ("03", "现场", "检测人员工作台", "采集、预览、现场检测与记录导出的一体化操作台", "success", self._open_inspector_window),
            (
                "04",
                "工程",
                "工程师分析平台",
                "桥梁、隧道、索力与道路算法模块的统一入口",
                "warning",
                self._open_engineer_window,
            ),
        ]

        for idx, (_code, _tag, title, desc, accent, command) in enumerate(cards):
            row, col = divmod(idx, 2)
            self._build_role_card(self.role_grid, row, col, title, desc, accent, command)

    def _build_role_card(self, parent, row, column, title, desc, accent, command):
        colors = self.ui_manager.colors
        fonts = self.ui_manager.fonts_for(self.root)

        shell = tk.Frame(parent, bg=colors["shadow"])
        shell.grid(row=row, column=column, sticky="nsew", padx=10, pady=10)
        shell.grid_columnconfigure(0, weight=1)
        shell.grid_rowconfigure(0, weight=1)

        card = tk.Frame(shell, **self.ui_manager.card_style("default", accent))
        card.grid(row=0, column=0, sticky="nsew", padx=(0, 4), pady=(0, 4))
        card.grid_rowconfigure(3, weight=1)
        card.grid_columnconfigure(0, weight=1)
        self.role_cards.append(card)

        accent_line = tk.Frame(card, bg=self.ui_manager._tone(accent)["border"], height=4)
        accent_line.grid(row=0, column=0, sticky="ew")

        title_label = tk.Label(
            card,
            text=title,
            bg=colors["surface"],
            fg=colors["ink"],
            font=fonts["title"],
            anchor="w",
            justify="left",
        )
        title_label.grid(row=1, column=0, sticky="ew", padx=20, pady=(18, 0))

        desc_label = tk.Label(
            card,
            text=desc,
            bg=colors["surface"],
            fg=colors["muted"],
            font=fonts["body"],
            anchor="nw",
            justify="left",
        )
        desc_label.grid(row=2, column=0, sticky="nsew", padx=20, pady=(8, 12))
        self.role_desc_labels.append(desc_label)

        action_row = tk.Frame(card, bg=colors["surface"])
        action_row.grid(row=3, column=0, sticky="new", padx=20, pady=(6, 18))
        action_row.grid_columnconfigure(0, weight=1)

        tone = accent if accent != "neutral" else "neutral"
        action_button = tk.Button(
            card,
            text="进入工作区",
            command=command,
            font=fonts["button"],
            anchor="center",
            justify="center",
            takefocus=0,
        )
        self.ui_manager.style_button(action_button, tone, "solid")
        self.role_action_buttons.append(action_button)
        self.role_floating_buttons.append((action_button, card))
        self._position_workspace_button(action_button, card)
        card.bind("<Configure>", lambda _event, target=action_button, host=card: self._position_workspace_button(target, host), add="+")

        self.ui_manager.bind_hover(card, accent, related_widgets=[title_label, desc_label, action_row])

    def _apply_root_scale(self, zoom: float):
        pad_x = self.ui_manager.space(zoom, 20, 16)
        pad_y = self.ui_manager.space(zoom, 12, 10)
        self.hero_subtitle.config(wraplength=max(620, int(self.root.winfo_width() * 0.72)))
        for label in self.role_desc_labels:
            label.config(wraplength=max(240, int(self.root.winfo_width() * 0.22)))
        for button, card in self.role_floating_buttons:
            button.config(padx=pad_x, pady=pad_y)
            self._position_workspace_button(button, card)

    def _position_workspace_button(self, button, card):
        zoom = self.ui_manager.current_zoom(self.root)
        offset_x = self.ui_manager.space(zoom, 18, 14)
        offset_y = self.ui_manager.space(zoom, 34, 26)
        button.place(relx=1.0, rely=1.0, anchor="se", x=-offset_x, y=-offset_y)

    def _open_decision_window(self):
        if self.decision_app is None:
            from ui.decision_ui import DecisionMakerApp

            self.decision_app = DecisionMakerApp(self)
        self.decision_app.openDecisionWindow()

    def _open_admin_window(self):
        if self.admin_app is None:
            from ui.admin_ui import AdminConsoleApp

            self.admin_app = AdminConsoleApp(self)
        self.admin_app.openAdminWindow()

    def _open_inspector_window(self):
        if self.inspector_app is None:
            from ui.inspector_ui import InspectorApp

            self.inspector_app = InspectorApp(self)
        self.inspector_app.openInspectorWindow()

    def _open_engineer_window(self):
        from ui.engineer_ui import EngineerApp

        EngineerApp.createEngineerMainPage(self, self.ui_manager)


if __name__ == "__main__":
    import ttkbootstrap as ttk

    context = AppContext.create_default()
    root = ttk.Window(themename="litera")
    app = CivilEngineeringDetectionApp(root, context=context)
    root.protocol("WM_DELETE_WINDOW", lambda: (context.close(), root.destroy()))
    root.mainloop()
