"""Legacy administrator settings and ten-second status refresh in Qt."""
from copy import deepcopy
from PySide6.QtCore import Property, Signal, Slot, QTimer
from services.storage import SETTING_MONTHLY_BUDGET, SETTING_RISK_THRESHOLD
from ui_qt.controllers.common import ViewController
from ui_qt.workers import TaskRunner


class AdminController(ViewController):
    settingsRequested = Signal()
    stateChanged = Signal()
    def __init__(self,context,images,parent=None):
        super().__init__(context,images,parent)
        self.changed.connect(self.stateChanged.emit)
        self._settings=context.storage.get_settings_snapshot(); self._status=[]
        self._runner=TaskRunner(self); self._runner.succeeded.connect(self._received)
        self._runner.failed.connect(lambda _id,message:self.message('状态查询失败',message))
        self._timer=QTimer(self); self._timer.setInterval(10000); self._timer.timeout.connect(self.refreshStatus)
    @Property(int,notify=stateChanged)
    def budget(self): return self._settings[SETTING_MONTHLY_BUDGET]
    @Property(int,notify=stateChanged)
    def threshold(self): return self._settings[SETTING_RISK_THRESHOLD]
    @Property('QVariantList',constant=True)
    def capabilityRows(self):
        return [dict(name='道路识别',status='已接入',method='图像检测模型',note='本地道路模型已配置'),dict(name='桥梁识别',status='已接入',method='图像检测模型',note='本地桥梁模型已配置'),dict(name='索力识别',status='已接入',method='视觉跟踪 + 频谱分解',note='视频点选、轨迹跟踪与频谱分析'),dict(name='隧道识别',status='未接入',method='-',note='当前单机版未接入')]
    @Property('QVariantList',notify=stateChanged)
    def statusRows(self): return deepcopy(self._status)
    @Property(int,constant=True)
    def refreshInterval(self): return self._timer.interval()
    @property
    def refreshActive(self): return self._timer.isActive()
    @Slot()
    def activate(self):
        if self._closed:return
        self.refreshStatus(); self._timer.start()
    @Slot()
    def refreshStatus(self):
        if self._closed:return
        service=self.context.status_service
        self._runner.start('status',lambda payload,cancel,progress:service.get_status_snapshot(),{})
    def _received(self,ident,result):
        if self._closed:return
        self._status=result; self.changed.emit()
    def _save(self,value,key,minimum,maximum,error):
        if self._closed:return
        try:
            number=int(value.strip())
            if number<minimum or maximum is not None and number>maximum: raise ValueError()
        except (ValueError,AttributeError): self.message('配置错误',error); return
        try:self.context.storage.set_setting(key,number)
        except Exception as exc:self.message('保存失败',f'无法保存配置：{type(exc).__name__}'); return
        self._settings=self.context.storage.get_settings_snapshot(); self.changed.emit()
        self.message('保存成功',f'已保存：{number}'+(' 万元' if key==SETTING_MONTHLY_BUDGET else ' 分'))
    @Slot(str)
    def saveBudget(self,value): self._save(value,SETTING_MONTHLY_BUDGET,1,None,'月度养护预算必须是大于 0 的正整数。')
    @Slot(str)
    def saveThreshold(self,value): self._save(value,SETTING_RISK_THRESHOLD,1,100,'风险关注阈值必须是 1 到 100 之间的整数。')
    @Slot()
    def openSettings(self):
        if not self._closed:self.settingsRequested.emit()
    @Slot()
    def close(self,*,wait=False):
        self._timer.stop(); self._runner.close(wait=wait); super().close(wait=wait)
