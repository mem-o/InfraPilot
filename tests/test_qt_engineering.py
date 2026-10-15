"""T8: Qt adapters preserve the frozen engineer detection and cable core.

Synthetic signal/video fixtures verify algorithms, not real-media acceptance.
"""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from threading import Event
from types import SimpleNamespace
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import numpy as np
from PIL import Image
from PySide6.QtCore import QCoreApplication, QEvent, QMetaObject, QObject, QPointF, Qt, QUrl, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest

APP = QGuiApplication.instance() or QGuiApplication([])
ROOT = Path(__file__).resolve().parents[1]


def spin_until(predicate, timeout=4):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not predicate():
        APP.processEvents()
        time.sleep(.01)
    APP.processEvents()
    return predicate()


def require_module(case, name):
    case.assertIsNotNone(importlib.util.find_spec(name), f'{name} is not implemented')


class EngineeringTests(unittest.TestCase):
    def test_engineer_routes_and_keeps_tunnel_unavailable(self):
        require_module(self, 'ui_qt.controllers.engineering')
        from ui_qt.controllers.engineering import EngineeringController
        controller = EngineeringController(SimpleNamespace(), None)
        routed, notices = [], []
        controller.navigate.connect(routed.append)
        controller.notice.connect(lambda title, text: notices.append((title, text)))
        for kind in ('bridge', 'cable', 'road', 'tunnel'):
            controller.openModule(kind)
        self.assertEqual(routed, ['bridge', 'cable', 'road'])
        self.assertIn('未接入', notices[0][0])
        controller.close()
        controller.openModule('road')
        self.assertEqual(len(routed), 3)

    def test_detector_uses_shared_service_read_only_and_recovers_after_error(self):
        require_module(self, 'ui_qt.controllers.engineering')
        from services.detection_service import DetectionService
        from ui_qt.controllers.engineering import DetectorController
        from ui_qt.image_provider import FigureImageProvider
        # The production detection service runs normally, with only unavailable
        # YOLO model hardware replaced by a deterministic model boundary.
        image = np.full((35, 60, 3), 255, dtype=np.uint8)
        predicted = SimpleNamespace(names={}, boxes=[], plot=lambda **kwargs: image.copy())
        model = mock.Mock()
        model.predict.side_effect = [RuntimeError('fixture inference failure'), [predicted]]
        service = DetectionService()
        for scene in ('road', 'bridge'):
            with self.subTest(scene=scene), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / '中文 路桥.png'
                Image.fromarray(image).save(path)
                context = SimpleNamespace(detection_service=service, storage=mock.Mock())
                controller = DetectorController(context, FigureImageProvider(), scene=scene)
                controller.selectFile(QUrl.fromLocalFile(str(path)).toString())
                self.assertEqual(controller.filePath, str(path))
                self.assertTrue(controller.chartUrl.startswith('image://figures/'))
                model.predict.side_effect = [RuntimeError('fixture inference failure'), [predicted]]
                with mock.patch.object(service, '_load_model', return_value=(model, 'fixture.pt')):
                    controller.runDetection()
                    self.assertTrue(spin_until(lambda: not controller.busy))
                    self.assertIn('失败', controller.statusText)
                    controller.runDetection()
                    self.assertTrue(spin_until(lambda: not controller.busy))
                self.assertIn('检测完成', controller.statusText)
                self.assertIn('0', controller.resultText)
                self.assertEqual(model.predict.call_args.kwargs['source'], str(path))
                self.assertFalse(model.predict.call_args.kwargs['save'])
                context.storage.assert_not_called()
                self.assertEqual(context.storage.mock_calls, [])
                self.assertEqual(controller.figure.axes[0].get_title(), '')
                controller.close(wait=True)

    def test_drop_selects_first_legal_local_file_preserving_spaces(self):
        require_module(self, 'ui_qt.controllers.engineering')
        from ui_qt.controllers.engineering import DetectorController
        from ui_qt.image_provider import FigureImageProvider
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / '桥梁 图片.PNG'
            Image.new('RGB', (20, 30)).save(path)
            controller = DetectorController(SimpleNamespace(), FigureImageProvider())
            controller.dropFiles(['https://example.com/a.png', str(Path(tmp) / 'bad.txt'), QUrl.fromLocalFile(str(path))])
            self.assertEqual(controller.filePath, str(path))
            controller.dropFiles(['https://example.com/a.png'])
            self.assertIn('图片', controller.errorText)
            controller.selectFile(str(Path(tmp) / 'bad.png'))
            self.assertIn('失败', controller.statusText)
            controller.selectFile(str(path))
            self.assertEqual(controller.errorText, '')
            controller.close(wait=True)

    def test_closing_detector_ignores_late_result_and_fresh_window_reopens(self):
        require_module(self, 'ui_qt.controllers.engineering')
        from ui_qt.controllers.engineering import DetectorController
        from ui_qt.image_provider import FigureImageProvider
        entered, release = Event(), Event()
        def detect(*args):
            entered.set()
            release.wait(3)
            return {'annotated_image': np.zeros((10, 10, 3)), 'defect_count': 0,
                    'dominant_label': '未发现病害', 'severity_level': '低'}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'a.png'
            Image.new('RGB', (10, 10)).save(path)
            context = SimpleNamespace(detection_service=SimpleNamespace(run_detection=detect))
            old = DetectorController(context, FigureImageProvider())
            old.selectFile(str(path))
            old.runDetection()
            self.assertTrue(entered.wait(2))
            old.close()
            release.set()
            old.close(wait=True)
            APP.processEvents()
            self.assertEqual(old.resultText, '')
            new = DetectorController(context, FigureImageProvider())
            new.selectFile(str(path)); new.runDetection()
            self.assertTrue(spin_until(lambda: not new.busy))
            self.assertIn('检测完成', new.statusText)
            new.close(wait=True)


class CableCoreTests(unittest.TestCase):
    def test_shared_core_keeps_sampling_and_fallback_fft_frozen(self):
        require_module(self, 'services.cable_analysis')
        from services.cable_analysis import CableAnalysisCore
        from modules.cable_force import CableForceAnalyzer
        self.assertTrue(issubclass(CableForceAnalyzer, CableAnalysisCore))
        self.assertEqual(CableAnalysisCore._resolve_tracking_sampling(30., 11.), (3, 10.))
        self.assertEqual(CableAnalysisCore._resolve_tracking_sampling(30., 60.), (1, 30.))
        signal = np.column_stack((np.zeros(90), np.sin(2 * np.pi * 3 * np.arange(90) / 30)))
        with mock.patch('services.cable_analysis.HAS_EMD', False):
            imfs, freqs = CableAnalysisCore.analyze_signal(signal, 30.)
        self.assertEqual(imfs.shape, (4, 90))
        np.testing.assert_allclose(imfs[0], signal[:, 1] - signal[:, 1].mean(), atol=1e-15)
        self.assertAlmostEqual(freqs[0], 15 * 9 / 44)
        self.assertEqual(freqs[3], 0)

    def test_emd_failure_and_empty_result_preserve_original_signal(self):
        require_module(self, 'services.cable_analysis')
        from services.cable_analysis import CableAnalysisCore
        data = np.column_stack((np.zeros(12), np.arange(12)))
        for value in (RuntimeError('EMD unavailable'), np.empty((0, 12))):
            with self.subTest(value=type(value).__name__), mock.patch('services.cable_analysis.HAS_EMD', True), mock.patch('services.cable_analysis.EMD', create=True) as emd:
                if isinstance(value, Exception):
                    emd.return_value.emd.side_effect = value
                else:
                    emd.return_value.emd.return_value = value
                imfs, _ = CableAnalysisCore.analyze_signal(data, 30.)
                np.testing.assert_array_equal(imfs[0], data[:, 1] - data[:, 1].mean())
                np.testing.assert_array_equal(imfs[1:], np.zeros((3, 12)))

    def test_qt_import_does_not_pull_in_tk_or_tkagg(self):
        require_module(self, 'ui_qt.controllers.cable_force')
        result = subprocess.run([sys.executable, '-c',
            "import ui_qt.controllers.cable_force, sys; assert 'tkinter' not in sys.modules; assert 'matplotlib.backends.backend_tkagg' not in sys.modules"],
            text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_initial_point_click_and_escape_remain_opencv_interactions(self):
        require_module(self, 'services.cable_analysis')
        from services.cable_analysis import CableAnalysisCore
        import cv2
        frame = np.zeros((25, 30, 3), dtype=np.uint8)
        with mock.patch.multiple('services.cable_analysis.cv2', namedWindow=mock.DEFAULT, resizeWindow=mock.DEFAULT, imshow=mock.DEFAULT, waitKey=mock.DEFAULT, setMouseCallback=mock.DEFAULT), mock.patch.object(CableAnalysisCore, '_draw_overlay_text', side_effect=lambda f,*args:f), mock.patch.object(CableAnalysisCore, '_window_closed', return_value=False):
            with mock.patch('services.cable_analysis.cv2.waitKey', return_value=27):
                self.assertIsNone(CableAnalysisCore._select_initial_point(frame))
            def click(_name, callback):
                callback(cv2.EVENT_LBUTTONDOWN, 12, 9, 0, None)
            with mock.patch('services.cable_analysis.cv2.setMouseCallback', side_effect=click):
                point = CableAnalysisCore._select_initial_point(frame)
            np.testing.assert_array_equal(point, [[[12., 9.]]])

    def test_tracking_skips_frames_preserves_trail_and_cleans_up(self):
        require_module(self, 'services.cable_analysis')
        from services.cable_analysis import CableAnalysisCore, TRACK_WINDOW
        import cv2
        frames = [np.zeros((30, 40, 3), dtype=np.uint8) for _ in range(7)]
        class Capture:
            def __init__(self): self.pos = 0; self.released = False
            def isOpened(self): return True
            def get(self, key): return len(frames) if key == cv2.CAP_PROP_FRAME_COUNT else self.pos
            def read(self):
                self.pos += 1
                return (True, frames[self.pos - 1].copy()) if self.pos <= len(frames) else (False, None)
            def release(self): self.released = True
        capture = Capture()
        with mock.patch('services.cable_analysis.cv2.VideoCapture', return_value=capture), mock.patch.multiple('services.cable_analysis.cv2', destroyAllWindows=mock.DEFAULT, namedWindow=mock.DEFAULT, resizeWindow=mock.DEFAULT, imshow=mock.DEFAULT, waitKey=mock.DEFAULT, circle=mock.DEFAULT), mock.patch.object(CableAnalysisCore, '_select_initial_point', return_value=np.array([[[12., 9.]]], np.float32)), mock.patch.object(CableAnalysisCore, '_window_closed', return_value=False), mock.patch.object(CableAnalysisCore, '_destroy_opencv_windows') as cleanup, mock.patch.object(CableAnalysisCore, '_draw_fast_overlay_text', side_effect=lambda f,*args:f), mock.patch('services.cable_analysis.cv2.calcOpticalFlowPyrLK', return_value=(np.array([[[13., 10.]]], np.float32), np.array([[1]]), None)) as flow:
            with mock.patch('services.cable_analysis.cv2.waitKey', return_value=0), mock.patch('services.cable_analysis.cv2.circle') as circles:
                result = CableAnalysisCore.track_points('fixture.mp4', 91, 30., 10.)
                self.assertEqual(flow.call_count, 2)
                self.assertEqual(circles.call_count, 4)
            self.assertEqual(result.status, 'ok')
            self.assertEqual(result.sample_rate, 10.)
            self.assertEqual(result.points.shape, (2, 2))
            self.assertTrue(capture.released)
            cleanup.assert_called_with('Cable Force Point Selection', TRACK_WINDOW)

    def test_cancellation_before_capture_does_not_open_an_opencv_window(self):
        require_module(self, 'services.cable_analysis')
        from services.cable_analysis import CableAnalysisCore
        cancel = Event(); cancel.set()
        with mock.patch('services.cable_analysis.cv2.VideoCapture') as capture:
            result = CableAnalysisCore.track_points('fixture.mp4', 91, 30., 30., cancel_event=cancel)
        self.assertEqual(result.status, 'cancelled')
        capture.assert_not_called()


class CableControllerTests(unittest.TestCase):
    def test_qt_tracking_uses_process_adapter_instead_of_parent_highgui(self):
        from ui_qt.controllers.cable_force import CableForceController
        from services.cable_analysis import TrackingResult
        from ui_qt.image_provider import FigureImageProvider
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'fixture.mp4'; path.touch()
            controller = CableForceController(SimpleNamespace(), FigureImageProvider())
            controller.selectFile(str(path))
            with mock.patch('services.cable_video_worker.track_video', return_value=TrackingResult('cancelled')) as boundary, mock.patch('services.cable_analysis.CableAnalysisCore.track_points', side_effect=AssertionError('Qt6 parent must never create OpenCV highgui')) as core:
                controller.startAnalysis('91', '3', '30', '30')
                self.assertTrue(spin_until(lambda: not controller.busy))
                self.assertEqual(controller.statusText, '状态：已取消')
                boundary.assert_called_once()
                core.assert_not_called()
            controller.close(wait=True)

    def test_cable_plot_zoom_restores_old_style_and_releases_image_owner(self):
        require_module(self, 'ui_qt.controllers.cable_force')
        from ui_qt.controllers.cable_force import CableForceController
        from ui_qt.image_provider import FigureImageProvider
        images = FigureImageProvider()
        controller = CableForceController(SimpleNamespace(), images)
        self.assertTrue(hasattr(controller, 'resizeChart'), 'chart must redraw at the actual QML viewport size')
        controller.resizeChart(900, 320)
        self.assertEqual(tuple(controller.figure.bbox.size), (900., 320.))
        controller.refreshChart()
        old = controller.chartUrl
        self.assertTrue(hasattr(controller, 'setZoom'), 'chart zoom adapter is missing')
        controller.setZoom(1.5)
        self.assertNotEqual(old, controller.chartUrl)
        self.assertEqual(controller.figure.axes[0].title.get_fontsize(), 21)
        self.assertEqual(controller.figure.axes[0].xaxis.label.get_fontsize(), 16)
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        canvas = FigureCanvasAgg(controller.figure); canvas.draw()
        for axis in controller.figure.axes:
            for label in (axis.title, axis.xaxis.label, axis.yaxis.label):
                bounds = label.get_window_extent(canvas.get_renderer())
                self.assertGreaterEqual(bounds.y0, 0, label.get_text())
                self.assertLessEqual(bounds.y1, controller.figure.bbox.height, label.get_text())
        key = controller._key
        controller.close(wait=True)
        self.assertNotIn(key, images._images)

    def test_tracking_rate_falls_back_to_requested_rate_like_legacy(self):
        require_module(self, 'ui_qt.controllers.cable_force')
        from ui_qt.controllers.cable_force import CableForceController
        from services.cable_analysis import TrackingResult
        from ui_qt.image_provider import FigureImageProvider
        points = np.column_stack((np.zeros(15), np.arange(15)))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'fixture.mp4'; path.touch()
            controller = CableForceController(SimpleNamespace(), FigureImageProvider())
            controller.selectFile(str(path))
            with mock.patch('services.cable_video_worker.track_video', return_value=TrackingResult('ok', points)), mock.patch('services.cable_analysis.CableAnalysisCore.analyze_signal', wraps=__import__('services.cable_analysis', fromlist=['CableAnalysisCore']).CableAnalysisCore.analyze_signal) as analyze:
                controller.startAnalysis('91', '3', '17', '30')
                self.assertTrue(spin_until(lambda: not controller.busy))
                self.assertEqual(analyze.call_args.args[1], 17.)
            controller.close(wait=True)

    def test_less_than_ten_points_errors_and_retry_generates_original_four_panels(self):
        require_module(self, 'ui_qt.controllers.cable_force')
        from ui_qt.controllers.cable_force import CableForceController
        from services.cable_analysis import TrackingResult
        from ui_qt.image_provider import FigureImageProvider
        data = np.column_stack((np.ones(90), np.sin(2 * np.pi * 3 * np.arange(90) / 30)))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / '索力 视频.mp4'; path.touch()
            controller = CableForceController(SimpleNamespace(), FigureImageProvider())
            controller.selectFile(str(path))
            with mock.patch('services.cable_video_worker.track_video', side_effect=[TrackingResult('ok', data[:9], 10.), TrackingResult('ok', data, 10.)]) as track, mock.patch('services.cable_analysis.HAS_EMD', False):
                controller.startAnalysis('91', 'not-used', '10', '30')
                self.assertTrue(spin_until(lambda: not controller.busy))
                self.assertIn('样本点不足', controller.errorText)
                controller.startAnalysis('91', 'not-used', '10', '30')
                self.assertTrue(spin_until(lambda: not controller.busy))
                self.assertIn('分析完成', controller.statusText)
                self.assertIn('90 个样本点', controller.resultText)
                self.assertEqual(track.call_args.args, (str(path), 91, 30., 10.))
            self.assertEqual(len(controller.figure.axes), 4)
            self.assertEqual(controller.figure.axes[0].get_title(), '原始信号')
            self.assertEqual(controller.figure.axes[0].get_xlabel(), '频率')
            self.assertEqual(controller.figure.axes[0].get_ylabel(), '幅值')
            self.assertTrue(controller.chartUrl.startswith('image://figures/'))
            controller.close(wait=True)

    def test_close_cancels_tracking_and_prevents_signal_analysis_after_late_return(self):
        require_module(self, 'ui_qt.controllers.cable_force')
        from ui_qt.controllers.cable_force import CableForceController
        from services.cable_analysis import TrackingResult
        from ui_qt.image_provider import FigureImageProvider
        entered, release = Event(), Event()
        events = []
        def track(*args, cancel_event=None, **kwargs):
            events.append(cancel_event); entered.set(); release.wait(3)
            return TrackingResult('ok', np.ones((12, 2)), 30.)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'fixture.mp4'; path.touch()
            controller = CableForceController(SimpleNamespace(), FigureImageProvider())
            controller.selectFile(str(path))
            with mock.patch('services.cable_video_worker.track_video', side_effect=track), mock.patch('services.cable_analysis.CableAnalysisCore.analyze_signal') as analyze:
                controller.startAnalysis('91', '3', '30', '30')
                self.assertTrue(entered.wait(2))
                controller.close(); self.assertTrue(events[0].is_set())
                release.set(); controller.close(wait=True); APP.processEvents()
                analyze.assert_not_called()
                self.assertNotIn('分析完成', controller.resultText)


class QmlEngineeringTests(unittest.TestCase):
    def test_cable_row_labels_do_not_collide_at_actual_default_minimum_and_zoom_viewports(self):
        from ui_qt.controllers.cable_force import CableForceController
        from ui_qt.image_provider import FigureImageProvider
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        engine = QQmlApplicationEngine(); images = FigureImageProvider()
        engine.addImageProvider('figures', images)
        controller = CableForceController(SimpleNamespace(), images)
        engine.setInitialProperties({'controller': controller})
        engine.load(QUrl.fromLocalFile(str(ROOT / 'ui_qt/qml/CableForceWindow.qml')))
        root = engine.rootObjects()[0]
        samples = np.arange(179) / 30.
        imfs = np.zeros((4, 179)); imfs[0] = 10 * np.sin(2 * np.pi * 2 * samples)
        try:
            QTest.qWait(60)
            for width, height, zoom in ((1180, 812, 1.), (1140, 800, 1.),
                                        (1140, 800, 1.5), (1140, 800, 2.)):
                with self.subTest(width=width, height=height, zoom=zoom):
                    root.resize(width, height); root.setProperty('manualZoom', zoom)
                    QTest.qWait(120)
                    controller._succeeded('signal', {'imfs': imfs, 'freqs': [2.045, 0, 0, 0],
                        'sample_rate': 30., 'has_emd': True})
                    QTest.qWait(60)
                    original_canvas = controller.figure.canvas
                    canvas = FigureCanvasAgg(controller.figure); canvas.draw()
                    renderer = canvas.get_renderer()
                    for upper, lower in ((0, 2), (1, 3)):
                        xlabel = controller.figure.axes[upper].xaxis.label.get_window_extent(renderer)
                        title = controller.figure.axes[lower].title.get_window_extent(renderer)
                        self.assertFalse(xlabel.overlaps(title),
                            f'actual {tuple(controller.figure.bbox.size)} viewport has colliding spectrum labels')
                        self.assertGreaterEqual(xlabel.y0 - title.y1, 4.)
                    controller.figure.set_canvas(original_canvas)
        finally:
            root.close(); controller.close(wait=True); engine.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_engineer_descriptions_clear_buttons_and_return_is_scroll_reachable(self):
        from ui_qt.controllers.engineering import EngineeringController
        from ui_qt.image_provider import FigureImageProvider
        def visual_find(item, predicate):
            if predicate(item): return item
            for child in item.childItems():
                found = visual_find(child, predicate)
                if found is not None: return found
            return None
        messages = []
        previous_handler = qInstallMessageHandler(lambda _kind, _context, message: messages.append(message))
        engine = QQmlApplicationEngine(); images = FigureImageProvider()
        engine.addImageProvider('figures', images)
        controller = EngineeringController(SimpleNamespace(), images)
        engine.setInitialProperties({'controller': controller})
        engine.load(QUrl.fromLocalFile(str(ROOT / 'ui_qt/qml/EngineerWindow.qml')))
        root = engine.rootObjects()[0]
        try:
            QTest.qWait(60)
            for width, height, zoom in ((1180, 812, 1.), (940, 680, 1.),
                                        (940, 680, 1.5), (940, 680, 2.)):
                with self.subTest(width=width, height=height, zoom=zoom):
                    root.resize(width, height); root.setProperty('manualZoom', zoom)
                    QTest.qWait(100)
                    for kind in ('bridge', 'tunnel', 'cable', 'road'):
                        button = visual_find(root.contentItem(), lambda item: item.objectName() == kind + 'ModuleButton')
                        self.assertIsNotNone(button)
                        column = button.parentItem()
                        description = next(child for item in column.childItems() for child in item.childItems()
                                           if len(str(child.property('text') or '')) > 8)
                        bottom = description.mapToScene(QPointF(0, description.height())).y()
                        button_top = button.mapToScene(QPointF()).y()
                        self.assertLessEqual(bottom + 8., button_top,
                                             kind + ' module description is covered by its action')
                    scroll = next(item for item in root.findChildren(QObject)
                                  if item.metaObject().className().startswith('ScrollView'))
                    target = visual_find(root.contentItem(), lambda item:
                        'Button' in item.metaObject().className() and item.property('text') == '返回主界面')
                    self.assertIsNotNone(target)
                    flickable = scroll.property('contentItem')
                    content = root.findChild(QObject, 'engineerPageContent')
                    self.assertIsNotNone(content)
                    right = target.mapToItem(content, QPointF(target.width(), 0)).x()
                    bottom = target.mapToItem(content, QPointF(0, target.height())).y()
                    flickable.setProperty('contentX', max(0, min(right - scroll.property('availableWidth'),
                        scroll.property('contentWidth') - scroll.property('availableWidth'))))
                    flickable.setProperty('contentY', max(0, min(bottom - scroll.property('availableHeight'),
                        scroll.property('contentHeight') - scroll.property('availableHeight'))))
                    APP.processEvents()
                    self.assertGreaterEqual(target.mapToScene(QPointF()).x(), -1)
                    self.assertGreaterEqual(target.mapToScene(QPointF()).y(), -1)
                    self.assertLessEqual(target.mapToScene(QPointF(target.width(), target.height())).x(), root.width() + 1)
                    self.assertLessEqual(target.mapToScene(QPointF(target.width(), target.height())).y(), root.height() + 1,
                                         'return must scroll completely into view')
            self.assertFalse([message for message in messages if 'binding loop' in message.lower()],
                             'engineer scrolling must not depend on a circular implicit height')
        finally:
            qInstallMessageHandler(previous_handler)
            root.close(); controller.close(wait=True); engine.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_manual_resize_preserves_initial_position_and_refocus_keeps_size(self):
        engine = QQmlApplicationEngine()
        engine.setInitialProperties({'baseWidth': 400., 'baseHeight': 300.,
                                     'minimumWidth': 240, 'minimumHeight': 180})
        engine.load(QUrl.fromLocalFile(str(ROOT / 'ui_qt/qml/components/ScaleWindow.qml')))
        self.assertTrue(engine.rootObjects())
        root = engine.rootObjects()[0]
        try:
            QTest.qWait(80)
            initial_position = root.position()
            initial_size = root.size()
            resized = (max(root.minimumWidth(), initial_size.width() - 100),
                       max(root.minimumHeight(), initial_size.height() - 80))
            self.assertNotEqual(resized, (initial_size.width(), initial_size.height()))
            root.resize(*resized)
            QTest.qWait(80)
            self.assertEqual(root.position(), initial_position,
                             'manual resize must not recenter/reposition the old-style window')
            self.assertEqual((root.width(), root.height()), resized)
            root.hide()
            self.assertTrue(QMetaObject.invokeMethod(root, 'focusWindow'))
            QTest.qWait(80)
            self.assertTrue(root.isVisible())
            self.assertEqual((root.width(), root.height()), resized,
                             'returning from a chooser/refocus must not restore oversized base geometry')
            self.assertEqual(root.position(), initial_position)
        finally:
            root.close(); engine.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_initial_geometry_dependencies_cannot_reset_manually_chosen_geometry(self):
        engine = QQmlApplicationEngine()
        engine.setInitialProperties({'baseWidth': 400., 'baseHeight': 300.,
                                     'minimumWidth': 240, 'minimumHeight': 180})
        engine.load(QUrl.fromLocalFile(str(ROOT / 'ui_qt/qml/components/ScaleWindow.qml')))
        self.assertTrue(engine.rootObjects())
        root = engine.rootObjects()[0]
        try:
            QTest.qWait(80)
            initial_size = (root.property('initialWidth'), root.property('initialHeight'))
            # QWindow's native/C++ geometry changes do not remove QML bindings.
            # A later initial-size dependency change must not reapply defaults.
            root.resize(root.width() - 80, root.height() - 60)
            root.setPosition(37, 43)
            QTest.qWait(80)
            chosen_geometry = root.geometry()
            root.setProperty('baseWidth', 320.)
            root.setProperty('baseHeight', 220.)
            QTest.qWait(80)
            self.assertNotEqual((root.property('initialWidth'), root.property('initialHeight')), initial_size,
                                'the test must actually invalidate initial-size dependencies')
            self.assertEqual(root.geometry(), chosen_geometry,
                             'initial sizing must be a one-shot snapshot, not a live geometry binding')
        finally:
            root.close(); engine.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_refocus_preserves_visible_maximized_window_state_and_geometry(self):
        engine = QQmlApplicationEngine()
        engine.setInitialProperties({'baseWidth': 400., 'baseHeight': 300.,
                                     'minimumWidth': 240, 'minimumHeight': 180})
        engine.load(QUrl.fromLocalFile(str(ROOT / 'ui_qt/qml/components/ScaleWindow.qml')))
        self.assertTrue(engine.rootObjects())
        root = engine.rootObjects()[0]
        try:
            QTest.qWait(80)
            # A desktop WM may maximize newly mapped windows before this test
            # starts. Establish a real, distinct normal geometry explicitly.
            root.showNormal()
            QTest.qWait(80)
            root.resize(480, 360)
            root.setPosition(100, 100)
            QTest.qWait(80)
            self.assertEqual(root.windowState(), Qt.WindowNoState,
                             'fixture must first establish a normal window')
            self.assertEqual((root.x(), root.y(), root.width(), root.height()),
                             (100, 100, 480, 360))
            normal_geometry = root.geometry()
            # The desktop WM maximizes role windows into its work area. Calling
            # QWindow.show() again means showNormal() and restores old geometry.
            root.showMaximized()
            QTest.qWait(80)
            self.assertEqual(root.windowState(), Qt.WindowMaximized)
            chosen_geometry = root.geometry()
            self.assertNotEqual(chosen_geometry, normal_geometry)
            self.assertTrue(QMetaObject.invokeMethod(root, 'focusWindow'))
            QTest.qWait(80)
            self.assertEqual(root.windowState(), Qt.WindowMaximized,
                             'chooser return must not normalize an already-visible parent')
            self.assertEqual(root.geometry(), chosen_geometry,
                             'refocus must retain the actual desktop position and size')
        finally:
            root.close(); engine.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_real_desktop_geometry_keeps_legacy_groups_and_key_actions_in_first_screen(self):
        from ui_qt.controllers.engineering import EngineeringController, DetectorController
        from ui_qt.controllers.cable_force import CableForceController
        from ui_qt.image_provider import FigureImageProvider
        variants = [('engineer', 'EngineerWindow.qml', EngineeringController, {}),
                    ('road', 'DetectorWindow.qml', DetectorController, {'scene': 'road'}),
                    ('bridge', 'DetectorWindow.qml', DetectorController, {'scene': 'bridge'}),
                    ('cable', 'CableForceWindow.qml', CableForceController, {})]
        for kind, filename, cls, kwargs in variants:
            with self.subTest(kind=kind):
                engine = QQmlApplicationEngine()
                images = FigureImageProvider(); engine.addImageProvider('figures', images)
                controller = cls(SimpleNamespace(), images, **kwargs)
                engine.setInitialProperties({'controller': controller})
                engine.load(QUrl.fromLocalFile(str(ROOT / 'ui_qt/qml' / filename)))
                try:
                    root = engine.rootObjects()[0]
                    # Xorg can deliver the initial show/configure after a resize.
                    # Let exposure settle, then measure the requested client size.
                    QTest.qWait(60)
                    root.resize(1180, 812)
                    QTest.qWait(80)
                    self.assertEqual((root.width(), root.height()), (1180, 812))
                    if kind == 'engineer':
                        def find_visual(item, name):
                            if item.objectName() == name: return item
                            for child in item.childItems():
                                found = find_visual(child, name)
                                if found is not None: return found
                            return None
                        bridge_button = find_visual(root.contentItem(), 'bridgeModuleButton')
                        self.assertIsNotNone(bridge_button)
                        bridge_card = bridge_button.parentItem().parentItem()
                        card_point = bridge_card.mapToScene(QPointF())
                        self.assertAlmostEqual(card_point.x(), 34, delta=4)
                        self.assertAlmostEqual(card_point.y(), 204, delta=8)
                        self.assertGreaterEqual(bridge_button.property('height'), 54)
                    elif kind in ('road', 'bridge'):
                        intro = next(item for item in root.findChildren(QObject)
                                     if str(item.property('text') or '').startswith('导入' + ('道路巡检' if kind == 'road' else '桥梁现场')))
                        self.assertLessEqual(intro.property('width'), 260)
                        action = root.findChild(QObject, 'runDetectionButton')
                        self.assertGreaterEqual(action.property('height'), 54)
                        self.assertAlmostEqual(action.mapToScene(QPointF()).y(), 274 if kind == 'road' else 300, delta=8)
                    else:
                        for name in ('blockSizeField', 'maxErrorField', 'sampleRateField', 'videoFpsField',
                                     'selectVideoButton', 'startCableAnalysisButton'):
                            control = root.findChild(QObject, name)
                            bottom = control.mapToScene(QPointF(0, control.property('height'))).y()
                            self.assertLessEqual(bottom, root.height() - 24, name + ' must be usable without scrolling')
                        progress = root.findChild(QObject, 'cableProgressBar')
                        self.assertIsNotNone(progress)
                        self.assertLessEqual(progress.mapToScene(QPointF(0, progress.property('height'))).y(), root.height() - 24)
                finally:
                    root.close(); controller.close(wait=True); engine.deleteLater()
                    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_all_three_pages_load_qml_and_close_their_controller(self):
        require_module(self, 'ui_qt.controllers.engineering')
        require_module(self, 'ui_qt.controllers.cable_force')
        from ui_qt.controllers.engineering import EngineeringController, DetectorController
        from ui_qt.controllers.cable_force import CableForceController
        from ui_qt.image_provider import FigureImageProvider
        for filename, cls in (('EngineerWindow.qml', EngineeringController), ('DetectorWindow.qml', DetectorController), ('CableForceWindow.qml', CableForceController)):
            with self.subTest(filename=filename):
                engine = QQmlApplicationEngine()
                images = FigureImageProvider(); engine.addImageProvider('figures', images)
                controller = cls(SimpleNamespace(), images)
                engine.setInitialProperties({'controller': controller})
                engine.load(QUrl.fromLocalFile(str(ROOT / 'ui_qt/qml' / filename)))
                try:
                    self.assertTrue(engine.rootObjects(), filename)
                    root = engine.rootObjects()[0]
                    self.assertTrue(root.isVisible())
                    self.assertGreaterEqual(root.width(), root.minimumWidth())
                    if cls is CableForceController:
                        APP.processEvents()
                        chart = root.findChild(QObject, 'cableChartPanel')
                        params = root.findChild(QObject, 'cableParamsPanel')
                        result = root.findChild(QObject, 'cableResultPanel')
                        self.assertIsNotNone(chart, 'chart geometry must be inspectable')
                        self.assertGreater(chart.property('height'), 250)
                        self.assertGreater(result.property('width'), params.property('width') * 1.5)
                        self.assertLess(result.property('width'), params.property('width') * 2.5)
                        root.setWidth(root.minimumWidth()); root.setHeight(root.minimumHeight())
                        APP.processEvents()
                        self.assertGreater(chart.property('height'), 250)
                        self.assertGreater(result.property('width'), params.property('width') * 1.5)
                    root.close(); APP.processEvents()
                    self.assertTrue(controller._closed)
                finally:
                    controller.close(wait=True); engine.deleteLater()
                    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


if __name__ == '__main__':
    unittest.main()
