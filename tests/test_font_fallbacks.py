import ast
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
from ui.ui_kit import UiManager

class FontFallbackTests(unittest.TestCase):
    def test_tk_selects_installed_chinese_font(self):
        root = MagicMock()
        with patch("ui.ui_kit.ttk.Style"), patch("ui.ui_kit.tkfont.families", return_value=("DejaVu Sans", "Noto Sans CJK SC", "Noto Sans Mono CJK SC")):
            ui = UiManager(root)
        self.assertEqual(ui._font_specs["body"]["family"], "Noto Sans CJK SC")
        self.assertEqual(ui._font_specs["mono"]["family"], "Noto Sans Mono CJK SC")

    def test_windows_font_preference_preserved(self):
        with patch("ui.ui_kit.ttk.Style"), patch("ui.ui_kit.tkfont.families", return_value=("Microsoft YaHei UI", "Consolas", "Noto Sans CJK SC")):
            ui = UiManager(MagicMock())
        self.assertEqual(ui._font_specs["body"]["family"], "Microsoft YaHei UI")
        self.assertEqual(ui._font_specs["mono"]["family"], "Consolas")

    def test_matplotlib_modules_include_noto(self):
        root = Path(__file__).resolve().parents[1]
        for name in ("modules/bridge_detector.py", "modules/road_detector.py", "modules/cable_force.py", "ui/decision_ui.py", "ui/inspector_ui.py"):
            tree = ast.parse((root / name).read_text())
            values = [ast.literal_eval(node.value) for node in ast.walk(tree) if isinstance(node, ast.Assign) and any(isinstance(t, ast.Subscript) and isinstance(t.slice, ast.Constant) and t.slice.value == "font.sans-serif" for t in node.targets)]
            with self.subTest(module=name):
                self.assertIn("Noto Sans CJK SC", values[0])
