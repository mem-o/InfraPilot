"""Real Agg/QImage contracts for the optional Qt frontend, without a display."""
import gc
import importlib
import json
from pathlib import Path
import subprocess
import sys
import unittest
import weakref

from matplotlib.artist import Artist
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QImage
from PySide6.QtQuick import QQuickImageProvider


ROOT = Path(__file__).resolve().parents[1]


def figure(color="red", width=240, height=120):
    return Figure(figsize=(width / 100, height / 100), dpi=100,
                  facecolor=color)


class BrokenArtist(Artist):
    def draw(self, renderer):
        raise RuntimeError("deliberate render failure")


class FigureImageProviderTests(unittest.TestCase):
    def provider(self):
        self.assertTrue((ROOT / "ui_qt/image_provider.py").is_file(),
                        "T6 FigureImageProvider has not been implemented")
        return importlib.import_module("ui_qt.image_provider").FigureImageProvider()

    def request(self, provider, url, requested=None):
        size = QSize()
        image = provider.requestImage(url.removeprefix("image://figures/"),
                                      size, requested or QSize())
        return image, size

    def test_publish_renders_rgba_with_original_pixel_size(self):
        provider = self.provider()
        self.assertIsInstance(provider, QQuickImageProvider)
        self.assertEqual(provider.imageType(), QQuickImageProvider.Image)
        url = provider.publish(figure((0.2, 0.4, 0.6, 0.5)))
        self.assertEqual(url, "image://figures/chart?v=1")
        image, size = self.request(provider, url)
        self.assertIsInstance(image, QImage)
        self.assertEqual(size, QSize(240, 120))
        self.assertEqual(image.size(), size)
        self.assertEqual(image.pixelColor(0, 0).getRgb(), (51, 102, 153, 128))

    def test_figure_with_axes_is_drawn_instead_of_only_background(self):
        provider = self.provider()
        chart = figure("white")
        axis = chart.add_axes((0.1, 0.1, 0.8, 0.8))
        axis.plot([0, 1], [0, 1], color="black", linewidth=4)
        image, _ = self.request(provider, provider.publish(chart))
        self.assertNotEqual(image.pixelColor(120, 60), QColor("white"))

    def test_returned_images_have_independent_storage(self):
        provider = self.provider()
        url = provider.publish(figure())
        first, _ = self.request(provider, url)
        second, _ = self.request(provider, url)
        self.assertNotEqual(first.cacheKey(), second.cacheKey())
        first.fill(QColor("blue"))
        self.assertEqual(second.pixelColor(0, 0), QColor("red"))
        again, _ = self.request(provider, url)
        self.assertEqual(again.pixelColor(0, 0), QColor("red"))

    def test_snapshot_is_detached_from_agg_and_original_canvas_is_restored(self):
        provider = self.provider()
        chart = figure()
        original_canvas = FigureCanvasAgg(chart)
        url = provider.publish(chart)
        self.assertIs(chart.canvas, original_canvas)
        chart.set_facecolor("blue")
        original_canvas.draw()
        image, _ = self.request(provider, url)
        self.assertEqual(image.pixelColor(0, 0), QColor("red"))

    def test_replacement_increments_url_and_expires_old_image(self):
        provider = self.provider()
        first = provider.publish(figure())
        second = provider.publish(figure("blue", 100, 80))
        self.assertEqual(second, "image://figures/chart?v=2")
        old_image, old_size = self.request(provider, first)
        self.assertTrue(old_image.isNull())
        self.assertEqual(old_size, QSize(0, 0))
        image, size = self.request(provider, second)
        self.assertEqual(size, QSize(100, 80))
        self.assertEqual(image.pixelColor(0, 0), QColor("blue"))

    def test_unpublished_unknown_and_malformed_requests_return_empty_images(self):
        provider = self.provider()
        image, size = self.request(provider, "chart?v=1")
        self.assertTrue(image.isNull())
        self.assertEqual(size, QSize(0, 0))
        provider.publish(figure())
        for identifier in ("", "other?v=1", "chart", "chart?v=0", "chart?v=2",
                           "chart?v=1&v=2", "chart?v=nan", "chart?v=01"):
            with self.subTest(identifier=identifier):
                image, size = self.request(provider, identifier)
                self.assertTrue(image.isNull())
                self.assertEqual(size, QSize(0, 0))

    def test_requested_box_preserves_aspect_ratio_and_reports_original_size(self):
        provider = self.provider()
        image, size = self.request(provider, provider.publish(figure()), QSize(60, 60))
        self.assertEqual(image.size(), QSize(60, 30))
        self.assertEqual(size, QSize(240, 120))

    def test_single_requested_dimension_scales_proportionally(self):
        provider = self.provider()
        url = provider.publish(figure())
        for request, expected in ((QSize(80, -1), QSize(80, 40)),
                                  (QSize(-1, 40), QSize(80, 40)),
                                  (QSize(0, 40), QSize(80, 40)),
                                  (QSize(0, 0), QSize(240, 120))):
            with self.subTest(request=request):
                image, size = self.request(provider, url, request)
                self.assertEqual(image.size(), expected)
                self.assertEqual(size, QSize(240, 120))

    def test_optional_size_pointer_may_be_none(self):
        provider = self.provider()
        url = provider.publish(figure())
        image = provider.requestImage(url.split("figures/")[1], None, QSize())
        self.assertEqual(image.size(), QSize(240, 120))

    def test_repeated_publications_do_not_retain_figures_or_old_versions(self):
        provider = self.provider()
        references = []
        for index in range(30):
            chart = figure("red" if index % 2 else "blue")
            references.append(weakref.ref(chart))
            url = provider.publish(chart)
            del chart
        gc.collect()
        self.assertTrue(all(reference() is None for reference in references))
        self.assertEqual(url, "image://figures/chart?v=30")
        for version in range(1, 30):
            self.assertTrue(self.request(provider, f"chart?v={version}")[0].isNull())
        self.assertFalse(self.request(provider, url)[0].isNull())

    def test_render_failure_restores_canvas_and_preserves_successful_snapshot(self):
        provider = self.provider()
        url = provider.publish(figure())
        broken = figure("blue")
        original_canvas = broken.canvas
        broken.add_artist(BrokenArtist())
        with self.assertRaisesRegex(RuntimeError, "deliberate render failure"):
            provider.publish(broken)
        self.assertIs(broken.canvas, original_canvas)
        self.assertEqual(self.request(provider, url)[0].pixelColor(0, 0), QColor("red"))
        self.assertEqual(provider.publish(figure()), "image://figures/chart?v=2")

    def test_oversized_or_zero_sized_figures_are_rejected_before_allocation(self):
        provider = self.provider()
        url = provider.publish(figure())
        for width, height in ((20000, 20000), (0, 120), (240, 0)):
            with self.subTest(width=width, height=height):
                with self.assertRaises(ValueError):
                    provider.publish(figure(width=width, height=height))
        self.assertFalse(self.request(provider, url)[0].isNull())
        self.assertEqual(provider.publish(figure()), "image://figures/chart?v=2")

    def test_oversized_requested_output_is_empty_without_losing_current_image(self):
        provider = self.provider()
        url = provider.publish(figure())
        image, size = self.request(provider, url, QSize(20000, 20000))
        self.assertTrue(image.isNull())
        self.assertEqual(size, QSize(240, 120))
        self.assertFalse(self.request(provider, url)[0].isNull())

    def test_provider_import_and_publish_do_not_load_pyplot_or_tk(self):
        self.provider()
        result = subprocess.run([sys.executable, "-c", """
import json, sys
from matplotlib.figure import Figure
from ui_qt.image_provider import FigureImageProvider
FigureImageProvider().publish(Figure(figsize=(1, 1)))
print(json.dumps([name for name in sys.modules if name == 'matplotlib.pyplot'
    or name == 'tkinter' or name.startswith('tkinter.')
    or 'backend_tk' in name]))
"""], cwd=ROOT, text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [])


if __name__ == "__main__":
    unittest.main()
