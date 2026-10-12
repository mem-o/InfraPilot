import ast
import unittest
from pathlib import Path


class DetectorViewTests(unittest.TestCase):
    def test_road_and_bridge_views_do_not_set_plot_titles(self):
        root = Path(__file__).resolve().parents[1]
        for module_path in (root / "modules" / "road_detector.py", root / "modules" / "bridge_detector.py"):
            tree = ast.parse(module_path.read_text(encoding="utf-8"))
            set_title_calls = [
                node
                for node in ast.walk(tree)
                if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "set_title"
            ]
            self.assertEqual(set_title_calls, [], f"{module_path.name} should not render small plot titles")


if __name__ == "__main__":
    unittest.main()
