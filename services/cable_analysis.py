"""Frozen cable tracking/decomposition shared by the Tk and QML adapters.

The optional cancellation event only adds window-lifetime cancellation. It does
not change frame skipping, optical flow, EMD fallback, FFT bins or peak rules.
"""
import os
from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.fft import fft
from scipy.signal import find_peaks, savgol_filter

POINT_SELECT_WINDOW = "Cable Force Point Selection"
TRACK_WINDOW = "Cable Force Tracking"
WINDOW_FONT_CANDIDATES = ("msyh.ttc", "msyhbd.ttc", "simhei.ttf")

@dataclass(slots=True)
class TrackingResult:
    status: str
    points: np.ndarray | None = None
    sample_rate: float | None = None
    message: str = ""

try:
    from PyEMD import EMD
    HAS_EMD = True
except ImportError:
    HAS_EMD = False


class CableAnalysisCore:
    @classmethod
    def track_points(cls, video_path, block_size, video_fps=None, sample_rate=None, progress_callback=None, *, cancel_event=None):
        if cancel_event is not None and cancel_event.is_set():
            return TrackingResult(status="cancelled", message="已取消索力跟踪。")
        cv2.destroyAllWindows()
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            cap.release()
            raise RuntimeError("无法打开视频文件。")

        try:
            frame_step, effective_sample_rate = cls._resolve_tracking_sampling(video_fps, sample_rate)
            frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            last_progress = -1
            ret, first_frame = cap.read()
            if not ret:
                raise RuntimeError("无法读取视频首帧。")

            old_gray = cv2.cvtColor(first_frame, cv2.COLOR_BGR2GRAY)
            p0 = (cls._select_initial_point(first_frame) if cancel_event is None else
                  cls._select_initial_point(first_frame, cancel_event=cancel_event))
            if p0 is None:
                return TrackingResult(status="cancelled", message="已取消索力点选取。")

            cls._destroy_opencv_windows(POINT_SELECT_WINDOW)

            lk_params = dict(
                winSize=(block_size, block_size),
                maxLevel=3,
                criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.03),
            )

            data_points = []
            cv2.namedWindow(TRACK_WINDOW, cv2.WINDOW_NORMAL)
            cv2.resizeWindow(TRACK_WINDOW, 960, 540)

            while True:
                if cancel_event is not None and cancel_event.is_set():
                    return TrackingResult(status="cancelled", message="已取消索力跟踪。")
                current_frame = int(cap.get(cv2.CAP_PROP_POS_FRAMES) or 0)
                frame = None
                ret = False
                for _ in range(frame_step):
                    ret, frame = cap.read()
                    if not ret:
                        break
                if not ret:
                    break

                if progress_callback is not None and frame_count > 1:
                    progress = 5 + int(min(80, (current_frame / frame_count) * 80))
                    if progress != last_progress:
                        progress_callback(progress, f"进度：正在跟踪视频 {progress}%")
                        last_progress = progress

                frame_gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                p1, st, _err = cv2.calcOpticalFlowPyrLK(old_gray, frame_gray, p0, None, **lk_params)

                if p1 is not None and st is not None and st[0][0] == 1:
                    p0 = p1
                    x, y = p1[0].ravel()
                    data_points.append([x, y])
                    cv2.circle(frame, (int(x), int(y)), 10, (0, 0, 255), -1)
                    cv2.circle(frame, (int(x), int(y)), 12, (255, 255, 255), 2)

                frame = cls._draw_fast_overlay_text(
                    frame,
                    "Press ESC or close the window to cancel",
                )
                cv2.imshow(TRACK_WINDOW, frame)

                key = cv2.waitKey(1) & 0xFF
                if key == 27:
                    return TrackingResult(status="cancelled", message="已取消索力跟踪。")
                if cls._window_closed(TRACK_WINDOW):
                    return TrackingResult(status="cancelled", message="已关闭索力跟踪窗口。")

                old_gray = frame_gray.copy()

            return TrackingResult(status="ok", points=np.array(data_points, dtype=np.float32), sample_rate=effective_sample_rate)
        finally:
            cap.release()
            cls._destroy_opencv_windows(POINT_SELECT_WINDOW, TRACK_WINDOW)

    @staticmethod
    def _resolve_tracking_sampling(video_fps, sample_rate):
        if video_fps is None or video_fps <= 0:
            return 1, sample_rate
        if sample_rate is None or sample_rate <= 0 or sample_rate >= video_fps:
            return 1, video_fps

        frame_step = max(1, int(round(video_fps / sample_rate)))
        return frame_step, video_fps / frame_step

    @classmethod
    def _select_initial_point(cls, first_frame, *, cancel_event=None):
        selected_point = None

        def on_mouse(event, x, y, flags, param):
            nonlocal selected_point
            if event == cv2.EVENT_LBUTTONDOWN:
                selected_point = np.array([[[x, y]]], dtype=np.float32)

        cv2.namedWindow(POINT_SELECT_WINDOW, cv2.WINDOW_NORMAL)
        cv2.resizeWindow(POINT_SELECT_WINDOW, 1080, 600)
        cv2.setMouseCallback(POINT_SELECT_WINDOW, on_mouse)

        while True:
            if cancel_event is not None and cancel_event.is_set():
                return None
            temp_img = first_frame.copy()
            temp_img = cls._draw_overlay_text(
                temp_img,
                "请点击索力点开始",
                "Click the cable point to start",
            )
            if selected_point is not None:
                x, y = selected_point[0][0]
                cv2.circle(temp_img, (int(x), int(y)), 10, (0, 0, 255), -1)
                cv2.circle(temp_img, (int(x), int(y)), 12, (255, 255, 255), 2)

            cv2.imshow(POINT_SELECT_WINDOW, temp_img)

            key = cv2.waitKey(20) & 0xFF
            if selected_point is not None:
                return selected_point
            if key == 27 or cls._window_closed(POINT_SELECT_WINDOW):
                return None

    @staticmethod
    def _destroy_opencv_windows(*window_names):
        if not window_names:
            cv2.destroyAllWindows()
            return
        for window_name in window_names:
            if not window_name:
                continue
            try:
                cv2.destroyWindow(window_name)
            except cv2.error:
                continue

    @staticmethod
    def _window_closed(window_name):
        try:
            return cv2.getWindowProperty(window_name, cv2.WND_PROP_VISIBLE) < 1
        except cv2.error:
            return True

    @staticmethod
    @lru_cache(maxsize=8)
    def _load_overlay_font(size):
        fonts_dir = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        for font_name in WINDOW_FONT_CANDIDATES:
            font_path = os.path.join(fonts_dir, font_name)
            if os.path.exists(font_path):
                try:
                    return ImageFont.truetype(font_path, size=size)
                except OSError:
                    continue

        for font_name in ("Microsoft YaHei UI", "Microsoft YaHei", "SimHei"):
            try:
                return ImageFont.truetype(font_name, size=size)
            except OSError:
                continue
        return None

    @classmethod
    def _draw_overlay_text(cls, frame, cn_text, fallback_text, origin=(26, 24), color=(72, 255, 96)):
        font = cls._load_overlay_font(30)
        if font is None:
            x, y = origin
            baseline_y = y + 28
            cv2.putText(frame, fallback_text, (x, baseline_y), cv2.FONT_HERSHEY_SIMPLEX, 0.9, color, 2, cv2.LINE_AA)
            return frame

        rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        image = Image.fromarray(rgb_frame)
        draw = ImageDraw.Draw(image)
        text_box = draw.textbbox((0, 0), cn_text, font=font)
        box_width = text_box[2] - text_box[0]
        box_height = text_box[3] - text_box[1]
        left, top = origin
        padding_x = 14
        padding_y = 10
        draw.rounded_rectangle(
            (
                left - padding_x,
                top - padding_y,
                left + box_width + padding_x,
                top + box_height + padding_y,
            ),
            radius=10,
            fill=(16, 32, 51),
        )
        draw.text((left, top), cn_text, font=font, fill=color)
        return cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)

    @staticmethod
    def _draw_fast_overlay_text(frame, text, origin=(26, 24), color=(72, 255, 96)):
        x, y = origin
        cv2.rectangle(frame, (x - 12, y - 12), (x + 500, y + 36), (16, 32, 51), -1)
        cv2.putText(frame, text, (x, y + 20), cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2, cv2.LINE_AA)
        return frame

    @staticmethod
    def analyze_signal(data, fs):
        y = data[:, 1]
        y = y - np.mean(y)
        imfs = np.zeros((4, len(y)))
        dom_freqs = [0] * 4

        if HAS_EMD:
            try:
                emd = EMD()
                calculated_imfs = emd.emd(y)
                if calculated_imfs is not None and calculated_imfs.shape[0] > 0:
                    count = min(4, calculated_imfs.shape[0])
                    imfs[:count, :] = calculated_imfs[:count, :]
                else:
                    imfs[0, :] = y
            except Exception:
                imfs[0, :] = y
        else:
            imfs[0, :] = y
            if len(y) > 31:
                imfs[1, :] = savgol_filter(y, 31, 3)
                imfs[2, :] = y - imfs[1, :]

        for i in range(4):
            sig = imfs[i, :]
            if np.all(sig == 0):
                continue
            length = len(sig)
            if length == 0:
                continue
            yf = fft(sig)
            xf = np.linspace(0.0, fs / 2.0, length // 2)
            psd = 2.0 / length * np.abs(yf[0:length // 2])
            peaks, _ = find_peaks(psd, height=np.max(psd) * 0.1 if np.max(psd) > 0 else 0)
            if len(peaks) > 0:
                best_peak = peaks[np.argmax(psd[peaks])]
                dom_freqs[i] = xf[best_peak]

        return imfs, dom_freqs

    @staticmethod
    def plot_spectra(axes, imfs, fs):
        for i, ax in enumerate(axes):
            ax.clear()
            sig = imfs[i, :]
            title = f"分量 {i + 1}" if HAS_EMD else ("原始信号" if i == 0 else "无数据")
            ax.set_title(title, pad=16)
            ax.set_xlabel("频率", labelpad=6)
            ax.set_ylabel("幅值", labelpad=6)

            if np.all(sig == 0) or len(sig) == 0:
                continue

            length = len(sig)
            yf = fft(sig)
            xf = np.linspace(0.0, fs / 2.0, length // 2)
            psd = 2.0 / length * np.abs(yf[0:length // 2])
            ax.plot(xf, psd, "b-")

            peaks, _ = find_peaks(psd, height=np.max(psd) * 0.1 if np.max(psd) > 0 else 0)
            if len(peaks) > 0:
                best_peak = peaks[np.argmax(psd[peaks])]
                ax.plot(xf[best_peak], psd[best_peak], "ro")
                ax.text(xf[best_peak], psd[best_peak], f" {xf[best_peak]:.3f}次/秒", va="bottom")

