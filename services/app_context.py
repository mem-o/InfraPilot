import os
from dataclasses import dataclass, field, replace

from services.ai_analysis import AIAnalysisService
from services.deepseek_client import DeepSeekConfig
from services.detection_service import DetectionService
from services.status_service import SystemStatusService
from services.storage import LocalStorage


@dataclass(slots=True)
class AppContext:
    storage: LocalStorage
    detection_service: DetectionService
    status_service: SystemStatusService
    ai_service: AIAnalysisService = field(default_factory=AIAnalysisService)

    @classmethod
    def create_default(cls) -> "AppContext":
        storage = LocalStorage()
        config = DeepSeekConfig.from_environment()
        if not os.environ.get("DEEPSEEK_MODEL", "").strip():
            config = replace(config, model=storage.get_setting("deepseek_model", "deepseek-flash"))
        return cls(
            storage=storage,
            detection_service=DetectionService(),
            status_service=SystemStatusService(),
            ai_service=AIAnalysisService(config),
        )

    def close(self) -> None:
        self.storage.close()
