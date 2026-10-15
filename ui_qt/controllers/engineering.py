"""QML engineer navigation and read-only road/bridge detection adapters."""
from pathlib import Path
from uuid import uuid4

from matplotlib.figure import Figure
from matplotlib import font_manager
from PIL import Image
from PySide6.QtCore import QObject, Property, QUrl, Signal, Slot

from app_config import ROAD_DISPLAY_CONF, BRIDGE_DISPLAY_CONF, BRIDGE_YOLO_IOU, get_road_model_path
from ui_qt.workers import TaskRunner

IMAGE_SUFFIXES = ('.jpg', '.jpeg', '.png', '.bmp')
VIDEO_SUFFIXES = ('.mp4', '.avi', '.mov', '.mkv')


def local_path(value):
    """Accept local paths/QML file URLs without losing Chinese or embedded spaces."""
    if isinstance(value, QUrl):
        return value.toLocalFile() if value.isLocalFile() else ''
    value = str(value or '')
    url = QUrl(value)
    if url.isLocalFile():
        return url.toLocalFile()
    # Drive-letter paths are not remote URL schemes on Windows.
    if url.scheme() and not (len(url.scheme()) == 1 and len(value) > 2 and value[1] == ':'):
        return ''
    return value


def first_legal_file(values, suffixes):
    for value in values:
        path = local_path(value)
        if path and Path(path).suffix.lower() in suffixes and Path(path).is_file():
            return path
    return ''


from ui_qt.chart_style import style_figure


class EngineeringController(QObject):
    navigate = Signal(str)
    notice = Signal(str, str)

    def __init__(self, context, images, parent=None):
        super().__init__(parent)
        self.context, self.images = context, images
        self._closed = False

    @Slot(str)
    def openModule(self, kind):
        if self._closed:
            return
        if kind in ('road', 'bridge', 'cable'):
            self.navigate.emit(kind)
        elif kind == 'tunnel':
            self.notice.emit('未接入', '隧道识别未纳入当前单机版，当前只接入道路、桥梁与索力模块。')

    @Slot()
    def close(self, *, wait=False):
        self._closed = True


class DetectorController(QObject):
    changed = Signal()
    notice = Signal(str, str)

    def __init__(self, context, images, scene='road', parent=None):
        super().__init__(parent)
        aliases = {'road': 'road', '道路': 'road', 'bridge': 'bridge', '桥梁': 'bridge'}
        if scene not in aliases:
            raise ValueError('Unsupported engineer detector scene')
        self.context, self.images = context, images
        self._scene = aliases[scene]
        self._closed = self._busy = False
        self._path = self._chart = self._error = self._result = ''
        self._status = '状态：就绪'
        self._key = 'detector-' + uuid4().hex
        self._zoom = 1.
        self.figure = Figure(figsize=(7.4, 5.8), dpi=100)
        self.figure.add_subplot(111).axis('off')
        self._runner = TaskRunner(self)
        self._runner.succeeded.connect(self._succeeded)
        self._runner.failed.connect(self._failed)

    @Property(str, constant=True)
    def scene(self): return self._scene

    @Property(str, constant=True)
    def sceneLabel(self): return '道路' if self._scene == 'road' else '桥梁'

    @Property(str, constant=True)
    def paramsText(self):
        if self._scene == 'road':
            return ('[系统参数]\n本地模型:\n' + ('已配置' if get_road_model_path() else '未配置') +
                    f'\n检测置信度: {ROAD_DISPLAY_CONF:.2f}\n\n适用范围:\n路面裂缝、坑槽、破损、修补痕迹。')
        return f'[系统参数]\n本地模型:\n已配置\n检测置信度: {BRIDGE_DISPLAY_CONF:.2f}\n交并比阈值: {BRIDGE_YOLO_IOU}\n\n适用病害:\n裂缝、锈蚀、掉块。'

    @Property(bool, notify=changed)
    def busy(self): return self._busy
    @Property(str, notify=changed)
    def filePath(self): return self._path
    @Property(str, notify=changed)
    def chartUrl(self): return self._chart
    @Property(str, notify=changed)
    def statusText(self): return self._status
    @Property(str, notify=changed)
    def resultText(self): return self._result
    @Property(str, notify=changed)
    def errorText(self): return self._error

    def _show_image(self, image):
        axis = self.figure.axes[0]
        axis.clear(); axis.imshow(image); axis.axis('off')
        style_figure(self.figure, self._zoom)
        self._chart = self.images.publish(self.figure, key=self._key)

    @Slot(float, float)
    def resizeChart(self, width, height):
        if self._closed or width < 2 or height < 2:
            return
        width, height = min(4096, round(width)), min(4096, round(height))
        self.figure.set_size_inches(width / self.figure.dpi, height / self.figure.dpi, forward=False)
        if self._chart:
            self._chart = self.images.publish(self.figure, key=self._key)
            self.changed.emit()

    @Slot(float)
    def setZoom(self, zoom):
        if self._closed: return
        self._zoom = max(.85, min(2., float(zoom)))
        if self._chart:
            style_figure(self.figure, self._zoom)
            self._chart = self.images.publish(self.figure, key=self._key)
            self.changed.emit()

    @Slot(str)
    def selectFile(self, value):
        if self._closed:
            return
        path = local_path(value)
        if not path:
            return
        self._runner.cancel('detection')
        self._busy = False
        self._error = self._result = ''
        try:
            if Path(path).suffix.lower() not in IMAGE_SUFFIXES:
                raise ValueError('请导入图片文件。')
            with Image.open(path) as image:
                image.load()
                self._show_image(image.copy())
        except (OSError, ValueError) as error:
            self._path = ''
            self._status = '状态：图像读取失败'
            self._error = f'无法读取{self.sceneLabel}图片: {error}'
            self.notice.emit('错误', self._error)
        else:
            self._path = path
            self._status = '状态：图像已载入'
        self.changed.emit()

    @Slot('QVariantList')
    def dropFiles(self, values):
        if self._closed:
            return
        path = first_legal_file(values, IMAGE_SUFFIXES)
        if path:
            self.selectFile(path)
        else:
            self._error = '请拖入图片文件。'
            self.notice.emit('提示', self._error)
            self.changed.emit()

    @Slot()
    def runDetection(self):
        if self._closed or self._busy:
            return
        if not self._path:
            self._error = f'请先导入{self.sceneLabel}图像'
            self.notice.emit('提示', self._error)
            self.changed.emit()
            return
        service = self.context.detection_service
        self._busy, self._error, self._result = True, '', ''
        self._status = '状态：正在识别，请稍候...'
        self.changed.emit()
        def detect(payload, cancel_event, progress):
            if cancel_event.is_set(): return None
            try:
                # Engineer windows deliberately never save a detection record.
                return service.run_detection(payload['scene'], payload['path'])
            except Exception as error:
                return {'error': f'{type(error).__name__}: {error}'}
        self._runner.start('detection', detect, {'scene': self._scene, 'path': self._path})

    @Slot(str, object)
    def _succeeded(self, task_id, result):
        if self._closed or task_id != 'detection' or result is None:
            return
        self._busy = False
        if 'error' in result:
            self._failed(task_id, result['error'])
            return
        try:
            self._show_image(result['annotated_image'])
            prefix = '道路病害分析完成！' if self._scene == 'road' else '桥梁病害识别完成！'
            detail = '处疑似道路病害。' if self._scene == 'road' else '处疑似病害。'
            self._result = f"{prefix}\n共发现 {result['defect_count']} {detail}\n主导病害：{result['dominant_label']} | 风险等级：{result['severity_level']}"
        except Exception as error:
            self._failed(task_id, str(error)); return
        self._status = '状态：检测完成，结果已生成'
        self.changed.emit()
        self.notice.emit('检测结果' if self._scene == 'road' else '检测成功', self._result)

    @Slot(str, str)
    def _failed(self, task_id, message):
        if self._closed or task_id != 'detection': return
        self._busy = False
        self._status = '状态：检测失败'
        self._error = f'{self.sceneLabel}病害识别出错: {message}'
        self.changed.emit()
        self.notice.emit('推理失败', self._error)

    @Slot()
    def close(self, *, wait=False):
        self._closed, self._busy = True, False
        self._runner.close(wait=wait)
        self.images.release(self._key)
        self.figure.clear()
