"""Lucide 线条图标（ISC 许可，见 assets/icons/LICENSE.txt）：按当前主题颜色渲染。"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from . import theme

ICON_DIR = Path(__file__).resolve().parent.parent / "assets" / "icons"
_DPR = 2


def available(name: str) -> bool:
    return (ICON_DIR / f"{name}.svg").is_file()


@lru_cache(maxsize=256)
def _render(name: str, color: str, fill: bool, size: int) -> QPixmap:
    path = ICON_DIR / f"{name}.svg"
    if not path.is_file():
        return QPixmap()
    svg = path.read_text(encoding="utf-8").replace("currentColor", color)
    if fill:
        svg = svg.replace('fill="none"', f'fill="{color}"')
    pixmap = QPixmap(size * _DPR, size * _DPR)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    QSvgRenderer(QByteArray(svg.encode("utf-8"))).render(painter, QRectF(0, 0, size * _DPR, size * _DPR))
    painter.end()
    pixmap.setDevicePixelRatio(_DPR)
    return pixmap


def icon(name: str, color: str | None = None, size: int = 18, *, fill: bool = False) -> QIcon:
    """返回带正常 / 禁用两种颜色的 QIcon；fill=True 时把线条图标填实（如录音红点）。"""
    normal = _render(name, color or theme.TEXT_STRONG, fill, size)
    disabled = _render(name, theme.TEXT_FAINT, fill, size)
    result = QIcon()
    for state in (QIcon.State.Off, QIcon.State.On):
        result.addPixmap(normal, QIcon.Mode.Normal, state)
        result.addPixmap(normal, QIcon.Mode.Active, state)
        result.addPixmap(disabled, QIcon.Mode.Disabled, state)
    return result
