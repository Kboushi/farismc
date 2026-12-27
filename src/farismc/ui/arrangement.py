"""编排视图：全曲时间线总览（轨道 × 小节），支持片段移动 / 复制 / 裁剪 / 循环、段落标记与结构操作。"""
from __future__ import annotations

import math
import os

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QScrollBar,
    QSizePolicy,
    QSpinBox,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from .. import audio_io
from ..i18n import t
from ..model import (
    AUDIO_KIND,
    MAX_BARS,
    MIN_CLIP_BEATS,
    MAX_SIG_NODES,
    MAX_TEMPO_NODES,
    MIN_BPM,
    MAX_BPM,
    SECTION_KINDS,
    TIME_SIGNATURES,
    Project,
    is_valid_time_signature,
    parse_time_signature,
    time_signature_beat_unit,
    Section,
    audio_clip_effective_stretch,
    audio_clip_left_room,
    audio_clip_source_bounds,
    clip_source_notes,
    find_audio_clip,
    section_kind_label,
    visible_clips,
    audio_clip_comp_ranges,
    audio_clip_take_by_id,
    resolve_audio_path,
)
from . import theme
from .widgets import ComboBox
from .browser import accept_library_drag, mime_ids

BAR_ZOOM_LEVELS: list[int] = [28, 40, 56, 76, 104, 140, 190, 260]
DEFAULT_BAR_ZOOM = 56
LANE_LABEL_W = 150.0
RULER_H = 46.0
ROW_H = 46.0
EDGE_GRAB = 7.0
CLIP_PAD_Y = 5.0
SECTION_CHIP_H = 18.0

SECTION_COLORS: dict[str, str] = {
    "verse": "#3b82f6",
    "chorus": "#ef4444",
    "bridge": "#a855f7",
    "interlude": "#10b981",
    "outro": "#f59e0b",
    "custom": "#6b7280",
}
TRACK_CLIP_COLORS: list[str] = [
    "#4b7be0",
    "#e0803f",
    "#3bb273",
    "#a35fd6",
    "#d9534f",
    "#2f9fb3",
    "#c79a2e",
    "#7a869a",
]
DEFAULT_CLIP_NAMES: list[str] = [""]
AUDIO_CLIP_COLOR = "#2f9fb3"
AUDIO_CLIP_MUTED_COLOR = "#7a869a"
AUDIO_DRAG_SNAP_BEATS = 0.25
FADE_HANDLE_R = 3.5
FADE_HANDLE_HIT = 8.0


def clip_base_color(track_index: int, clip) -> str:
    if clip.color:
        return clip.color
    return TRACK_CLIP_COLORS[track_index % len(TRACK_CLIP_COLORS)]


def _shade(color: str, factor: float) -> QColor:
    c = QColor(color)
    if factor < 1.0:
        return c.darker(int(round(100.0 / max(0.1, factor))))
    return c.lighter(int(round(100.0 * factor)))


def _elide(text: str, width: float, font=None) -> str:
    fm = QFontMetrics(font) if font is not None else QFontMetrics(QApplication.font())
    return fm.elidedText(text, Qt.TextElideMode.ElideRight, int(max(0, width)))


class ArrangementCanvas(QWidget):
    """编排画布：小节刻度 + 段落、轨道行、片段（含循环重复与音符预览）、循环区与播放头。"""

    clipSelected = Signal(int, str, float)  # 轨道序号, 片段 id, 起始拍
    clipActivated = Signal(int, float)  # 轨道序号, 起始拍
    clipMoveRequested = Signal(int, str, float, bool)  # 轨道序号, 片段 id, 新起始拍, 是否复制
    clipResizeRequested = Signal(int, str, float)  # 轨道序号, 片段 id, 新结束拍
    clipLeftResizeRequested = Signal(int, str, float)  # 轨道序号, 片段 id, 新起始拍
    clipRenameRequested = Signal(int, str)
    clipColorRequested = Signal(int, str)
    clipLoopRequested = Signal(int, str)
    clipLoopClearRequested = Signal(int, str)
    clipDuplicateRequested = Signal(int, str)
    clipDeleteRequested = Signal(int, str)
    clipJumpRequested = Signal(int, str, float)
    audioClipEditRequested = Signal(int, str)
    audioClipSplitRequested = Signal(int, str, float)
    audioClipFadeRequested = Signal(int, str, float, float)  # 轨道序号, 片段 id, 淡入（拍）, 淡出（拍）
    audioClipToggleRequested = Signal(int, str, str)  # 轨道序号, 片段 id, reverse / invert
    audioClipNormalizeRequested = Signal(int, str)
    audioClipRecordTakeRequested = Signal(int, str)  # 轨道序号, 片段 id
    audioClipTakeCompRequested = Signal(int, str)  # 轨道序号, 片段 id
    materializeRequested = Signal(int)
    seekRequested = Signal(float)
    trackSelected = Signal(int)
    barRangeSelected = Signal(int, int)
    sectionAddRequested = Signal(int)
    sectionActivated = Signal(str)
    sectionDeleteRequested = Signal(str)
    barRangeDeleteRequested = Signal()
    barRangeCleared = Signal()
    markersRequested = Signal()
    tempoRequested = Signal()
    zoomRequested = Signal(int)
    libraryDropRequested = Signal(str, int, float)  # 素材 id, 轨道序号（-1 = 无）, 拍

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("arrangementCanvas")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(False)
        self.setMinimumSize(360, 220)
        self.project: Project | None = None
        self.selected_track_index = 0
        self.playhead = 0.0
        self.px_per_bar = DEFAULT_BAR_ZOOM
        self.scroll_x = 0.0
        self.scroll_y = 0.0
        self.selected_clip: tuple[int, str] | None = None
        self.sel_range: tuple[int, int] | None = None
        self._drag: dict | None = None
        self._section_rects: list[tuple[QRectF, Section]] = []
        self._hscroll: QScrollBar | None = None
        self._vscroll: QScrollBar | None = None
        self._syncing_scroll = False
        self._hover: QPointF | None = None
        self._audio_wave_cache: dict = {}
        self.setAcceptDrops(True)

    # ============================================================ 素材库拖入（v1.0 FR-X2）
    def dragEnterEvent(self, event) -> None:
        if accept_library_drag(event):
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if accept_library_drag(event):
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:
        ids = mime_ids(event.mimeData())
        if not ids:
            super().dropEvent(event)
            return
        pos = event.position()
        beat = max(0.0, float(self.x_to_beat(float(pos.x()))))
        track_index = int(self.bar_at_y(float(pos.y())))
        event.acceptProposedAction()
        self.libraryDropRequested.emit(ids[0], track_index, beat)
    def set_scrollbars(self, h: QScrollBar, v: QScrollBar) -> None:
        self._hscroll = h
        self._vscroll = v
        h.valueChanged.connect(self._on_hscroll)
        v.valueChanged.connect(self._on_vscroll)
        self._update_scrollbars()

    def _track_clips(self, track):
        if track.kind == AUDIO_KIND:
            return list(track.audio_clips)
        if self.project is None:
            return []
        return visible_clips(self.project, track)

    def set_project(self, project: Project | None, selected_track_index: int = 0, playhead: float = 0.0) -> None:
        self.project = project
        self.selected_track_index = max(0, int(selected_track_index))
        self.playhead = float(playhead)
        if self.selected_clip is not None and project is not None:
            idx, cid = self.selected_clip
            if not (0 <= idx < len(project.tracks)):
                self.selected_clip = None
            else:
                track = project.tracks[idx]
                pool = track.audio_clips if track.kind == AUDIO_KIND else track.clips
                if not any(c.id == cid for c in pool):
                    self.selected_clip = None
        bars = project.bars if project is not None else 1
        if self.sel_range is not None:
            s, e = self.sel_range
            s = max(0, min(s, bars - 1))
            e = max(s + 1, min(e, bars))
            self.sel_range = (s, e)
        self._clamp_scroll()
        self._update_scrollbars()
        self.update()

    def set_selected_track(self, index: int) -> None:
        if index != self.selected_track_index:
            self.selected_track_index = int(index)
            self.update()

    def set_playhead(self, beat: float) -> None:
        self.playhead = float(beat)
        self.update()

    def set_selection_range(self, start_bar: int | None, end_bar: int | None = None) -> None:
        if start_bar is None or end_bar is None:
            self.sel_range = None
        else:
            bars = self.project.bars if self.project is not None else 1
            s = max(0, min(int(start_bar), bars - 1))
            e = max(s + 1, min(int(end_bar), bars))
            self.sel_range = (s, e)
        self.update()

    def selected_clip_object(self):
        if self.project is None or self.selected_clip is None:
            return None, None
        idx, cid = self.selected_clip
        if not (0 <= idx < len(self.project.tracks)):
            return None, None
        track = self.project.tracks[idx]
        pool = track.audio_clips if track.kind == AUDIO_KIND else track.clips
        for clip in pool:
            if clip.id == cid:
                return idx, clip
        return None, None

    def plot_rect(self) -> QRectF:
        return QRectF(LANE_LABEL_W, RULER_H, max(10.0, self.width() - LANE_LABEL_W), max(10.0, self.height() - RULER_H))

    def _content_w(self) -> float:
        bars = self.project.bars if self.project is not None else 1
        return bars * self.px_per_bar

    def _content_h(self) -> float:
        count = len(self.project.tracks) if self.project is not None else 0
        return count * ROW_H

    def _viewport_w(self) -> float:
        return max(10.0, self.width() - LANE_LABEL_W)

    def _viewport_h(self) -> float:
        return max(10.0, self.height() - RULER_H)

    def _max_scroll_x(self) -> float:
        return max(0.0, self._content_w() - self._viewport_w())

    def _max_scroll_y(self) -> float:
        return max(0.0, self._content_h() - self._viewport_h())

    def _clamp_scroll(self) -> None:
        self.scroll_x = max(0.0, min(self.scroll_x, self._max_scroll_x()))
        self.scroll_y = max(0.0, min(self.scroll_y, self._max_scroll_y()))

    def _update_scrollbars(self) -> None:
        if self._hscroll is None or self._vscroll is None:
            return
        self._syncing_scroll = True
        try:
            self._hscroll.setRange(0, int(round(self._max_scroll_x())))
            self._hscroll.setPageStep(int(self._viewport_w()))
            self._hscroll.setSingleStep(int(self.px_per_bar))
            self._hscroll.setValue(int(round(self.scroll_x)))
            self._vscroll.setRange(0, int(round(self._max_scroll_y())))
            self._vscroll.setPageStep(int(self._viewport_h()))
            self._vscroll.setSingleStep(int(ROW_H))
            self._vscroll.setValue(int(round(self.scroll_y)))
        finally:
            self._syncing_scroll = False

    def _on_hscroll(self, value: int) -> None:
        if self._syncing_scroll:
            return
        self.scroll_x = float(value)
        self.update()

    def _on_vscroll(self, value: int) -> None:
        if self._syncing_scroll:
            return
        self.scroll_y = float(value)
        self.update()

    # ---------------- 小节 / 拍 ↔ 像素 ----------------
    def bar_to_x(self, bar: float) -> float:
        return LANE_LABEL_W + float(bar) * self.px_per_bar - self.scroll_x

    def beat_to_x(self, beat: float) -> float:
        p = self.project
        if p is None:
            return LANE_LABEL_W
        beat = max(0.0, float(beat))
        total = p.total_beats
        if beat >= total - 1e-9:
            return self.bar_to_x(p.bars)
        bar = max(0, min(p.bar_at_beat(beat), p.bars - 1))
        bar_start = p.bar_start_beat(bar)
        bb = max(0.25, p.bar_beats(bar))
        frac = max(0.0, min(1.0, (beat - bar_start) / bb))
        return self.bar_to_x(bar + frac)

    def x_to_bar_float(self, x: float) -> float:
        return (float(x) - LANE_LABEL_W + self.scroll_x) / max(1.0, float(self.px_per_bar))

    def x_to_bar(self, x: float) -> int:
        p = self.project
        bars = p.bars if p is not None else 1
        return max(0, min(int(math.floor(self.x_to_bar_float(x))), bars - 1))

    def x_to_beat(self, x: float) -> float:
        p = self.project
        if p is None:
            return 0.0
        content_bar = self.x_to_bar_float(x)
        if content_bar >= p.bars:
            return p.total_beats
        bar = max(0, int(math.floor(max(0.0, content_bar))))
        frac = max(0.0, min(1.0, content_bar - bar))
        if frac <= 1e-9:
            return p.bar_start_beat(bar)
        return p.bar_start_beat(bar) + frac * max(0.25, p.bar_beats(bar))

    def bar_at_y(self, y: float) -> int:
        if self.project is None or y < RULER_H:
            return -1
        idx = int(math.floor((float(y) - RULER_H + self.scroll_y) / ROW_H))
        if 0 <= idx < len(self.project.tracks):
            return idx
        return -1

    def row_rect(self, index: int) -> QRectF:
        pr = self.plot_rect()
        top = RULER_H + index * ROW_H - self.scroll_y
        return QRectF(pr.left(), top, pr.width(), ROW_H)

    def _clip_rect(self, track_index: int, clip, row_top: float) -> QRectF:
        x1 = self.beat_to_x(clip.start)
        x2 = self.beat_to_x(clip.start + clip.length)
        return QRectF(x1, row_top + CLIP_PAD_Y, max(2.0, x2 - x1), ROW_H - CLIP_PAD_Y * 2)

    # ============================================================ 缩放 / 滚动
    def zoom_in(self) -> None:
        self._set_zoom_index(BAR_ZOOM_LEVELS.index(self.px_per_bar) + 1 if self.px_per_bar in BAR_ZOOM_LEVELS else 2)

    def zoom_out(self) -> None:
        self._set_zoom_index(BAR_ZOOM_LEVELS.index(self.px_per_bar) - 1 if self.px_per_bar in BAR_ZOOM_LEVELS else 2)

    def _set_zoom_index(self, index: int) -> None:
        index = max(0, min(len(BAR_ZOOM_LEVELS) - 1, index))
        if BAR_ZOOM_LEVELS[index] == self.px_per_bar:
            return
        center_x = self._viewport_w() / 2.0
        self._clamp_scroll()
        center_bar = self.x_to_bar_float(LANE_LABEL_W + center_x)
        self.px_per_bar = BAR_ZOOM_LEVELS[index]
        self.scroll_x = center_bar * self.px_per_bar - center_x
        self._clamp_scroll()
        self._update_scrollbars()
        self.update()

    def ensure_beat_visible(self, beat: float) -> None:
        self._clamp_scroll()
        x = self.beat_to_x(beat)
        left = LANE_LABEL_W
        right = self.width()
        if x < left + 24:
            self.scroll_x = max(0.0, self.scroll_x - (left + 24 - x))
        elif x > right - 40:
            self.scroll_x = min(self._max_scroll_x(), self.scroll_x + (x - (right - 40)))
        self._clamp_scroll()
        self._update_scrollbars()

    def ensure_track_visible(self, index: int) -> None:
        self._clamp_scroll()
        top = index * ROW_H
        bottom = top + ROW_H
        if top < self.scroll_y:
            self.scroll_y = top
        elif bottom > self.scroll_y + self._viewport_h():
            self.scroll_y = bottom - self._viewport_h()
        self._clamp_scroll()
        self._update_scrollbars()

    # ============================================================ 绘制
    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor(theme.WINDOW_BG))
        p = self.project
        if p is None:
            return
        plot = self.plot_rect()
        rows = len(p.tracks)

        # ---- 轨道行 ----
        painter.save()
        painter.setClipRect(plot)
        for i, track in enumerate(p.tracks):
            row = self.row_rect(i)
            if row.bottom() < plot.top() or row.top() > plot.bottom():
                continue
            bg = QColor(theme.ROW_WHITE if i % 2 == 0 else theme.ROW_BLACK)
            if i == self.selected_track_index:
                bg = QColor(theme.TRACK_SELECTED_BG)
            painter.fillRect(row, bg)
            painter.setPen(QPen(QColor(theme.TRACK_BORDER), 1))
            painter.drawLine(QPointF(row.left(), row.bottom()), QPointF(row.right(), row.bottom()))
            # 片段
            clips = self._track_clips(track)
            for c_index, clip in enumerate(clips):
                if track.kind == AUDIO_KIND:
                    self._paint_audio_clip(painter, i, track, clip, c_index, row.top())
                else:
                    self._paint_clip(painter, i, track, clip, c_index, row.top())
        # 网格竖线（画在片段之后也清晰可见的节拍线）
        for bar in range(p.bars + 1):
            x = self.bar_to_x(bar)
            if x < plot.left() - 1 or x > plot.right() + 1:
                continue
            painter.setPen(QPen(QColor(theme.GRID_BAR), 1))
            painter.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
        if self.px_per_bar >= 40:
            for bar in range(p.bars):
                start = p.bar_start_beat(bar)
                sig = p.signature_at_bar(bar)
                num, den = int(sig[0]), int(sig[1])
                unit = time_signature_beat_unit(num, den)
                for k in range(1, num):
                    x = self.beat_to_x(start + k * unit)
                    if x < plot.left() or x > plot.right():
                        continue
                    painter.setPen(QPen(QColor(theme.GRID_BEAT if self.px_per_bar >= 76 else theme.GRID_FINE), 1))
                    painter.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
        if self.px_per_bar >= 140:
            for bar in range(p.bars):
                start = p.bar_start_beat(bar)
                sig = p.signature_at_bar(bar)
                num, den = int(sig[0]), int(sig[1])
                unit = time_signature_beat_unit(num, den)
                for k in range(num):
                    x = self.beat_to_x(start + (k + 0.5) * unit)
                    painter.setPen(QPen(QColor(theme.GRID_FINE), 1))
                    painter.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
        # 小节范围选择高亮
        if self.sel_range is not None:
            s, e = self.sel_range
            x1 = self.bar_to_x(s)
            x2 = self.bar_to_x(e)
            fill = QColor(theme.ACCENT)
            fill.setAlpha(28)
            painter.fillRect(QRectF(x1, plot.top(), max(1.0, x2 - x1), plot.height()), fill)
            pen = QPen(QColor(theme.ACCENT), 1.5)
            painter.setPen(pen)
            painter.drawLine(QPointF(x1, plot.top()), QPointF(x1, plot.bottom()))
            painter.drawLine(QPointF(x2, plot.top()), QPointF(x2, plot.bottom()))
        # 循环区
        if p.loop.enabled and p.loop.end_bar > p.loop.start_bar:
            x1 = self.bar_to_x(p.loop.start_bar)
            x2 = self.bar_to_x(p.loop.end_bar)
            band = QColor(theme.ACCENT)
            band.setAlpha(18)
            painter.fillRect(QRectF(x1, plot.top(), max(1.0, x2 - x1), plot.height()), band)
        # 拖动预览
        self._paint_drag_preview(painter)
        # 播放头
        self._paint_playhead_line(painter, plot.top(), plot.bottom())
        painter.restore()

        # ---- 小节刻度 / 段落（顶部）----
        ruler = QRectF(0, 0, self.width(), RULER_H)
        painter.fillRect(ruler, QColor(theme.RULER_BG))
        painter.setPen(QPen(QColor(theme.TRACK_BORDER), 1))
        painter.drawLine(QPointF(0, RULER_H - 0.5), QPointF(self.width(), RULER_H - 0.5))
        painter.save()
        painter.setClipRect(QRectF(LANE_LABEL_W, 0, self.width() - LANE_LABEL_W, RULER_H))
        self._paint_sections(painter, p)
        self._paint_bars(painter, p)
        if self.sel_range is not None:
            s, e = self.sel_range
            x1 = self.bar_to_x(s)
            x2 = self.bar_to_x(e)
            fill = QColor(theme.ACCENT)
            fill.setAlpha(56)
            painter.fillRect(QRectF(x1, RULER_H - 12, max(1.0, x2 - x1), 12), fill)
        if p.loop.enabled and p.loop.end_bar > p.loop.start_bar:
            x1 = self.bar_to_x(p.loop.start_bar)
            x2 = self.bar_to_x(p.loop.end_bar)
            painter.fillRect(QRectF(x1, RULER_H - 7, max(1.0, x2 - x1), 6), QColor(theme.ACCENT))
        self._paint_playhead_line(painter, 0, RULER_H)
        painter.restore()

        # ---- 左侧轨道标题列 ----
        side = QRectF(0, RULER_H, LANE_LABEL_W, max(0.0, self.height() - RULER_H))
        painter.fillRect(side, QColor(theme.SIDEBAR_BG))
        painter.save()
        painter.setClipRect(side)
        font = painter.font()
        font.setPointSizeF(10.5)
        painter.setFont(font)
        for i, track in enumerate(p.tracks):
            row = QRectF(0, RULER_H + i * ROW_H - self.scroll_y, LANE_LABEL_W, ROW_H)
            if row.bottom() < RULER_H or row.top() > self.height():
                continue
            if i == self.selected_track_index:
                painter.fillRect(row, QColor(theme.TRACK_SELECTED_BG))
            painter.setPen(QPen(QColor(theme.TRACK_BORDER), 1))
            painter.drawLine(QPointF(0, row.bottom()), QPointF(LANE_LABEL_W, row.bottom()))
            dot = QColor(theme.ACCENT if track.kind != "drum" else theme.ACCENT_STRONG)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(dot)
            painter.drawEllipse(QPointF(14, row.center().y()), 3.5, 3.5)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(theme.TEXT_STRONG if i == self.selected_track_index else theme.TEXT), 1))
            name = _elide(track.name, LANE_LABEL_W - 30, painter.font())
            painter.drawText(QRectF(24, row.top(), LANE_LABEL_W - 28, ROW_H), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, name)
        painter.restore()
        painter.setPen(QPen(QColor(theme.TRACK_BORDER), 1))
        painter.drawLine(QPointF(LANE_LABEL_W - 0.5, RULER_H), QPointF(LANE_LABEL_W - 0.5, self.height()))

        # ---- 左上角 ----
        corner = QRectF(0, 0, LANE_LABEL_W, RULER_H)
        painter.fillRect(corner, QColor(theme.RULER_BG))
        painter.setPen(QPen(QColor(theme.TEXT_DIM), 1))
        small = painter.font()
        small.setPointSizeF(9.5)
        small.setBold(False)
        painter.setFont(small)
        painter.drawText(corner.adjusted(10, 0, -6, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         t("小节 · {count} 条轨道", count=rows))
        painter.setPen(QPen(QColor(theme.TRACK_BORDER), 1))
        painter.drawLine(QPointF(0, RULER_H - 0.5), QPointF(LANE_LABEL_W, RULER_H - 0.5))
        painter.drawLine(QPointF(LANE_LABEL_W - 0.5, 0), QPointF(LANE_LABEL_W - 0.5, RULER_H))
        if rows == 0:
            painter.setPen(QPen(QColor(theme.TEXT_DIM), 1))
            painter.drawText(plot, Qt.AlignmentFlag.AlignCenter, t("没有轨道"))

    def _paint_clip(self, painter: QPainter, track_index: int, track, clip, clip_index: int, row_top: float) -> None:
        p = self.project
        rect = self._clip_rect(track_index, clip, row_top)
        if rect.right() < LANE_LABEL_W - 2 or rect.left() > self.width() + 2:
            return
        base = clip_base_color(track_index, clip)
        color = QColor(base)
        selected = self.selected_clip == (track_index, clip.id) and bool(clip.id)
        fill = QColor(color)
        fill.setAlpha(170 if selected else 135)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(rect, 4.0, 4.0)
        border = QColor(theme.ACCENT_BORDER if selected else theme.TEXT_STRONG)
        if not selected:
            border = _shade(base, 0.55)
        painter.setPen(QPen(border, 2.0 if selected else 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, 4.0, 4.0)

        # 循环模式重复边界与倍数
        text = clip.name or t("片段 {n}", n=clip_index + 1)
        if clip.loop and clip.length > 1e-9:
            pattern = clip.pattern_length()
            reps = int(math.ceil((clip.length - 1e-9) / pattern))
            if reps > 1:
                text = f"{text} ×{reps}"
            x = self.beat_to_x(clip.start + pattern)
            while x < rect.right() - 2:
                if x > rect.left() + 2:
                    pen = QPen(QColor(theme.NOTE_TEXT), 1)
                    pen.setStyle(Qt.PenStyle.DashLine)
                    painter.setPen(pen)
                    painter.drawLine(QPointF(x, rect.top() + 2), QPointF(x, rect.bottom() - 2))
                x += pattern * self.px_per_bar / max(0.25, p.bar_beats(p.bar_at_beat(clip.start))) if pattern else rect.width()

        # 音符预览
        src = clip_source_notes(track, clip)
        if rect.width() >= 14 and src and p is not None:
            notes = []
            if clip.loop:
                pattern = clip.pattern_length()
                reps = int(math.ceil(clip.length / max(0.01, pattern)))
                for k in range(min(reps, 64)):
                    offset = k * pattern
                    for n in src:
                        start = n.start + offset
                        if start >= clip.start + clip.length - 1e-9:
                            continue
                        notes.append((start, min(n.length, clip.start + clip.length - start), n.pitch))
            else:
                notes = [(n.start, n.length, n.pitch) for n in src]
            if notes:
                lo = min(pitch for _s, _l, pitch in notes)
                hi = max(pitch for _s, _l, pitch in notes)
                span = max(1, hi - lo)
                top = rect.top() + 3.0
                bottom = rect.bottom() - 3.0

                def note_y(pitch: int) -> float:
                    if hi == lo:
                        return (top + bottom) / 2.0
                    return bottom - (pitch - lo) / span * (bottom - top)

                painter.setPen(Qt.PenStyle.NoPen)
                preview = QColor(255, 255, 255)
                preview.setAlpha(185)
                painter.setBrush(preview)
                for start, length, pitch in notes:
                    nx1 = self.beat_to_x(start)
                    nx2 = self.beat_to_x(start + length)
                    if nx2 < rect.left() or nx1 > rect.right():
                        continue
                    nx1 = max(nx1, rect.left() + 1)
                    nx2 = min(nx2, rect.right() - 1)
                    if nx2 - nx1 < 1.5:
                        nx2 = nx1 + 1.5
                    y = note_y(pitch)
                    painter.drawRoundedRect(QRectF(nx1, y - 1.4, nx2 - nx1, 2.8), 1.2, 1.2)
                painter.setBrush(Qt.BrushStyle.NoBrush)

        # 名称
        if rect.width() >= 34:
            font = painter.font()
            font.setPointSizeF(9.5)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QPen(QColor("#ffffff"), 1))
            fm = QFontMetrics(font)
            label = fm.elidedText(text, Qt.TextElideMode.ElideRight, int(rect.width() - 10))
            painter.drawText(QRectF(rect.left() + 5, rect.top() + 1, rect.width() - 8, 15),
                             Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)
            font.setBold(False)
            painter.setFont(font)

    def _audio_clip_label(self, clip) -> str:
        text = clip.name or t("音频片段")
        parts: list[str] = []
        if clip.muted:
            parts.append(t("静音"))
        pitch = float(clip.pitch)
        if abs(pitch) > 0.01:
            parts.append(f"{pitch:+.0f}st")
        stretch = float(clip.stretch)
        if abs(stretch - 1.0) > 0.01:
            parts.append(f"{stretch:.2f}×")
        if clip.follow_bpm:
            parts.append(t("跟随 BPM"))
        if getattr(clip, "reverse", False):
            parts.append(t("倒放"))
        if getattr(clip, "invert", False):
            parts.append(t("反相"))
        if getattr(clip, "comp", None):
            parts.append(t("Take 拼接"))
        if parts:
            text = f"{text} · " + " · ".join(parts)
        return text

    def _paint_audio_clip(self, painter: QPainter, track_index: int, track, clip, clip_index: int, row_top: float) -> None:
        p = self.project
        rect = self._clip_rect(track_index, clip, row_top)
        if rect.right() < LANE_LABEL_W - 2 or rect.left() > self.width() + 2:
            return
        selected = self.selected_clip == (track_index, clip.id) and bool(clip.id)
        missing = p is None or not os.path.isfile(p.audio_clip_abs_path(clip))
        base = QColor(AUDIO_CLIP_MUTED_COLOR if (clip.muted or missing) else AUDIO_CLIP_COLOR)
        fill = QColor(base)
        fill.setAlpha(180 if selected else 140)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(rect, 4.0, 4.0)
        border = QColor(theme.ACCENT_BORDER) if selected else base.lighter(135)
        painter.setPen(QPen(border, 2.0 if selected else 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, 4.0, 4.0)

        inner = rect.adjusted(2.0, 15.0, -2.0, -2.0)
        if inner.width() >= 8.0 and inner.height() >= 4.0 and not missing and p is not None:
            self._paint_audio_waveform(painter, p, clip, inner, bool(clip.muted))
            self._paint_audio_comp(painter, p, clip, inner, bool(clip.muted))
            pen = QPen(QColor(255, 255, 255, 110), 1.0)
            pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            if clip.fade_in > 1e-9:
                fx = self.beat_to_x(clip.start + clip.fade_in)
                painter.drawLine(QPointF(rect.left() + 1, rect.bottom() - 2),
                                 QPointF(min(fx, rect.right() - 1), rect.top() + 15))
            if clip.fade_out > 1e-9:
                fx = self.beat_to_x(clip.start + clip.length - clip.fade_out)
                painter.drawLine(QPointF(max(fx, rect.left() + 1), rect.top() + 15),
                                 QPointF(rect.right() - 1, rect.bottom() - 2))
        if not missing and p is not None and rect.width() >= 12 and rect.height() >= 18:
            self._paint_audio_envelope(painter, clip, rect, inner)

        if rect.width() >= 34:
            font = painter.font()
            font.setPointSizeF(9.5)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QPen(QColor("#ffffff"), 1))
            fm = QFontMetrics(font)
            label = fm.elidedText(self._audio_clip_label(clip), Qt.TextElideMode.ElideRight, int(rect.width() - 10))
            painter.drawText(QRectF(rect.left() + 5, rect.top() + 1, rect.width() - 8, 14),
                             Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)
            font.setBold(False)
            painter.setFont(font)
        if missing and rect.width() >= 20:
            font = painter.font()
            font.setPointSizeF(8.5)
            painter.setFont(font)
            painter.setPen(QPen(QColor("#ffffff"), 1))
            painter.drawText(inner, Qt.AlignmentFlag.AlignCenter, t("音频文件缺失"))
        _ = clip_index

    def _wave_envelope(self, abs_path: str, offset_s: float, end_s: float, buckets: int):
        try:
            st = os.stat(abs_path)
            stat_key = (int(st.st_mtime_ns), int(st.st_size))
        except OSError:
            return None
        key = (abs_path, stat_key, round(offset_s, 4), round(end_s, 4), buckets)
        if key in self._audio_wave_cache:
            return self._audio_wave_cache[key]
        env = None
        try:
            audio, sr = audio_io.load_audio(abs_path)
        except Exception:
            audio, sr = None, 0
        if audio is not None:
            i0 = max(0, int(round(offset_s * sr)))
            i1 = min(len(audio), int(round(end_s * sr)))
            if i1 > i0:
                env = audio_io.waveform_envelope(audio[i0:i1], buckets)
        if len(self._audio_wave_cache) > 160:
            self._audio_wave_cache.clear()
        self._audio_wave_cache[key] = env
        return env

    def _draw_envelope(self, painter: QPainter, env, sub: QRectF, color: QColor) -> None:
        if env is None or len(env) == 0 or sub.width() <= 0:
            return
        mid = sub.center().y()
        half = sub.height() / 2.0
        step = sub.width() / float(len(env))
        painter.setPen(QPen(color, 1.2))
        for idx in range(len(env)):
            x = sub.left() + (idx + 0.5) * step
            h = max(0.5, min(1.0, float(env[idx])) * half)
            painter.drawLine(QPointF(x, mid - h), QPointF(x, mid + h))

    def _paint_audio_waveform(self, painter: QPainter, p: Project, clip, inner: QRectF, muted: bool) -> None:
        abs_path = p.audio_clip_abs_path(clip)
        bpm = p.bpm_at_beat(clip.start)
        offset, end_s = audio_clip_source_bounds(clip, bpm)
        buckets = max(8, min(600, int(inner.width() / 2.0)))
        env = self._wave_envelope(abs_path, offset, end_s, buckets)
        if env is None or len(env) == 0:
            return
        if getattr(clip, "reverse", False):
            env = env[::-1]
        color = QColor(255, 255, 255)
        color.setAlpha(100 if muted else 190)
        self._draw_envelope(painter, env, inner, color)

    def _paint_audio_comp(self, painter: QPainter, p: Project, clip, inner: QRectF, muted: bool) -> None:
        comp = getattr(clip, "comp", None)
        takes = getattr(clip, "takes", None)
        if not comp or not takes:
            return
        try:
            ranges = audio_clip_comp_ranges(clip)
        except Exception:
            ranges = []
        if not ranges:
            return
        bpm = max(1.0, float(p.bpm_at_beat(clip.start)))
        stretch = audio_clip_effective_stretch(clip, bpm)
        for sa, sb, tid in ranges:
            take = audio_clip_take_by_id(clip, tid)
            if take is None:
                continue
            x1 = max(inner.left(), self.beat_to_x(clip.start + sa))
            x2 = min(inner.right(), self.beat_to_x(clip.start + sb))
            if x2 - x1 < 1.0:
                continue
            sub = QRectF(x1, inner.top(), x2 - x1, inner.height())
            painter.save()
            painter.setClipRect(sub.adjusted(0.0, 0.0, 0.0, 0.0))
            tint = QColor(255, 196, 84, 46 if muted else 70)
            painter.fillRect(sub, tint)
            try:
                abs_take = resolve_audio_path(p.base_dir, take.path) if hasattr(p, "base_dir") else take.path
            except Exception:
                abs_take = take.path
            src_a = float(take.offset) + sa * 60.0 / bpm * stretch
            src_b = float(take.offset) + sb * 60.0 / bpm * stretch
            if take.duration > 0:
                src_b = min(src_b, float(take.duration))
            buckets = max(6, min(400, int((x2 - x1) / 2.0)))
            env = self._wave_envelope(abs_take, max(0.0, src_a), max(max(0.0, src_a) + 1e-4, src_b), buckets)
            wave_col = QColor(255, 236, 190)
            wave_col.setAlpha(110 if muted else 230)
            self._draw_envelope(painter, env, sub, wave_col)
            painter.setPen(QPen(QColor(255, 214, 120, 190), 1.4))
            painter.drawLine(QPointF(x1 + 0.5, inner.top()), QPointF(x1 + 0.5, inner.bottom()))
            if x2 - x1 >= 34:
                font = painter.font()
                font.setPointSizeF(8.0)
                painter.setFont(font)
                painter.setPen(QPen(QColor(255, 255, 255, 220), 1))
                fm = QFontMetrics(font)
                name = fm.elidedText(take.name, Qt.TextElideMode.ElideRight, int(x2 - x1 - 6))
                painter.drawText(QRectF(x1 + 3, inner.top() + 1, x2 - x1 - 4, 11),
                                 Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
            painter.restore()

    def _fade_handle_positions(self, rect: QRectF, clip) -> tuple[QPointF, QPointF]:
        r = FADE_HANDLE_R
        y = rect.top() + r + 2.0
        x1 = min(max(self.beat_to_x(clip.start + float(clip.fade_in)), rect.left() + r + 1), rect.right() - r - 1)
        x2 = min(max(self.beat_to_x(clip.start + clip.length - float(clip.fade_out)), rect.left() + r + 1),
                 rect.right() - r - 1)
        return QPointF(x1, y), QPointF(x2, y)

    def _fade_handle_at(self, rect: QRectF, clip, pos: QPointF) -> str | None:
        for name, pt in zip(("fade-in", "fade-out"), self._fade_handle_positions(rect, clip)):
            if abs(pos.x() - pt.x()) <= FADE_HANDLE_HIT and abs(pos.y() - pt.y()) <= FADE_HANDLE_HIT:
                return name
        return None

    def _paint_audio_envelope(self, painter: QPainter, clip, rect: QRectF, inner: QRectF) -> None:
        length = max(1e-6, float(clip.length))
        gain = 10.0 ** (float(clip.gain_db) / 20.0)
        fi = max(0.0, min(float(clip.fade_in), length))
        fo = max(0.0, min(float(clip.fade_out), length))
        if abs(float(clip.gain_db)) > 0.01 or fi > 1e-9 or fo > 1e-9:
            mid = inner.center().y()
            half = max(1.0, inner.height() / 2.0 - 1.0)

            def pt(beat_rel: float, amp: float) -> QPointF:
                frac = min(1.0, max(0.0, beat_rel / length))
                return QPointF(inner.left() + frac * inner.width(), mid - half * max(0.0, min(1.0, amp)))

            pts = [pt(0.0, gain if fi <= 1e-9 else 0.0)]
            if fi > 1e-9:
                pts.append(pt(fi, gain))
            if fo > 1e-9:
                pts.append(pt(max(fi, length - fo), gain))
            pts.append(pt(length, gain if fo <= 1e-9 else 0.0))
            pen = QPen(QColor(255, 255, 255, 215), 1.4)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPolyline(QPolygonF(pts))
        p_in, p_out = self._fade_handle_positions(rect, clip)
        painter.setPen(QPen(QColor(16, 42, 52, 220), 1.0))
        painter.setBrush(QColor(255, 255, 255, 235))
        for pt in (p_in, p_out):
            painter.drawEllipse(pt, FADE_HANDLE_R, FADE_HANDLE_R)

    def _paint_sections(self, painter: QPainter, p: Project) -> None:
        self._section_rects = []
        sections = sorted(p.sections, key=lambda s: s.bar)
        font = painter.font()
        font.setPointSizeF(9.0)
        font.setBold(True)
        painter.setFont(font)
        fm = QFontMetrics(font)
        for i, sec in enumerate(sections):
            x1 = self.bar_to_x(sec.bar)
            next_bar = sections[i + 1].bar if i + 1 < len(sections) else p.bars
            x2 = self.bar_to_x(next_bar)
            if x2 < LANE_LABEL_W - 2 or x1 > self.width() + 2:
                continue
            width = max(8.0, x2 - x1 - 3.0)
            rect = QRectF(x1 + 1.5, 4.0, width, SECTION_CHIP_H)
            self._section_rects.append((rect, sec))
            color = QColor(SECTION_COLORS.get(sec.kind, SECTION_COLORS["custom"]))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawRoundedRect(rect, 4.0, 4.0)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            if rect.width() >= 26:
                painter.setPen(QPen(QColor("#ffffff"), 1))
                label = fm.elidedText(sec.display_name(), Qt.TextElideMode.ElideRight, int(rect.width() - 10))
                painter.drawText(rect.adjusted(5, 0, -4, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)
        font.setBold(False)
        painter.setFont(font)

    def _paint_bars(self, painter: QPainter, p: Project) -> None:
        font = painter.font()
        font.setPointSizeF(9.0)
        font.setBold(False)
        painter.setFont(font)
        for bar in range(p.bars):
            x = self.bar_to_x(bar)
            if x < LANE_LABEL_W - 1 or x > self.width():
                continue
            painter.setPen(QPen(QColor(theme.RULER_TEXT), 1))
            painter.drawLine(QPointF(x, RULER_H - 8), QPointF(x, RULER_H - 1))
            label = str(bar + 1)
            if self.px_per_bar >= 40 or bar % 4 == 0 or bar == 0:
                painter.drawText(QRectF(x + 3, RULER_H - 17, max(20.0, self.px_per_bar - 4), 15),
                                 Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)

    def _paint_playhead_line(self, painter: QPainter, y1: float, y2: float) -> None:
        if self.project is None:
            return
        x = self.beat_to_x(self.playhead)
        if x < LANE_LABEL_W - 1 or x > self.width() + 1:
            return
        painter.setPen(QPen(QColor(theme.PLAYHEAD), 1.5))
        painter.drawLine(QPointF(x, y1), QPointF(x, y2))
        if y1 <= 0:
            path = QPainterPath()
            path.moveTo(x - 5, 0)
            path.lineTo(x + 5, 0)
            path.lineTo(x, 8)
            path.closeSubpath()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.PLAYHEAD))
            painter.drawPath(path)
            painter.setBrush(Qt.BrushStyle.NoBrush)

    def _paint_drag_preview(self, painter: QPainter) -> None:
        drag = self._drag
        if not drag or drag.get("preview") is None:
            return
        preview = drag["preview"]
        color = QColor(drag.get("color", theme.ACCENT))
        color.setAlpha(90)
        painter.setPen(QPen(QColor(theme.ACCENT_BORDER), 1.5, Qt.PenStyle.DashLine))
        painter.setBrush(color)
        painter.drawRoundedRect(preview, 4.0, 4.0)
        painter.setBrush(Qt.BrushStyle.NoBrush)

    # ============================================================ 交互
    def _clip_at(self, track_index: int, x: float):
        p = self.project
        if p is None or not (0 <= track_index < len(p.tracks)):
            return None
        track = p.tracks[track_index]
        for clip in reversed(self._track_clips(track)):
            x1 = self.beat_to_x(clip.start)
            x2 = self.beat_to_x(clip.start + clip.length)
            if x1 - EDGE_GRAB <= x <= x2 + EDGE_GRAB:
                return clip
        return None

    def _ensure_real_clip(self, track_index: int, clip):
        p = self.project
        if p is None or not (0 <= track_index < len(p.tracks)):
            return None
        track = p.tracks[track_index]
        if clip.id:
            return clip
        self.materializeRequested.emit(track_index)
        for c in track.clips:
            if abs(c.start - clip.start) < 1e-3 and abs(c.length - clip.length) < 1e-3:
                return c
        return None

    def _section_at(self, pos: QPointF):
        for rect, sec in self._section_rects:
            if rect.adjusted(-1, -2, 1, 2).contains(pos):
                return sec
        return None

    def mousePressEvent(self, event) -> None:
        p = self.project
        if p is None:
            return super().mousePressEvent(event)
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        pos = event.position()
        button = event.button()
        y = pos.y()
        x = pos.x()

        if y < RULER_H:
            sec = self._section_at(pos)
            if button == Qt.MouseButton.RightButton:
                bar = self.x_to_bar(x)
                menu = QMenu(self)
                act_add = menu.addAction(t("添加段落标记…"))
                act_edit_sec = menu.addAction(t("编辑段落…")) if sec is not None else None
                act_delete_sec = menu.addAction(t("删除段落")) if sec is not None else None
                menu.addSeparator()
                act_delete_bars = menu.addAction(t("删除所选小节")) if self.sel_range is not None else None
                if act_delete_bars is not None:
                    menu.addSeparator()
                act_markers = menu.addAction(t("标记窗口…"))
                act_tempo = menu.addAction(t("速度与拍号映射…"))
                chosen = menu.exec(event.globalPosition().toPoint())
                if chosen is act_add:
                    self.sectionAddRequested.emit(bar)
                elif act_edit_sec is not None and chosen is act_edit_sec:
                    self.sectionActivated.emit(sec.id)
                elif act_delete_sec is not None and chosen is act_delete_sec:
                    self.sectionDeleteRequested.emit(sec.id)
                elif act_delete_bars is not None and chosen is act_delete_bars:
                    self.barRangeDeleteRequested.emit()
                elif chosen is act_markers:
                    self.markersRequested.emit()
                elif chosen is act_tempo:
                    self.tempoRequested.emit()
                return
            if x < LANE_LABEL_W:
                return
            if sec is not None:
                if event.type() == event.Type.MouseButtonDblClick:
                    self.sectionActivated.emit(sec.id)
                    return
                self._drag = {"mode": "section", "section": sec, "start_pos": pos}
                return
            if button == Qt.MouseButton.LeftButton:
                anchor = self.x_to_bar(x)
                rng = self.sel_range
                was_selected = rng is not None and rng[0] <= anchor < rng[1]
                self._drag = {
                    "mode": "range", "anchor": anchor, "cur": anchor,
                    "moved": False, "toggle": was_selected,
                }
                if not was_selected:
                    self.sel_range = (anchor, anchor + 1)
                self.seekRequested.emit(p.bar_start_beat(anchor))
                self.update()
            return

        # 轨道区
        if x < LANE_LABEL_W:
            row = self.bar_at_y(y)
            if row >= 0:
                self.trackSelected.emit(row)
            return
        row = self.bar_at_y(y)
        if row < 0:
            return
        self.trackSelected.emit(row)
        clip = self._clip_at(row, x)
        if button == Qt.MouseButton.RightButton:
            if clip is not None:
                real = self._ensure_real_clip(row, clip)
                if real is not None:
                    self.selected_clip = (row, real.id)
                    self.clipSelected.emit(row, real.id, real.start)
                    self._show_clip_menu(row, real, event.globalPosition().toPoint(), self.x_to_beat(x))
                    self.update()
            return
        if button != Qt.MouseButton.LeftButton:
            return
        if clip is None:
            self.selected_clip = None
            self._drag = None
            bar = self.x_to_bar(x)
            self.seekRequested.emit(p.bar_start_beat(bar))
            self.update()
            return
        real = self._ensure_real_clip(row, clip)
        if real is None:
            return
        self.selected_clip = (row, real.id)
        self.clipSelected.emit(row, real.id, real.start)
        rect = self._clip_rect(row, real, self.row_rect(row).top())
        is_audio = p.tracks[row].kind == AUDIO_KIND
        fade_mode = self._fade_handle_at(rect, real, pos) if is_audio else None
        if fade_mode is not None:
            mode = fade_mode
        elif x >= rect.right() - EDGE_GRAB:
            mode = "resize"
        elif x <= rect.left() + EDGE_GRAB and not bool(getattr(real, "loop", False)):
            mode = "left-resize"
        else:
            mode = "move"
        self._drag = {
            "mode": mode,
            "row": row,
            "clip_id": real.id,
            "press_x": float(x),
            "orig_start": float(real.start),
            "orig_length": float(real.length),
            "orig_bar": p.bar_at_beat(real.start),
            "orig_fade_in": float(getattr(real, "fade_in", 0.0)),
            "orig_fade_out": float(getattr(real, "fade_out", 0.0)),
            "duplicate": bool(event.modifiers() & Qt.KeyboardModifier.AltModifier) and not is_audio,
            "preview": None,
            "moved": False,
            "color": AUDIO_CLIP_COLOR if is_audio else clip_base_color(row, real),
        }
        self.update()

    def mouseDoubleClickEvent(self, event) -> None:
        p = self.project
        if p is None:
            return super().mouseDoubleClickEvent(event)
        pos = event.position()
        if pos.y() < RULER_H:
            if pos.x() >= LANE_LABEL_W:
                sec = self._section_at(pos)
                if sec is not None:
                    self.sectionActivated.emit(sec.id)
                    return
                self.sectionAddRequested.emit(self.x_to_bar(pos.x()))
            return
        if pos.x() < LANE_LABEL_W:
            return
        row = self.bar_at_y(pos.y())
        if row < 0:
            return
        clip = self._clip_at(row, pos.x())
        if clip is not None:
            real = self._ensure_real_clip(row, clip)
            if real is not None:
                self.selected_clip = (row, real.id)
                if p.tracks[row].kind == AUDIO_KIND:
                    self.audioClipEditRequested.emit(row, real.id)
                else:
                    self.clipActivated.emit(row, real.start)
        else:
            self.sectionAddRequested.emit(self.x_to_bar(pos.x()))

    def mouseMoveEvent(self, event) -> None:
        drag = self._drag
        p = self.project
        if drag is None or p is None:
            return super().mouseMoveEvent(event)
        pos = event.position()
        mode = drag["mode"]
        if mode in ("fade-in", "fade-out"):
            row = drag["row"]
            cid = drag["clip_id"]
            track = self.project.tracks[row] if 0 <= row < len(self.project.tracks) else None
            clip = find_audio_clip(track, cid) if (track is not None and track.kind == AUDIO_KIND) else None
            if clip is None:
                self.update()
                return
            snap = AUDIO_DRAG_SNAP_BEATS
            delta = self.x_to_beat(pos.x()) - self.x_to_beat(drag["press_x"])
            if mode == "fade-in":
                val = round((drag["orig_fade_in"] + delta) / snap) * snap
            else:
                val = round((drag["orig_fade_out"] - delta) / snap) * snap
            val = round(max(0.0, min(float(clip.length), val)), 4)
            if mode == "fade-in":
                if abs(val - clip.fade_in) > 1e-9:
                    drag["moved"] = True
                    clip.fade_in = val
            elif abs(val - clip.fade_out) > 1e-9:
                drag["moved"] = True
                clip.fade_out = val
            self.update()
            return
        if mode == "section":
            if abs(pos.x() - drag["start_pos"].x()) > 6 or abs(pos.y() - drag["start_pos"].y()) > 6:
                self._drag = None
            return
        if mode == "range":
            cur = self.x_to_bar(pos.x())
            if cur != drag["cur"]:
                drag["cur"] = cur
                drag["moved"] = True
                a = drag["anchor"]
                self.sel_range = (min(a, cur), max(a, cur) + 1)
                self.update()
            return
        row = drag["row"]
        if not (0 <= row < len(p.tracks)):
            self._drag = None
            return
        track = p.tracks[row]
        if track.kind == AUDIO_KIND:
            clip = find_audio_clip(track, drag["clip_id"])
        else:
            clip = next((c for c in track.clips if c.id == drag["clip_id"]), None)
        if clip is None:
            self._drag = None
            return
        row_top = self.row_rect(row).top()
        if mode == "move":
            dx = pos.x() - drag["press_x"]
            if abs(dx) >= 3:
                drag["moved"] = True
            if track.kind == AUDIO_KIND:
                snap = AUDIO_DRAG_SNAP_BEATS
                orig_x = self.beat_to_x(drag["orig_start"])
                raw_beat = self.x_to_beat(orig_x + dx)
                start_beat = round(raw_beat / snap) * snap
                max_start = max(0.0, p.total_beats - drag["orig_length"])
                start_beat = max(0.0, min(max_start, start_beat))
                drag["target_beat"] = start_beat
                drag["preview"] = QRectF(
                    self.beat_to_x(start_beat), row_top + CLIP_PAD_Y,
                    max(2.0, self.beat_to_x(start_beat + drag["orig_length"]) - self.beat_to_x(start_beat)),
                    ROW_H - CLIP_PAD_Y * 2,
                )
                self.update()
                return
            delta_bars = int(round(dx / max(1.0, self.px_per_bar)))
            bars = max(1, p.bar_at_beat(drag["orig_start"] + drag["orig_length"] - 1e-6) - drag["orig_bar"] + 1)
            target_bar = max(0, min(drag["orig_bar"] + delta_bars, p.bars - 1))
            start_beat = p.bar_start_beat(target_bar)
            if start_beat + drag["orig_length"] > p.total_beats + 1e-9:
                # 末尾放不下时贴齐曲尾
                limit_bar = drag["orig_bar"]
                while limit_bar < p.bars and p.bar_start_beat(limit_bar) + drag["orig_length"] <= p.total_beats + 1e-9:
                    limit_bar += 1
                target_bar = max(0, min(target_bar, max(0, limit_bar - 1)))
                start_beat = p.bar_start_beat(target_bar)
            drag["target_beat"] = start_beat
            rect = QRectF(self.beat_to_x(start_beat), row_top + CLIP_PAD_Y,
                          max(2.0, self.beat_to_x(start_beat + drag["orig_length"]) - self.beat_to_x(start_beat)),
                          ROW_H - CLIP_PAD_Y * 2)
            drag["preview"] = rect
            drag["target_bar"] = target_bar
        elif mode in ("resize", "left-resize"):
            drag["moved"] = True
            if track.kind == AUDIO_KIND:
                snap = AUDIO_DRAG_SNAP_BEATS
                raw = self.x_to_beat(pos.x())
                orig_start = float(drag["orig_start"])
                orig_len = float(drag["orig_length"])
                bpm = p.bpm_at_beat(orig_start)
                stretch_eff = audio_clip_effective_stretch(clip, bpm)
                if mode == "resize":
                    if clip.duration > 0:
                        if getattr(clip, "reverse", False):
                            max_len = (float(clip.length) + max(0.0, float(clip.offset)) * stretch_eff * bpm / 60.0)
                        else:
                            max_len = max(0.0, float(clip.duration) - float(clip.offset)) * stretch_eff * bpm / 60.0
                        max_end = min(p.total_beats, orig_start + max_len)
                    else:
                        max_end = p.total_beats
                    end_beat = round(raw / snap) * snap
                    end_beat = max(orig_start + MIN_CLIP_BEATS, min(max_end, end_beat))
                    start_x = self.beat_to_x(orig_start)
                    end_x = self.beat_to_x(end_beat)
                    drag["target_beat"] = end_beat
                    drag["preview"] = QRectF(start_x, row_top + CLIP_PAD_Y, max(4.0, end_x - start_x), ROW_H - CLIP_PAD_Y * 2)
                else:
                    old_end = orig_start + orig_len
                    left_room = audio_clip_left_room(clip, bpm)
                    lo = 0.0 if math.isinf(left_room) else max(0.0, orig_start - left_room)
                    hi = max(lo, old_end - MIN_CLIP_BEATS)
                    start_beat = round(raw / snap) * snap
                    start_beat = max(lo, min(hi, start_beat))
                    end_x = self.beat_to_x(old_end)
                    drag["target_beat"] = start_beat
                    drag["preview"] = QRectF(self.beat_to_x(start_beat), row_top + CLIP_PAD_Y,
                                             max(4.0, end_x - self.beat_to_x(start_beat)), ROW_H - CLIP_PAD_Y * 2)
                self.update()
                return
            content_bar = self.x_to_bar_float(pos.x())
            target_bar = int(round(content_bar))
            if mode == "resize":
                min_end_bar = p.bar_at_beat(drag["orig_start"] + 0.01) + 1
                target_bar = max(min_end_bar, min(target_bar, p.bars))
                end_beat = p.total_beats if target_bar >= p.bars else p.bar_start_beat(target_bar)
                start_x = self.beat_to_x(drag["orig_start"])
                end_x = self.beat_to_x(end_beat)
                drag["target_beat"] = end_beat
                drag["preview"] = QRectF(start_x, row_top + CLIP_PAD_Y, max(4.0, end_x - start_x), ROW_H - CLIP_PAD_Y * 2)
            else:
                orig_end_bar = p.bar_at_beat(drag["orig_start"] + drag["orig_length"] - 1e-6) + 1
                target_bar = max(0, min(target_bar, orig_end_bar - 1))
                start_beat = p.bar_start_beat(target_bar)
                end_x = self.beat_to_x(drag["orig_start"] + drag["orig_length"])
                drag["target_beat"] = start_beat
                drag["preview"] = QRectF(self.beat_to_x(start_beat), row_top + CLIP_PAD_Y,
                                         max(4.0, end_x - self.beat_to_x(start_beat)), ROW_H - CLIP_PAD_Y * 2)
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        drag = self._drag
        self._drag = None
        if drag is None or self.project is None:
            return super().mouseReleaseEvent(event)
        mode = drag["mode"]
        if mode in ("fade-in", "fade-out"):
            row = drag["row"]
            cid = drag["clip_id"]
            track = self.project.tracks[row] if 0 <= row < len(self.project.tracks) else None
            clip = find_audio_clip(track, cid) if (track is not None and track.kind == AUDIO_KIND) else None
            if clip is None:
                self.update()
                return
            orig_in = float(drag.get("orig_fade_in", 0.0))
            orig_out = float(drag.get("orig_fade_out", 0.0))
            changed = bool(drag.get("moved")) and (
                abs(clip.fade_in - orig_in) > 1e-9 or abs(clip.fade_out - orig_out) > 1e-9
            )
            if changed:
                new_in = float(clip.fade_in)
                new_out = float(clip.fade_out)
                clip.fade_in = orig_in
                clip.fade_out = orig_out
                self.audioClipFadeRequested.emit(row, cid, new_in, new_out)
            else:
                clip.fade_in = orig_in
                clip.fade_out = orig_out
            self.update()
            return
        if mode == "section":
            sec = drag.get("section")
            if sec is not None:
                self.seekRequested.emit(self.project.bar_start_beat(sec.bar))
            self.update()
            return
        if mode == "range":
            if drag.get("toggle") and not drag.get("moved"):
                self.sel_range = None
                self.barRangeCleared.emit()
                self.update()
                return
            a = drag["anchor"]
            cur = drag.get("cur", a)
            s, e = min(a, cur), max(a, cur) + 1
            self.sel_range = (s, e)
            self.barRangeSelected.emit(s, e)
            self.update()
            return
        if not drag.get("moved"):
            self.update()
            return
        row = drag["row"]
        cid = drag["clip_id"]
        target = drag.get("target_beat")
        if target is None:
            self.update()
            return
        if mode == "move":
            if abs(target - drag["orig_start"]) < 1e-9:
                self.update()
                return
            self.clipMoveRequested.emit(row, cid, float(target), bool(drag.get("duplicate")))
        elif mode == "resize":
            self.clipResizeRequested.emit(row, cid, float(target))
        elif mode == "left-resize":
            self.clipLeftResizeRequested.emit(row, cid, float(target))
        self.update()

    def wheelEvent(self, event) -> None:
        mods = event.modifiers()
        if mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier):
            delta = event.angleDelta().y()
            if delta:
                self.zoomRequested.emit(1 if delta > 0 else -1)
            event.accept()
            return
        dy = event.angleDelta().y()
        dx = event.angleDelta().x()
        if mods & Qt.KeyboardModifier.ShiftModifier and dx == 0:
            dx, dy = dy, 0
        if dx:
            self.scroll_x = max(0.0, min(self.scroll_x - dx * 0.5, self._max_scroll_x()))
        if dy:
            self.scroll_y = max(0.0, min(self.scroll_y - dy * 0.5, self._max_scroll_y()))
        self._update_scrollbars()
        self.update()
        event.accept()

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            if self.selected_clip is not None:
                idx, cid = self.selected_clip
                if idx in range(len(self.project.tracks) if self.project else 0):
                    self.clipDeleteRequested.emit(idx, cid)
                event.accept()
                return
            if self.sel_range is not None:
                self.barRangeDeleteRequested.emit()
                event.accept()
                return
        if key == Qt.Key.Key_Escape:
            had_range = self.sel_range is not None
            self.sel_range = None
            self.selected_clip = None
            self._drag = None
            self.update()
            if had_range:
                self.barRangeCleared.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def _show_clip_menu(self, row: int, clip, global_pos, click_beat: float | None = None) -> None:
        p = self.project
        track = p.tracks[row] if p is not None and 0 <= row < len(p.tracks) else None
        if track is not None and track.kind == AUDIO_KIND:
            menu = QMenu(self)
            act_props = menu.addAction(t("打开属性…"))
            beat = float(click_beat if click_beat is not None else clip.start + clip.length / 2.0)
            can_split = clip.start + MIN_CLIP_BEATS <= beat <= clip.start + clip.length - MIN_CLIP_BEATS
            act_split = menu.addAction(t("在单击处分割"))
            act_split.setEnabled(can_split)
            menu.addSeparator()
            act_rev = menu.addAction(t("倒放片段"))
            act_rev.setCheckable(True)
            act_rev.setChecked(bool(getattr(clip, "reverse", False)))
            act_inv = menu.addAction(t("反相片段"))
            act_inv.setCheckable(True)
            act_inv.setChecked(bool(getattr(clip, "invert", False)))
            act_norm = menu.addAction(t("归一化（峰值 -1 dB）"))
            menu.addSeparator()
            act_take_rec = menu.addAction(t("录制新 Take（从片段起点）…"))
            act_take_comp = menu.addAction(t("Take 拼接 / 管理…"))
            menu.addSeparator()
            act_dup = menu.addAction(t("复制片段"))
            act_del = menu.addAction(t("删除片段"))
            chosen = menu.exec(global_pos)
            if chosen is act_props:
                self.audioClipEditRequested.emit(row, clip.id)
            elif chosen is act_take_rec:
                self.audioClipRecordTakeRequested.emit(row, clip.id)
            elif chosen is act_take_comp:
                self.audioClipTakeCompRequested.emit(row, clip.id)
            elif chosen is act_split and can_split:
                self.audioClipSplitRequested.emit(row, clip.id, beat)
            elif chosen is act_rev:
                self.audioClipToggleRequested.emit(row, clip.id, "reverse")
            elif chosen is act_inv:
                self.audioClipToggleRequested.emit(row, clip.id, "invert")
            elif chosen is act_norm:
                self.audioClipNormalizeRequested.emit(row, clip.id)
            elif chosen is act_dup:
                self.clipDuplicateRequested.emit(row, clip.id)
            elif chosen is act_del:
                self.clipDeleteRequested.emit(row, clip.id)
            return
        menu = QMenu(self)
        act_rename = menu.addAction(t("重命名…"))
        act_color = menu.addAction(t("修改颜色"))
        menu.addSeparator()
        act_loop = menu.addAction(t("循环重复…"))
        act_unloop = menu.addAction(t("取消循环"))
        act_unloop.setEnabled(bool(clip.loop))
        menu.addSeparator()
        act_dup = menu.addAction(t("复制片段"))
        act_del = menu.addAction(t("删除片段"))
        menu.addSeparator()
        act_jump = menu.addAction(t("跳转到编辑位置"))
        chosen = menu.exec(global_pos)
        if chosen is act_rename:
            self.clipRenameRequested.emit(row, clip.id)
        elif chosen is act_color:
            self.clipColorRequested.emit(row, clip.id)
        elif chosen is act_loop:
            self.clipLoopRequested.emit(row, clip.id)
        elif chosen is act_unloop:
            self.clipLoopClearRequested.emit(row, clip.id)
        elif chosen is act_dup:
            self.clipDuplicateRequested.emit(row, clip.id)
        elif chosen is act_del:
            self.clipDeleteRequested.emit(row, clip.id)
        elif chosen is act_jump:
            self.clipJumpRequested.emit(row, clip.id, clip.start)

    def refresh_geometry(self) -> None:
        self._clamp_scroll()
        self._update_scrollbars()
        self.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._clamp_scroll()
        self._update_scrollbars()

    def refresh_theme(self) -> None:
        self.update()

    def refresh_icons(self) -> None:
        """编排视图没有线条图标。"""

    def retranslate(self) -> None:
        self.update()


class ArrangementView(QWidget):
    """编排视图面板：顶部操作栏 + 可滚动编排画布。"""

    addBarRequested = Signal()
    addSectionRequested = Signal()
    markersRequested = Signal()
    tempoRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("arrangementView")
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        bar = QWidget()
        bar.setObjectName("arrangeBar")
        h = QHBoxLayout(bar)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        self.title_label = QLabel(t("编排视图"))
        self.title_label.setObjectName("arrangeTitle")
        h.addWidget(self.title_label)
        h.addSpacing(8)
        self.hint = QLabel(t("双击片段跳转编辑 · 拖动片段移动（按住 Option 复制）· 拖动边缘裁剪 · 拖动小节刻度选择范围"))
        self.hint.setObjectName("arrangeHint")
        self.hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        h.addWidget(self.hint, 1)
        self.btn_add_bar = QPushButton(t("＋ 添加小节"))
        self.btn_add_bar.setObjectName("arrangeAddBarBtn")
        self.btn_add_bar.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        h.addWidget(self.btn_add_bar)
        self.btn_add_section = QPushButton(t("添加段落…"))
        self.btn_add_section.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_markers = QPushButton(t("标记窗口…"))
        self.btn_markers.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_tempo = QPushButton(t("速度与拍号…"))
        self.btn_tempo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for b in (self.btn_add_section, self.btn_markers, self.btn_tempo):
            b.setObjectName("arrangeBtn")
            h.addWidget(b)
        root.addWidget(bar)

        self.canvas = ArrangementCanvas()
        self.hscroll = QScrollBar(Qt.Orientation.Horizontal)
        self.vscroll = QScrollBar(Qt.Orientation.Vertical)
        self.hscroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.vscroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.canvas.set_scrollbars(self.hscroll, self.vscroll)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(0)
        grid.addWidget(self.canvas, 0, 0)
        grid.addWidget(self.vscroll, 0, 1)
        grid.addWidget(self.hscroll, 1, 0)
        root.addLayout(grid, 1)

        self.btn_add_bar.clicked.connect(self.addBarRequested.emit)
        self.btn_add_section.clicked.connect(self.addSectionRequested.emit)
        self.btn_markers.clicked.connect(self.markersRequested.emit)
        self.btn_tempo.clicked.connect(self.tempoRequested.emit)
        self.canvas.zoomRequested.connect(self._on_zoom_requested)
        self._update_add_bar_button()

    def _on_zoom_requested(self, direction: int) -> None:
        if direction > 0:
            self.canvas.zoom_in()
        else:
            self.canvas.zoom_out()

    # ---------------- 转发接口（与钢琴卷帘 / 自动化编辑器一致） ----------------
    def set_project(self, project, selected_track_index: int = 0, playhead: float = 0.0) -> None:
        self.canvas.set_project(project, selected_track_index, playhead)

    def set_selected_track(self, index: int) -> None:
        self.canvas.set_selected_track(index)

    def set_selection_range(self, start_bar: int | None, end_bar: int | None = None) -> None:
        self.canvas.set_selection_range(start_bar, end_bar)

    def _update_add_bar_button(self) -> None:
        self.btn_add_bar.setText(t("＋ 添加小节"))
        self.btn_add_bar.setToolTip(t("添加空白小节：弹窗选择在任意小节前/后添加及数量（所有轨道联动，可撤销）"))

    def set_playhead(self, beats: float) -> None:
        self.canvas.set_playhead(beats)

    def ensure_beat_visible(self, beats: float) -> None:
        self.canvas.ensure_beat_visible(beats)

    def refresh_geometry(self) -> None:
        self.canvas.refresh_geometry()

    def zoom_in(self) -> None:
        self.canvas.zoom_in()

    def zoom_out(self) -> None:
        self.canvas.zoom_out()

    # ---------------- 界面刷新 ----------------
    def refresh_theme(self) -> None:
        self.hint.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 11px;")
        self.btn_add_bar.setStyleSheet(
            f"QPushButton {{ color: {theme.PANEL_BG}; background: {theme.ACCENT}; border: 1px solid {theme.ACCENT_BORDER};"
            f" border-radius: 5px; padding: 3px 10px; font-size: 11px; font-weight: bold; }}"
            f"QPushButton:hover {{ background: {theme.ACCENT_STRONG}; }}"
            f"QPushButton:pressed {{ background: {theme.ACCENT}; }}"
        )
        for b in (self.btn_add_section, self.btn_markers, self.btn_tempo):
            b.setStyleSheet(
                f"QPushButton {{ color: {theme.TEXT_STRONG}; background: transparent; border: 1px solid {theme.TRACK_BORDER};"
                f" border-radius: 5px; padding: 3px 9px; font-size: 11px; }}"
                f"QPushButton:hover {{ background: {theme.TOOLBAR_HOVER_BG}; }}"
            )
        self.hscroll.setStyleSheet("")
        self.vscroll.setStyleSheet("")
        self.canvas.refresh_theme()

    def refresh_icons(self) -> None:
        self.canvas.refresh_icons()

    def retranslate(self) -> None:
        self.title_label.setText(t("编排视图"))
        tip = t("双击片段跳转编辑 · 拖动片段移动（按住 Option 复制）· 拖动边缘裁剪 · 拖动小节刻度选择范围")
        self.hint.setText(tip)
        self.btn_add_section.setText(t("添加段落…"))
        self.btn_markers.setText(t("标记窗口…"))
        self.btn_tempo.setText(t("速度与拍号…"))
        self.btn_add_section.setToolTip(t("在指定小节添加段落标记（主歌 / 副歌 / 桥段 / 间奏 / 尾奏 / 自定义）"))
        self.btn_markers.setToolTip(t("打开标记窗口：跳转、重命名、排序、删除段落，或导出带标记的 MIDI"))
        self.btn_tempo.setToolTip(t("编辑多点速度变化与拍号变化"))
        self._update_add_bar_button()
        self.canvas.retranslate()


# ====================================================================== 对话框
class SectionDialog(QDialog):
    """添加 / 编辑段落标记。"""

    def __init__(self, project: Project, bar: int = 0, section: Section | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project = project
        self._section = section
        self.deleted = False
        self.setWindowTitle(t("编辑段落标记") if section is not None else t("添加段落标记"))
        self.setMinimumWidth(320)
        form = QFormLayout(self)
        self.bar_spin = QSpinBox()
        self.bar_spin.setRange(1, max(1, project.bars))
        self.bar_spin.setValue(int(max(0, min(bar, project.bars - 1))) + 1)
        self.kind_combo = ComboBox()
        for key, label in SECTION_KINDS:
            self.kind_combo.addItem(t(label), key)
        self.name_edit = QLineEdit()
        self.name_edit.setMaxLength(40)
        self.name_edit.setPlaceholderText(t("留空则使用段落类型名称"))
        if section is not None:
            self.bar_spin.setValue(int(section.bar) + 1)
            idx = self.kind_combo.findData(section.kind)
            if idx >= 0:
                self.kind_combo.setCurrentIndex(idx)
            self.name_edit.setText(section.name)
        form.addRow(t("起始小节"), self.bar_spin)
        form.addRow(t("段落类型"), self.kind_combo)
        form.addRow(t("名称"), self.name_edit)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(t("确定"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t("取消"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        if section is not None:
            self.btn_delete = QPushButton(t("删除段落"), self)
            self.btn_delete.setObjectName("sectionDeleteBtn")
            self.btn_delete.clicked.connect(self._on_delete_clicked)
            buttons.addButton(self.btn_delete, QDialogButtonBox.ButtonRole.DestructiveRole)
        form.addRow(buttons)

    def _on_delete_clicked(self) -> None:
        self.deleted = True
        self.accept()

    def values(self) -> dict:
        return {
            "bar": int(self.bar_spin.value()) - 1,
            "kind": str(self.kind_combo.currentData() or "custom"),
            "name": self.name_edit.text().strip(),
        }


class InsertBarsDialog(QDialog):
    """快速添加空白小节：选择参考小节、前后位置与数量。"""

    def __init__(self, project: Project, at_bar: int | None = None, direction: str = "after",
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(t("添加空白小节"))
        self.setModal(True)
        self.setMinimumWidth(380)
        self._total_bars = int(project.bars)
        if at_bar is None:
            at_bar = self._total_bars
        at_bar = max(0, min(int(at_bar), self._total_bars))
        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        self.bar_spin = QSpinBox()
        self.bar_spin.setRange(1, max(1, self._total_bars))
        self.bar_spin.setSuffix(t(" 小节"))
        self.bar_spin.setKeyboardTracking(False)
        self.dir_combo = ComboBox()
        self.dir_combo.addItem(t("在此小节前"), "before")
        self.dir_combo.addItem(t("在此小节后"), "after")
        if direction == "before":
            ref_bar = min(max(1, at_bar + 1), self._total_bars)
            self.dir_combo.setCurrentIndex(0)
        else:
            ref_bar = min(max(1, at_bar if at_bar > 0 else 1), self._total_bars)
            self.dir_combo.setCurrentIndex(1)
        self.bar_spin.setValue(ref_bar)
        pos_row = QWidget()
        pos_layout = QHBoxLayout(pos_row)
        pos_layout.setContentsMargins(0, 0, 0, 0)
        pos_layout.setSpacing(6)
        pos_layout.addWidget(self.bar_spin)
        pos_layout.addWidget(self.dir_combo)
        pos_layout.addStretch(1)
        self.count_spin = QSpinBox()
        self.count_spin.setRange(1, max(1, MAX_BARS - self._total_bars))
        self.count_spin.setValue(1)
        self.count_spin.setSuffix(t(" 小节"))
        self.count_spin.setKeyboardTracking(False)
        form.addRow(t("添加位置："), pos_row)
        form.addRow(t("添加数量："), self.count_spin)
        self.preview_label = QLabel()
        self.preview_label.setWordWrap(True)
        self.preview_label.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 11px;")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(t("确定"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t("取消"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)
        layout.addLayout(form)
        layout.addWidget(self.preview_label)
        layout.addWidget(buttons)
        self.bar_spin.valueChanged.connect(self._update_preview)
        self.dir_combo.currentIndexChanged.connect(self._update_preview)
        self.count_spin.valueChanged.connect(self._update_preview)
        self._update_preview()

    def _update_preview(self, *_args) -> None:
        pos = int(self.bar_spin.value())
        count = int(self.count_spin.value())
        if self._direction() == "before":
            self.preview_label.setText(t(
                "将在第 {bar} 小节前添加 {count} 个空白小节，原有内容整体后移（可撤销）",
                bar=pos, count=count,
            ))
        elif pos >= self._total_bars:
            self.preview_label.setText(t("将在工程末尾添加 {count} 个空白小节（可撤销）", count=count))
        else:
            self.preview_label.setText(t(
                "将在第 {bar} 小节后添加 {count} 个空白小节，后面的内容整体后移（可撤销）",
                bar=pos, count=count,
            ))

    def _direction(self) -> str:
        return str(self.dir_combo.currentData() or "after")

    def values(self) -> tuple[int, int]:
        bar = int(self.bar_spin.value())
        at_bar = bar - 1 if self._direction() == "before" else bar
        return at_bar, int(self.count_spin.value())


class TempoCurveWidget(QWidget):
    """速度映射曲线预览：横轴为小节，纵轴为 BPM，节点间按保持 / 线性 / 缓入缓出绘制。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._points: list[tuple[float, float, str]] = []
        self._total_beats = 16.0
        self._beats_per_bar = 4.0
        self._bar_starts: list[float] | None = None
        self.setMinimumHeight(118)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setToolTip(t("速度曲线预览：圆点为速度节点，曲线表示节点间的速度过渡"))

    def set_curve(
        self,
        points: list[tuple[float, float, str]],
        total_beats: float,
        beats_per_bar: float,
        bar_starts: list[float] | None = None,
    ) -> None:
        self._points = sorted(points, key=lambda item: item[0])
        self._total_beats = max(1.0, float(total_beats))
        self._beats_per_bar = max(0.25, float(beats_per_bar))
        self._bar_starts = [float(b) for b in bar_starts] if bar_starts else None
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect().adjusted(10, 10, -10, -18)
        palette = self.palette()
        painter.fillRect(self.rect(), palette.base())
        painter.setPen(QPen(palette.mid().color(), 1))
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
        if rect.width() <= 4 or rect.height() <= 4 or not self._points:
            return
        lo, hi = 40.0, 240.0
        painter.setPen(QPen(palette.mid().color(), 1, Qt.PenStyle.DotLine))
        for bpm in (60, 120, 180, 240):
            y = rect.bottom() - (bpm - lo) / (hi - lo) * rect.height()
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            painter.setPen(QPen(palette.text().color(), 1))
            painter.drawText(QRectF(rect.left() + 2, y - 12, 34, 12), Qt.AlignmentFlag.AlignLeft, f"{bpm}")
            painter.setPen(QPen(palette.mid().color(), 1, Qt.PenStyle.DotLine))
        beats_per_bar = self._beats_per_bar
        if self._bar_starts:
            starts = [b for b in self._bar_starts if 0.0 <= b <= self._total_beats + 1e-6]
            bars = max(0, len(starts) - 1)
            positions = [(idx, start) for idx, start in enumerate(starts)]
        else:
            bars = max(1, int(round(self._total_beats / beats_per_bar)))
            positions = [(bar, bar * beats_per_bar) for bar in range(bars + 1)]
        if bars <= 0:
            positions = [(0, 0.0), (1, self._total_beats)]
            bars = 1
        for bar, beat in positions[::max(1, bars // 8)]:
            x = rect.left() + max(0.0, min(1.0, beat / self._total_beats)) * rect.width()
            painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            painter.setPen(QPen(palette.text().color(), 1))
            painter.drawText(QRectF(x - 12, rect.bottom() + 2, 36, 14), Qt.AlignmentFlag.AlignLeft, str(bar + 1))
            painter.setPen(QPen(palette.mid().color(), 1, Qt.PenStyle.DotLine))
        pts = self._points
        def map_x(beat: float) -> float:
            return rect.left() + max(0.0, min(1.0, beat / self._total_beats)) * rect.width()
        def map_y(bpm: float) -> float:
            return rect.bottom() - (max(lo, min(hi, bpm)) - lo) / (hi - lo) * rect.height()
        path = QPainterPath()
        samples: list[tuple[float, float]] = []
        end_beat = self._total_beats
        first = pts[0]
        segments = [(p[0], p[1], p[2], pts[i + 1][0], pts[i + 1][1]) for i, p in enumerate(pts) if i + 1 < len(pts)]
        samples.append((0.0, first[1]))
        for b0, v0, ramp, b1, v1 in segments:
            if b1 <= b0:
                continue
            steps = 28
            for k in range(1, steps + 1):
                x = k / steps
                samples.append((b0 + (b1 - b0) * x, Project._ramp_bpm(v0, v1, ramp, x)))
        if pts[-1][0] < end_beat:
            samples.append((end_beat, pts[-1][1]))
        samples = [(b, v) for b, v in samples if b <= end_beat + 1e-6]
        if samples:
            path.moveTo(map_x(samples[0][0]), map_y(samples[0][1]))
            for b, v in samples[1:]:
                path.lineTo(map_x(b), map_y(v))
        accent = palette.highlight().color()
        painter.setPen(QPen(accent, 2.2))
        painter.drawPath(path)
        for b, v, _ramp in pts:
            if b > end_beat + 1e-6:
                continue
            painter.setBrush(accent)
            painter.setPen(QPen(palette.base().color(), 1.2))
            painter.drawEllipse(QPointF(map_x(b), map_y(v)), 4.8, 4.8)
        painter.end()


class TempoMapDialog(QDialog):
    """速度与拍号映射编辑：最多 8 个速度节点（40–240 BPM）与按小节的拍号变化。"""

    def __init__(self, project: Project, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project = project
        self.setWindowTitle(t("速度与拍号映射"))
        self.setMinimumWidth(620)
        self._tempo_bars: list[QSpinBox] = []
        self._tempo_beat_offsets: list[QDoubleSpinBox] = []
        self._tempo_bpms: list[QSpinBox] = []
        self._tempo_ramps: list[QComboBox] = []
        self._sig_bars: list[QSpinBox] = []
        self._sig_combos: list[QComboBox] = []

        root = QVBoxLayout(self)
        root.setSpacing(8)

        tempo_group = QGroupBox(t("速度映射（40–240 BPM，最多 8 个节点，位置精确到拍）"))
        tl = QVBoxLayout(tempo_group)
        self.tempo_table = QTableWidget(0, 3)
        self.tempo_table.setHorizontalHeaderLabels([t("起始位置"), "BPM", t("到下一节点")])
        self.tempo_table.verticalHeader().setVisible(False)
        self.tempo_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tempo_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tempo_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tempo_table.setMaximumHeight(190)
        tl.addWidget(self.tempo_table)
        self.tempo_curve = TempoCurveWidget(self)
        tl.addWidget(self.tempo_curve)
        tbtns = QHBoxLayout()
        self.btn_add_tempo = QPushButton(t("添加速度节点"))
        self.btn_del_tempo = QPushButton(t("删除速度节点"))
        tbtns.addWidget(self.btn_add_tempo)
        tbtns.addWidget(self.btn_del_tempo)
        tbtns.addStretch(1)
        tl.addLayout(tbtns)
        root.addWidget(tempo_group)

        sig_group = QGroupBox(t("拍号映射（按小节，最多 8 个变化节点）"))
        sl = QVBoxLayout(sig_group)
        self.sig_table = QTableWidget(0, 2)
        self.sig_table.setHorizontalHeaderLabels([t("起始小节"), t("拍号")])
        self.sig_table.verticalHeader().setVisible(False)
        self.sig_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.sig_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.sig_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.sig_table.setMaximumHeight(190)
        sl.addWidget(self.sig_table)
        sbtns = QHBoxLayout()
        self.btn_add_sig = QPushButton(t("添加拍号节点"))
        self.btn_del_sig = QPushButton(t("删除拍号节点"))
        sbtns.addWidget(self.btn_add_sig)
        sbtns.addWidget(self.btn_del_sig)
        sbtns.addStretch(1)
        sl.addLayout(sbtns)
        root.addWidget(sig_group)

        self.hint = QLabel(t("时间换算统一按「拍 → 秒」分段积分；速度节点可设在小节内任意拍位，所有轨道、WAV 导出与 MIDI 导出都会使用这里的速度与拍号映射。"))
        self.hint.setWordWrap(True)
        root.addWidget(self.hint)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(t("确定"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t("取消"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self.btn_add_tempo.clicked.connect(lambda: self.add_tempo_node())
        self.btn_del_tempo.clicked.connect(lambda: self.remove_tempo_node(self.tempo_table.currentRow()))
        self.btn_add_sig.clicked.connect(lambda: self.add_sig_node())
        self.btn_del_sig.clicked.connect(lambda: self.remove_sig_node(self.sig_table.currentRow()))

        self._load()

    # ---------------- 数据装载 ----------------
    def _load(self) -> None:
        p = self.project
        self._tempo_bars.clear()
        self._tempo_beat_offsets.clear()
        self._tempo_bpms.clear()
        self._tempo_ramps.clear()
        self._sig_bars.clear()
        self._sig_combos.clear()
        self.tempo_table.setRowCount(0)
        self.sig_table.setRowCount(0)
        for i, node in enumerate(p.tempo_nodes()[:MAX_TEMPO_NODES]):
            bar0 = 0 if i == 0 else p.bar_at_beat(node.beat)
            offset = 0.0 if i == 0 else max(0.0, node.beat - p.bar_start_beat(bar0))
            self._append_tempo_row(bar0, node.bpm, fixed=(i == 0), ramp=node.normalized_ramp(), beat_offset=offset)
        for i, node in enumerate(p.time_sig_nodes()):
            self._append_sig_row(node.bar, [node.numerator, node.denominator], fixed=(i == 0))
        self._refresh_curve()

    def _row_beat(self, index: int) -> float:
        p = self.project
        if index <= 0:
            return 0.0
        bar0 = max(0, min(int(self._tempo_bars[index].value()) - 1, p.bars - 1))
        offset = float(self._tempo_beat_offsets[index].value()) if index < len(self._tempo_beat_offsets) else 0.0
        return round(p.bar_start_beat(bar0) + max(0.0, offset), 4)

    def _refresh_curve(self) -> None:
        p = self.project
        points: list[tuple[float, float, str]] = []
        for i, (bpm_spin, ramp_combo) in enumerate(zip(self._tempo_bpms, self._tempo_ramps)):
            beat = self._row_beat(i)
            ramp = ramp_combo.currentData() or "hold"
            points.append((beat, float(bpm_spin.value()), str(ramp)))
        points.sort(key=lambda item: item[0])
        bar_starts = [p.bar_start_beat(bar) for bar in range(p.bars + 1)]
        self.tempo_curve.set_curve(points, p.total_beats, p.beats_per_bar, bar_starts)

    def _sync_beat_range(self, bar_spin: QSpinBox, beat_spin: QDoubleSpinBox) -> None:
        p = self.project
        bar0 = max(0, min(int(bar_spin.value()) - 1, p.bars - 1))
        beat_spin.setMaximum(max(0.0, float(p.bar_beats(bar0))))
        self._refresh_curve()

    def _append_tempo_row(self, bar0: int, bpm: float, fixed: bool, ramp: str = "hold", beat_offset: float = 0.0) -> None:
        p = self.project
        row = self.tempo_table.rowCount()
        self.tempo_table.insertRow(row)
        bar0 = max(0, min(int(bar0), p.bars - 1))
        bar_spin = QSpinBox()
        bar_spin.setRange(1, max(1, p.bars))
        bar_spin.setValue(bar0 + 1)
        bar_spin.setEnabled(not fixed)
        bar_spin.setToolTip(t("速度变化从该位置开始生效（可选小节内任意拍位）"))
        beat_spin = QDoubleSpinBox()
        beat_spin.setDecimals(2)
        beat_spin.setSingleStep(0.25)
        beat_spin.setRange(0.0, max(0.0, float(p.bar_beats(bar0))))
        beat_spin.setValue(0.0 if fixed else max(0.0, min(float(beat_offset), float(p.bar_beats(bar0)))))
        beat_spin.setEnabled(not fixed)
        beat_spin.setToolTip(t("速度变化从该位置开始生效（可选小节内任意拍位）"))
        pos_widget = QWidget()
        pos_layout = QHBoxLayout(pos_widget)
        pos_layout.setContentsMargins(2, 0, 2, 0)
        pos_layout.setSpacing(3)
        pos_layout.addWidget(bar_spin, 1)
        pos_layout.addWidget(QLabel(t("小节")))
        pos_layout.addWidget(beat_spin, 1)
        pos_layout.addWidget(QLabel(t("拍")))
        bpm_spin = QSpinBox()
        bpm_spin.setRange(MIN_BPM, MAX_BPM)
        bpm_spin.setValue(int(round(bpm)))
        bpm_spin.setSuffix(" BPM")
        ramp_combo = ComboBox()
        for code in ("hold", "linear", "ease"):
            label = {"hold": t("保持"), "linear": t("线性渐变"), "ease": t("缓入缓出")}[code]
            ramp_combo.addItem(label, code)
        idx = ramp_combo.findData(ramp if ramp in ("hold", "linear", "ease") else "hold")
        ramp_combo.setCurrentIndex(max(0, idx))
        ramp_combo.setToolTip(t("该节点到下一节点之间的速度过渡方式"))
        bar_spin.valueChanged.connect(lambda _v, b=bar_spin, o=beat_spin: self._sync_beat_range(b, o))
        beat_spin.valueChanged.connect(lambda _v: self._refresh_curve())
        bpm_spin.valueChanged.connect(lambda _v: self._refresh_curve())
        ramp_combo.currentIndexChanged.connect(lambda _i: self._refresh_curve())
        self.tempo_table.setCellWidget(row, 0, pos_widget)
        self.tempo_table.setCellWidget(row, 1, bpm_spin)
        self.tempo_table.setCellWidget(row, 2, ramp_combo)
        self._tempo_bars.append(bar_spin)
        self._tempo_beat_offsets.append(beat_spin)
        self._tempo_bpms.append(bpm_spin)
        self._tempo_ramps.append(ramp_combo)

    def _append_sig_row(self, bar0: int, sig: list[int], fixed: bool) -> None:
        p = self.project
        row = self.sig_table.rowCount()
        self.sig_table.insertRow(row)
        bar_spin = QSpinBox()
        bar_spin.setRange(1, max(1, p.bars))
        bar_spin.setValue(int(max(0, min(bar0, p.bars - 1))) + 1)
        bar_spin.setEnabled(not fixed)
        bar_spin.setToolTip(t("拍号变化从该小节开始生效"))
        combo = ComboBox()
        combo.setEditable(True)
        combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        combo.setToolTip(t("可下拉选择预设，也可直接输入自定义拍号（分子 1–32，分母 1 / 2 / 4 / 8 / 16），如 7/8"))
        for num, den in TIME_SIGNATURES:
            combo.addItem(f"{num}/{den}", (num, den))
        sig_pair = [int(sig[0]), int(sig[1])]
        if sig_pair in TIME_SIGNATURES:
            combo.setCurrentIndex(TIME_SIGNATURES.index(sig_pair))
        else:
            combo.setCurrentIndex(-1)
            combo.setEditText(f"{sig_pair[0]}/{sig_pair[1]}")
        self.sig_table.setCellWidget(row, 0, bar_spin)
        self.sig_table.setCellWidget(row, 1, combo)
        self._sig_bars.append(bar_spin)
        self._sig_combos.append(combo)

    # ---------------- 节点编辑 ----------------
    def tempo_count(self) -> int:
        return len(self._tempo_bpms)

    def sig_count(self) -> int:
        return len(self._sig_combos)

    def add_tempo_node(self, bar0: int | None = None, bpm: int | None = None, beat_offset: float = 0.0) -> bool:
        if len(self._tempo_bpms) >= MAX_TEMPO_NODES:
            return False
        p = self.project
        if bar0 is None:
            if self._tempo_bpms:
                last_beat = self._row_beat(len(self._tempo_bpms) - 1)
                candidate = last_beat + float(p.beats_per_bar)
                if p.total_beats > 0:
                    candidate = min(candidate, max(0.0, p.total_beats - 0.25))
                bar0 = p.bar_at_beat(candidate)
                beat_offset = max(0.0, candidate - p.bar_start_beat(bar0))
            else:
                bar0 = 0
                beat_offset = 0.0
        if bpm is None:
            bpm = int(self._tempo_bpms[-1].value()) if self._tempo_bpms else p.bpm
        self._append_tempo_row(int(bar0), float(bpm), fixed=False, beat_offset=float(beat_offset))
        self.tempo_table.selectRow(self.tempo_table.rowCount() - 1)
        self._refresh_curve()
        return True

    def remove_tempo_node(self, index: int) -> bool:
        if index <= 0 or index >= len(self._tempo_bpms) or len(self._tempo_bpms) <= 1:
            return False
        self.tempo_table.removeRow(index)
        self._tempo_bars.pop(index)
        if index < len(self._tempo_beat_offsets):
            self._tempo_beat_offsets.pop(index)
        self._tempo_bpms.pop(index)
        if index < len(self._tempo_ramps):
            self._tempo_ramps.pop(index)
        self._refresh_curve()
        return True

    def add_sig_node(self, bar0: int | None = None, numerator: int = 4, denominator: int = 4) -> bool:
        if len(self._sig_combos) - 1 >= MAX_SIG_NODES:
            return False
        if not is_valid_time_signature(numerator, denominator):
            return False
        p = self.project
        if bar0 is None:
            last = int(self._sig_bars[-1].value()) - 1 if self._sig_bars else 0
            bar0 = min(p.bars - 1, last + 1)
        self._append_sig_row(int(bar0), [int(numerator), int(denominator)], fixed=False)
        self.sig_table.selectRow(self.sig_table.rowCount() - 1)
        return True

    def remove_sig_node(self, index: int) -> bool:
        if index <= 0 or index >= len(self._sig_combos) or len(self._sig_combos) <= 1:
            return False
        self.sig_table.removeRow(index)
        self._sig_bars.pop(index)
        self._sig_combos.pop(index)
        return True

    def tempo_values(self) -> list[tuple[float, int]]:
        """返回 [(绝对拍位置, BPM)]；第 0 拍固定为第 1 行，重复位置以后者为准。"""
        by_beat: dict[float, int] = {}
        for i, bpm_spin in enumerate(self._tempo_bpms):
            by_beat[self._row_beat(i)] = int(bpm_spin.value())
        return sorted(by_beat.items())

    def tempo_values_with_ramps(self) -> list[tuple[float, int, str]]:
        """返回 [(绝对拍位置, BPM, 过渡方式)]；重复位置以后者为准。"""
        by_beat: dict[float, tuple[int, str]] = {}
        for i, (bpm_spin, ramp_combo) in enumerate(zip(self._tempo_bpms, self._tempo_ramps)):
            ramp = str(ramp_combo.currentData() or "hold")
            by_beat[self._row_beat(i)] = (int(bpm_spin.value()), ramp)
        return [(beat, val[0], val[1]) for beat, val in sorted(by_beat.items())]

    def sig_values(self) -> list[tuple[int, int, int]]:
        """返回 [(起始小节(0 起), 分子, 分母)]；0 小节固定为第 1 行。"""
        p = self.project
        by_bar: dict[int, tuple[int, int]] = {}
        for i, (bar_spin, combo) in enumerate(zip(self._sig_bars, self._sig_combos)):
            parsed = parse_time_signature(combo.currentText().strip())
            if parsed is None:
                data = combo.currentData()
                if data is not None and is_valid_time_signature(data[0], data[1]):
                    parsed = [int(data[0]), int(data[1])]
            num, den = (parsed[0], parsed[1]) if parsed is not None else (4, 4)
            bar0 = 0 if i == 0 else int(bar_spin.value()) - 1
            by_bar[max(0, min(bar0, p.bars - 1))] = (num, den)
        return [(bar, sig[0], sig[1]) for bar, sig in sorted(by_bar.items())]


class MarkersDialog(QDialog):
    """标记窗口：段落 / 标记列表，支持跳转、重命名、排序、设为循环区、删除、导出带标记的 MIDI。"""

    def __init__(
        self,
        project: Project,
        on_jump=None,
        on_rename=None,
        on_move=None,
        on_delete=None,
        on_loop=None,
        on_add=None,
        on_export=None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.project = project
        self.on_jump = on_jump
        self.on_rename = on_rename
        self.on_move = on_move
        self.on_delete = on_delete
        self.on_loop = on_loop
        self.on_add = on_add
        self.on_export = on_export
        self.setWindowTitle(t("标记窗口"))
        self.setMinimumSize(460, 380)

        root = QVBoxLayout(self)
        root.setSpacing(8)
        self.list = QListWidget()
        self.list.setObjectName("markersList")
        root.addWidget(self.list, 1)

        actions = QHBoxLayout()
        self.btn_jump = QPushButton(t("跳转"))
        self.btn_rename = QPushButton(t("重命名…"))
        self.btn_up = QPushButton(t("上移"))
        self.btn_down = QPushButton(t("下移"))
        self.btn_loop = QPushButton(t("设为循环区"))
        self.btn_delete = QPushButton(t("删除"))
        for b in (self.btn_jump, self.btn_rename, self.btn_up, self.btn_down, self.btn_loop, self.btn_delete):
            actions.addWidget(b)
        actions.addStretch(1)
        root.addLayout(actions)

        bottom = QHBoxLayout()
        self.btn_add = QPushButton(t("添加…"))
        self.btn_export = QPushButton(t("导出带标记的 MIDI…"))
        self.btn_close = QPushButton(t("关闭"))
        bottom.addWidget(self.btn_add)
        bottom.addWidget(self.btn_export)
        bottom.addStretch(1)
        bottom.addWidget(self.btn_close)
        root.addLayout(bottom)

        self.btn_jump.clicked.connect(lambda: self.jump_selected())
        self.btn_rename.clicked.connect(lambda: self.rename_selected())
        self.btn_up.clicked.connect(lambda: self.move_selected(-1))
        self.btn_down.clicked.connect(lambda: self.move_selected(1))
        self.btn_loop.clicked.connect(lambda: self.loop_selected())
        self.btn_delete.clicked.connect(lambda: self.delete_selected())
        self.btn_add.clicked.connect(lambda: self.add_requested())
        self.btn_export.clicked.connect(lambda: self.export_requested())
        self.btn_close.clicked.connect(self.accept)
        self.list.itemDoubleClicked.connect(lambda _item: self.jump_selected())
        self.list.currentRowChanged.connect(lambda _r: self._update_buttons())

        self.refresh()

    def refresh(self) -> None:
        current_id = self.selected_id()
        self.list.blockSignals(True)
        self.list.clear()
        for sec in sorted(self.project.sections, key=lambda s: s.bar):
            text = t(
                "第 {bar} 小节 · {name} · {kind}",
                bar=sec.bar + 1,
                name=sec.display_name(),
                kind=section_kind_label(sec.kind),
            )
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, sec.id)
            self.list.addItem(item)
        self.list.blockSignals(False)
        if current_id is not None:
            self.select_id(current_id)
        elif self.list.count():
            self.list.setCurrentRow(0)
        self._update_buttons()

    def _update_buttons(self) -> None:
        has = self.list.currentItem() is not None and self.selected_id() is not None
        for b in (self.btn_jump, self.btn_rename, self.btn_up, self.btn_down, self.btn_loop, self.btn_delete):
            b.setEnabled(has)

    def section_ids(self) -> list[str]:
        ids: list[str] = []
        for i in range(self.list.count()):
            ids.append(str(self.list.item(i).data(Qt.ItemDataRole.UserRole)))
        return ids

    def selected_id(self) -> str | None:
        item = self.list.currentItem()
        if item is None:
            return None
        data = item.data(Qt.ItemDataRole.UserRole)
        return str(data) if data else None

    def select_id(self, section_id: str) -> bool:
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.ItemDataRole.UserRole) == section_id:
                self.list.setCurrentRow(i)
                return True
        return False

    # ---------------- 操作（可由测试直接调用） ----------------
    def jump_selected(self) -> bool:
        sid = self.selected_id()
        if sid is None:
            return False
        if self.on_jump is not None:
            self.on_jump(sid)
        return True

    def rename_selected(self, name: str | None = None) -> bool:
        sid = self.selected_id()
        if sid is None:
            return False
        sec = next((s for s in self.project.sections if s.id == sid), None)
        if sec is None:
            return False
        if name is None:
            text, ok = QInputDialog.getText(self, t("重命名段落"), t("名称"), text=sec.name or sec.display_name())
            if not ok:
                return False
            name = text
        if self.on_rename is not None:
            self.on_rename(sid, str(name))
        self.refresh()
        self.select_id(sid)
        return True

    def move_selected(self, delta: int) -> bool:
        sid = self.selected_id()
        if sid is None:
            return False
        if self.on_move is not None:
            self.on_move(sid, int(delta))
        self.refresh()
        self.select_id(sid)
        return True

    def delete_selected(self) -> bool:
        sid = self.selected_id()
        if sid is None:
            return False
        if self.on_delete is not None:
            self.on_delete(sid)
        self.refresh()
        return True

    def loop_selected(self) -> bool:
        sid = self.selected_id()
        if sid is None:
            return False
        if self.on_loop is not None:
            self.on_loop(sid)
        self.refresh()
        return True

    def add_requested(self) -> None:
        if self.on_add is not None:
            self.on_add()
        self.refresh()

    def export_requested(self) -> None:
        if self.on_export is not None:
            self.on_export()
