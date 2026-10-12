# main.py
import logging
import tkinter as tk
import matplotlib

# 【必须】按照requirements.txt中的要求安装相关软件包
matplotlib.use('TkAgg')

from services.app_context import AppContext
from ui.main_window import CivilEngineeringDetectionApp


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s"
    )

    import ttkbootstrap as ttk

    root = ttk.Window(themename="litera")
    context = AppContext.create_default()

    # 启动主应用
    app = CivilEngineeringDetectionApp(root, context=context)

    def close_app():
        context.close()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close_app)

    # 进入主循环
    try:
        root.mainloop()
    except KeyboardInterrupt:
        # 允许在控制台中断程序时静默退出，避免显示误导性的 traceback
        close_app()
