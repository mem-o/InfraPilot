"""Qt-only lifetime/input adapter for the shared, frozen cable analysis core."""
import math
from pathlib import Path
from threading import Lock
from uuid import uuid4

from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import RendererAgg
from PySide6.QtCore import QObject, Property, Signal, Slot

from services import cable_analysis as cable
from services import cable_video_worker
from ui_qt.controllers.engineering import VIDEO_SUFFIXES, first_legal_file, local_path, style_figure
from ui_qt.workers import TaskRunner

# Keep one interactive cable selection active across QML windows. OpenCV itself
# runs on its isolated child process main thread, never this Qt6 worker thread.
_TRACKING_LOCK = Lock()


class CableForceController(QObject):
    changed = Signal()
    notice = Signal(str, str)

    def __init__(self, context, images, parent=None):
        super().__init__(parent)
        self.context, self.images = context, images
        self._closed = self._busy = False
        self._path = self._chart = self._error = ''
        self._result = '等待分析...\n'
        self._status, self._progress_text, self._progress = '状态：就绪', '进度：等待分析', 0.
        self._key = 'cable-' + uuid4().hex
        self._zoom = 1.
        self._requested_sample_rate = 30.
        self.figure = Figure(figsize=(11.4, 6.5), dpi=100)
        for idx in range(4):
            axis = self.figure.add_subplot(2, 2, idx + 1)
            axis.set_title(f'分量 {idx + 1}', pad=16)
            axis.set_xlabel('频率', labelpad=6)
            axis.set_ylabel('幅值', labelpad=6)
        self._layout_chart()
        self._runner = TaskRunner(self)
        self._runner.succeeded.connect(self._succeeded)
        self._runner.failed.connect(self._failed)
        self._runner.progress.connect(self._progressed)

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
    @Property(float, notify=changed)
    def progress(self): return self._progress
    @Property(str, notify=changed)
    def progressText(self): return self._progress_text

    def _layout_chart(self):
        for axis in self.figure.axes:
            axis.title.set_y(1.05)
            axis.xaxis.labelpad = axis.yaxis.labelpad = 6
        style_figure(self.figure, self._zoom)
        # Keep the legacy 2x2 arrangement and default spacing. On short QML
        # viewports reserve actual font pixels so titles/axis labels stay visible.
        height = self.figure.bbox.height
        top_margin = max(.10 * height, 48 * self._zoom)
        bottom_margin = max(.11 * height, 48 * self._zoom)
        gap = max(1., 84 * self._zoom)
        axis_height = max(8., (height - top_margin - bottom_margin - gap) / 2.)
        self.figure.subplots_adjust(left=.065, right=.987,
            top=1 - min(.4, top_margin / height), bottom=min(.4, bottom_margin / height),
            wspace=.16, hspace=max(1.20, gap / axis_height))
        # Reserve the actual rendered gap, not only nominal font sizes. Tight
        # bboxes update label positions without drawing another full bitmap.
        renderer = RendererAgg(int(self.figure.bbox.width), int(height), self.figure.dpi)
        for _ in range(3):
            for axis in self.figure.axes:
                axis.get_tightbbox(renderer)
            clearance = min(
                self.figure.axes[upper].xaxis.label.get_window_extent(renderer).y0 -
                self.figure.axes[lower].title.get_window_extent(renderer).y1
                for upper, lower in ((0, 2), (1, 3)))
            required = 4 * self._zoom - clearance
            if required <= 0:
                break
            params = self.figure.subplotpars
            span = (params.top - params.bottom) * height
            current_gap = params.hspace * span / (2 + params.hspace)
            target_gap = min(span - 16, current_gap + required + 1)
            if target_gap <= current_gap:
                break
            self.figure.subplots_adjust(hspace=2 * target_gap / (span - target_gap))

    @Slot(float, float)
    def resizeChart(self, width, height):
        if self._closed or width < 2 or height < 2:
            return
        width, height = min(4096, round(width)), min(4096, round(height))
        self.figure.set_size_inches(width / self.figure.dpi, height / self.figure.dpi, forward=False)
        self._layout_chart()
        self.refreshChart()

    @Slot(float)
    def setZoom(self, zoom):
        if self._closed: return
        self._zoom = max(.85, min(2., float(zoom)))
        self._layout_chart()
        self.refreshChart()

    @Slot()
    def refreshChart(self):
        if not self._closed:
            self._chart = self.images.publish(self.figure, key=self._key)
            self.changed.emit()

    @Slot(str)
    def selectFile(self, value):
        if self._closed or self._busy:
            return
        path = local_path(value)
        if not path:
            return
        self._error = ''
        if Path(path).suffix.lower() not in VIDEO_SUFFIXES or not Path(path).is_file():
            self._error = '请选择可读取的视频文件。'
            self.notice.emit('提示', self._error)
        else:
            self._path = path
            self._result = f'已选择: {Path(path).name}\n'
        self.changed.emit()

    @Slot('QVariantList')
    def dropFiles(self, values):
        if self._closed or self._busy:
            return
        path = first_legal_file(values, VIDEO_SUFFIXES)
        if path:
            self.selectFile(path)
        else:
            self._error = '请拖入视频文件。'
            self.notice.emit('提示', self._error)
            self.changed.emit()

    @Slot(str, str, str, str)
    def startAnalysis(self, block_size, max_error, sample_rate, video_fps):
        if self._closed or self._busy:
            return
        if not self._path:
            self._error = '请先选择视频文件！'
            self.notice.emit('提示', self._error)
            self.changed.emit()
            return
        try:
            block_size, sample_rate, video_fps = int(block_size), float(sample_rate), float(video_fps)
            if not math.isfinite(sample_rate) or sample_rate <= 0:
                raise ValueError('采样频率必须大于 0')
            if not math.isfinite(video_fps) or video_fps <= 0:
                raise ValueError('视频帧率必须大于 0')
            if block_size <= 0:
                raise ValueError('块大小必须大于 0')
        except (ValueError, OverflowError) as error:
            self._error = f'参数无效: {error}'
            self.notice.emit('参数错误', self._error)
            self.changed.emit()
            return
        # max_error is intentionally not parsed/applied: the legacy UI displays
        # it but its optical-flow/decomposition algorithm never used the field.
        self._requested_sample_rate = sample_rate
        self._busy, self._error = True, ''
        self._status, self._progress_text, self._progress = '状态：等待索力点选取', '进度：等待点选索力点', 0.
        self._result += '>>> 请在弹出的窗口中直接点击索力点...\n'
        self.changed.emit()

        def track(payload, cancel_event, progress):
            if not _TRACKING_LOCK.acquire(blocking=False):
                return {'error': '已有索力点选或跟踪窗口正在运行，请结束后重试。'}
            try:
                result = cable_video_worker.track_video(
                    payload['path'], payload['block_size'], payload['video_fps'], payload['sample_rate'],
                    progress_callback=lambda percent, text: progress({'percent': percent, 'text': text}),
                    cancel_event=cancel_event)
                if cancel_event.is_set(): return None
                return result
            except Exception as error:
                return {'error': str(error)}
            finally:
                _TRACKING_LOCK.release()
        self._runner.start('tracking', track, {'path': self._path, 'block_size': block_size,
                                               'sample_rate': sample_rate, 'video_fps': video_fps})

    @Slot(str, object)
    def _progressed(self, task_id, value):
        if self._closed or task_id != 'tracking': return
        self._progress = max(0., min(100., float(value['percent'])))
        self._progress_text = value['text']
        self._status = '状态：正在跟踪视频...'
        self.changed.emit()

    @Slot(str, object)
    def _succeeded(self, task_id, payload):
        if self._closed or payload is None: return
        if isinstance(payload, dict) and 'error' in payload:
            self._failed(task_id, payload['error']); return
        if task_id == 'tracking':
            if payload.status == 'cancelled':
                self._busy = False
                self._status = '状态：已取消'
                self._result += (payload.message or '已取消索力点选取。') + '\n'
                self.changed.emit(); return
            if payload.points is None or len(payload.points) < 10:
                self._failed(task_id, '追踪样本点不足，无法完成频谱分析。'); return
            self._result += f'追踪完成，共获取 {len(payload.points)} 个样本点。\n'
            self._status, self._progress_text, self._progress = '状态：正在进行频谱分析...', '进度：正在进行频谱分析', 90.
            self.changed.emit()
            # Snapshot only data/rate. Cancel/close prevents this second stage
            # and TaskRunner ignores a previous generation's late completion.
            def analyze(data, cancel_event, progress):
                if cancel_event.is_set(): return None
                try:
                    imfs, frequencies = cable.CableAnalysisCore.analyze_signal(data['points'], data['sample_rate'])
                    return {'imfs': imfs, 'freqs': frequencies, 'sample_rate': data['sample_rate'], 'has_emd': cable.HAS_EMD}
                except Exception as error:
                    return {'error': str(error)}
            self._runner.start('signal', analyze, {'points': payload.points, 'sample_rate': payload.sample_rate or self._requested_sample_rate})
        elif task_id == 'signal':
            try:
                cable.CableAnalysisCore.plot_spectra(self.figure.axes, payload['imfs'], payload['sample_rate'])
                self._layout_chart()
                self._chart = self.images.publish(self.figure, key=self._key)
            except Exception as error:
                self._failed(task_id, str(error)); return
            self._result += '正在进行分解和频谱分析...\n' + '-' * 30 + '\n分析结果（主要频率）:\n'
            for idx, frequency in enumerate(payload['freqs']):
                if frequency > 0:
                    label = f'分量 {idx + 1}' if payload['has_emd'] else ('原始信号' if idx == 0 else '空')
                    self._result += f'{label}: {frequency:.3f} 次/秒\n'
            self._busy = False
            self._status, self._progress_text, self._progress = '状态：分析完成', '进度：分析完成', 100.
            self.changed.emit()

    @Slot(str, str)
    def _failed(self, task_id, message):
        if self._closed: return
        self._busy = False
        self._error = message
        self._status, self._progress_text, self._progress = '状态：分析失败', '进度：分析失败', 0.
        self._result += f'发生错误: {message}\n'
        self.changed.emit()
        self.notice.emit('分析失败', message)

    @Slot()
    def cancelAnalysis(self):
        if self._closed or not self._busy: return
        self._runner.cancel('tracking'); self._runner.cancel('signal')
        self._busy = False
        self._status, self._progress_text = '状态：已取消', '进度：已取消'
        self._result += '已取消索力分析。\n'
        self.changed.emit()

    @Slot()
    def close(self, *, wait=False):
        self._closed, self._busy = True, False
        self._runner.close(wait=wait)
        self.images.release(self._key)
        self.figure.clear()
