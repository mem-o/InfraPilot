"""Legacy single-shot AI windows, using the existing session-only configuration.

Workers never save history. Only a live, uncancelled controller may accept a
result and persist it on the GUI thread; close/cancel invalidates late delivery.
"""
from copy import deepcopy
from dataclasses import replace
from functools import partial
from pathlib import Path
import re

from PySide6.QtCore import QObject, Property, Signal, Slot, QUrl

from services.ai_analysis import AnalysisError, build_analysis_snapshot, format_analysis_report
from services.decision_support import generate_maintenance_plans
from services.deepseek_client import DeepSeekClient, DeepSeekConfig, DeepSeekError
from ui_qt.workers import TaskRunner


def build_current_snapshot(context):
    """Same 30-day/new summary and plans as the legacy decision AI entry.

    Capture settings and records together; this is a read, never a migration.
    The shared summary builder omits paths/images and caps detailed records.
    """
    current = context.storage.decision_snapshot()
    settings = current['settings']
    budget = settings['monthly_budget']
    records = current['inspections']
    return build_analysis_snapshot(records, generate_maintenance_plans(records, budget),
                                   budget, settings['risk_threshold'])


def _safe_error(error, config, fallback):
    if not isinstance(error, (AnalysisError, DeepSeekError)):
        return fallback
    message = str(error)
    if config.api_key:
        message = message.replace(config.api_key, '[已隐藏]')
    return message


def _test_connection(payload, cancelled, progress):
    config = payload['config']
    if cancelled.is_set():
        return None
    try:
        model = DeepSeekClient(config).test_connection()
    except Exception as error:
        return {'error': _safe_error(error, config, '连接测试失败，请检查网络和设置后重试。')}
    return {'model': str(model).replace(config.api_key, '[已隐藏]')}


def _analyze(service, payload, cancelled, progress):
    if cancelled.is_set():
        return None
    config, snapshot = payload['config'], payload['snapshot']
    try:
        result = service.analyze(snapshot, config=config)
    except Exception as error:
        return {'error': _safe_error(error, config, 'AI 分析失败，请检查设置和网络后手动重试。')}
    return {'snapshot': snapshot, 'result': result}


class _AIController(QObject):
    changed = Signal()

    def __init__(self, context, images=None, parent=None):
        super().__init__(parent)
        self.context = context
        self._closed = False
        self._busy = False
        self._status = ''
        self._runner = TaskRunner(self)
        self._runner.failed.connect(self._worker_failed)

    @Property(bool, notify=changed)
    def busy(self):
        return self._busy

    @Property(str, notify=changed)
    def statusText(self):
        return self._status

    def _status_changed(self, text):
        if self._closed:
            return
        self._status = text
        self.changed.emit()

    def _worker_failed(self, task_id, error):
        if self._closed:
            return
        self._busy = False
        self._status_changed('任务未完成，请检查设置后手动重试。')

    @Slot()
    def cancel(self):
        if self._closed or not self._busy:
            return
        self._runner.cancel('ai')
        self._busy = False
        self._status_changed('已取消等待，不会接收或保存本次结果；已发送的 API 请求可能仍计费。')

    @Slot()
    def close(self, *, wait=False):
        self._closed = True
        self._busy = False
        self._runner.close(wait=wait)


class AISettingsController(_AIController):
    settingsApplied = Signal()
    settingsChanged = Signal()

    def __init__(self, context, images=None, parent=None):
        super().__init__(context, images, parent)
        config = context.ai_service.config
        self._api_key, self._model = config.api_key, config.model
        self._status = '密钥仅在本次运行中使用；连接测试会发送一次小额计费请求。'
        self._runner.succeeded.connect(self._test_finished)

    @Property(str, notify=settingsChanged)
    def apiKey(self):
        return self._api_key

    @Property(str, notify=settingsChanged)
    def model(self):
        return self._model

    def _form_config(self, api_key, model):
        # Preserve the existing timeout/token settings; never read environment
        # credentials or replace the shared service just to test a draft form.
        return replace(self.context.ai_service.config, api_key=api_key.strip(), model=model.strip())

    @Slot(str, str)
    def applySettings(self, api_key, model):
        if self._closed or self._busy:
            return
        config = self._form_config(api_key, model)
        try:
            applied = self.context.ai_service.configure(config.api_key, config.model)
        except (ValueError, DeepSeekError):
            self._status_changed('设置无效，请检查模型名称与密钥。')
            return
        self._api_key, self._model = applied.api_key, applied.model
        self.settingsChanged.emit()
        try:
            self.context.storage.set_setting('deepseek_model', applied.model)
        except Exception:
            self._status_changed('设置已应用到当前会话，但模型保存失败，请检查本地数据库。')
        else:
            self._status_changed('设置已应用；密钥仅保留在当前会话。' if applied.api_key else
                                 '模型已应用；当前会话没有 API 密钥，生成分析前请填写密钥。')
        self.settingsApplied.emit()

    @Slot(str, str)
    def testConnection(self, api_key, model):
        if self._closed or self._busy:
            return
        config = self._form_config(api_key, model)
        if not config.api_key or not config.model:
            self._status_changed('请填写 API 密钥和模型名称后再测试。')
            return
        self._busy = True
        self._status_changed('正在测试连接；此操作会产生一次小额 API 费用…')
        self._runner.start('ai', _test_connection, {'config': config})

    def _test_finished(self, task_id, result):
        if self._closed or not result:
            return
        self._busy = False
        self._status_changed(result['error'] if 'error' in result else
                             f"连接成功，服务模型：{result['model']}。")

    @Slot()
    def close(self, *, wait=False):
        super().close(wait=wait)
        self._api_key = ''
        self.settingsChanged.emit()


class AIAnalysisController(_AIController):
    stateChanged = Signal()
    settingsRequested = Signal()

    def __init__(self, context, images=None, parent=None, *, snapshot_provider=None):
        super().__init__(context, images, parent)
        self.changed.connect(self.stateChanged.emit)
        self.snapshot_provider = snapshot_provider or partial(build_current_snapshot, context)
        self._current_record = None
        self._report_text = ''
        self._freshness = ''
        self._count = ''
        self._status = 'AI 建议仅供人工复核，不会修改检测记录或审批状态。'
        self._runner.succeeded.connect(self._generation_finished)
        try:
            self._count = self._counts(self.snapshot_provider())
        except Exception:
            self._count = '当前业务摘要读取失败'
        self.loadLast()

    @Property(str, notify=stateChanged)
    def reportText(self):
        return self._report_text

    @Property(str, notify=stateChanged)
    def freshnessText(self):
        return self._freshness

    @Property(str, notify=stateChanged)
    def countText(self):
        return self._count

    @property
    def current_record(self):
        return deepcopy(self._current_record)

    @staticmethod
    def _counts(snapshot):
        return (f"检测记录共 {snapshot.get('total_records', 0)} 条；"
                f"发送 {len(snapshot.get('inspections', []))} 条摘要；"
                f"省略 {snapshot.get('omitted_records', 0)} 条；"
                f"候选方案 {len(snapshot.get('plans', []))} 项。")

    @Slot()
    def openSettings(self):
        if not self._closed:
            self.settingsRequested.emit()

    @Slot()
    def generate(self):
        if self._closed or self._busy:
            return
        try:
            snapshot = deepcopy(self.snapshot_provider())
            self._count = self._counts(snapshot)
        except Exception:
            self._status_changed('无法读取当前业务摘要，请稍后重试。')
            return
        if not snapshot.get('total_records') or not snapshot.get('inspections'):
            self._status_changed('当前没有可分析的检测记录，不会发送 API 请求。')
            return
        config = self.context.ai_service.config
        if not config.api_key:
            self._status_changed('请先在 DeepSeek 设置中配置 API 密钥。')
            return
        self._busy = True
        self._status_changed('正在向 DeepSeek 发送业务摘要（不上传图片）；请稍候…')
        # Only the service and Python values reach the worker, never a QObject.
        self._runner.start('ai', partial(_analyze, self.context.ai_service),
                           {'snapshot': snapshot, 'config': config})

    def _generation_finished(self, task_id, value):
        if self._closed or not value:
            return
        self._busy = False
        if 'error' in value:
            self._status_changed(value['error'])
            return
        snapshot, result = value['snapshot'], value['result']
        try:
            record = self.context.storage.save_ai_analysis(snapshot, result)
            saved = True
        except Exception:
            record = {'snapshot': snapshot, **result}
            saved = False
        if not self._display_record(record):
            if not saved:
                self._status_changed('分析未保存，且报告格式化失败；请手动重试。')
            return
        self._status_changed('分析已保存。' if saved else '分析已生成但未保存；请立即导出 TXT 或稍后重试。')

    def _display_record(self, record):
        try:
            report_text = format_analysis_report(record)
            count = self._counts(record['snapshot'])
            stable = deepcopy(record)
        except Exception:
            self._status_changed('报告格式化失败，请稍后重试。')
            return False
        self._current_record = stable
        self._report_text = report_text
        self._count = count
        self.refreshFreshness()
        return True

    @Slot()
    def refreshFreshness(self):
        if self._closed:
            return
        if self._current_record is None:
            self._freshness = ''
        else:
            try:
                changed = self.snapshot_provider().get('fingerprint') != self._current_record['snapshot'].get('fingerprint')
            except Exception:
                self._freshness = '无法核对当前数据，请人工确认分析时点。'
            else:
                self._freshness = ('当前数据已变化，本报告基于生成时的历史快照。' if changed else
                                   '报告快照与当前数据一致。')
        self.changed.emit()

    @Slot()
    def loadLast(self):
        if self._closed or self._busy:
            return
        try:
            records = self.context.storage.list_ai_analyses(limit=1)
        except Exception:
            self._status_changed('读取历史分析失败，请检查本地数据库。')
            return
        if records:
            if self._display_record(records[0]):
                self._status_changed('已读取上次分析。')
        else:
            self._status_changed('暂无历史分析。点击“生成 AI 分析”后才会发送请求。')

    @Slot(str)
    def exportTxt(self, location):
        if self._closed or not location:
            return
        self.refreshFreshness()
        if not self._report_text:
            self._status_changed('当前没有可导出的分析报告。')
            return
        url = QUrl(location)
        if url.isLocalFile():
            if url.host() not in ('', 'localhost'):
                self._status_changed('请选择本地文件位置导出。')
                return
            path = url.toLocalFile()
        elif url.scheme() and not re.match(r'^[a-zA-Z]:[\\/]', location):
            self._status_changed('请选择本地文件位置导出。')
            return
        else:
            path = location
        try:
            Path(path).write_text(self._report_text, encoding='utf-8')
        except (OSError, ValueError):
            self._status_changed('导出失败，请选择可写入的位置。')
        else:
            self._status_changed('报告已导出。')
