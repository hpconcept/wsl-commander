import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PyQt6.QtGui import QImage

_SCRIPT = Path(__file__).parents[1] / "packaging" / "msix" / "make_assets.py"


class TileImageTests(unittest.TestCase):
    def test_icon_fills_and_centres_on_a_scaled_display(self):
        # A separate process, because the scale factor is read at Qt start-up.
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_SCALE_FACTOR="2")
        with tempfile.TemporaryDirectory() as output:
            subprocess.run(
                [sys.executable, str(_SCRIPT), output],
                env=env,
                check=True,
                capture_output=True,
                timeout=60,
            )
            logo = QImage(os.path.join(output, "Square44x44Logo.scale-200.png"))
            tile = QImage(os.path.join(output, "Wide310x150Logo.scale-100.png"))

        # The plain logo reaches all four edges.
        middle = logo.width() // 2
        for x, y in ((middle, 3), (middle, logo.height() - 4)):
            self.assertGreater(logo.pixelColor(x, y).alpha(), 200)
        for x, y in ((3, middle), (logo.width() - 4, middle)):
            self.assertGreater(logo.pixelColor(x, y).alpha(), 200)

        # The padded tile has equal margins left and right.
        row = tile.height() // 2
        opaque = [x for x in range(tile.width()) if tile.pixelColor(x, row).alpha()]
        self.assertLessEqual(abs(opaque[0] - (tile.width() - 1 - opaque[-1])), 1)


if __name__ == "__main__":
    unittest.main()
