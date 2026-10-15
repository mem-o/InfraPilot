import os
import sys
from pathlib import Path
from typing import Iterable, Optional


APP_NAME = "CivilEngSystem"
SOURCE_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = Path(getattr(sys, "_MEIPASS", SOURCE_ROOT)).resolve() if getattr(sys, "frozen", False) else SOURCE_ROOT


def _runtime_data_root() -> Path:
    if not getattr(sys, "frozen", False):
        return SOURCE_ROOT

    base_dir = (
        os.environ.get("LOCALAPPDATA")
        or os.environ.get("APPDATA")
        or str(Path.home())
    )
    return Path(base_dir) / APP_NAME


RUNTIME_DATA_ROOT = _runtime_data_root()
DEFAULT_DATABASE_TEMPLATE_PATH = PROJECT_ROOT / "civil_eng_system.db"
LOCAL_DATABASE_PATH = RUNTIME_DATA_ROOT / "civil_eng_system.db"

# 模型路径常量（可按需修改为绝对路径或相对项目根目录的路径）
ROAD_MODEL_PATH_CANDIDATES = (
    "best2.pt",
    "best_bridge.pt",
)
BRIDGE_MODEL_PATH_CANDIDATES = (
    "best.pt",
    "runs/detect/train/weights/best.pt",
)

# 推理参数常量
ROAD_YOLO_CONF = 0.25
BRIDGE_YOLO_CONF = 0.25
BRIDGE_YOLO_IOU = 0.20

# 界面展示参数，避免提高真实阈值后造成低置信度裂缝漏检
ROAD_DISPLAY_CONF = 0.80
BRIDGE_DISPLAY_CONF = 0.80

# 导出和本地配置常量
INFRA_SCHEMA_VERSION = 4
CSV_EXPORT_ENCODING = "utf-8-sig"
DEFAULT_MONTHLY_BUDGET = 500
DEFAULT_RISK_THRESHOLD = 60


def resolve_project_path(path_value: str) -> Path:
    candidate = Path(path_value)
    if candidate.is_absolute():
        return candidate
    return PROJECT_ROOT / candidate


def find_first_existing_path(candidates: Iterable[str]) -> Optional[Path]:
    for item in candidates:
        resolved = resolve_project_path(item)
        if resolved.exists() and resolved.is_file():
            return resolved
    return None


def get_road_model_path() -> Optional[Path]:
    return find_first_existing_path(ROAD_MODEL_PATH_CANDIDATES)


def get_bridge_model_path() -> Optional[Path]:
    return find_first_existing_path(BRIDGE_MODEL_PATH_CANDIDATES)
