from datetime import datetime
from pathlib import Path

from app_config import PROJECT_ROOT

try:
    import psutil

    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False


def _bytes_to_gb(num_bytes: float) -> float:
    return round(num_bytes / (1024 ** 3), 1)


class SystemStatusService:
    def __init__(self, probe_path: str | Path | None = None) -> None:
        self.probe_path = Path(probe_path or PROJECT_ROOT)

    @staticmethod
    def _row(name: str, status: str, value: str, updated_at: str) -> dict[str, str]:
        return {
            "name": name,
            "status": status,
            "value": value,
            "updated_at": updated_at,
        }

    def _unknown_snapshot(self, updated_at: str) -> list[dict[str, str]]:
        return [
            self._row("CPU使用率", "未知", "-", updated_at),
            self._row("内存使用", "未知", "-", updated_at),
            self._row("磁盘空间", "未知", "-", updated_at),
            self._row("网络状态", "未知", "-", updated_at),
        ]

    def get_status_snapshot(self) -> list[dict[str, str]]:
        updated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if not HAS_PSUTIL:
            return self._unknown_snapshot(updated_at)

        try:
            cpu_percent = psutil.cpu_percent(interval=0.1)
            memory = psutil.virtual_memory()
            disk_usage = psutil.disk_usage(self.probe_path.anchor or str(self.probe_path))
            net_stats = psutil.net_if_stats()
            active_interfaces = sum(1 for item in net_stats.values() if item.isup)
        except Exception:
            return self._unknown_snapshot(updated_at)

        cpu_status = "正常" if cpu_percent < 80 else "繁忙"
        memory_status = "正常" if memory.percent < 80 else "繁忙"
        disk_used_percent = (disk_usage.used / disk_usage.total * 100) if disk_usage.total else 0
        disk_status = "正常" if disk_used_percent < 90 else "紧张"
        network_status = "正常" if active_interfaces > 0 else "异常"

        return [
            self._row("CPU使用率", cpu_status, f"{cpu_percent:.0f}%", updated_at),
            self._row("内存使用", memory_status, f"{memory.percent:.0f}%", updated_at),
            self._row(
                "磁盘空间",
                disk_status,
                f"{_bytes_to_gb(disk_usage.free)}GB 可用 / {_bytes_to_gb(disk_usage.total)}GB",
                updated_at,
            ),
            self._row("网络状态", network_status, f"{active_interfaces} 个接口在线" if active_interfaces else "无在线接口", updated_at),
        ]
