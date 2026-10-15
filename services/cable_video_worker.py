"""Run the unchanged OpenCV interaction in a dedicated process main thread.

This module's import is stdlib-only. In particular, its ``-m`` entry point must
never initialize the Qt6 application before OpenCV's own Qt5 highgui event loop.
The parent sends a JSON snapshot and receives progress plus an exact NPZ array.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from queue import Empty, Full, Queue
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time


_CANCEL_GRACE_SECONDS = 1.
_TERMINATE_GRACE_SECONDS = .5


class _MarkerCancelEvent:
    """The existing core needs only the Event.is_set() cancellation contract."""
    def __init__(self, path):
        self.path = Path(path)

    def is_set(self):
        return self.path.exists()


def write_tracking_result(path, result):
    """Keep point values, shape and dtype; represent None separately from zero."""
    import numpy as np
    path = Path(path)
    temporary = path.with_suffix('.partial')
    try:
        with temporary.open('wb') as output:
            np.savez_compressed(output,
                status=np.array(result.status),
                points=np.asarray(result.points) if result.points is not None else np.empty((0, 2), np.float32),
                has_points=np.array(result.points is not None),
                sample_rate=np.array(result.sample_rate if result.sample_rate is not None else 0.),
                has_rate=np.array(result.sample_rate is not None), message=np.array(result.message))
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def read_tracking_result(path):
    import numpy as np
    from services.cable_analysis import TrackingResult
    try:
        with np.load(path, allow_pickle=False) as data:
            return TrackingResult(status=str(data['status'].item()),
                points=data['points'].copy() if data['has_points'].item() else None,
                sample_rate=data['sample_rate'].item() if data['has_rate'].item() else None,
                message=str(data['message'].item()))
    except (OSError, ValueError, KeyError, EOFError) as error:
        raise RuntimeError('无法读取视频跟踪结果。') from error


def run_worker(request_path, result_path, cancel_path):
    """Child main-thread entry: import only the original non-Tk cable core."""
    from services.cable_analysis import CableAnalysisCore
    try:
        payload = json.loads(Path(request_path).read_text(encoding='utf-8'))
        def progress(percent, text):
            print(json.dumps({'percent': percent, 'text': text}, ensure_ascii=False), flush=True)
        result = CableAnalysisCore.track_points(payload['video_path'], payload['block_size'],
            payload.get('video_fps'), payload.get('sample_rate'),
            progress_callback=progress, cancel_event=_MarkerCancelEvent(cancel_path))
        write_tracking_result(result_path, result)
        return 0
    except Exception as error:
        Path(result_path).unlink(missing_ok=True)
        print(f'{type(error).__name__}: {error}', file=sys.stderr, flush=True)
        return 1


def _read_progress(pipe, messages):
    try:
        for line in pipe:
            try:
                payload = json.loads(line)
            except (ValueError, TypeError):
                # Optional libraries can print startup diagnostics. Such text
                # is not progress and never becomes a successful result.
                continue
            if isinstance(payload, dict) and 'percent' in payload and 'text' in payload:
                try:
                    messages.put_nowait(payload)
                except Full:
                    pass
    finally:
        pipe.close()


def _stop_owned_process(process):
    """Terminate only this Popen handle, then always reap it. Never kill by name."""
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=_TERMINATE_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=2)
    else:
        process.wait()


def track_video(video_path, block_size, video_fps=None, sample_rate=None,
                progress_callback=None, *, cancel_event=None):
    """TaskRunner-compatible process boundary with cooperative/forced cleanup.

    Point selection may wait indefinitely for the user. Cancellation first sets
    the core's marker Event, then bounds teardown if highgui or video I/O hangs.
    This developer ``-m`` entry is not a frozen-bundle launch contract.
    """
    from services.cable_analysis import TrackingResult
    cancelled = lambda: cancel_event is not None and cancel_event.is_set()
    if cancelled():
        return TrackingResult('cancelled', message='已取消索力跟踪。')
    if getattr(sys, 'frozen', False):
        raise RuntimeError('当前打包版本尚未提供独立视频跟踪进程入口。')
    environment = os.environ.copy()
    # Qt5 highgui must discover its own plugins, not inherit Qt6 paths. cv2's
    # own import will set its platform/font directories in the isolated child.
    for name in ('QT_PLUGIN_PATH', 'QT_QPA_PLATFORM_PLUGIN_PATH', 'QT_QPA_FONTDIR'):
        environment.pop(name, None)
    environment['MPLBACKEND'] = 'Agg'
    project_root = str(Path(__file__).resolve().parents[1])
    environment['PYTHONPATH'] = project_root + (os.pathsep + environment['PYTHONPATH'] if environment.get('PYTHONPATH') else '')

    with TemporaryDirectory(prefix='infrapilot-cable-') as tmp:
        directory = Path(tmp)
        request, result, marker = (directory / name for name in ('request.json', 'result.npz', 'cancel'))
        request.write_text(json.dumps({'video_path': os.fspath(video_path), 'block_size': block_size,
            'video_fps': video_fps, 'sample_rate': sample_rate}, ensure_ascii=False), encoding='utf-8')
        messages = Queue(maxsize=256)
        with (directory / 'stderr.log').open('w+b') as stderr:
            process = subprocess.Popen([sys.executable, '-u', '-m', 'services.cable_video_worker',
                str(request), str(result), str(marker)], env=environment,
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=stderr,
                text=True, encoding='utf-8', errors='replace', bufsize=1)
            reader = Thread(target=_read_progress, args=(process.stdout, messages), daemon=True,
                            name='infrapilot-cable-progress')
            reader_started = False
            cancellation_started = None
            try:
                reader.start()
                reader_started = True
                while True:
                    if cancelled():
                        if cancellation_started is None:
                            marker.touch()
                            cancellation_started = time.monotonic()
                        elif time.monotonic() - cancellation_started >= _CANCEL_GRACE_SECONDS:
                            _stop_owned_process(process)
                            break
                    try:
                        update = messages.get(timeout=.02)
                    except Empty:
                        pass
                    else:
                        if progress_callback is not None and not cancelled():
                            progress_callback(update['percent'], update['text'])
                    if process.poll() is not None:
                        break
                process.wait()
            finally:
                _stop_owned_process(process)
                if reader_started:
                    reader.join(timeout=2)
                else:
                    process.stdout.close()
            if cancelled():
                return TrackingResult('cancelled', message='已取消索力跟踪。')
            # Drain progress queued immediately before normal process exit.
            while not messages.empty():
                update = messages.get_nowait()
                if progress_callback is not None:
                    progress_callback(update['percent'], update['text'])
            if cancelled():
                return TrackingResult('cancelled', message='已取消索力跟踪。')
            if process.returncode:
                stderr.seek(0, os.SEEK_END)
                stderr.seek(max(0, stderr.tell() - 4096))
                detail = stderr.read().decode('utf-8', errors='replace').strip()
                raise RuntimeError(f'视频跟踪进程退出（{process.returncode}）: {detail}')
            if not result.is_file():
                raise RuntimeError('视频跟踪进程未生成结果。')
            return read_tracking_result(result)


if __name__ == '__main__':
    if len(sys.argv) != 4:
        print('Expected request JSON, result NPZ and cancellation marker.', file=sys.stderr)
        raise SystemExit(2)
    raise SystemExit(run_worker(*sys.argv[1:]))
