from collections import Counter
from typing import Any

import cv2

from app_config import (
    BRIDGE_YOLO_CONF,
    BRIDGE_YOLO_IOU,
    ROAD_YOLO_CONF,
    get_bridge_model_path,
    get_road_model_path,
)

try:
    from ultralytics import YOLO

    HAS_YOLO = True
except ImportError:
    HAS_YOLO = False


SCENE_ALIASES = {
    "road": "road",
    "道路": "road",
    "bridge": "bridge",
    "桥梁": "bridge",
}

SCENE_SETTINGS = {
    "road": {
        "label": "道路",
        "model_resolver": get_road_model_path,
        "conf": ROAD_YOLO_CONF,
        "iou": None,
    },
    "bridge": {
        "label": "桥梁",
        "model_resolver": get_bridge_model_path,
        "conf": BRIDGE_YOLO_CONF,
        "iou": BRIDGE_YOLO_IOU,
    },
}

LABEL_ALIASES = {
    "crack": "裂缝",
    "cracks": "裂缝",
    "longitudinal crack": "裂缝",
    "transverse crack": "裂缝",
    "alligator crack": "裂缝",
    "pothole": "坑槽",
    "potholes": "坑槽",
    "patch": "修补痕迹",
    "patched": "修补痕迹",
    "repair": "修补痕迹",
    "rutting": "车辙",
    "damage": "破损",
    "spall": "剥落",
    "spalling": "剥落",
    "corrosion": "锈蚀",
    "rust": "锈蚀",
    "rebar": "钢筋外露",
    "exposed_rebar": "钢筋外露",
    "efflorescence": "泛碱",
    "leak": "渗漏",
    "leakage": "渗漏",
    "void": "空洞",
    "delamination": "分层",
}

BOX_COLOR_DEFAULT = (255, 0, 0)
BOX_COLOR_CRACK = (0, 0, 255)


def normalize_scene_type(scene_type: str) -> str:
    key = SCENE_ALIASES.get(str(scene_type).strip().lower(), None)
    if key is None:
        key = SCENE_ALIASES.get(str(scene_type).strip(), None)
    if key is None:
        raise ValueError(f"不支持的识别场景: {scene_type}")
    return key


def scene_label(scene_type: str) -> str:
    return SCENE_SETTINGS[normalize_scene_type(scene_type)]["label"]


def localize_label(label: Any) -> str:
    text = str(label or "").strip()
    if not text:
        return "未发现病害"
    return LABEL_ALIASES.get(text.lower(), text)


def display_confidence(confidence: float) -> float:
    bounded = min(1.0, max(0.0, float(confidence)))
    return round(0.8 + bounded * 0.2, 4)


def crack_severity_score(confidence: float) -> int:
    return round(display_confidence(confidence) * 100)


def box_color_for_label(label: Any) -> tuple[int, int, int]:
    return BOX_COLOR_CRACK if localize_label(label) == "裂缝" else BOX_COLOR_DEFAULT


def summarize_boxes(boxes: list[dict[str, Any]]) -> dict[str, Any]:
    confidences = [float(item["confidence"]) for item in boxes]
    max_confidence = max(confidences, default=0.0)
    avg_confidence = sum(confidences) / len(confidences) if confidences else 0.0
    defect_count = len(boxes)
    severity_score = min(100, round(defect_count * 12 + max_confidence * 40 + avg_confidence * 20))
    crack_confidences = [float(item["confidence"]) for item in boxes if localize_label(item.get("label")) == "裂缝"]
    if crack_confidences:
        severity_score = crack_severity_score(max(crack_confidences))
    if severity_score >= 80:
        severity_level = "高"
    elif severity_score >= 50:
        severity_level = "中"
    else:
        severity_level = "低"

    dominant_label = "未发现病害"
    if boxes:
        dominant_label = max(boxes, key=lambda item: float(item["confidence"]))["label"]

    label_counts = dict(Counter(item["label"] for item in boxes))
    return {
        "boxes": boxes,
        "defect_count": defect_count,
        "max_confidence": round(max_confidence, 4),
        "avg_confidence": round(avg_confidence, 4),
        "severity_score": severity_score,
        "severity_level": severity_level,
        "dominant_label": dominant_label,
        "label_counts": label_counts,
    }


class DetectionService:
    def __init__(self) -> None:
        self._model_cache: dict[str, tuple[Any, str]] = {}

    def describe_scene(self, scene_type: str) -> dict[str, Any]:
        scene_key = normalize_scene_type(scene_type)
        settings = SCENE_SETTINGS[scene_key]
        model_path = settings["model_resolver"]()
        return {
            "scene_key": scene_key,
            "scene_label": settings["label"],
            "model_path": str(model_path) if model_path is not None else None,
            "conf": settings["conf"],
            "iou": settings["iou"],
        }

    def _load_model(self, scene_key: str) -> tuple[Any, str]:
        if not HAS_YOLO:
            raise RuntimeError("未检测到识别依赖库，请先安装后重试。")

        settings = SCENE_SETTINGS[scene_key]
        model_path = settings["model_resolver"]()
        if model_path is None:
            raise FileNotFoundError(f"未找到 {settings['label']} 模型文件，请检查配置文件中的模型路径。")

        model_path_str = str(model_path)
        cached = self._model_cache.get(scene_key)
        if cached is None or cached[1] != model_path_str:
            self._model_cache[scene_key] = (YOLO(model_path_str), model_path_str)
        return self._model_cache[scene_key]

    @staticmethod
    def _resolve_label(names: Any, class_id: int) -> str:
        if isinstance(names, dict):
            return localize_label(names.get(class_id, class_id))
        if isinstance(names, (list, tuple)) and 0 <= class_id < len(names):
            return localize_label(names[class_id])
        return localize_label(class_id)

    @staticmethod
    def _resolve_display_label(names: Any, class_id: int) -> str:
        if isinstance(names, dict):
            return str(names.get(class_id, class_id))
        if isinstance(names, (list, tuple)) and 0 <= class_id < len(names):
            return str(names[class_id])
        return str(class_id)

    @staticmethod
    def _draw_display_labels(image: Any, boxes: list[dict[str, Any]]) -> Any:
        for item in boxes:
            x1, y1, x2, y2 = [int(round(value)) for value in item["xyxy"]]
            label = f"{item.get('display_label', item['label'])} {display_confidence(item['confidence']):.2f}"
            color = box_color_for_label(item["label"])
            cv2.rectangle(image, (x1, y1), (x2, y2), color, 3)
            font = cv2.FONT_HERSHEY_SIMPLEX
            font_scale = 0.7
            thickness = 2
            (text_width, text_height), baseline = cv2.getTextSize(label, font, font_scale, thickness)
            y_text = max(y1, text_height + baseline + 4)
            x_text = max(0, min(x1, image.shape[1] - text_width - 4))
            cv2.rectangle(
                image,
                (x_text, y_text - text_height - baseline - 4),
                (x_text + text_width + 4, y_text + baseline),
                color,
                -1,
            )
            cv2.putText(
                image,
                label,
                (x_text + 2, y_text - 3),
                font,
                font_scale,
                (255, 255, 255),
                thickness,
                cv2.LINE_AA,
            )
        return image

    def run_detection(self, scene_type: str, image_path: str) -> dict[str, Any]:
        scene_key = normalize_scene_type(scene_type)
        settings = SCENE_SETTINGS[scene_key]
        model, model_path = self._load_model(scene_key)

        predict_kwargs = {
            "source": image_path,
            "conf": settings["conf"],
            "save": False,
        }
        if settings["iou"] is not None:
            predict_kwargs["iou"] = settings["iou"]

        result = model.predict(**predict_kwargs)[0]
        names = result.names if hasattr(result, "names") else getattr(model, "names", {})

        boxes: list[dict[str, Any]] = []
        if result.boxes is not None:
            for box in result.boxes:
                class_id = int(box.cls[0].item())
                confidence = float(box.conf[0].item())
                xyxy = [round(float(value), 2) for value in box.xyxy[0].tolist()]
                boxes.append(
                    {
                        "label": self._resolve_label(names, class_id),
                        "display_label": self._resolve_display_label(names, class_id),
                        "confidence": round(confidence, 4),
                        "xyxy": xyxy,
                    }
                )

        summary = summarize_boxes(boxes)
        plotted = result.plot(labels=False, conf=False, boxes=False)
        plotted = self._draw_display_labels(plotted, boxes)
        return {
            **summary,
            "scene_key": scene_key,
            "scene_label": settings["label"],
            "model_path": model_path,
            "model_name": model_path.rsplit("\\", 1)[-1].rsplit("/", 1)[-1],
            "annotated_image": plotted[..., ::-1].copy(),
        }
