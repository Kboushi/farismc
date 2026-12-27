"""步进鼓机网格（鼓组轨）：纵轴鼓音色、横轴 16 分音符步进格。"""
from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QMenu, QScrollBar, QStyle, QWidget

from ..i18n import t
from ..model import (
    DRUM_LANES,
    Note,
    Project,
    Track,
    is_valid_time_signature,
    time_signature_beat_unit,
)
from . import theme
from .browser import accept_library_drag, mime_ids

LABEL_MIN_W = 88
LABEL_MAX_W = 264
RULER_H = 26
CELL_W = 32
CELL_H = 38
CELL_W_GAP = 4
TOP_PAD = 10
STEP_BEATS = 0.25
DEFAULT_VELOCITY = 110
EMPTY_HINT = "点击或拖动格子添加鼓点"
EMPTY_HINT_SUB = "右键任意小节可把这一小节的节奏复制到其他小节"

_LANE_COLORS = [
    "#e8734a", "#4f8ff7", "#3bb273", "#b06ee6", "#e6b422", "#3fb8c9",
    "#d95f7a", "#6a7fe0", "#2f9e7d", "#c767c9", "#cf9a2a", "#5a9bb5",
    "#e06c3b", "#3f7ed8", "#43a06a", "#9a63d6", "#d1a832", "#45a9bf",
    "#c85c77", "#5f72d4", "#2f8f71", "#b85fbb", "#bf8c26", "#4f8aa3",
]


class DrumGrid(QWidget):
    notesChanged = Signal()
    selectionChanged = Signal()
    playheadRequested = Signal(float)
    previewRequested = Signal(int, int)  # pitch, velocity
    libraryDropRequested = Signal(str, float)  # 素材 id, 拍

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.project: Project | None = None
        self.track: Track | None = None
        self._project_ref: Project | None = None
        self._scroll_x = 0
        self._scroll_y = 0
        self._playhead = 0.0
        self._drag: dict | None = None
        self._scrubbing = False
        self._selected: set[Note] = set()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setMinimumSize(220, 150)
        self.hbar = QScrollBar(Qt.Orientation.Horizontal, self)
        self.vbar = QScrollBar(Qt.Orientation.Vertical, self)
        self.hbar.setSingleStep(CELL_W)
        self.vbar.setSingleStep(CELL_H)
        self.hbar.valueChanged.connect(self._on_hbar)
        self.vbar.valueChanged.connect(self._on_vbar)
        self._label_w = LABEL_MIN_W
        self._index_w = 18
        self._recalc_label_metrics()

    # ------------------------------------------------------------------ 基础
    def _name_font(self) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(13)
        font.setBold(True)
        return font

    def _small_font(self) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(10)
        return font

    def _recalc_label_metrics(self) -> None:
        name_fm = QFontMetrics(self._name_font())
        small_fm = QFontMetrics(self._small_font())
        index_w = max(small_fm.horizontalAdvance(f"#{i}") for i in range(1, len(DRUM_LANES) + 1)) + 2
        name_w = max(name_fm.horizontalAdvance(t(name)) for _pitch, name in DRUM_LANES)
        self._index_w = index_w
        self._label_w = max(LABEL_MIN_W, min(LABEL_MAX_W, 20 + name_w + 4 + 8 + index_w + 8))

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._recalc_label_metrics()
            self._layout_scrollbars()

    def set_project(self, project: Project | None, track: Track | None) -> None:
        old_track = self.track
        if project is not None and project is not self._project_ref:
            self._project_ref = project
            self._scroll_x = 0
            self._scroll_y = 0
        self.project = project
        self.track = track
        if track is not old_track and self._selected:
            self._selected = set()
            self.selectionChanged.emit()
        self._drag = None
        self._scrubbing = False
        self.refresh_geometry()

    def refresh_geometry(self) -> None:
        self._sync_ranges()
        self.update()

    def _total_steps(self) -> int:
        if self.project is None:
            return 0
        return int(round(self.project.total_beats / STEP_BEATS))

    def _sb_extent(self) -> int:
        return max(12, self.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent, None, self))

    def _viewport(self) -> tuple[int, int]:
        sb = self._sb_extent()
        return max(1, self.width() - self._label_w - sb), max(1, self.height() - RULER_H - sb)

    def _content_size(self) -> tuple[float, float]:
        return self._total_steps() * CELL_W, TOP_PAD * 2 + len(DRUM_LANES) * CELL_H

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._layout_scrollbars()

    def _layout_scrollbars(self) -> None:
        w, h = self.width(), self.height()
        sb = self._sb_extent()
        self.hbar.setGeometry(self._label_w, h - sb, max(0, w - self._label_w - sb), sb)
        self.vbar.setGeometry(w - sb, RULER_H, sb, max(0, h - sb - RULER_H))
        self._sync_ranges()

    def _sync_ranges(self) -> None:
        vw, vh = self._viewport()
        cw, ch = self._content_size()
        hmax = int(max(0.0, cw - vw))
        vmax = int(max(0.0, ch - vh))
        self.hbar.blockSignals(True)
        self.vbar.blockSignals(True)
        self.hbar.setRange(0, hmax)
        self.hbar.setPageStep(vw)
        self.vbar.setRange(0, vmax)
        self.vbar.setPageStep(vh)
        self._scroll_x = max(0, min(int(self._scroll_x), hmax))
        self._scroll_y = max(0, min(int(self._scroll_y), vmax))
        self.hbar.setValue(self._scroll_x)
        self.vbar.setValue(self._scroll_y)
        self.hbar.blockSignals(False)
        self.vbar.blockSignals(False)

    def _on_hbar(self, value: int) -> None:
        self._scroll_x = int(value)
        self.update()

    def _on_vbar(self, value: int) -> None:
        self._scroll_y = int(value)
        self.update()

    # ------------------------------------------------------------------ 坐标换算
    def _step_to_x(self, step: float) -> float:
        return self._label_w + step * CELL_W - self._scroll_x

    def _x_to_step(self, x: float) -> int:
        return int(math.floor((x - self._label_w + self._scroll_x) / CELL_W))

    # ------------------------------------------------------------------ 素材库拖入（v1.0 FR-X2）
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
        step = max(0, int(self._x_to_step(float(event.position().x()))))
        event.acceptProposedAction()
        self.libraryDropRequested.emit(ids[0], float(step) * float(STEP_BEATS))

    def _lane_top(self, lane: int) -> float:
        return RULER_H + TOP_PAD + lane * CELL_H - self._scroll_y

    def _cell_at(self, x: float, y: float) -> tuple[int, int] | None:
        if x < self._label_w or y < RULER_H:
            return None
        lane = int((y - RULER_H + self._scroll_y - TOP_PAD) // CELL_H)
        if not (0 <= lane < len(DRUM_LANES)):
            return None
        step = self._x_to_step(x)
        if not (0 <= step < self._total_steps()):
            return None
        return lane, step

    def _lane_at(self, y: float) -> int | None:
        lane = int((y - RULER_H + self._scroll_y - TOP_PAD) // CELL_H)
        if 0 <= lane < len(DRUM_LANES):
            top = self._lane_top(lane)
            if top <= y <= top + CELL_H:
                return lane
        return None

    def _note_for(self, lane: int, step: int) -> Note | None:
        if self.track is None:
            return None
        pitch = DRUM_LANES[lane][0]
        target = step * STEP_BEATS
        for note in self.track.notes:
            if note.pitch == pitch and abs(note.start - target) < 1e-6:
                return note
        return None

    def _cell_rect(self, lane: int, step: int) -> QRectF:
        x = self._step_to_x(step)
        top = self._lane_top(lane)
        return QRectF(x + 2, top + 4, CELL_W - 4, CELL_H - 8)

    def _note_cell(self, note: Note) -> tuple[int, int] | None:
        for lane, (pitch, _name) in enumerate(DRUM_LANES):
            if pitch != note.pitch:
                continue
            step = int(round(note.start / STEP_BEATS))
            if abs(note.start - step * STEP_BEATS) > 1e-6:
                return None
            return lane, step
        return None

    # ------------------------------------------------------------------ 选中
    @property
    def selected_notes(self) -> list[Note]:
        if self.track is None:
            return []
        return sorted(
            (n for n in self._selected if n in self.track.notes),
            key=lambda n: (n.start, n.pitch),
        )

    def _set_selection(self, notes, emit: bool = True) -> None:
        new = {n for n in notes if self.track is not None and n in self.track.notes}
        if new == self._selected:
            return
        self._selected = new
        self.update()
        if emit:
            self.selectionChanged.emit()

    def clear_selection(self) -> None:
        self._set_selection(set())

    def delete_selected(self) -> bool:
        if not self._selected or self.track is None or self._drag is not None:
            return False
        removed = [n for n in self._selected if n in self.track.notes]
        if not removed:
            self._selected = set()
            return False
        removed_ids = {id(n) for n in removed}
        self.track.notes = [n for n in self.track.notes if id(n) not in removed_ids]
        self._selected = set()
        self.update()
        self.selectionChanged.emit()
        self.notesChanged.emit()
        return True

    # ------------------------------------------------------------------ 播放头
    def set_playhead(self, beat: float) -> None:
        old_x = self._step_to_x(self._playhead / STEP_BEATS)
        self._playhead = float(beat)
        new_x = self._step_to_x(self._playhead / STEP_BEATS)
        if abs(old_x - new_x) < 0.5:
            return
        for x in (old_x, new_x):
            rx = int(x) - 4
            if rx + 12 >= self._label_w and rx < self.width():
                self.update(rx, 0, 12, self.height())

    def ensure_beat_visible(self, beat: float) -> None:
        vw, _ = self._viewport()
        x = beat / STEP_BEATS * CELL_W - self._scroll_x
        if x < 0 or x > vw - CELL_W * 2:
            new_x = int(round(beat / STEP_BEATS * CELL_W - vw * 0.15))
            new_x = max(0, min(new_x, self.hbar.maximum()))
            if new_x != self._scroll_x:
                self.hbar.setValue(new_x)

    def focus_content(self) -> None:
        """水平滚到本轨首个鼓点。"""
        if self.project is None or self.track is None or not self.track.notes:
            return
        first = max(0.0, min(float(n.start) for n in self.track.notes))
        vw, _ = self._viewport()
        target_x = max(0, min(int(round(first / STEP_BEATS * CELL_W - vw * 0.15)), self.hbar.maximum()))
        if target_x != self._scroll_x:
            self.hbar.setValue(target_x)

    def retranslate(self) -> None:
        self._recalc_label_metrics()
        self._layout_scrollbars()
        self.update()

    # ------------------------------------------------------------------ 绘制
    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(theme.PANEL_BG))
        if self.project is None or self.track is None:
            p.setPen(QColor(theme.RULER_TEXT))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, t("没有选中的轨道"))
            p.end()
            return
        sb = self._sb_extent()
        vw = max(1, w - self._label_w - sb)
        vh = max(1, h - RULER_H - sb)
        steps = self._total_steps()
        bar_starts = [
            int(round(self.project.bar_start_beat(bar) / STEP_BEATS))
            for bar in range(self.project.bars + 1)
        ]
        bar_start_set = set(bar_starts)
        beat_steps: set[int] = set()
        for bar in range(self.project.bars):
            sig = self.project.signature_at_bar(bar)
            num, den = int(sig[0]), int(sig[1])
            if not is_valid_time_signature(num, den):
                num, den = 4, 4
            unit = time_signature_beat_unit(num, den)
            for k in range(num):
                beat_steps.add(bar_starts[bar] + int(round(k * unit / STEP_BEATS)))

        # ---------- 内容区 ----------
        p.save()
        p.setClipRect(QRectF(self._label_w, RULER_H, vw, vh))
        small = QFont(self.font())
        small.setPixelSize(10)
        for lane, (pitch, _name) in enumerate(DRUM_LANES):
            top = self._lane_top(lane)
            if top + CELL_H < RULER_H or top > RULER_H + vh:
                continue
            base_color = QColor(_LANE_COLORS[lane % len(_LANE_COLORS)])
            dark_color = base_color.darker(140)
            if lane % 2 == 0:
                p.fillRect(self._label_w, int(top), vw, CELL_H, QColor(theme.DRUM_LANE_ALT))
            step0 = max(0, int((self._scroll_x - CELL_W) // CELL_W))
            step1 = min(steps, int((self._scroll_x + vw) // CELL_W) + 2)
            for step in range(step0, step1):
                x = self._step_to_x(step)
                rect = QRectF(x + 2, top + 4, CELL_W - 4, CELL_H - 8)
                note = self._note_for(lane, step)
                active = note is not None
                in_bar = step in bar_start_set
                beat_start = step in beat_steps
                if active:
                    selected = note in self._selected
                    if selected:
                        sel_bg = QColor(theme.NOTE_SELECTED_BG)
                        p.setPen(QPen(QColor(theme.NOTE_SELECTED_BORDER), 2.5))
                        p.setBrush(sel_bg)
                        p.drawRoundedRect(rect, 5, 5)
                        glyph = QColor(theme.NOTE_SELECTED_BORDER) if sel_bg.lightness() > 150 else QColor(255, 255, 255)
                        path = QPainterPath()
                        cx, cy = rect.center().x(), rect.center().y()
                        path.moveTo(cx - 5.0, cy + 0.5)
                        path.lineTo(cx - 1.5, cy + 4.0)
                        path.lineTo(cx + 5.5, cy - 4.0)
                        check_pen = QPen(glyph, 2.4)
                        check_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                        check_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                        p.setPen(check_pen)
                        p.setBrush(Qt.BrushStyle.NoBrush)
                        p.drawPath(path)
                    else:
                        fill = dark_color if beat_start else base_color
                        p.setPen(QPen(QColor(theme.PANEL_BG), 1))
                        p.setBrush(fill)
                        p.drawRoundedRect(rect, 5, 5)
                        p.setPen(QPen(QColor(255, 255, 255, 200), 1))
                        p.drawLine(rect.left() + 4, rect.center().y(), rect.right() - 4, rect.center().y())
                else:
                    if in_bar:
                        p.setPen(QPen(QColor(theme.DRUM_CELL_OFF_BAR_BORDER), 1))
                        p.setBrush(QColor(theme.DRUM_CELL_OFF_BAR))
                    else:
                        p.setPen(QPen(QColor(theme.DRUM_CELL_OFF_BORDER), 1))
                        p.setBrush(QColor(theme.DRUM_CELL_OFF))
                    p.drawRoundedRect(rect, 5, 5)
            # 小节分隔线
            for bar in range(self.project.bars + 1):
                bx = int(round(self._step_to_x(bar_starts[bar])))
                if self._label_w <= bx <= self._label_w + vw:
                    p.setPen(QPen(QColor(theme.GRID_BAR), 1.4))
                    p.drawLine(bx, RULER_H, bx, RULER_H + vh)
        # 空轨道引导提示
        if not self.track.notes:
            cx = self._label_w + vw / 2.0
            cy = RULER_H + vh / 2.0
            hint_font = QFont(self.font())
            hint_font.setPixelSize(15)
            p.setFont(hint_font)
            p.setPen(QColor(theme.EMPTY_HINT))
            p.drawText(QRectF(self._label_w, cy - 36, vw, 24), Qt.AlignmentFlag.AlignCenter, t(EMPTY_HINT))
            sub_font = QFont(self.font())
            sub_font.setPixelSize(11)
            p.setFont(sub_font)
            p.setPen(QColor(theme.EMPTY_HINT_SUB))
            p.drawText(QRectF(self._label_w, cy - 10, vw, 20), Qt.AlignmentFlag.AlignCenter, t(EMPTY_HINT_SUB))
        # 框选矩形
        d = self._drag
        if d is not None and d["mode"] == "marquee":
            mx0, mx1 = sorted((d["x0"], d["x1"]))
            my0, my1 = sorted((d["y0"], d["y1"]))
            p.setPen(QPen(QColor(theme.MARQUEE_BORDER), 2, Qt.PenStyle.DashLine))
            fill = QColor(theme.MARQUEE_FILL)
            fill.setAlpha(70)
            p.setBrush(fill)
            p.drawRect(QRectF(mx0, my0, mx1 - mx0, my1 - my0))
        # 播放头（内容区）
        px = self._step_to_x(self._playhead / STEP_BEATS)
        if self._label_w <= px <= self._label_w + vw:
            p.setPen(QPen(QColor(theme.PLAYHEAD), 2))
            p.drawLine(int(px), RULER_H, int(px), RULER_H + vh)
        p.restore()

        # ---------- 顶部时间标尺 ----------
        p.fillRect(self._label_w, 0, vw, RULER_H, QColor(theme.RULER_BG))
        p.setPen(QPen(QColor(theme.TRACK_BORDER), 1))
        p.drawLine(self._label_w, RULER_H, self._label_w + vw, RULER_H)
        bar_font = QFont(small)
        bar_font.setPixelSize(11)
        bar_font.setBold(True)
        p.setFont(bar_font)
        for bar in range(self.project.bars + 1):
            start_step = bar_starts[bar]
            bx = int(round(self._step_to_x(start_step)))
            if bx < self._label_w - 60 or bx > self._label_w + vw + 1:
                continue
            if bar < self.project.bars:
                p.setPen(QPen(QColor(theme.GRID_BAR), 1))
                p.drawLine(bx, RULER_H - 7, bx, RULER_H)
                p.setPen(QColor(theme.RULER_TEXT))
                p.drawText(bx + 5, 16, t("第 {bar} 小节", bar=bar + 1))
                sig = self.project.signature_at_bar(bar)
                num, den = int(sig[0]), int(sig[1])
                if not is_valid_time_signature(num, den):
                    num, den = 4, 4
                unit = time_signature_beat_unit(num, den)
                for k in range(1, num):
                    tx = int(round(self._step_to_x(start_step + k * unit / STEP_BEATS)))
                    if self._label_w <= tx <= self._label_w + vw:
                        p.setPen(QPen(QColor(theme.GRID_BEAT), 1))
                        p.drawLine(tx, RULER_H - 4, tx, RULER_H)
        if self._label_w <= px <= self._label_w + vw:
            p.setPen(QPen(QColor(theme.PLAYHEAD), 2))
            p.drawLine(int(px), 0, int(px), RULER_H)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.PLAYHEAD))
            p.drawPolygon([QPointF(px - 5, RULER_H), QPointF(px + 5, RULER_H), QPointF(px, RULER_H - 8)])

        # ---------- 左侧鼓音色标签 ----------
        p.fillRect(0, RULER_H, self._label_w, vh, QColor(theme.SIDEBAR_BG))
        name_font = self._name_font()
        name_fm = QFontMetrics(name_font)
        name_avail = max(1, self._label_w - 36 - self._index_w)
        for lane, (pitch, name) in enumerate(DRUM_LANES):
            top = self._lane_top(lane)
            if top + CELL_H < RULER_H or top > RULER_H + vh:
                continue
            color = QColor(_LANE_COLORS[lane % len(_LANE_COLORS)])
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            p.drawRoundedRect(QRectF(8, top + CELL_H / 2 - 13, 4, 26), 2, 2)
            p.setFont(name_font)
            p.setPen(QColor(theme.DRUM_LABEL_TEXT))
            label = name_fm.elidedText(t(name), Qt.TextElideMode.ElideRight, name_avail)
            p.drawText(QRectF(20, top, name_avail, CELL_H),
                       Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter
                       | Qt.AlignmentFlag.AlignLeft, label)
            p.setFont(small)
            p.setPen(QColor(theme.DRUM_LABEL_INDEX))
            p.drawText(QRectF(self._label_w - 8 - self._index_w, top, self._index_w, CELL_H),
                       Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter
                       | Qt.AlignmentFlag.AlignRight, f"#{lane + 1}")
        p.setPen(QPen(QColor(theme.TRACK_BORDER), 1))
        p.drawLine(self._label_w - 1, 0, self._label_w - 1, h)
        p.fillRect(0, 0, self._label_w, RULER_H, QColor(theme.RULER_BG))
        p.setPen(QPen(QColor(theme.TRACK_BORDER), 1))
        p.drawLine(0, RULER_H, self._label_w, RULER_H)
        p.setFont(small)
        p.setPen(QColor(theme.RULER_TEXT))
        p.drawText(QRectF(8, 0, self._label_w - 12, RULER_H),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, t("鼓音色 ＼ 小节"))
        p.end()

    # ------------------------------------------------------------------ 鼠标
    def mousePressEvent(self, event) -> None:
        if self.project is None or self.track is None or event.button() != Qt.MouseButton.LeftButton:
            return
        self.setFocus()
        x, y = event.position().x(), event.position().y()
        if y < RULER_H and x >= self._label_w:
            self._scrubbing = True
            self._emit_ruler_beat(x)
            return
        if x < self._label_w and y >= RULER_H:
            lane = self._lane_at(y)
            if lane is not None:
                self.previewRequested.emit(DRUM_LANES[lane][0], DEFAULT_VELOCITY)
            return
        vw, vh = self._viewport()
        in_content = self._label_w <= x <= self._label_w + vw and RULER_H <= y <= RULER_H + vh
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        cell = self._cell_at(x, y)
        if shift:
            if cell is not None:
                existing = self._note_for(*cell)
                if existing is not None:
                    if existing in self._selected:
                        self._selected.discard(existing)
                    else:
                        self._selected.add(existing)
                        self.previewRequested.emit(existing.pitch, existing.velocity)
                    self.update()
                    self.selectionChanged.emit()
                    return
            if in_content:
                self._drag = {
                    "mode": "marquee",
                    "x0": x, "y0": y, "x1": x, "y1": y,
                    "base": set(self._selected),
                }
                self.update()
            return
        if cell is None:
            if in_content and self._selected:
                self.clear_selection()
            return
        if self._selected:
            self.clear_selection()
        lane, step = cell
        pitch = DRUM_LANES[lane][0]
        existing = self._note_for(lane, step)
        if existing is not None:
            self.track.notes.remove(existing)
            self._drag = {"mode": "erase", "added": [], "removed": [existing], "visited": {cell}, "changed": True}
        else:
            note = Note(pitch=pitch, start=step * STEP_BEATS, length=STEP_BEATS, velocity=DEFAULT_VELOCITY)
            self.track.notes.append(note)
            self.previewRequested.emit(pitch, DEFAULT_VELOCITY)
            self._drag = {"mode": "paint", "added": [note], "removed": [], "visited": {cell}, "changed": True}
        self.update()

    def mouseMoveEvent(self, event) -> None:
        if self.project is None or self.track is None:
            return
        x, y = event.position().x(), event.position().y()
        if self._scrubbing:
            self._emit_ruler_beat(x)
            return
        d = self._drag
        if d is None:
            return
        if d["mode"] == "marquee":
            vw, vh = self._viewport()
            x = max(float(self._label_w), min(x, float(self._label_w + vw)))
            y = max(float(RULER_H), min(y, float(RULER_H + vh)))
            d["x1"], d["y1"] = x, y
            mx0, mx1 = sorted((d["x0"], x))
            my0, my1 = sorted((d["y0"], y))
            marquee = QRectF(mx0, my0, mx1 - mx0, my1 - my0)
            new = set(d["base"])
            for note in self.track.notes:
                cell = self._note_cell(note)
                if cell is not None and self._cell_rect(*cell).intersects(marquee):
                    new.add(note)
            if new != self._selected:
                self._selected = new
                self.selectionChanged.emit()
            self.update()
            return
        cell = self._cell_at(x, y)
        if cell is None or cell in d["visited"]:
            return
        d["visited"].add(cell)
        lane, step = cell
        existing = self._note_for(lane, step)
        if d["mode"] == "paint":
            if existing is None:
                note = Note(pitch=DRUM_LANES[lane][0], start=step * STEP_BEATS, length=STEP_BEATS,
                            velocity=DEFAULT_VELOCITY)
                self.track.notes.append(note)
                d["added"].append(note)
                d["changed"] = True
                self.previewRequested.emit(note.pitch, note.velocity)
                self.update()
        else:
            if existing is not None:
                self.track.notes.remove(existing)
                d["removed"].append(existing)
                d["changed"] = True
                self.update()

    def mouseReleaseEvent(self, event) -> None:
        if self._scrubbing:
            self._scrubbing = False
            return
        d = self._drag
        if d is None:
            return
        self._drag = None
        if d.get("changed"):
            self.notesChanged.emit()
        self.update()

    def mouseDoubleClickEvent(self, event) -> None:
        self.mousePressEvent(event)

    def contextMenuEvent(self, event) -> None:
        if self.project is None or self.track is None:
            return
        cell = self._cell_at(event.pos().x(), event.pos().y())
        if cell is None:
            return
        note = self._note_for(*cell)
        bar = self.project.bar_at_beat(cell[1] * STEP_BEATS)
        menu = QMenu(self)
        act_delete = None
        act_delete_sel = None
        selected = self.selected_notes
        if selected:
            act_delete_sel = menu.addAction(t("删除所选 ({count})", count=len(selected)))
            menu.addSeparator()
        if note is not None:
            act_delete = menu.addAction(t("删除此击打"))
            menu.addSeparator()
        copy_menu = menu.addMenu(t("复制第 {bar} 小节到", bar=bar + 1))
        copy_actions: dict[object, int] = {}
        if self.project.bars <= 1:
            act_none = copy_menu.addAction(t("（没有其他小节）"))
            act_none.setEnabled(False)
        else:
            for dst in range(self.project.bars):
                if dst == bar:
                    continue
                act = copy_menu.addAction(t("第 {bar} 小节", bar=dst + 1))
                copy_actions[act] = dst
        chosen = menu.exec(event.globalPos())
        if chosen is None:
            return
        if act_delete_sel is not None and chosen == act_delete_sel:
            self.delete_selected()
        elif act_delete is not None and chosen == act_delete and note in self.track.notes:
            self.track.notes = [n for n in self.track.notes if n is not note]
            self._selected.discard(note)
            self.update()
            self.notesChanged.emit()
        elif chosen in copy_actions:
            self.copy_bar(bar, copy_actions[chosen])

    def _steps_per_bar(self) -> int:
        if self.project is None:
            return 0
        return max(1, int(round(self.project.beats_per_bar / STEP_BEATS)))

    def copy_bar(self, src_bar: int, dst_bar: int) -> bool:
        """把第 src_bar 小节（0 起）的全部鼓点复制到第 dst_bar 小节（覆盖原内容）。"""
        if self.project is None or self.track is None:
            return False
        bars = self.project.bars
        if not (0 <= src_bar < bars and 0 <= dst_bar < bars) or src_bar == dst_bar:
            return False
        src_lo, src_hi = self.project.bar_range_beats(src_bar, src_bar + 1)
        dst_lo, dst_hi = self.project.bar_range_beats(dst_bar, dst_bar + 1)
        src_hi -= 1e-9
        dst_hi -= 1e-9
        src_notes = [n for n in self.track.notes if src_lo <= n.start < src_hi]
        dst_notes = [n for n in self.track.notes if dst_lo <= n.start < dst_hi]
        dst_ids = {id(n) for n in dst_notes}
        added: list[Note] = []
        for note in src_notes:
            added.append(Note(
                pitch=note.pitch,
                start=(dst_lo + (note.start - src_lo)),
                length=note.length,
                velocity=note.velocity,
            ))
        changed = bool(dst_notes) or bool(added)
        if changed:
            self.track.notes = [n for n in self.track.notes if id(n) not in dst_ids] + added
            if self._selected:
                alive = {n for n in self._selected if n in self.track.notes}
                if alive != self._selected:
                    self._selected = alive
                    self.selectionChanged.emit()
            self.update()
            self.notesChanged.emit()
        return True

    def wheelEvent(self, event) -> None:
        dy = event.angleDelta().y()
        dx = event.angleDelta().x()
        if (event.modifiers() & Qt.KeyboardModifier.ShiftModifier) and dx == 0:
            dx, dy = dy, 0
        if dx:
            self.hbar.setValue(self.hbar.value() - dx)
        elif dy:
            # 无垂直滚动需求时，滚轮默认横向滚动（时间轴）
            if self.vbar.maximum() > 0:
                self.vbar.setValue(self.vbar.value() - dy)
            else:
                self.hbar.setValue(self.hbar.value() - dy)
        event.accept()

    def _emit_ruler_beat(self, x: float) -> None:
        total = self.project.total_beats
        beat = max(0.0, min(total, (x - self._label_w + self._scroll_x) / CELL_W * STEP_BEATS))
        beat = round(beat / STEP_BEATS) * STEP_BEATS
        beat = max(0.0, min(total, beat))
        self.playheadRequested.emit(beat)

    def _cancel_drag(self) -> None:
        d = self._drag
        self._drag = None
        if not d or self.track is None:
            return
        if d.get("mode") == "marquee":
            self._set_selection(d["base"])
            return
        for note in d["added"]:
            if note in self.track.notes:
                self.track.notes.remove(note)
        for note in d["removed"]:
            if note not in self.track.notes:
                self.track.notes.append(note)
        self.update()

    # ------------------------------------------------------------------ 键盘
    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key == Qt.Key.Key_Escape:
            if self._drag is not None:
                self._cancel_drag()
                event.accept()
                return
            if self._selected:
                self._set_selection(set())
                event.accept()
                return
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            if self.delete_selected():
                event.accept()
                return
        super().keyPressEvent(event)
