import unittest
from unittest import mock

from modules.cable_force import CableForceAnalyzer


class FakeEntry:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value


class FakeButton:
    def __init__(self, text):
        self.state = None
        self.text = text

    def cget(self, key):
        if key == "text":
            return self.text
        raise KeyError(key)

    def config(self, **kwargs):
        if "state" in kwargs:
            self.state = kwargs["state"]
        if "text" in kwargs:
            self.text = kwargs["text"]


class FakeText:
    def __init__(self):
        self.lines = []

    def insert(self, _index, text):
        self.lines.append(text)

    def see(self, _index):
        pass

    def delete(self, *_args):
        self.lines.clear()


class FakeStatus:
    def __init__(self):
        self.value = ""

    def set(self, value):
        self.value = value


class FakeVar(FakeStatus):
    pass


class FakeRoot:
    def after(self, _delay, callback):
        callback()

    def update_idletasks(self):
        raise AssertionError("Tk root should not be force-updated before async tracking")

    def update(self):
        raise AssertionError("Tk root should not be force-updated before async tracking")


class CableForceAsyncTests(unittest.TestCase):
    def make_analyzer(self):
        analyzer = CableForceAnalyzer()
        analyzer.video_path = "demo.mp4"
        analyzer.root = FakeRoot()
        analyzer.samplerate_entry = FakeEntry("30")
        analyzer.framerate_entry = FakeEntry("30")
        analyzer.block_size_entry = FakeEntry("91")
        analyzer.select_btn = FakeButton("选择视频")
        analyzer.analyze_btn = FakeButton("开始分析")
        analyzer.result_text = FakeText()
        analyzer.status_var = FakeStatus()
        analyzer.progress_var = FakeVar()
        analyzer.progress_text_var = FakeVar()
        return analyzer

    def test_start_full_analysis_schedules_tracking_without_blocking_tk_callback(self):
        analyzer = self.make_analyzer()

        with (
            mock.patch("modules.cable_force.run_async_task") as run_async,
            mock.patch("modules.cable_force.messagebox.showerror"),
            mock.patch.object(CableForceAnalyzer, "track_points") as track_points,
        ):
            analyzer.start_full_analysis()

            self.assertTrue(run_async.called)
            self.assertFalse(track_points.called)

            scheduled_task = run_async.call_args.args[1]
            scheduled_task()
            track_points.assert_called_once_with("demo.mp4", 91, 30.0, 30.0, progress_callback=mock.ANY)

    def test_tracking_sampling_uses_requested_sample_rate_to_skip_frames(self):
        step, effective_rate = CableForceAnalyzer._resolve_tracking_sampling(video_fps=30.0, sample_rate=10.0)

        self.assertEqual(step, 3)
        self.assertEqual(effective_rate, 10.0)

    def test_progress_updates_value_and_text(self):
        analyzer = self.make_analyzer()

        analyzer._set_progress(42, "正在跟踪")

        self.assertEqual(analyzer.progress_var.value, 42)
        self.assertEqual(analyzer.progress_text_var.value, "正在跟踪")


if __name__ == "__main__":
    unittest.main()
