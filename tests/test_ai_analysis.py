import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services import ai_analysis
from services.storage import LocalStorage


def example_snapshot():
    return ai_analysis.build_analysis_snapshot(
        [{"id": "I1", "scene_type": "桥梁", "defect_count": 1,
          "max_confidence": 0.31, "avg_confidence": 0.31,
          "severity_score": 86, "severity_level": "高", "dominant_label": "裂缝",
          "labels_json": '{"裂缝": 1}', "status": "new", "created_at": "2026-09-22 10:00:00",
          "source_path": "C:/private/photo.jpg", "file_name": "private.jpg"}],
        [{"plan_id": "方案-001", "plan_name": "应急处治", "estimated_cost": 115,
          "risk_reduction": 37, "priority": 1, "linked_inspection_ids": ["I1"]}],
        500, 60,
    )


def example_analysis():
    return {"summary": "建议现场复核。", "recommended_plan_id": "方案-001",
            "plan_comparisons": [{"plan_id": "方案-001", "reason": "优先处理待复核记录。"}],
            "inspection_findings": [{"inspection_id": "I1", "observation": "识别到疑似裂缝。",
                                     "suggestion": "补充现场测量。"}],
            "missing_information": ["裂缝宽度"]}


class AnalysisTests(unittest.TestCase):
    def test_snapshot_uses_allowlisted_fields_without_changing_records(self):
        snapshot = example_snapshot()
        encoded = json.dumps(snapshot, ensure_ascii=False)
        self.assertNotIn("private", encoded)
        self.assertEqual(snapshot["inspections"][0]["max_confidence"], 0.31)
        self.assertEqual(snapshot["inspections"][0]["severity_score"], 86)
        self.assertEqual(snapshot["monthly_budget"], 500)

    def test_snapshot_limits_detail_and_fingerprints_omitted_records(self):
        rows = [{"id": str(i), "severity_level": "低", "severity_score": i, "status": "new"}
                for i in range(105)]
        before = copy.deepcopy(rows)
        snapshot = ai_analysis.build_analysis_snapshot(rows, [], 500, 60)
        self.assertEqual(rows, before)
        self.assertEqual(snapshot["total_records"], 105)
        self.assertEqual(snapshot["omitted_records"], 5)
        self.assertEqual(len(snapshot["inspections"]), 100)
        self.assertEqual(snapshot["inspections"][0]["id"], "104")
        rows[0]["dominant_label"] = "变化"
        changed = ai_analysis.build_analysis_snapshot(rows, [], 500, 60)
        self.assertNotEqual(snapshot["fingerprint"], changed["fingerprint"])

    def test_rejects_hallucinated_plan_and_record_ids(self):
        for key, mutate in [
            ("plan", lambda value: value.update(recommended_plan_id="未知方案")),
            ("record", lambda value: value["inspection_findings"][0].update(inspection_id="I9")),
        ]:
            with self.subTest(key=key):
                value = example_analysis()
                mutate(value)
                with self.assertRaises(ai_analysis.AnalysisError):
                    ai_analysis.validate_analysis(value, example_snapshot())

    def test_empty_summary_and_wrong_collection_types_are_rejected(self):
        for key, value in [("summary", " "), ("missing_information", "宽度"),
                           ("plan_comparisons", None), ("inspection_findings", ["I1"])]:
            with self.subTest(key=key):
                answer = example_analysis()
                answer[key] = value
                with self.assertRaises(ai_analysis.AnalysisError):
                    ai_analysis.validate_analysis(answer, example_snapshot())

    def test_analysis_keeps_input_and_candidate_plans_unchanged(self):
        snapshot = example_snapshot()
        before = copy.deepcopy(snapshot)
        response = {"content": json.dumps(example_analysis()), "model": "served-model",
                    "usage": {"total_tokens": 230}}
        with patch("services.ai_analysis.DeepSeekClient.complete", return_value=response):
            result = ai_analysis.AIAnalysisService().analyze(snapshot)
        self.assertEqual(snapshot, before)
        self.assertEqual(result["model"], "served-model")
        self.assertEqual(result["analysis"]["summary"], "建议现场复核。")
        self.assertEqual(result["usage"]["total_tokens"], 230)

    def test_no_records_rejected_before_any_network_request(self):
        snapshot = ai_analysis.build_analysis_snapshot([], [], 500, 60)
        with patch("services.ai_analysis.DeepSeekClient.complete", side_effect=AssertionError("network")):
            with self.assertRaisesRegex(ai_analysis.AnalysisError, "记录"):
                ai_analysis.AIAnalysisService().analyze(snapshot)

    def test_malformed_json_is_a_user_facing_error(self):
        with patch("services.ai_analysis.DeepSeekClient.complete", return_value={"content": "not-json"}):
            with self.assertRaises(ai_analysis.AnalysisError):
                ai_analysis.AIAnalysisService().analyze(example_snapshot())


class AnalysisStorageTests(unittest.TestCase):
    def test_analysis_survives_reopen_without_mutating_existing_business_records(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test.db"
            storage = LocalStorage(path)
            storage.save_inspection({"id": "I1", "status": "new", "severity_score": 86})
            before = storage.list_inspections()
            saved = storage.save_ai_analysis(example_snapshot(), {
                "analysis": example_analysis(), "model": "served-model", "usage": {"total_tokens": 230},
            })
            storage.close()
            storage = LocalStorage(path)
            try:
                history = storage.list_ai_analyses(limit=1)
                self.assertEqual(history[0]["id"], saved["id"])
                self.assertEqual(history[0]["snapshot"]["monthly_budget"], 500)
                self.assertEqual(history[0]["analysis"], example_analysis())
                self.assertEqual(storage.list_inspections(), before)
                self.assertEqual(storage.list_decisions(), [])
            finally:
                storage.close()


if __name__ == "__main__":
    unittest.main()
