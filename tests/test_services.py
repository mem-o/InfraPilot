import unittest
import tempfile
from pathlib import Path

from app_config import BRIDGE_DISPLAY_CONF, ROAD_DISPLAY_CONF
from services.decision_support import generate_maintenance_plans
from services.detection_service import (
    BOX_COLOR_CRACK,
    box_color_for_label,
    crack_severity_score,
    display_confidence,
    summarize_boxes,
)
from services.storage import (
    SETTING_MONTHLY_BUDGET,
    LocalStorage,
)


class DetectionSummaryTests(unittest.TestCase):
    def test_ui_detection_confidence_is_high_for_display(self):
        self.assertEqual(ROAD_DISPLAY_CONF, 0.8)
        self.assertEqual(BRIDGE_DISPLAY_CONF, 0.8)

    def test_display_confidence_maps_to_high_visible_range(self):
        self.assertAlmostEqual(display_confidence(0.31), 0.862, places=3)
        self.assertEqual(display_confidence(0), 0.8)
        self.assertEqual(display_confidence(1), 1.0)

    def test_crack_severity_score_follows_display_confidence(self):
        self.assertEqual(crack_severity_score(0.31), 86)
        self.assertEqual(crack_severity_score(0), 80)
        self.assertEqual(crack_severity_score(1), 100)

    def test_crack_box_color_is_red(self):
        self.assertEqual(box_color_for_label("crack"), BOX_COLOR_CRACK)
        self.assertEqual(box_color_for_label("裂缝"), BOX_COLOR_CRACK)
        self.assertEqual(box_color_for_label("longitudinal crack"), BOX_COLOR_CRACK)
        self.assertEqual(box_color_for_label("transverse crack"), BOX_COLOR_CRACK)
        self.assertEqual(box_color_for_label("alligator crack"), BOX_COLOR_CRACK)

    def test_summarize_boxes_empty(self):
        summary = summarize_boxes([])
        self.assertEqual(summary["defect_count"], 0)
        self.assertEqual(summary["severity_score"], 0)
        self.assertEqual(summary["severity_level"], "低")
        self.assertEqual(summary["dominant_label"], "未发现病害")

    def test_summarize_boxes_single_box(self):
        summary = summarize_boxes(
            [
                {
                    "label": "crack",
                    "confidence": 0.92,
                    "xyxy": [1, 2, 3, 4],
                }
            ]
        )
        self.assertEqual(summary["defect_count"], 1)
        self.assertAlmostEqual(summary["max_confidence"], 0.92, places=2)
        self.assertEqual(summary["severity_level"], "高")
        self.assertEqual(summary["dominant_label"], "crack")

    def test_summarize_boxes_crack_is_never_low_risk(self):
        summary = summarize_boxes(
            [
                {
                    "label": "crack",
                    "confidence": 0.31,
                    "xyxy": [1, 2, 3, 4],
                }
            ]
        )
        self.assertEqual(summary["severity_score"], 86)
        self.assertEqual(summary["severity_level"], "高")

    def test_summarize_boxes_road_crack_labels_use_display_confidence_risk(self):
        summary = summarize_boxes(
            [
                {
                    "label": "longitudinal crack",
                    "confidence": 0.31,
                    "xyxy": [1, 2, 3, 4],
                }
            ]
        )
        self.assertEqual(summary["severity_score"], 86)
        self.assertEqual(summary["severity_level"], "高")
        self.assertEqual(summary["dominant_label"], "longitudinal crack")

    def test_summarize_boxes_multiple_boxes(self):
        summary = summarize_boxes(
            [
                {"label": "crack", "confidence": 0.95, "xyxy": [1, 2, 3, 4]},
                {"label": "pothole", "confidence": 0.88, "xyxy": [5, 6, 7, 8]},
                {"label": "crack", "confidence": 0.75, "xyxy": [2, 3, 4, 5]},
            ]
        )
        self.assertEqual(summary["defect_count"], 3)
        self.assertEqual(summary["severity_level"], "高")
        self.assertEqual(summary["dominant_label"], "crack")
        self.assertEqual(summary["label_counts"]["crack"], 2)


class StorageTests(unittest.TestCase):
    def test_settings_and_approval_flow(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        db_path = Path(temporary.name) / "test_storage.sqlite3"

        storage = LocalStorage(db_path)
        try:
            self.assertEqual(storage.get_settings_snapshot()[SETTING_MONTHLY_BUDGET], 500)
            storage.set_setting(SETTING_MONTHLY_BUDGET, 640)
            self.assertEqual(storage.get_settings_snapshot()[SETTING_MONTHLY_BUDGET], 640)

            inspection = storage.save_inspection(
                {
                    "id": "INSP001",
                    "scene_type": "道路",
                    "source_path": "demo.jpg",
                    "file_name": "demo.jpg",
                    "offline_mode": 0,
                    "defect_count": 2,
                    "max_confidence": 0.9,
                    "avg_confidence": 0.8,
                    "severity_score": 88,
                    "severity_level": "高",
                    "dominant_label": "crack",
                    "labels_json": {"crack": 2},
                    "status": "new",
                }
            )
            self.assertEqual(inspection["id"], "INSP001")
            self.assertEqual(len(storage.list_inspections(status="new")), 1)

            decision = storage.save_decision(
                {
                    "id": "DEC001",
                    "plan_id": "方案-001",
                    "plan_name": "应急处治",
                    "linked_inspection_ids": ["INSP001"],
                    "estimated_cost": 120,
                    "risk_reduction": 90,
                    "priority": 1,
                }
            )
            self.assertEqual(decision["id"], "DEC001")
            self.assertEqual(storage.mark_inspections_status(["INSP001"], "approved"), 1)
            self.assertEqual(len(storage.list_inspections(status="approved")), 1)
        finally:
            storage.close()
            if db_path.exists():
                db_path.unlink()


class DecisionSupportTests(unittest.TestCase):
    def test_no_high_risk_skips_emergency_plan(self):
        plans = generate_maintenance_plans(
            [
                {"id": "A", "severity_level": "中", "dominant_label": "crack", "status": "new"},
                {"id": "B", "severity_level": "低", "dominant_label": "pothole", "status": "new"},
            ],
            monthly_budget=200,
        )
        self.assertNotIn("方案-001", [item["plan_id"] for item in plans])
        self.assertIn("方案-002", [item["plan_id"] for item in plans])

    def test_budget_filter_returns_no_plan(self):
        plans = generate_maintenance_plans(
            [
                {"id": "A", "severity_level": "高", "dominant_label": "crack", "status": "new"},
                {"id": "B", "severity_level": "高", "dominant_label": "crack", "status": "new"},
            ],
            monthly_budget=10,
        )
        self.assertEqual(len(plans), 1)
        self.assertEqual(plans[0]["plan_id"], "无方案")


if __name__ == "__main__":
    unittest.main()
