"""Bounded, headless Matplotlib snapshots for QML's ``image://figures`` URLs.

Register one instance with ``engine.addImageProvider("figures", provider)``.
Use the URL returned by ``publish`` with ``Image.cache: false`` and
``Image.fillMode: Image.PreserveAspectFit``. Only the latest URL for each owner key is valid.
This bridge transports pixels; chart interaction and export remain the
responsibility of the owning controller, which retains its Figure.
"""
from __future__ import annotations

import math
from threading import RLock

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QImage
from PySide6.QtQuick import QQuickImageProvider


# One RGBA snapshot is at most 64 MiB. There is no per-version image history.
MAX_IMAGE_PIXELS = 16 * 1024 * 1024


class FigureImageProvider(QQuickImageProvider):
    """Publish an owned raster snapshot without retaining its Figure/canvas.

    Requests are reentrant, including QML's asynchronous image-loader thread.
    Callers must not mutate a Figure while it is being published. A failed
    render leaves the previous snapshot and version unchanged.
    """

    def __init__(self):
        super().__init__(QQuickImageProvider.Image)
        self._lock = RLock()
        self._images = {}
        self._version = 0

    def publish(self, figure: Figure, *, key: str = "chart") -> str:
        """Render using Agg and return a new, cache-distinct QML image URL."""
        if not key or not key.replace("-", "").replace("_", "").isalnum():
            raise ValueError("Invalid image owner key")
        with self._lock:
            if key not in self._images and len(self._images) >= 32:
                raise ValueError("Too many active image owners")
            width, height = figure.bbox.size
            if not all(math.isfinite(value) and value >= 1 for value in (width, height)):
                raise ValueError("Figure dimensions must be finite and at least one pixel")
            width, height = int(width), int(height)
            if width * height > MAX_IMAGE_PIXELS:
                raise ValueError("Figure exceeds the 16-megapixel image limit")

            original_canvas = figure.canvas
            try:
                canvas = FigureCanvasAgg(figure)
                canvas.draw()
                # Agg owns buffer_rgba(); copy before the canvas can disappear
                # or a later draw can overwrite that buffer.
                image = QImage(canvas.buffer_rgba(), width, height, width * 4,
                               QImage.Format_RGBA8888).copy()
                if image.isNull():
                    raise ValueError("Unable to allocate the Figure snapshot")
            finally:
                figure.set_canvas(original_canvas)

            self._version += 1
            self._images[key] = (self._version, image)
            return f"image://figures/{key}?v={self._version}"

    def release(self, key: str) -> None:
        """Release a closed window's image without affecting other windows."""
        with self._lock:
            self._images.pop(key, None)

    def requestImage(self, identifier: str, size: QSize | None,
                     requestedSize: QSize) -> QImage:
        """Return a deep copy, fitted to requested dimensions without stretching.

        ``size`` always receives the original image size (zero for unknown or
        expired URLs). One positive requested dimension scales proportionally;
        two specify a bounding box. Oversized output requests return a null
        image rather than allocating an unbounded buffer.
        """
        with self._lock:
            key = identifier.partition("?v=")[0]
            version, image = self._images.get(key, (0, QImage()))
            if image.isNull() or identifier != f"{key}?v={version}":
                if size is not None:
                    size.setWidth(0)
                    size.setHeight(0)
                return QImage()

            width, height = image.width(), image.height()
            if size is not None:
                size.setWidth(width)
                size.setHeight(height)

            ratios = []
            if requestedSize.width() > 0:
                ratios.append(requestedSize.width() / width)
            if requestedSize.height() > 0:
                ratios.append(requestedSize.height() / height)
            scale = min(ratios) if ratios else 1
            target_width = max(1, round(width * scale))
            target_height = max(1, round(height * scale))
            if target_width * target_height > MAX_IMAGE_PIXELS:
                return QImage()
            if (target_width, target_height) == (width, height):
                return image.copy()
            return image.scaled(target_width, target_height,
                                      Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
