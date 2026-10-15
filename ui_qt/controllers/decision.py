"""Immutable displayed decisions and one-use trusted UI confirmation."""
from copy import deepcopy
from pathlib import Path
import uuid
from matplotlib.figure import Figure
from PySide6.QtCore import Property, Signal, Slot
from services.dispatch_order import DEFAULT_DISPATCH_ORDER_DIR
from services.decision_support import generate_maintenance_plans
from services.detection_service import localize_label
from services.decision_execution import issue_plan
from services.infra.contracts import content_hash
from services.infra.repository import InfraRepository
from ui_qt.controllers.common import ViewController


class DecisionController(ViewController):
    analysisRequested = Signal()
    stateChanged = Signal()
    confirmationRequested=Signal()
    def __init__(self,context,images,parent=None,*,output_dir=None):
        super().__init__(context,images,parent)
        self.changed.connect(self.stateChanged.emit)
        self.output_dir=Path(output_dir or DEFAULT_DISPATCH_ORDER_DIR)
        self._snapshot={}; self._plans=[]; self._alerts=[]; self._high_attention=False; self._trend={}; self._operations={}; self._confirmation={}
        self.figure=Figure(figsize=(7,3.6),dpi=100)
    @Property('QVariantList',notify=stateChanged)
    def planRows(self):return deepcopy(self._plans)
    @Property('QVariantList',notify=stateChanged)
    def alertRows(self):return deepcopy(self._alerts)
    @Property(str,notify=stateChanged)
    def alertText(self):return ' | '.join(self._alerts) or '当前无待处理检测记录。'
    @Property(str,notify=stateChanged)
    def alertColor(self):return '#E75F72' if self._high_attention else '#FF9F43' if self._alerts else '#5F7390'
    @Property(int,notify=stateChanged)
    def budget(self):return self._snapshot.get('settings',{}).get('monthly_budget',0)
    @Property(int,notify=stateChanged)
    def threshold(self):return self._snapshot.get('settings',{}).get('risk_threshold',0)
    @Property(bool,notify=stateChanged)
    def canApprove(self):return bool(self._operations) and not self._closed
    @Property(str,notify=stateChanged)
    def confirmationToken(self):return self._confirmation.get('token','')
    @Property(str,notify=stateChanged)
    def confirmationKind(self):return self._confirmation.get('kind','')
    @Property(str,notify=stateChanged)
    def confirmationText(self):return self._confirmation.get('text','')
    @property
    def snapshot(self):return deepcopy(self._snapshot)
    @property
    def trend(self):return deepcopy(self._trend)
    @Slot()
    def refresh(self):
        if self._closed:return
        self._confirmation={}
        try:
            self._snapshot=self.context.storage.decision_snapshot()
            self._plans=generate_maintenance_plans(self._snapshot['inspections'],self.budget)
            self._operations={p['plan_id']:'legacy-dispatch:'+content_hash(dict(target_hash=self._snapshot['target_hash'],plan=p,output_dir=str(self.output_dir.resolve()))) for p in self._plans if p['plan_id']!='无方案'}
            self._alerts=[]; self._high_attention=False
            for item in self._snapshot['inspections'][:3]:
                level='高危' if item['severity_level']=='高' or int(item['severity_score'])>=self.threshold else '中危' if item['severity_level']=='中' else '低危'
                self._high_attention = self._high_attention or level=='高危'
                self._alerts.append(f"{level}：{item['scene_type']} / {item['file_name']} / {localize_label(item['dominant_label'])} / 风险分 {item['severity_score']}")
            self._trend=self.context.storage.get_daily_max_severity(days=7)
            self.figure.clear(); axis=self.figure.add_subplot(111)
            if self._trend['has_records']:
                points=self._trend['points']; values=[p['max_severity'] for p in points]
                axis.plot([p['label'] for p in points],values,color='#E75F72',marker='o')
                axis.set_title('最近 7 天每日最高风险分'); axis.set_xlabel('日期'); axis.set_ylabel('风险分')
                axis.axhline(y=self.threshold,color='#FF9F43',linestyle='--',linewidth=1.5,label='关注阈值')
                axis.set_ylim(0,max(100,max(values+[self.threshold])+10)); axis.legend()
            else:
                axis.axis('off'); axis.text(.5,.5,'最近 7 天暂无检测数据',ha='center',va='center',color='#5F7390')
            self.publish(self.figure)
        except Exception as exc:
            self._plans=[]; self._operations={}; self.message('加载失败',f'无法加载决策数据：{type(exc).__name__}')
        self.changed.emit()
    @Slot(str)
    def requestApproval(self,plan_id):
        if self._closed:return
        self._confirmation={}
        plan=next((p for p in self._plans if p['plan_id']==plan_id and p.get('linked_inspection_ids')),None)
        if plan is None:self.message('提示','请先在上方表格中选中一个可执行方案。');return
        if self._snapshot['needs_migration']:
            data=dict(kind='migration',text='首次下发需要增加事务与恢复记录。将先备份，再验证并升级数据库，保留历史记录。升级后方案会刷新，请重新确认下发。是否继续？')
        else:
            data=dict(kind='dispatch',plan=deepcopy(plan),snapshot=deepcopy(self._snapshot),operation=self._operations[plan_id],text=f"确认批准 {plan['plan_id']} {plan['plan_name']}？\n预计成本：{plan['estimated_cost']} 万。\n关联检测记录：{len(plan['linked_inspection_ids'])} 条。")
        self._confirmation=dict(data,token=uuid.uuid4().hex); self.changed.emit(); self.confirmationRequested.emit()
    @Slot()
    def cancelApproval(self):self._confirmation={}; self.changed.emit()
    @Slot(str)
    def confirmApproval(self,token):
        if self._closed or not token or token!=self.confirmationToken:return
        action=self._confirmation; self._confirmation={}; self.changed.emit()
        if action['kind']=='migration':
            try:migration=InfraRepository(self.context.storage.db_path).migrate()
            except Exception as exc:self.message('升级失败',str(exc));return
            self.refresh(); self.message('升级完成',f'已备份：{migration.backup_path}\n方案已刷新，请重新选择并确认下发。');return
        plan=action['plan']; snapshot=action['snapshot']; ids=set(plan['linked_inspection_ids'])
        linked=[i for i in snapshot['inspections'] if i['id'] in ids]
        try:
            receipt=issue_plan(self.context.storage,plan,linked,self.output_dir,operation_id=action['operation'],expected_hash=snapshot['target_hash'])
        except Exception as exc:
            if isinstance(exc,ValueError):self.refresh()
            self.message('下发失败',f'下发未完成：{exc}');return
        if receipt['state']!='committed':self.message('下发待核对',receipt.get('reason','请核对恢复记录和下发单。'));return
        decision=receipt['decision']; self.refresh()
        self.message('批准成功',f"方案 {plan['plan_id']} 已完成本地下发。\n本地决策编号：{decision['id']}\n已更新检测记录：{receipt['affected_count']} 条\nTXT下发单：{decision['dispatch_text_path']}\nCSV下发单：{decision['dispatch_csv_path']}")
    @Slot()
    def openAnalysis(self):
        if not self._closed:self.analysisRequested.emit()
    @Slot()
    def close(self,*,wait=False):
        self._confirmation={}; super().close(wait=wait)
