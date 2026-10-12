import tkinter as tk
from tkinter import messagebox

from ui.ui_kit import UiManager
from ui.window_navigation import close_window_and_focus_parent


class EngineerApp:
    @staticmethod
    def _get_ui_manager(parent_app):
        if parent_app is not None and hasattr(parent_app, "ui_manager"):
            return parent_app.ui_manager

        owner = tk._default_root if tk._default_root is not None else tk.Tk()
        return UiManager(owner)

    @staticmethod
    def createEngineerMainPage(parentApp, ui_manager=None):
        ui_manager = ui_manager or EngineerApp._get_ui_manager(parentApp)
        owner = parentApp.root if parentApp is not None and hasattr(parentApp, "root") else tk._default_root
        detection_service = getattr(getattr(parentApp, "context", None), "detection_service", None)

        window = ui_manager.create_window(
            owner,
            "工程师分析平台",
            base_size=(1080, 760),
            min_size=(940, 680),
            resizable=True,
        )
        window.lift()
        window.focus_force()
        window.protocol("WM_DELETE_WINDOW", lambda: close_window_and_focus_parent(window, owner))

        colors = ui_manager.colors
        fonts = ui_manager.fonts_for(window)
        action_buttons = []
        desc_labels = []

        window.grid_rowconfigure(1, weight=1)
        window.grid_columnconfigure(0, weight=1)

        hero_shell = tk.Frame(window, bg=colors["shadow"])
        hero_shell.grid(row=0, column=0, sticky="ew", padx=24, pady=(24, 14))
        hero_shell.grid_columnconfigure(0, weight=1)

        hero = tk.Frame(hero_shell, **ui_manager.card_style("default"))
        hero.grid(row=0, column=0, sticky="ew", padx=(0, 4), pady=(0, 4))
        hero.grid_columnconfigure(0, weight=1)

        tk.Frame(hero, bg=colors["glow"], height=4).grid(row=0, column=0, sticky="ew")

        tk.Label(
            hero,
            text="工程师分析平台",
            bg=colors["surface"],
            fg=colors["ink"],
            font=fonts["hero"],
            anchor="w",
        ).grid(row=1, column=0, sticky="ew", padx=20, pady=(18, 0))

        intro = tk.Label(
            hero,
            text="面向桥梁、隧道、索力与道路场景的统一分析入口，集成识别、诊断与结果查看能力。",
            bg=colors["surface"],
            fg=colors["muted"],
            font=fonts["body"],
            anchor="w",
            justify="left",
        )
        intro.grid(row=2, column=0, sticky="ew", padx=20, pady=(8, 18))

        content = tk.Frame(window, bg=colors["bg"])
        content.grid(row=1, column=0, sticky="nsew", padx=24, pady=(0, 24))
        content.grid_rowconfigure(0, weight=1)
        content.grid_columnconfigure(0, weight=1)

        grid = tk.Frame(content, bg=colors["bg"])
        grid.grid(row=0, column=0, sticky="nsew")
        for row in range(2):
            grid.grid_rowconfigure(row, weight=1, uniform="engineer-row")
        for col in range(2):
            grid.grid_columnconfigure(col, weight=1, uniform="engineer-col")

        modules = [
            ("01", "桥梁", "桥梁识别", "桥梁裂缝、锈蚀、掉块识别与结果可视化。", "warning",
             lambda: EngineerApp._open_bridge(window, ui_manager, detection_service)),
            ("02", "隧道", "隧道识别", "当前单机版未接入隧道识别能力。", "neutral",
             lambda: EngineerApp._open_tunnel(window)),
            ("03", "索力", "索力识别", "视频点选、分解与频谱分析一体化页面。", "primary",
             lambda: EngineerApp._open_cable(window, ui_manager)),
            ("04", "道路", "道路识别", "道路裂缝、坑槽与破损检测的统一分析工作区。", "success",
             lambda: EngineerApp._open_road(window, ui_manager, detection_service)),
        ]

        for idx, (_code, _tag, title, desc, kind, command) in enumerate(modules):
            row, col = divmod(idx, 2)
            shell = tk.Frame(grid, bg=colors["shadow"])
            shell.grid(row=row, column=col, sticky="nsew", padx=10, pady=10)
            shell.grid_rowconfigure(0, weight=1)
            shell.grid_columnconfigure(0, weight=1)

            card = tk.Frame(shell, **ui_manager.card_style("default", kind))
            card.grid(row=0, column=0, sticky="nsew", padx=(0, 4), pady=(0, 4))
            card.grid_rowconfigure(2, weight=1)
            card.grid_columnconfigure(0, weight=1)

            tk.Frame(card, bg=ui_manager._tone(kind)["border"], height=4).grid(row=0, column=0, sticky="ew")

            title_label = tk.Label(
                card,
                text=title,
                bg=colors["surface"],
                fg=colors["ink"],
                font=fonts["title"],
                anchor="w",
                justify="left",
            )
            title_label.grid(row=1, column=0, sticky="ew", padx=18, pady=(18, 0))

            desc_label = tk.Label(
                card,
                text=desc,
                bg=colors["surface"],
                fg=colors["muted"],
                font=fonts["body"],
                anchor="nw",
                justify="left",
            )
            desc_label.grid(row=2, column=0, sticky="nsew", padx=18, pady=(8, 12))
            desc_labels.append(desc_label)

            button = tk.Button(card, text="进入模块", command=command, font=fonts["button"])
            ui_manager.style_button(button, kind if kind != "neutral" else "neutral", "soft" if kind == "neutral" else "solid")
            button.grid(row=3, column=0, sticky="ew", padx=18, pady=(0, 18))
            action_buttons.append(button)

            ui_manager.bind_hover(card, kind, related_widgets=[title_label, desc_label])

        footer = tk.Frame(window, **ui_manager.card_style("shell"))
        footer.grid(row=2, column=0, sticky="ew", padx=24, pady=(0, 18))
        footer.grid_columnconfigure(0, weight=1)

        close_button = tk.Button(
            footer,
            text="返回主界面",
            command=lambda: close_window_and_focus_parent(window, owner),
            font=fonts["button"],
        )
        ui_manager.style_button(close_button, "neutral", "ghost")
        close_button.grid(row=0, column=1, sticky="e", padx=(0, 14), pady=10)
        action_buttons.append(close_button)

        def apply_scale(zoom):
            wraplength = max(260, int(window.winfo_width() * 0.24))
            pad_x = ui_manager.space(zoom, 18, 12)
            pad_y = ui_manager.space(zoom, 12, 8)
            intro.config(wraplength=max(520, int(window.winfo_width() * 0.70)))
            for label in desc_labels:
                label.config(wraplength=wraplength)
            for button in action_buttons:
                button.config(padx=pad_x, pady=pad_y)

        ui_manager.register_scalable(window, apply_callback=apply_scale)

    @staticmethod
    def _open_bridge(parent_window, ui_manager, detection_service=None):
        from modules.bridge_detector import BridgeDiseaseDetector

        BridgeDiseaseDetector.openDetector(parent_window, ui_manager, detection_service=detection_service)

    @staticmethod
    def _open_cable(parent_window, ui_manager):
        from modules.cable_force import CableForceAnalyzer

        CableForceAnalyzer.openAnalyzer(parent_window, ui_manager)

    @staticmethod
    def _open_road(parent_window, ui_manager, detection_service=None):
        from modules.road_detector import RoadDiseaseDetector

        RoadDiseaseDetector.openDetector(parent_window, ui_manager, detection_service=detection_service)

    @staticmethod
    def _open_tunnel(parent_window):
        messagebox.showinfo("未接入", "隧道识别未纳入当前单机版，当前只接入道路、桥梁与索力模块。", parent=parent_window)
        parent_window.lift()
        parent_window.focus_force()


if __name__ == "__main__":
    root = tk.Tk()
    root.withdraw()

    class DummyParent:
        def __init__(self, root):
            self.root = root

    parent = DummyParent(root)
    parent.ui_manager = UiManager(root)
    EngineerApp.createEngineerMainPage(parent, parent.ui_manager)
    root.mainloop()
