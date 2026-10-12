import csv
from pathlib import Path
from typing import Any, Iterable

from app_config import RUNTIME_DATA_ROOT


DEFAULT_DISPATCH_ORDER_DIR = RUNTIME_DATA_ROOT / "outputs" / "dispatch_orders"
CSV_HEADERS = [
    "决策编号",
    "下发时间",
    "方案编号",
    "方案名称",
    "预计成本(万)",
    "风险降低率(%)",
    "优先级",
    "主导病害",
    "检测记录编号",
    "场景类型",
    "文件名",
    "风险等级",
    "风险分",
    "主要病害",
]


def _safe_filename(value: Any) -> str:
    forbidden = '<>:"/\\|?*'
    cleaned = "".join("_" if char in forbidden or ord(char) < 32 else char for char in str(value))
    cleaned = cleaned.strip(" .")
    return cleaned or "dispatch_order"


def _inspection_rows(
    decision: dict[str, Any],
    plan: dict[str, Any],
    inspections: Iterable[dict[str, Any]],
) -> list[dict[str, Any]]:
    rows = []
    for inspection in inspections:
        rows.append(
            {
                "决策编号": decision.get("id", ""),
                "下发时间": decision.get("created_at", ""),
                "方案编号": decision.get("plan_id", ""),
                "方案名称": decision.get("plan_name", ""),
                "预计成本(万)": decision.get("estimated_cost", ""),
                "风险降低率(%)": decision.get("risk_reduction", ""),
                "优先级": decision.get("priority", ""),
                "主导病害": plan.get("dominant_label", ""),
                "检测记录编号": inspection.get("id", ""),
                "场景类型": inspection.get("scene_type", ""),
                "文件名": inspection.get("file_name", ""),
                "风险等级": inspection.get("severity_level", ""),
                "风险分": inspection.get("severity_score", ""),
                "主要病害": inspection.get("dominant_label", ""),
            }
        )
    if not rows:
        rows.append(
            {
                "决策编号": decision.get("id", ""),
                "下发时间": decision.get("created_at", ""),
                "方案编号": decision.get("plan_id", ""),
                "方案名称": decision.get("plan_name", ""),
                "预计成本(万)": decision.get("estimated_cost", ""),
                "风险降低率(%)": decision.get("risk_reduction", ""),
                "优先级": decision.get("priority", ""),
                "主导病害": plan.get("dominant_label", ""),
                "检测记录编号": "",
                "场景类型": "",
                "文件名": "",
                "风险等级": "",
                "风险分": "",
                "主要病害": "",
            }
        )
    return rows


def _write_text_order(
    path: Path,
    decision: dict[str, Any],
    plan: dict[str, Any],
    inspections: list[dict[str, Any]],
) -> None:
    lines = [
        "桥路慧检养护方案下发单",
        "",
        f"决策编号：{decision.get('id', '')}",
        f"下发时间：{decision.get('created_at', '')}",
        f"方案编号：{decision.get('plan_id', '')}",
        f"方案名称：{decision.get('plan_name', '')}",
        f"预计成本：{decision.get('estimated_cost', '')} 万",
        f"风险降低率：{decision.get('risk_reduction', '')}%",
        f"优先级：{decision.get('priority', '')}",
        f"主导病害：{plan.get('dominant_label', '')}",
        "",
        "关联检测记录：",
    ]
    if inspections:
        for index, inspection in enumerate(inspections, start=1):
            lines.append(
                (
                    f"{index}. {inspection.get('id', '')} | "
                    f"{inspection.get('scene_type', '')} | "
                    f"{inspection.get('file_name', '')} | "
                    f"{inspection.get('severity_level', '')} | "
                    f"风险分 {inspection.get('severity_score', '')} | "
                    f"{inspection.get('dominant_label', '')}"
                )
            )
    else:
        lines.append("无关联检测记录")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_csv_order(
    path: Path,
    rows: list[dict[str, Any]],
) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=CSV_HEADERS)
        writer.writeheader()
        writer.writerows(rows)


def export_dispatch_order(
    decision: dict[str, Any],
    plan: dict[str, Any],
    inspections: Iterable[dict[str, Any]],
    output_dir: str | Path = DEFAULT_DISPATCH_ORDER_DIR,
) -> dict[str, str]:
    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)

    inspection_list = list(inspections)
    filename_base = _safe_filename(decision.get("id", "dispatch_order"))
    text_path = destination / f"{filename_base}.txt"
    csv_path = destination / f"{filename_base}.csv"

    _write_text_order(text_path, decision, plan, inspection_list)
    _write_csv_order(csv_path, _inspection_rows(decision, plan, inspection_list))

    return {
        "dispatch_text_path": str(text_path),
        "dispatch_csv_path": str(csv_path),
    }
