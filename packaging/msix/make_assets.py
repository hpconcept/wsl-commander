"""Render the MSIX tile and logo images from the application icon.

Usage: python packaging/msix/make_assets.py <output directory>
"""

import os
import sys

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QGuiApplication, QIcon, QImage, QPainter

_ICON = os.path.join(
    os.path.dirname(__file__), os.pardir, os.pardir, "assets", "icon", "icon.ico"
)

# name: (width, height, share of the height taken by the icon)
_TILES = {
    "StoreLogo": (50, 50, 1.0),
    "Square44x44Logo": (44, 44, 1.0),
    "SmallTile": (71, 71, 0.66),
    "Square150x150Logo": (150, 150, 0.66),
    "Wide310x150Logo": (310, 150, 0.66),
}
_SCALES = (100, 200, 400)
# Taskbar and Start list sizes, shown without a backing plate.
_TARGET_SIZES = (16, 24, 32, 48, 256)


def _render(icon: QImage, width: int, height: int, share: float) -> QImage:
    side = round(height * share)
    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.drawImage(
        (width - side) // 2,
        (height - side) // 2,
        icon.scaled(
            side,
            side,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        ),
    )
    painter.end()
    return image


def _source(icon: QIcon, size: int) -> QImage:
    # Use the hand-tuned small frames of the .ico where one exists. The fixed
    # ratio of 1 keeps display scaling from shrinking the icon on its tile.
    side = min(size, 256)
    return icon.pixmap(QSize(side, side), 1.0).toImage()


def _save(image: QImage, path: str) -> None:
    if not image.save(path, "PNG"):
        raise OSError(f"Could not write {path}")


def main(output: str) -> None:
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)
    icon = QIcon(os.path.abspath(_ICON))
    if icon.isNull():
        raise OSError(f"Could not read {_ICON}")
    os.makedirs(output, exist_ok=True)
    for name, (width, height, share) in _TILES.items():
        for scale in _SCALES:
            w, h = width * scale // 100, height * scale // 100
            source = _source(icon, round(h * share))
            path = os.path.join(output, f"{name}.scale-{scale}.png")
            _save(_render(source, w, h, share), path)
    for size in _TARGET_SIZES:
        image = _render(_source(icon, size), size, size, 1.0)
        base = os.path.join(output, f"Square44x44Logo.targetsize-{size}")
        _save(image, f"{base}.png")
        _save(image, f"{base}_altform-unplated.png")
    del app


if __name__ == "__main__":
    main(sys.argv[1])
