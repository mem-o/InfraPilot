import ast
import unittest
from pathlib import Path


class PackagingSpecTests(unittest.TestCase):
    def test_packaging_requires_project_conda_environment(self):
        spec_path = Path(__file__).resolve().parents[1] / "CivilEngSystem.spec"
        spec_tree = ast.parse(spec_path.read_text(encoding="utf-8"))
        required_env_assignment = next(
            node
            for node in spec_tree.body
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == "REQUIRED_BUILD_ENV_NAME" for target in node.targets)
        )
        required_env = required_env_assignment.value.value
        guard_call_exists = any(
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Name)
            and node.value.func.id == "ensure_expected_build_environment"
            for node in spec_tree.body
        )

        self.assertEqual(required_env, "CivilEngSystem")
        self.assertTrue(guard_call_exists)

    def test_ultralytics_tracker_modules_are_excluded_from_collection(self):
        spec_path = Path(__file__).resolve().parents[1] / "CivilEngSystem.spec"
        spec_tree = ast.parse(spec_path.read_text(encoding="utf-8"))
        filter_function = next(
            node
            for node in spec_tree.body
            if isinstance(node, ast.FunctionDef) and node.name == "should_collect_ultralytics_module"
        )
        namespace = {}
        exec(compile(ast.Module(body=[filter_function], type_ignores=[]), str(spec_path), "exec"), namespace)

        should_collect = namespace["should_collect_ultralytics_module"]

        self.assertFalse(should_collect("ultralytics.trackers"))
        self.assertFalse(should_collect("ultralytics.trackers.byte_tracker"))
        self.assertTrue(should_collect("ultralytics.models.yolo"))

    def test_ultralytics_trackers_are_excluded_from_analysis(self):
        spec_path = Path(__file__).resolve().parents[1] / "CivilEngSystem.spec"
        spec_tree = ast.parse(spec_path.read_text(encoding="utf-8"))
        excludes_assignment = next(
            node
            for node in spec_tree.body
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == "ULTRALYTICS_TRACKER_EXCLUDES" for target in node.targets)
        )
        excluded_modules = {item.value for item in excludes_assignment.value.elts}

        self.assertIn("ultralytics.trackers", excluded_modules)
        self.assertIn("ultralytics.trackers.utils.matching", excluded_modules)

    def test_qt_bindings_are_excluded_from_analysis(self):
        spec_path = Path(__file__).resolve().parents[1] / "CivilEngSystem.spec"
        spec_tree = ast.parse(spec_path.read_text(encoding="utf-8"))
        excludes_assignment = next(
            node
            for node in spec_tree.body
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == "QT_BINDING_EXCLUDES" for target in node.targets)
        )
        excluded_modules = {item.value for item in excludes_assignment.value.elts}

        self.assertIn("PyQt5", excluded_modules)
        self.assertIn("PySide6", excluded_modules)

    def test_unrelated_base_environment_packages_are_excluded_from_analysis(self):
        spec_path = Path(__file__).resolve().parents[1] / "CivilEngSystem.spec"
        spec_tree = ast.parse(spec_path.read_text(encoding="utf-8"))
        excludes_assignment = next(
            node
            for node in spec_tree.body
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == "BASE_ENVIRONMENT_EXCLUDES" for target in node.targets)
        )
        excluded_modules = {item.value for item in excludes_assignment.value.elts}

        for module_name in ("IPython", "jupyterlab", "notebook", "bokeh", "panel", "skimage", "astropy"):
            self.assertIn(module_name, excluded_modules)


if __name__ == "__main__":
    unittest.main()
