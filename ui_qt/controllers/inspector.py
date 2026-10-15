"""Inspection workbench: capture immutable UI inputs, then persist successful live results."""
import csv
from datetime import datetime
from pathlib import Path
from copy import deepcopy
from PIL import Image
import numpy as np
from matplotlib.figure import Figure
from PySide6.QtCore import Property, Signal, Slot
from app_config import CSV_EXPORT_ENCODING
from services.detection_service import localize_label
from ui_qt.controllers.common import ViewController,local_path
from ui_qt.workers import TaskRunner


class InspectorController(ViewController):
    stateChanged = Signal()
    def __init__(self,context,images,parent=None):
        super().__init__(context,images,parent)
        self.changed.connect(self.stateChanged.emit)
        self._file=''; self._scene='道路'; self._offline=False; self._busy=False; self._logs=[]
        self.figure=Figure(figsize=(9,3.6),dpi=100)
        self._runner=TaskRunner(self); self._runner.succeeded.connect(self._success); self._runner.failed.connect(self._failure)
        self.log('等待采集图像...')
    @Property(str,notify=stateChanged)
    def filePath(self):return self._file
    @Property(str,notify=stateChanged)
    def scene(self):return self._scene
    @Property(bool,notify=stateChanged)
    def offline(self):return self._offline
    @Property(bool,notify=stateChanged)
    def busy(self):return self._busy
    @Property(str,notify=stateChanged)
    def logText(self):return '\n'.join(self._logs)
    @Property('QVariantList',notify=stateChanged)
    def deviceRows(self):
        return [dict(name='采集设备',status='本地工作站'),dict(name='最近文件',status=Path(self._file).name if self._file else '未采集'),dict(name='识别场景',status=self._scene),dict(name='数据同步',status='离线缓存' if self._offline else '实时同步')]
    def log(self,text):
        self._logs.append(f'[{datetime.now():%Y-%m-%d %H:%M:%S}] {text}'); self.changed.emit()
    @Slot(str)
    def setScene(self,value):
        if self._closed or self._busy or value not in ('道路','桥梁'):return
        self._scene=value; self.log(f'识别场景已切换为：{value}')
    @Slot(bool)
    def setOffline(self,value):
        if self._closed or self._busy:return
        self._offline=value; self.log('已切换至离线模式，后续检测记录将标记为本地缓存。' if value else '已切换至实时同步模式，后续检测记录将标记为实时同步。')
    def _render(self,image,title):
        self.figure.clear(); ax=self.figure.add_subplot(111); ax.imshow(image); ax.axis('off'); ax.set_title(title)
        self.publish(self.figure)
    @Slot(str)
    def collect(self,value):
        if self._closed or self._busy or not value:return
        path=local_path(value)
        try:
            with Image.open(path) as image: pixels=np.array(image.convert('RGB'))
            self._render(pixels,f'采集图像预览：{Path(path).name}')
        except (OSError,ValueError,SyntaxError) as exc:
            self.message('采集失败',f'无法读取图像文件：{exc}'); return
        self._file=path; self.log(f'采集成功：{Path(path).name}')
    @Slot('QVariantList')
    def dropFiles(self,values):
        for value in values:
            path=local_path(value)
            if Path(path).suffix.lower() in ('.jpg','.jpeg','.png','.bmp') and Path(path).is_file():
                self.collect(path);return
        self.message('文件类型错误','请拖入 JPG、PNG、JPEG 或 BMP 图像。')
    @Slot()
    def detect(self):
        if self._closed or self._busy:return
        if not self._file:self.message('提示','请先采集待检测图像。');return
        self._busy=True; self.log('正在执行视觉检测...')
        inputs=dict(path=self._file,file_name=Path(self._file).name,scene=self._scene,offline=self._offline)
        service=self.context.detection_service
        def run(payload,cancel,progress):
            if cancel.is_set():return None
            result=service.run_detection(payload['scene'],payload['path'])
            return dict(inputs=payload,result=result)
        self._runner.start('detect',run,inputs)
    def _success(self,ident,result):
        if self._closed or result is None:return
        self._busy=False
        payload=result['result']; inputs=result['inputs']
        try:
            record=self.context.storage.save_inspection(dict(scene_type=payload['scene_label'],source_path=inputs['path'],file_name=inputs['file_name'],offline_mode=inputs['offline'],defect_count=payload['defect_count'],max_confidence=payload['max_confidence'],avg_confidence=payload['avg_confidence'],severity_score=payload['severity_score'],severity_level=payload['severity_level'],dominant_label=payload['dominant_label'],labels_json=payload['label_counts'],status='new'))
            self._render(payload['annotated_image'],f"{payload['scene_label']}检测结果：{payload['dominant_label']} / 风险{payload['severity_level']}")
        except Exception as exc:
            self.message('检测结果保存失败',f'请核对记录后重试：{type(exc).__name__}');return
        self.log(f"检测完成：{payload['scene_label']} | 缺陷 {payload['defect_count']} 处 | 主导病害 {payload['dominant_label']} | 风险分 {payload['severity_score']}")
        self.log(f"检测记录已写入本地数据库：{record['id']}")
        self.message('检测完成',f"检测完成，已保存本地记录。\n记录编号：{record['id']}\n主导病害：{payload['dominant_label']} | 风险等级：{payload['severity_level']}")
    def _failure(self,ident,message):
        if self._closed:return
        self._busy=False; self.log(f'检测失败：{message}'); self.message('检测失败',message)
    @Slot()
    def cancel(self):
        if self._closed:return
        self._runner.cancel('detect'); self._busy=False; self.log('已取消检测；晚到结果不会保存。')
    @Slot(str)
    def exportRecords(self,value):
        if self._closed or not value:return
        path=local_path(value)
        rows=sorted(self.context.storage.list_inspections(limit=200),key=lambda item:item.get('created_at',''),reverse=True)
        try:
            with open(path,'w',newline='',encoding=CSV_EXPORT_ENCODING) as handle:
                writer=csv.writer(handle)
                writer.writerows([['导出时间',datetime.now().strftime('%Y-%m-%d %H:%M:%S')],['同步模式','离线缓存' if self._offline else '实时同步'],['最近采集文件',Path(self._file).name if self._file else '未采集'],['当前识别场景',self._scene],[],['最近一次设备状态快照'],['设备项','状态']])
                writer.writerows([[row['name'],row['status']] for row in self.deviceRows])
                writer.writerows([[],['本地检测记录摘要'],['记录编号','检测时间','场景','文件名','缺陷数','风险等级','风险分','主导病害','状态']])
                for row in rows:
                    writer.writerow([row.get('id',''),row.get('created_at',''),row.get('scene_type',''),row.get('file_name',''),row.get('defect_count',0),row.get('severity_level',''),row.get('severity_score',0),localize_label(row.get('dominant_label','')),{'new':'待处理','approved':'已批准'}.get(row.get('status'),row.get('status',''))])
        except OSError as exc:self.message('导出失败',f'写入记录文件失败：{exc}');return
        self.log(f'检测记录已导出：{path}'); self.message('导出成功',f'记录文件已导出至：\n{path}')
    @Slot()
    def close(self,*,wait=False):
        self._busy=False; self._runner.close(wait=wait); super().close(wait=wait)
