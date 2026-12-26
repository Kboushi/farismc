"""Render the FarisMC DMG window background (gradient + arrow + install prompt)."""

import sys
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

# Canvas larger than the Finder window content (660x420) so extra area shows gradient.
WIDTH = 1200
HEIGHT = 800
DPI_72 = 2835

PROMPT = "Drag FarisMC to Applications to install"

SVG = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}">
  <defs>
    <linearGradient id="bg" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="{WIDTH}" y2="{HEIGHT}">
      <stop offset="0" stop-color="#eaf1fd"/>
      <stop offset="0.45" stop-color="#f7faff"/>
      <stop offset="1" stop-color="#e6ecfb"/>
    </linearGradient>
    <linearGradient id="ink" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0" stop-color="#5b7cf0"/>
      <stop offset="1" stop-color="#3657c9"/>
    </linearGradient>
  </defs>
  <rect width="{WIDTH}" height="{HEIGHT}" fill="url(#bg)"/>
  <g fill="none" stroke="url(#ink)" stroke-width="7" stroke-linecap="round" stroke-linejoin="round">
    <path d="M 256 204 C 290 178, 336 176, 372 194"/>
    <path d="M 356 180 L 378 196 L 354 206"/>
    <path d="M 404 172 L 404 201" stroke-width="5"/>
    <ellipse cx="396" cy="204" rx="9" ry="7" fill="url(#ink)" stroke="none"/>
  </g>
</svg>
"""


def render(scale: int, out: Path) -> None:
    renderer = QSvgRenderer(QByteArray(SVG.encode("utf-8")))
    image = QImage(
        WIDTH * scale, HEIGHT * scale, QImage.Format.Format_ARGB32_Premultiplied
    )
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    painter.scale(scale, scale)
    renderer.render(painter, QRectF(0, 0, WIDTH, HEIGHT))

    font = QFont()
    font.setFamilies(["Helvetica Neue", "Arial"])
    font.setPixelSize(15)
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.8)
    painter.setFont(font)
    painter.setPen(QColor("#5d74a8"))
    painter.drawText(
        QRectF(20, 294, 620, 38),
        Qt.AlignmentFlag.AlignCenter,
        PROMPT,
    )
    painter.end()
    # Finder draws 96-DPI images at 72/96 scale; write 72 DPI so it maps 1:1 to points.
    image.setDotsPerMeterX(DPI_72)
    image.setDotsPerMeterY(DPI_72)
    image.save(str(out))


def main() -> None:
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)
    if len(sys.argv) < 2:
        raise SystemExit("usage: make_dmg_background.py OUT_DIR")
    out_dir = Path(sys.argv[1])
    out_dir.mkdir(parents=True, exist_ok=True)
    render(1, out_dir / "background.png")
    render(2, out_dir / "background@2x.png")


if __name__ == "__main__":
    main()
