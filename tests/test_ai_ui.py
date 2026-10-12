import threading
import time
import tkinter as tk
import unittest
from unittest.mock import patch

from services.deepseek_client import DeepSeekConfig
from services.ai_analysis import AnalysisError
from ui.ai_assistant import AIAnalysisWindow, DeepSeekSettingsDialog
from ui.ui_kit import UiManager


SNAPSHOT = {"monthly_budget": 500, "risk_threshold": 60, "total_records": 1,
            "omitted_records": 0, "inspections": [{"id": "I1"}], "plans": [],
            "fingerprint": "old"}
RESULT = {"analysis": {"summary": "现场复核"}, "model": "deepseek-flash",
          "usage": {}, "created_at": "2026-09-22 10:00:00"}


class Storage:
    def __init__(self):
        self.settings = {}
        self.saved = []
        self.fail_save = False

    def set_setting(self, key, value):
        self.settings[key] = value

    def list_ai_analyses(self, limit=1):
        return self.saved[-limit:]

    def save_ai_analysis(self, snapshot, result):
        if self.fail_save:
            raise OSError("private database path")
        record = {"id": len(self.saved) + 1, "snapshot": snapshot, **result}
        self.saved.append(record)
        return record


class Service:
    def __init__(self):
        self.config = DeepSeekConfig(api_key="", model="deepseek-flash")
        self.release = threading.Event()
        self.calls = []

    def configure(self, api_key, model):
        self.config = DeepSeekConfig(api_key=api_key, model=model)

    def analyze(self, snapshot, *, config=None):
        self.calls.append((snapshot, config))
        self.release.wait(2)
        return RESULT


class Context:
    def __init__(self):
        self.ai_service = Service()
        self.storage = Storage()


class AIUITests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.ui = UiManager(self.root)
        self.context = Context()

    def tearDown(self):
        self.context.ai_service.release.set()
        self.root.destroy()

    def pump_until(self, predicate):
        deadline = time.time() + 2
        while time.time() < deadline and not predicate():
            self.root.update()
            time.sleep(0.01)
        self.assertTrue(predicate())

    def test_settings_persist_model_only_and_mask_key(self):
        dialog = DeepSeekSettingsDialog(self.root, self.context, self.ui)
        self.assertEqual(dialog.key_entry.cget("show"), "•")
        self.assertIn("deepseek-v4-pro", dialog.model_entry.cget("values"))
        dialog.key_var.set("session-secret")
        dialog.model_var.set("deepseek-reasoner")
        dialog.apply()
        self.assertEqual(self.context.ai_service.config.api_key, "session-secret")
        self.assertEqual(self.context.storage.settings, {"deepseek_model": "deepseek-reasoner"})

    def test_connection_uses_current_form_config_without_persisting_key(self):
        dialog = DeepSeekSettingsDialog(self.root, self.context, self.ui)
        dialog.key_var.set("testing-secret")
        with patch("ui.ai_assistant.DeepSeekClient.test_connection", return_value="served"):
            dialog.test_connection()
            self.pump_until(lambda: not dialog.task_runner.busy)
        self.assertIn("成功", dialog.status_var.get())
        self.assertEqual(self.context.storage.settings, {})

    def test_generation_uses_fixed_snapshot_and_shows_stale_result(self):
        self.context.ai_service.configure("session-key", "deepseek-flash")
        current = dict(SNAPSHOT)
        window = AIAnalysisWindow(self.root, self.context, self.ui, lambda: dict(current))
        with patch("ui.ai_assistant.format_analysis_report", return_value="AI 报告"):
            window.generate()
            self.pump_until(lambda: bool(self.context.ai_service.calls))
            current["fingerprint"] = "new"
            self.context.ai_service.release.set()
            self.pump_until(lambda: not window.task_runner.busy)
        self.assertEqual(self.context.ai_service.calls[0][0]["fingerprint"], "old")
        self.assertIn("AI 报告", window.report.get("1.0", "end"))
        self.assertIn("已变化", window.freshness_var.get())
        self.assertEqual(len(self.context.storage.saved), 1)

    def test_save_failure_keeps_report_and_discloses_unsaved_status(self):
        self.context.ai_service.configure("session-key", "deepseek-flash")
        self.context.storage.fail_save = True
        window = AIAnalysisWindow(self.root, self.context, self.ui, lambda: dict(SNAPSHOT))
        with patch("ui.ai_assistant.format_analysis_report", return_value="AI 报告"):
            window.generate()
            self.context.ai_service.release.set()
            self.pump_until(lambda: not window.task_runner.busy)
        self.assertIn("AI 报告", window.report.get("1.0", "end"))
        self.assertIn("未保存", window.status_var.get())
        self.assertNotIn("private", window.status_var.get())

    def test_freshness_rechecks_after_report_was_displayed(self):
        current = dict(SNAPSHOT)
        self.context.storage.saved.append({"id": 1, "snapshot": dict(SNAPSHOT), **RESULT})
        with patch("ui.ai_assistant.format_analysis_report", return_value="AI 报告"):
            window = AIAnalysisWindow(self.root, self.context, self.ui, lambda: dict(current))
            current["fingerprint"] = "new"
            window.window.event_generate("<FocusIn>")
            self.root.update()
        self.assertIn("已变化", window.freshness_var.get())
        self.assertIn("已读取", window.status_var.get())

    def test_empty_snapshot_never_starts_paid_request(self):
        empty = dict(SNAPSHOT, total_records=0, inspections=[])
        window = AIAnalysisWindow(self.root, self.context, self.ui, lambda: empty)
        window.generate()
        self.assertEqual(self.context.ai_service.calls, [])
        self.assertIn("记录", window.status_var.get())

    def test_analysis_validation_message_is_shown_safely(self):
        window = AIAnalysisWindow(self.root, self.context, self.ui, lambda: dict(SNAPSHOT))
        window._generation_error(AnalysisError("模型返回了未知方案，请重试。"))
        self.assertIn("未知方案", window.status_var.get())

    def test_invalid_historical_report_keeps_existing_text_and_failure_status(self):
        window = AIAnalysisWindow(self.root, self.context, self.ui, lambda: dict(SNAPSHOT))
        with patch("ui.ai_assistant.format_analysis_report", return_value="先前报告"):
            window._display_record({"snapshot": dict(SNAPSHOT), **RESULT})
        self.context.storage.saved.append({"id": 2, "snapshot": dict(SNAPSHOT), **RESULT})
        with patch("ui.ai_assistant.format_analysis_report", side_effect=ValueError("private upstream")):
            window.load_last()
        self.assertIn("先前报告", window.report.get("1.0", "end"))
        self.assertIn("格式", window.status_var.get())
        self.assertNotIn("private", window.status_var.get())


if __name__ == "__main__":
    unittest.main()
