import os
import io
import json
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from services.app_context import AppContext
from services.ai_analysis import AIAnalysisService
from services.deepseek_client import DeepSeekConfig
from services.storage import LocalStorage
from ui.decision_ui import DecisionMakerApp
from ui.admin_ui import AdminConsoleApp
from ui.ui_kit import UiManager


class AIIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.storage = LocalStorage(Path(self.directory.name) / "app.db")
        self.addCleanup(self.directory.cleanup)
        self.addCleanup(self.storage.close)

    def test_ai_snapshot_follows_current_budget_and_pending_records_without_issuing_decision(self):
        self.storage.save_inspection({"id": "pending", "severity_level": "高", "severity_score": 90})
        self.storage.save_inspection({"id": "approved", "status": "approved", "severity_level": "高"})
        self.storage.set_setting("monthly_budget", 10)
        app = DecisionMakerApp(SimpleNamespace(context=SimpleNamespace(storage=self.storage)))
        snapshot = app._create_ai_snapshot()
        self.assertEqual([row["id"] for row in snapshot["inspections"]], ["pending"])
        self.assertEqual(snapshot["monthly_budget"], 10)
        self.assertEqual(snapshot["plans"], [])
        self.assertEqual(self.storage.list_decisions(), [])
        self.storage.set_setting("monthly_budget", 500)
        updated = app._create_ai_snapshot()
        self.assertNotEqual(updated["fingerprint"], snapshot["fingerprint"])
        self.assertIn("方案-001", [row["plan_id"] for row in updated["plans"]])
        self.assertEqual(len(self.storage.list_inspections(status="new")), 1)

    def test_saved_model_used_without_saving_environment_key(self):
        self.storage.set_setting("deepseek_model", "saved-model")
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "environment-key", "DEEPSEEK_MODEL": ""}), \
                patch("services.app_context.LocalStorage", return_value=self.storage):
            context = AppContext.create_default()
        self.assertEqual(context.ai_service.config.model, "saved-model")
        self.assertEqual(context.ai_service.config.api_key, "environment-key")
        self.assertIsNone(self.storage.get_setting("deepseek_api_key"))

    def test_settings_to_report_and_export_through_real_widgets_and_mock_http(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"Tk display unavailable: {exc}")
        self.addCleanup(root.destroy)
        root.withdraw()
        errors = []
        root.report_callback_exception = lambda *args: errors.append(args)
        manager = UiManager(root)
        context = SimpleNamespace(storage=self.storage, ai_service=AIAnalysisService(DeepSeekConfig()))
        parent = SimpleNamespace(root=root, context=context, ui_manager=manager)
        admin = AdminConsoleApp(parent)
        admin.adminUI = root
        admin._open_ai_settings()
        settings = admin._ai_settings_dialog
        settings.window.withdraw()
        settings.key_var.set("test-key")
        settings.model_var.set("deepseek-flash")
        settings.apply()
        self.assertEqual(context.ai_service.config.api_key, "test-key")
        settings.window.destroy()
        self.storage.save_inspection({"id": "I1", "severity_level": "高", "severity_score": 86})
        decision = DecisionMakerApp(parent)
        decision.decisionUI = root
        decision._open_ai_analysis()
        window = decision._ai_analysis_window
        window.window.withdraw()
        answer = {"summary": "补充现场复核。", "recommended_plan_id": "方案-001",
                  "plan_comparisons": [{"plan_id": "方案-001", "reason": "优先处置。"}],
                  "inspection_findings": [{"inspection_id": "I1", "observation": "待处理记录。",
                                            "suggestion": "现场复核。"}], "missing_information": ["现场尺寸"]}
        response = {"model": "deepseek-flash", "choices": [{"message": {"content": json.dumps(answer)},
                                                              "finish_reason": "stop"}],
                    "usage": {"total_tokens": 150}}
        with patch("services.deepseek_client.urlopen", return_value=io.BytesIO(json.dumps(response).encode())):
            window.generate()
            deadline = time.monotonic() + 4
            while window.current_record is None and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
        self.assertIsNotNone(window.current_record, window.status_var.get())
        self.assertEqual(len(self.storage.list_ai_analyses()), 1)
        self.assertEqual(self.storage.list_inspections()[0]["status"], "new")
        self.assertEqual(self.storage.list_decisions(), [])
        export_path = Path(self.directory.name) / "report.txt"
        with patch("ui.ai_assistant.filedialog.asksaveasfilename", return_value=str(export_path)):
            window.export_txt()
        self.assertIn("补充现场复核", export_path.read_text(encoding="utf-8"))
        self.assertNotIn("test-key", export_path.read_text(encoding="utf-8"))
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
