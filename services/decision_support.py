from collections import Counter
from typing import Any

from services.detection_service import localize_label


def _dominant_label(records: list[dict[str, Any]]) -> str:
    labels = [localize_label(item.get("dominant_label") or "未发现病害") for item in records]
    if not labels:
        return "-"
    return Counter(labels).most_common(1)[0][0]


def generate_maintenance_plans(
    inspections: list[dict[str, Any]],
    monthly_budget: int,
) -> list[dict[str, Any]]:
    active_records = [item for item in inspections if item.get("status", "new") == "new"]
    high_records = [item for item in active_records if item.get("severity_level") == "高"]
    medium_records = [item for item in active_records if item.get("severity_level") == "中"]
    low_records = [item for item in active_records if item.get("severity_level") == "低"]

    high_count = len(high_records)
    medium_count = len(medium_records)
    low_count = len(low_records)
    active_count = len(active_records)

    candidates: list[dict[str, Any]] = []

    if high_records:
        linked_records = high_records + medium_records
        candidates.append(
            {
                "plan_id": "方案-001",
                "plan_name": "应急处治",
                "estimated_cost": 80 + 35 * high_count + 18 * medium_count,
                "risk_reduction": min(95, 25 + 12 * high_count + 6 * medium_count),
                "priority": 1,
                "dominant_label": _dominant_label(linked_records),
                "linked_inspection_ids": [item["id"] for item in linked_records],
            }
        )

    if medium_records or low_records:
        linked_records = medium_records + low_records
        candidates.append(
            {
                "plan_id": "方案-002",
                "plan_name": "重点养护",
                "estimated_cost": 50 + 20 * medium_count + 8 * low_count,
                "risk_reduction": min(90, 18 + 8 * medium_count + 3 * low_count),
                "priority": 2,
                "dominant_label": _dominant_label(linked_records),
                "linked_inspection_ids": [item["id"] for item in linked_records],
            }
        )

    if active_records:
        candidates.append(
            {
                "plan_id": "方案-003",
                "plan_name": "例行复检",
                "estimated_cost": 20 + 5 * active_count,
                "risk_reduction": min(60, 10 + 2 * active_count),
                "priority": 3,
                "dominant_label": _dominant_label(active_records),
                "linked_inspection_ids": [item["id"] for item in active_records],
            }
        )

    available_plans = [item for item in candidates if int(item["estimated_cost"]) <= int(monthly_budget)]
    if not available_plans:
        return [
            {
                "plan_id": "无方案",
                "plan_name": "当前无可执行方案",
                "estimated_cost": 0,
                "risk_reduction": 0,
                "priority": "-",
                "dominant_label": "-",
                "linked_inspection_ids": [],
            }
        ]
    return available_plans[:3]
