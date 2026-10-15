"""Opt-in v0.2 preview. Defaults to a disposable empty database, never production."""
import argparse
import json
import sqlite3
from contextlib import contextmanager, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory

from services.app_context import AppContext
from services.ai_analysis import AIAnalysisService
from services.deepseek_client import DeepSeekConfig
from services.detection_service import DetectionService
from services.status_service import SystemStatusService
from services.storage import LocalStorage
from services.infra.imports import generate_demo
from services.infra.repository import InfraRepository
from ui_qt.app import run_qt, run_roles_qt
from ui_qt.workspace_services import ExistingStorage


_PREVIEW_MARKER = '.infrapilot-disposable-preview.json'
_PREVIEW_FORMAT = 'infrapilot-disposable-preview-v1'
_LEGACY_PREVIEW_COLUMNS = {
    'settings': 'key value',
    'inspections': 'id scene_type source_path file_name offline_mode defect_count max_confidence avg_confidence severity_score severity_level dominant_label labels_json status created_at',
    'decisions': 'id plan_id plan_name linked_inspection_ids estimated_cost risk_reduction priority dispatch_text_path dispatch_csv_path created_at',
    'ai_analyses': 'id snapshot_json analysis_json model usage_json created_at',
}


def _preview_metadata(directory):
    path = Path(directory)
    marker = path / _PREVIEW_MARKER
    database = path / 'preview.db'
    if path.is_symlink() or marker.is_symlink() or database.is_symlink():
        raise ValueError('预览目录、标记或数据库不能是符号链接。')
    try:
        metadata = json.loads(marker.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        raise ValueError('已有目录不是本应用创建的独立预览目录；请指定一个新目录。') from None
    if (not isinstance(metadata, dict) or metadata.get('format') != _PREVIEW_FORMAT or
            type(metadata.get('demo')) is not bool or not database.is_file()):
        raise ValueError('预览目录标记或数据库无效；不会打开或升级已有业务库。')
    # Validate both schemas read-only. In particular, LocalStorage.initialize
    # must not silently repair missing legacy tables/columns or reseed settings.
    from services.infra import schema
    try:
        with schema.connect(database, read_only=True) as connection:
            if schema.current_version(connection) != schema.VERSION:
                raise ValueError('预览库版本不受支持；不会自动迁移。')
            schema._check(connection)  # shared read-only integrity/DDL validator
            for table, columns in _LEGACY_PREVIEW_COLUMNS.items():
                present = {row['name'] for row in connection.execute(f'PRAGMA table_info({table})')}
                if not set(columns.split()).issubset(present):
                    raise ValueError(f'预览库结构不完整：{table}；不会自动修复。')
    except sqlite3.DatabaseError as exc:
        raise ValueError('预览数据库无效；不会自动修复或升级。') from exc
    return metadata


@contextmanager
def preview_context(*, demo=False, directory=None):
    """Open only a fresh temporary DB or an explicitly marked test workspace.

    A persistent path must be new on first use. Existing unmarked directories,
    database links and unsupported schemas are refused before any business open.
    """
    allocation = TemporaryDirectory(prefix='infrapilot-qt-preview-') if directory is None else nullcontext(str(directory))
    with allocation as allocated:
        root = Path(allocated)
        reopen = directory is not None and root.exists()
        if reopen:
            metadata = _preview_metadata(root)
            if demo and not metadata['demo']:
                raise ValueError('此预览原为非演示库；--demo 不会改写已有目录，请使用新目录。')
        else:
            if directory is not None:
                root.mkdir(parents=True, exist_ok=False)
            metadata = {'format': _PREVIEW_FORMAT, 'demo': bool(demo)}
        storage = ExistingStorage(root / 'preview.db') if reopen else LocalStorage(root / 'preview.db')
        context = AppContext(storage, DetectionService(), SystemStatusService(),
                             AIAnalysisService(DeepSeekConfig(api_key='', model=storage.get_setting('deepseek_model', 'deepseek-flash'))))
        try:
            repo = InfraRepository(storage.db_path)
            if not reopen:
                repo.migrate()
                if demo:
                    batch = generate_demo(seed=20261015, assets=9)
                    repo.apply_import(batch, operation_id='preview:demo', expected_hash=repo.snapshot_hash())
                if directory is not None:
                    # The marker is last: partially initialized directories never
                    # qualify as valid previews on a subsequent launch.
                    (root / _PREVIEW_MARKER).write_text(json.dumps(metadata), encoding='utf-8')
            yield context
        finally:
            context.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description='InfraPilot v0.2 QML预览；不打开正式业务库。')
    parser.add_argument('--demo', action='store_true', help='在新建独立预览库中加载明确标注的模拟资产')
    parser.add_argument('--preview-dir', type=Path, help='新建或重开本应用标记的独立验证目录；保留测试数据与会话，不接受正式业务库')
    parser.add_argument('--knowledge-model-root', type=Path, help='显式使用已有本地检索模型目录；不会自动下载')
    parser.add_argument('--roles', action='store_true', help='预览 T7–T9 旧业务 QML 页面；仅使用独立预览库')
    args = parser.parse_args(argv)
    with preview_context(demo=args.demo, directory=args.preview_dir) as context:
        demo = _preview_metadata(args.preview_dir)['demo'] if args.preview_dir else args.demo
        mode = ('模拟预览库 · 非真实工程数据' if demo else '独立验证库 · 非正式业务库') + (' · 关闭后保留测试数据与会话' if args.preview_dir else ' · 关闭后清理')
        if args.roles:
            return run_roles_qt(context, data_mode=mode, output_dir=context.storage.db_path.parent / 'dispatch_orders', model_root=args.knowledge_model_root)
        return run_qt(context, data_mode=mode, model_root=args.knowledge_model_root)


if __name__ == '__main__':
    raise SystemExit(main())
