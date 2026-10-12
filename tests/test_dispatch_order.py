import csv
import tempfile
import unittest
from pathlib import Path

from services.dispatch_order import export_dispatch_order
from services.storage import LocalStorage


class DispatchOrderExportTests(unittest.TestCase):
    def test_export_dispatch_order_writes_txt_and_csv(self):
        decision = {
            "id": "DEC001",
            "plan_id": "方案-001",
            "plan_name": "应急处治",
            "linked_inspection_ids": ["INSP001"],
            "estimated_cost": 120,
            "risk_reduction": 90,
            "priority": 1,
            "created_at": "2026-05-23 15:30:00",
        }
        plan = {
            "dominant_label": "裂缝",
        }
        inspections = [
            {
                "id": "INSP001",
                "scene_type": "道路",
                "file_name": "demo.jpg",
                "severity_level": "高",
                "severity_score": 88,
                "dominant_label": "crack",
            }
        ]

        with tempfile.TemporaryDirectory() as temp_dir:
            paths = export_dispatch_order(decision, plan, inspections, Path(temp_dir))

            text_path = Path(paths["dispatch_text_path"])
            csv_path = Path(paths["dispatch_csv_path"])
            self.assertTrue(text_path.exists())
            self.assertTrue(csv_path.exists())

            text = text_path.read_text(encoding="utf-8")
            self.assertIn("DEC001", text)
            self.assertIn("应急处治", text)
            self.assertIn("INSP001", text)

            with csv_path.open("r", encoding="utf-8-sig", newline="") as csv_file:
                rows = list(csv.DictReader(csv_file))
            self.assertEqual(rows[0]["决策编号"], "DEC001")
            self.assertEqual(rows[0]["方案名称"], "应急处治")
            self.assertEqual(rows[0]["检测记录编号"], "INSP001")


class DispatchOrderStorageTests(unittest.TestCase):
    def test_decision_records_dispatch_order_paths(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "storage.sqlite3"
            storage = LocalStorage(db_path)
            try:
                storage.save_decision(
                    {
                        "id": "DEC001",
                        "plan_id": "方案-001",
                        "plan_name": "应急处治",
                        "linked_inspection_ids": ["INSP001"],
                        "estimated_cost": 120,
                        "risk_reduction": 90,
                        "priority": 1,
                        "dispatch_text_path": "outputs/dispatch_orders/DEC001.txt",
                        "dispatch_csv_path": "outputs/dispatch_orders/DEC001.csv",
                    }
                )

                decisions = storage.list_decisions()
                self.assertEqual(decisions[0]["dispatch_text_path"], "outputs/dispatch_orders/DEC001.txt")
                self.assertEqual(decisions[0]["dispatch_csv_path"], "outputs/dispatch_orders/DEC001.csv")
            finally:
                storage.close()


if __name__ == "__main__":
    unittest.main()
