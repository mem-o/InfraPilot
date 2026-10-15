"""Process-boundary tests; helper children are protocol fixtures, not video QA."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Event
import time
import unittest
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]


def require_worker(case):
    case.assertIsNotNone(importlib.util.find_spec('services.cable_video_worker'),
                         'OpenCV highgui must run in its own process main thread')
    from services import cable_video_worker
    return cable_video_worker


class CableVideoWorkerTests(unittest.TestCase):
    def test_worker_import_never_initializes_the_qt6_app_or_tk(self):
        require_worker(self)
        code = "import services.cable_video_worker,sys; assert not any(name.startswith('PySide6') for name in sys.modules); assert 'ui_qt' not in sys.modules; assert 'tkinter' not in sys.modules"
        result = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_child_executes_unmodified_core_arguments_and_exact_result_round_trip(self):
        worker = require_worker(self)
        from services.cable_analysis import TrackingResult
        points = np.array([[1.25, -2.75], [3.5, 8.125]], dtype=np.float32)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            request = folder / 'request.json'; result = folder / 'result.npz'; cancel = folder / 'cancel'
            payload = {'video_path': str(folder / '中文 空格.mp4'), 'block_size': 91, 'video_fps': 30., 'sample_rate': 11.}
            request.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
            def track(*args, progress_callback=None, cancel_event=None):
                self.assertEqual(args, (payload['video_path'], 91, 30., 11.))
                self.assertFalse(cancel_event.is_set())
                progress_callback(42, '进度：跟踪中')
                return TrackingResult('ok', points, 10., '保持原值')
            stream = io.StringIO()
            with mock.patch('services.cable_analysis.CableAnalysisCore.track_points', side_effect=track), contextlib.redirect_stdout(stream):
                self.assertEqual(worker.run_worker(request, result, cancel), 0)
            self.assertEqual(json.loads(stream.getvalue()), {'percent': 42, 'text': '进度：跟踪中'})
            decoded = worker.read_tracking_result(result)
            self.assertEqual((decoded.status, decoded.sample_rate, decoded.message), ('ok', 10., '保持原值'))
            self.assertEqual(decoded.points.dtype, points.dtype)
            np.testing.assert_array_equal(decoded.points, points)

    def test_child_error_and_cancelled_none_fields_have_explicit_results(self):
        worker = require_worker(self)
        from services.cable_analysis import TrackingResult
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp); request = folder / 'request.json'; result = folder / 'result.npz'; cancel = folder / 'cancel'
            request.write_text(json.dumps({'video_path': 'fixture.mp4', 'block_size': 91, 'video_fps': 30., 'sample_rate': 30.}), encoding='utf-8')
            with mock.patch('services.cable_analysis.CableAnalysisCore.track_points', return_value=TrackingResult('cancelled', message='已关闭点选窗口。')):
                self.assertEqual(worker.run_worker(request, result, cancel), 0)
                decoded = worker.read_tracking_result(result)
                self.assertIsNone(decoded.points); self.assertIsNone(decoded.sample_rate)
                self.assertEqual(decoded.message, '已关闭点选窗口。')
            result.unlink()
            with mock.patch('services.cable_analysis.CableAnalysisCore.track_points', side_effect=RuntimeError('fixture video failure')), contextlib.redirect_stderr(io.StringIO()) as stderr:
                self.assertEqual(worker.run_worker(request, result, cancel), 1)
            self.assertFalse(result.exists())
            self.assertIn('fixture video failure', stderr.getvalue())

    def _run_protocol_child(self, source, *, cancel_on_progress=False):
        worker = require_worker(self)
        real_popen = subprocess.Popen
        processes, commands, progress_values = [], [], []
        cancel = Event()
        with tempfile.TemporaryDirectory() as tmp:
            helper = Path(tmp) / 'fixture_worker.py'
            helper.write_text('''import json,sys,time,os,signal
from pathlib import Path
import numpy as np
request, result, cancel = map(Path, sys.argv[1:])
payload=json.loads(request.read_text(encoding='utf-8'))
''' + source, encoding='utf-8')
            def launch(command, **kwargs):
                commands.append((command, kwargs))
                process = real_popen([sys.executable, '-u', str(helper), *command[-3:]], **kwargs)
                processes.append(process)
                return process
            def progress(percent, text):
                progress_values.append((percent, text))
                if cancel_on_progress: cancel.set()
            try:
                with mock.patch.object(worker.subprocess, 'Popen', side_effect=launch), mock.patch.dict(os.environ, {'QT_QPA_PLATFORM_PLUGIN_PATH': '/fixture/Qt6/plugins', 'QT_PLUGIN_PATH': '/fixture/Qt6'}):
                    outcome = worker.track_video('中文 空格.mp4', 91, 30., 11., progress_callback=progress, cancel_event=cancel)
                self.assertTrue(processes)
                self.assertIsNotNone(processes[0].poll(), 'owned child must always be reaped')
                self.assertEqual(commands[0][0][:4], [sys.executable, '-u', '-m', 'services.cable_video_worker'])
                self.assertNotIn('QT_QPA_PLATFORM_PLUGIN_PATH', commands[0][1]['env'])
                self.assertNotIn('QT_PLUGIN_PATH', commands[0][1]['env'])
                self.assertEqual(commands[0][1]['env']['MPLBACKEND'], 'Agg')
                self.assertFalse(Path(commands[0][0][-2]).exists(), 'temporary result must be cleaned')
                return outcome, progress_values, processes
            finally:
                for process in processes:
                    if process.poll() is None:
                        process.kill(); process.wait(timeout=3)

    def test_real_process_transport_preserves_snapshot_progress_points_and_rate(self):
        source = '''assert payload == {'video_path':'中文 空格.mp4','block_size':91,'video_fps':30.0,'sample_rate':11.0}
print(json.dumps({'percent':25,'text':'中文进度'}),flush=True)
np.savez_compressed(result,status=np.array('ok'),points=np.array([[1.25,2.5],[3.75,4.]],dtype=np.float32),has_points=np.array(True),sample_rate=np.array(10.),has_rate=np.array(True),message=np.array('完成'))
'''
        result, progress, _ = self._run_protocol_child(source)
        self.assertEqual((result.status, result.sample_rate, result.message), ('ok', 10., '完成'))
        self.assertEqual(result.points.dtype, np.dtype('float32'))
        np.testing.assert_array_equal(result.points, [[1.25, 2.5], [3.75, 4.]])
        self.assertEqual(progress, [(25, '中文进度')])

    def test_nonzero_exit_and_missing_result_are_reported_and_owned_children_reaped(self):
        for source, message in [("sys.stderr.write('fixture process failed\\n');sys.exit(7)\n", '7'), ("pass\n", '结果')]:
            with self.subTest(message=message), self.assertRaisesRegex(RuntimeError, message):
                self._run_protocol_child(source)

    def test_cancel_marker_allows_cooperative_exit_without_late_result(self):
        source = '''print(json.dumps({'percent':5,'text':'ready'}),flush=True)
while not cancel.exists(): time.sleep(.01)
np.savez_compressed(result,status=np.array('cancelled'),points=np.empty((0,2)),has_points=np.array(False),sample_rate=np.array(0.),has_rate=np.array(False),message=np.array('已取消'))
'''
        outcome, _, processes = self._run_protocol_child(source, cancel_on_progress=True)
        self.assertEqual(outcome.status, 'cancelled')
        self.assertEqual(processes[0].returncode, 0)

    def test_unresponsive_owned_child_is_terminated_and_reaped_on_cancel(self):
        source = '''if hasattr(signal,'SIGTERM'): signal.signal(signal.SIGTERM,signal.SIG_IGN)
print(json.dumps({'percent':5,'text':'ready'}),flush=True)
while True: time.sleep(.01)
'''
        start = time.monotonic()
        outcome, _, processes = self._run_protocol_child(source, cancel_on_progress=True)
        self.assertEqual(outcome.status, 'cancelled')
        self.assertIsNotNone(processes[0].returncode)
        self.assertLess(time.monotonic() - start, 6)

    def test_progress_thread_start_failure_cannot_leave_an_owned_child_alive(self):
        worker = require_worker(self)
        real_popen = subprocess.Popen
        processes = []
        def launch(command, **kwargs):
            process = real_popen([sys.executable, '-c', 'import time; time.sleep(30)'], **kwargs)
            processes.append(process)
            return process
        try:
            with mock.patch.object(worker.subprocess, 'Popen', side_effect=launch), mock.patch.object(worker.Thread, 'start', side_effect=RuntimeError('fixture thread resource failure')):
                with self.assertRaisesRegex(RuntimeError, 'thread resource failure'):
                    worker.track_video('fixture.mp4', 91, 30., 30.)
            self.assertTrue(processes)
            self.assertIsNotNone(processes[0].poll(), 'reader-start failure must terminate/reap the child')
        finally:
            for process in processes:
                if process.poll() is None: process.kill(); process.wait(timeout=3)

    def test_actual_module_child_reports_invalid_video(self):
        worker = require_worker(self)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(RuntimeError, '无法打开视频文件'):
                worker.track_video(str(Path(tmp) / '不存在 视频.mp4'), 91, 30., 30.)

    def test_empty_or_object_archives_fail_without_enabling_pickle(self):
        worker = require_worker(self)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'result.npz'; path.touch()
            with self.assertRaisesRegex(RuntimeError, '无法读取'):
                worker.read_tracking_result(path)
            np.savez(path, status=np.array('ok'), points=np.array([object()], dtype=object),
                     has_points=np.array(True), sample_rate=np.array(30.),
                     has_rate=np.array(True), message=np.array(''))
            with self.assertRaisesRegex(RuntimeError, '无法读取'):
                worker.read_tracking_result(path)

    def test_pre_cancelled_request_never_spawns_a_child(self):
        worker = require_worker(self)
        cancel = Event(); cancel.set()
        with mock.patch.object(worker.subprocess, 'Popen') as popen:
            result = worker.track_video('fixture.mp4', 91, 30., 30., cancel_event=cancel)
        self.assertEqual(result.status, 'cancelled')
        popen.assert_not_called()


if __name__ == '__main__':
    unittest.main()
