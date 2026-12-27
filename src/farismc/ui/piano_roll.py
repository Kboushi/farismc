"""钢琴卷帘编辑器（旋律轨）：纵轴音高、横轴时间，自绘网格。"""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QMenu, QScrollBar, QStyle, QWidget

from .. import performance
from ..i18n import t
from ..model import (
    MIDI_MAX,
    MIDI_MIN,
    Note,
    Project,
    Track,
    is_valid_time_signature,
    lyric_is_background,
    time_signature_beat_unit,
)
from . import theme
from .browser import accept_library_drag, mime_ids
from .keyboard import note_name

BLACK_PCS = {1, 3, 6, 8, 10}
ZOOM_LEVELS = [24, 32, 40, 48, 64, 80, 96, 128, 160, 192, 256]
DEFAULT_ZOOM_INDEX = 4  # 64 px / 拍
KEYBOARD_W = 56
RULER_H = 26
ROW_H = 16
EDGE_PX = 7
MIN_RESIZE_PX = 18
N_PITCHES = MIDI_MAX - MIDI_MIN + 1  # 73
DEFAULT_SCROLL_Y = 12 * ROW_H  # 默认视野顶部约为 C6
LANE_H = 64  # 底部力度条高度
LANE_PAD_TOP = 8
LANE_PAD_BOTTOM = 8
CTRL_LANE_H = 56  # 弯音 / 调制控制器车道高度
CTRL_LANE_KINDS: tuple[str, ...] = ("bend", "mod")
CTRL_LANE_LABELS: dict[str, str] = {"bend": "弯音", "mod": "调制"}
CTRL_LANE_PAD = 8
EMPTY_HINT = "点击或拖动空白处添加音符"
EMPTY_HINT_SUB = "Shift+拖动 框选 · Shift+点击 加选 · 下方力度条可拖动调整力度"
# (力度, 菜单文字)
VELOCITY_PRESETS: list[tuple[int, str]] = [
    (40, "pp · 40"),
    (60, "p · 60"),
    (80, "mp · 80"),
    (100, "mf · 100"),
    (115, "f · 115"),
    (127, "ff · 127"),
]


def _clamp(value: float, lo: float, hi: float) -> float:
    return lo if value < lo else hi if value > hi else value


class PianoRoll(QWidget):
    notesChanged = Signal()
    selectionChanged = Signal()
    playheadRequested = Signal(float)
    previewRequested = Signal(int, int)  # pitch, velocity
    lyricsRequested = Signal()
    libraryDropRequested = Signal(str, float)  # 素材 id, 拍

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.project: Project | None = None
        self.track: Track | None = None
        self._project_ref: Project | None = None
        self.snap = 0.25
        self._zoom_idx = DEFAULT_ZOOM_INDEX
        self._scroll_x = 0
        self._scroll_y = DEFAULT_SCROLL_Y
        self._selected: set[Note] = set()
        self._clipboard: list[tuple] = []
        self.last_change_kind: str | None = None
        self._velocity_lane = True
        self._controller_lanes: set[str] = set()
        self._drag: dict | None = None
        self._scrubbing = False
        self._playhead = 0.0
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setMinimumSize(220, 150)
        self.hbar = QScrollBar(Qt.Orientation.Horizontal, self)
        self.vbar = QScrollBar(Qt.Orientation.Vertical, self)
        self.hbar.setSingleStep(24)
        self.vbar.setSingleStep(ROW_H * 2)
        self.hbar.valueChanged.connect(self._on_hbar)
        self.vbar.valueChanged.connect(self._on_vbar)

    # ------------------------------------------------------------------ 基础
    @property
    def px_per_beat(self) -> int:
        return ZOOM_LEVELS[self._zoom_idx]

    @property
    def selected_note(self) -> Note | None:
        if len(self._selected) == 1:
            return next(iter(self._selected))
        return None

    @property
    def selected_notes(self) -> list[Note]:
        return sorted(self._selected, key=lambda n: (n.start, n.pitch))

    @property
    def has_clipboard(self) -> bool:
        return bool(self._clipboard)

    @property
    def velocity_lane_visible(self) -> bool:
        return self._velocity_lane

    def set_velocity_lane_visible(self, visible: bool) -> None:
        visible = bool(visible)
        if visible == self._velocity_lane:
            return
        self._velocity_lane = visible
        self._cancel_drag()
        self.refresh_geometry()

    def controller_lane_visible(self, kind: str) -> bool:
        return kind in self._controller_lanes

    @property
    def bend_lane_visible(self) -> bool:
        return "bend" in self._controller_lanes

    @property
    def mod_lane_visible(self) -> bool:
        return "mod" in self._controller_lanes

    def set_controller_lane_visible(self, kind: str, visible: bool) -> None:
        kind = str(kind)
        if kind not in CTRL_LANE_KINDS:
            return
        visible = bool(visible)
        if visible == (kind in self._controller_lanes):
            return
        if visible:
            self._controller_lanes.add(kind)
        else:
            self._controller_lanes.discard(kind)
        self._cancel_drag()
        self.refresh_geometry()

    def pitch_in_scale(self, pitch: int) -> bool:
        """音阶锁定开启时，该音高是否属于音阶（仅显示提示，不禁止输入）。"""
        if self.track is None:
            return True
        scale = getattr(self.track, "scale", None)
        if scale is None or not scale.enabled:
            return True
        return performance.scale_contains(int(pitch), int(scale.root), scale.mode)

    def set_snap(self, value: float) -> None:
        self.snap = max(0.05, float(value))

    def set_project(self, project: Project | None, track: Track | None) -> None:
        if project is not None and project is not self._project_ref:
            self._project_ref = project
            self._scroll_x = 0
            self._scroll_y = DEFAULT_SCROLL_Y
        self.project = project
        self.track = track
        self._selected = set()
        self._drag = None
        self._scrubbing = False
        self.refresh_geometry()
        self.selectionChanged.emit()

    def refresh_geometry(self) -> None:
        if self.track is None:
            self._selected = set()
        else:
            valid = {id(n) for n in self.track.notes}
            self._selected = {n for n in self._selected if id(n) in valid}
        self._sync_ranges()
        self.update()

    def _sb_extent(self) -> int:
        return max(12, self.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent, None, self))

    def _viewport(self) -> tuple[int, int]:
        sb = self._sb_extent()
        lane = (LANE_H if self._velocity_lane else 0) + CTRL_LANE_H * len(self._controller_lanes)
        return max(1, self.width() - KEYBOARD_W - sb), max(1, self.height() - RULER_H - sb - lane)

    def _content_size(self) -> tuple[float, float]:
        beats = self.project.total_beats if self.project is not None else 0.0
        return beats * self.px_per_beat, N_PITCHES * ROW_H

    def velocity_lane_rect(self) -> QRectF | None:
        if not self._velocity_lane:
            return None
        vw, vh = self._viewport()
        return QRectF(KEYBOARD_W, RULER_H + vh, vw, LANE_H)

    def controller_lane_rect(self, kind: str) -> QRectF | None:
        if kind not in self._controller_lanes:
            return None
        vw, vh = self._viewport()
        y = RULER_H + vh
        if self._velocity_lane:
            y += LANE_H
        for name in CTRL_LANE_KINDS:
            if name not in self._controller_lanes:
                continue
            if name == kind:
                return QRectF(KEYBOARD_W, y, vw, CTRL_LANE_H)
            y += CTRL_LANE_H
        return None

    def bend_lane_rect(self) -> QRectF | None:
        return self.controller_lane_rect("bend")

    def mod_lane_rect(self) -> QRectF | None:
        return self.controller_lane_rect("mod")

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._layout_scrollbars()

    def _layout_scrollbars(self) -> None:
        w, h = self.width(), self.height()
        sb = self._sb_extent()
        self.hbar.setGeometry(KEYBOARD_W, h - sb, max(0, w - KEYBOARD_W - sb), sb)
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
    def _x_to_beat(self, x: float) -> float:
        return (x - KEYBOARD_W + self._scroll_x) / self.px_per_beat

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
        beat = max(0.0, float(self._x_to_beat(float(event.position().x()))))
        event.acceptProposedAction()
        self.libraryDropRequested.emit(ids[0], beat)

    def _beat_to_x(self, beat: float) -> float:
        return KEYBOARD_W + beat * self.px_per_beat - self._scroll_x

    def _y_to_pitch(self, y: float) -> int:
        idx = int((y - RULER_H + self._scroll_y) // ROW_H)
        return MIDI_MAX - idx

    def _pitch_to_y(self, pitch: int) -> float:
        return RULER_H + (MIDI_MAX - pitch) * ROW_H - self._scroll_y

    def _clamp_beat(self, beat: float) -> float:
        total = self.project.total_beats if self.project is not None else 0.0
        return max(0.0, min(float(beat), total))

    def _snap_beat(self, beat: float, floor: bool = False) -> float:
        snap = self.snap
        return (math.floor(beat / snap) if floor else round(beat / snap)) * snap

    def _lane_values(self) -> tuple[float, float]:
        """(底边 y, 最大条高)"""
        _, vh = self._viewport()
        top = RULER_H + vh
        return top + LANE_H - LANE_PAD_BOTTOM, LANE_H - LANE_PAD_TOP - LANE_PAD_BOTTOM

    def _velocity_to_y(self, velocity: int) -> float:
        base_y, max_h = self._lane_values()
        return base_y - max_h * _clamp(float(velocity), 1.0, 127.0) / 127.0

    def _y_to_velocity(self, y: float) -> int:
        base_y, max_h = self._lane_values()
        ratio = (base_y - y) / max_h
        return int(_clamp(round(ratio * 127.0), 1, 127))

    # ------------------------------------------------------------------ 控制器车道
    def _controller_target(self, kind: str) -> dict | None:
        if self.track is None:
            return None
        total = float(self.project.total_beats) if self.project is not None else 0.0
        if kind == "bend":
            note = self.selected_note
            if note is not None and self.track is not None and note in self.track.notes:
                return {
                    "kind": "bend",
                    "points": note.bend_points,
                    "offset": float(note.start),
                    "lo": -performance.BEND_MAX_SEMITONES,
                    "hi": performance.BEND_MAX_SEMITONES,
                    "max_x": max(0.05, float(note.length)),
                    "note": note,
                }
            return {
                "kind": "bend",
                "points": self.track.bend_curve,
                "offset": 0.0,
                "lo": -performance.BEND_MAX_SEMITONES,
                "hi": performance.BEND_MAX_SEMITONES,
                "max_x": total,
                "note": None,
            }
        return {
            "kind": "mod",
            "points": self.track.mod_curve,
            "offset": 0.0,
            "lo": 0.0,
            "hi": performance.MOD_MAX,
            "max_x": total,
            "note": None,
        }

    def controller_points(self, kind: str) -> list[list[float]]:
        target = self._controller_target(kind) if kind in CTRL_LANE_KINDS else None
        return target["points"] if target is not None else []

    def controller_value_to_y(self, kind: str, value: float) -> float:
        lane = self.controller_lane_rect(kind)
        if lane is None:
            return 0.0
        top = lane.top() + CTRL_LANE_PAD
        bottom = lane.bottom() - CTRL_LANE_PAD
        lo, hi = (-performance.BEND_MAX_SEMITONES, performance.BEND_MAX_SEMITONES) if kind == "bend" else (0.0, performance.MOD_MAX)
        ratio = _clamp((float(value) - lo) / (hi - lo), 0.0, 1.0)
        return bottom - ratio * (bottom - top)

    def controller_y_to_value(self, kind: str, y: float) -> float:
        lane = self.controller_lane_rect(kind)
        if lane is None:
            return 0.0
        top = lane.top() + CTRL_LANE_PAD
        bottom = lane.bottom() - CTRL_LANE_PAD
        ratio = _clamp((bottom - y) / max(1.0, bottom - top), 0.0, 1.0)
        if kind == "bend":
            lo, hi = -performance.BEND_MAX_SEMITONES, performance.BEND_MAX_SEMITONES
            return round((lo + ratio * (hi - lo)) * 20.0) / 20.0
        return float(int(round(ratio * performance.MOD_MAX)))

    def _controller_point_at(self, kind: str, x: float, y: float):
        target = self._controller_target(kind)
        if target is None or self.controller_lane_rect(kind) is None:
            return None
        best = None
        for i, pt in enumerate(target["points"]):
            px = self._beat_to_x(target["offset"] + float(pt[0]))
            py = self.controller_value_to_y(kind, float(pt[1]))
            if abs(px - x) <= 7.0 and abs(py - y) <= 8.0:
                dist = abs(px - x) + abs(py - y)
                if best is None or dist < best[0]:
                    best = (dist, i)
        if best is None:
            return None
        return best[1], target

    def _in_controller_lane(self, kind: str, x: float, y: float) -> bool:
        lane = self.controller_lane_rect(kind)
        return lane is not None and lane.contains(x, y)

    def _controller_press(self, kind: str, x: float, y: float) -> None:
        target = self._controller_target(kind)
        if target is None:
            return
        hit = self._controller_point_at(kind, x, y)
        orig = [[float(p[0]), float(p[1])] for p in target["points"]]
        if hit is not None:
            index, target = hit
            point = target["points"][index]
            self._drag = {
                "mode": "controller", "kind": kind, "target": target, "point": point,
                "orig_points": orig, "changed": False,
            }
            self.update()
            return
        stored_x = self._x_to_beat(x) - float(target["offset"])
        if self.snap > 0:
            stored_x = round(stored_x / self.snap) * self.snap
        stored_x = _clamp(stored_x, 0.0, float(target["max_x"]))
        value = self.controller_y_to_value(kind, y)
        point = None
        for p in target["points"]:
            if abs(float(p[0]) - stored_x) < 1e-3:
                point = p
                break
        if point is None:
            point = [round(float(stored_x), 4), float(value)]
            target["points"].append(point)
        point[1] = round(float(value), 4) if kind == "bend" else float(value)
        target["points"].sort(key=lambda q: float(q[0]))
        self._drag = {
            "mode": "controller", "kind": kind, "target": target, "point": point,
            "orig_points": orig, "changed": True,
        }
        self.update()

    # ------------------------------------------------------------------ 缩放
    def zoom_in(self) -> None:
        self._set_zoom(self._zoom_idx + 1)

    def zoom_out(self) -> None:
        self._set_zoom(self._zoom_idx - 1)

    def _set_zoom(self, idx: int) -> None:
        idx = max(0, min(len(ZOOM_LEVELS) - 1, idx))
        if idx == self._zoom_idx:
            return
        vw, _ = self._viewport()
        center_beat = (self._scroll_x + vw / 2.0) / self.px_per_beat
        self._zoom_idx = idx
        self._sync_ranges()
        new_x = int(round(center_beat * self.px_per_beat - vw / 2.0))
        self._scroll_x = max(0, min(new_x, self.hbar.maximum()))
        self.hbar.blockSignals(True)
        self.hbar.setValue(self._scroll_x)
        self.hbar.blockSignals(False)
        self.update()

    # ------------------------------------------------------------------ 播放头
    def set_playhead(self, beat: float) -> None:
        old_x = self._beat_to_x(self._playhead)
        self._playhead = float(beat)
        new_x = self._beat_to_x(self._playhead)
        if abs(old_x - new_x) < 0.5:
            return
        for x in (old_x, new_x):
            rx = int(x) - 4
            if rx + 12 >= KEYBOARD_W and rx < self.width():
                self.update(rx, 0, 12, self.height())

    def ensure_beat_visible(self, beat: float) -> None:
        vw, _ = self._viewport()
        x = beat * self.px_per_beat - self._scroll_x
        if x < 0 or x > vw - 30:
            new_x = int(round(beat * self.px_per_beat - vw * 0.15))
            new_x = max(0, min(new_x, self.hbar.maximum()))
            if new_x != self._scroll_x:
                self.hbar.setValue(new_x)

    def focus_content(self) -> None:
        """滚到本轨内容：水平对齐首个音符，垂直居中音高范围。"""
        if self.project is None or self.track is None or not self.track.notes:
            return
        notes = self.track.notes
        first = max(0.0, min(float(n.start) for n in notes))
        lo = min(int(n.pitch) for n in notes)
        hi = max(int(n.pitch) for n in notes)
        vw, vh = self._viewport()
        target_x = max(0, min(int(round(first * self.px_per_beat - vw * 0.15)), self.hbar.maximum()))
        if target_x != self._scroll_x:
            self.hbar.setValue(target_x)
        mid = (lo + hi) / 2.0
        target_y = max(0, min(int(round((MIDI_MAX - mid) * ROW_H - vh / 2.0)), self.vbar.maximum()))
        if target_y != self._scroll_y:
            self.vbar.setValue(target_y)

    def retranslate(self) -> None:
        self.update()

    # ------------------------------------------------------------------ 绘制
    def paintEvent(self, event) -> None:
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(theme.PANEL_BG))
        if self.project is None or self.track is None:
            p.setPen(QColor(theme.RULER_TEXT))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, t("没有选中的轨道"))
            p.end()
            return
        sb = self._sb_extent()
        vw, vh = self._viewport()
        total_beats = self.project.total_beats
        ppb = self.px_per_beat
        bar_start_cells = {
            int(round(self.project.bar_start_beat(bar) / 0.25))
            for bar in range(self.project.bars + 1)
        }
        beat_cells: set[int] = set()
        for bar in range(self.project.bars):
            sig = self.project.signature_at_bar(bar)
            num, den = int(sig[0]), int(sig[1])
            if not is_valid_time_signature(num, den):
                num, den = 4, 4
            unit = time_signature_beat_unit(num, den)
            start = self.project.bar_start_beat(bar)
            for k in range(num):
                beat_cells.add(int(round((start + k * unit) / 0.25)))
        idx0 = max(0, int(self._scroll_y // ROW_H))
        idx1 = min(N_PITCHES - 1, int((self._scroll_y + vh) // ROW_H))

        # ---------- 内容区 ----------
        p.save()
        p.setClipRect(QRectF(KEYBOARD_W, RULER_H, vw, vh))
        for idx in range(idx0, idx1 + 1):
            pitch = MIDI_MAX - idx
            y = RULER_H + idx * ROW_H - self._scroll_y
            if pitch % 12 in BLACK_PCS:
                p.fillRect(KEYBOARD_W, int(y), vw, ROW_H, QColor(theme.ROW_BLACK))
            else:
                p.fillRect(KEYBOARD_W, int(y), vw, ROW_H, QColor(theme.ROW_WHITE))
            if not self.pitch_in_scale(pitch):
                dim = QColor(theme.ROW_SCALE_DIM)
                dim.setAlpha(70)
                p.fillRect(KEYBOARD_W, int(y), vw, ROW_H, dim)
            line_color = theme.GRID_BEAT if pitch % 12 == 0 else theme.GRID_FINE
            p.setPen(QPen(QColor(line_color), 1))
            p.drawLine(KEYBOARD_W, int(y + ROW_H), KEYBOARD_W + vw, int(y + ROW_H))
        # 垂直网格线
        beat0 = max(0.0, self._x_to_beat(KEYBOARD_W))
        beat1 = min(total_beats, self._x_to_beat(KEYBOARD_W + vw))
        first_cell = int(math.floor(beat0 / 0.25))
        last_cell = int(math.ceil(beat1 / 0.25))
        for cell in range(first_cell, last_cell + 1):
            beat = cell * 0.25
            if beat > total_beats + 1e-9:
                break
            x = int(round(self._beat_to_x(beat)))
            if cell in bar_start_cells:
                p.setPen(QPen(QColor(theme.GRID_BAR), 1.6))
                p.drawLine(x, RULER_H, x, RULER_H + vh)
            elif cell in beat_cells:
                p.setPen(QPen(QColor(theme.GRID_BEAT), 1))
                p.drawLine(x, RULER_H, x, RULER_H + vh)
            else:
                p.setPen(QPen(QColor(theme.GRID_FINE), 1))
                p.drawLine(x, RULER_H, x, RULER_H + vh)
        # 音符
        lyric_font = QFont(self.font())
        lyric_font.setPixelSize(9)
        backing_font = QFont(lyric_font)
        backing_font.setItalic(True)
        for note in self.track.notes:
            nx = self._beat_to_x(note.start)
            nw = note.length * ppb
            if nx + nw < KEYBOARD_W or nx > KEYBOARD_W + vw:
                continue
            ny = self._pitch_to_y(note.pitch)
            if ny + ROW_H < RULER_H or ny > RULER_H + vh:
                continue
            rect = QRectF(nx, ny + 1.0, max(nw - 1.0, 3.0), ROW_H - 2.0)
            selected = note in self._selected
            if selected:
                p.setPen(QPen(QColor(theme.NOTE_SELECTED_BORDER), 2))
                p.setBrush(QColor(theme.NOTE_SELECTED_BG))
            else:
                p.setPen(QPen(QColor(theme.NOTE_BORDER), 1))
                p.setBrush(QColor(theme.NOTE_BG))
            p.drawRoundedRect(rect, 3, 3)
            if note.lyric:
                backing = lyric_is_background(note.lyric)
                p.setFont(backing_font if backing else lyric_font)
                if backing:
                    text_color = QColor(theme.NOTE_TEXT)
                    text_color.setAlpha(190)
                    p.setPen(text_color)
                else:
                    p.setPen(QColor(theme.NOTE_TEXT))
                p.drawText(rect.adjusted(3.0, 0.0, 8.0, 0.0),
                           int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), note.lyric)
        # 空轨道引导提示
        if not self.track.notes:
            cx = KEYBOARD_W + vw / 2.0
            cy = RULER_H + vh / 2.0
            hint_font = QFont(self.font())
            hint_font.setPixelSize(15)
            p.setFont(hint_font)
            p.setPen(QColor(theme.EMPTY_HINT))
            p.drawText(QRectF(KEYBOARD_W, cy - 36, vw, 24), Qt.AlignmentFlag.AlignCenter, t(EMPTY_HINT))
            sub_font = QFont(self.font())
            sub_font.setPixelSize(11)
            p.setFont(sub_font)
            p.setPen(QColor(theme.EMPTY_HINT_SUB))
            p.drawText(QRectF(KEYBOARD_W, cy - 10, vw, 20), Qt.AlignmentFlag.AlignCenter, t(EMPTY_HINT_SUB))
        # 框选矩形
        d = self._drag
        if d is not None and d["mode"] == "marquee":
            mx0, mx1 = sorted((d["x0"], d["x1"]))
            my0, my1 = sorted((d["y0"], d["y1"]))
            p.setPen(QPen(QColor(theme.MARQUEE_BORDER), 1, Qt.PenStyle.DashLine))
            fill = QColor(theme.MARQUEE_FILL)
            fill.setAlpha(40)
            p.setBrush(fill)
            p.drawRect(QRectF(mx0, my0, mx1 - mx0, my1 - my0))
        # 播放头（内容区）
        px = self._beat_to_x(self._playhead)
        if KEYBOARD_W <= px <= KEYBOARD_W + vw:
            p.setPen(QPen(QColor(theme.PLAYHEAD), 2))
            p.drawLine(int(px), RULER_H, int(px), RULER_H + vh)
        p.restore()

        # ---------- 时间标尺 ----------
        p.fillRect(KEYBOARD_W, 0, vw, RULER_H, QColor(theme.RULER_BG))
        p.setPen(QPen(QColor(theme.TRACK_BORDER), 1))
        p.drawLine(KEYBOARD_W, RULER_H, KEYBOARD_W + vw, RULER_H)
        font = QFont(self.font())
        font.setPixelSize(11)
        font.setBold(True)
        p.setFont(font)
        prev_sig = None
        for bar in range(self.project.bars + 1):
            beat = self.project.bar_start_beat(bar)
            sig = self.project.signature_at_bar(min(bar, self.project.bars - 1))
            x = int(round(self._beat_to_x(beat)))
            if x < KEYBOARD_W - 30 or x > KEYBOARD_W + vw + 1:
                continue
            if bar < self.project.bars:
                p.setPen(QPen(QColor(theme.GRID_BAR), 1))
                p.drawLine(x, RULER_H - 7, x, RULER_H)
                p.setPen(QColor(theme.RULER_TEXT))
                p.drawText(x + 5, 14, str(bar + 1))
                if sig != prev_sig and (bar == 0 or sig != self.project.signature_at_bar(0)):
                    sig_font = QFont(font)
                    sig_font.setPixelSize(10)
                    p.setFont(sig_font)
                    p.drawText(x + 5, 25, f"{sig[0]}/{sig[1]}")
                    p.setFont(font)
                prev_sig = sig
                num, den = int(sig[0]), int(sig[1])
                if not is_valid_time_signature(num, den):
                    num, den = 4, 4
                unit = time_signature_beat_unit(num, den)
                for k in range(1, num):
                    bx = int(round(self._beat_to_x(beat + k * unit)))
                    if KEYBOARD_W <= bx <= KEYBOARD_W + vw:
                        p.setPen(QPen(QColor(theme.GRID_BEAT), 1))
                        p.drawLine(bx, RULER_H - 4, bx, RULER_H)
        if KEYBOARD_W <= px <= KEYBOARD_W + vw:
            p.setPen(QPen(QColor(theme.PLAYHEAD), 2))
            p.drawLine(int(px), 0, int(px), RULER_H)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.PLAYHEAD))
            p.drawPolygon([QPointF(px - 5, RULER_H), QPointF(px + 5, RULER_H), QPointF(px, RULER_H - 8)])

        # ---------- 左侧音高标尺 ----------
        label_font = QFont(self.font())
        label_font.setPixelSize(10)
        p.setFont(label_font)
        p.fillRect(0, RULER_H, KEYBOARD_W, vh, QColor(theme.PIANO_LABEL_BG))
        for idx in range(idx0, idx1 + 1):
            pitch = MIDI_MAX - idx
            y = RULER_H + idx * ROW_H - self._scroll_y
            is_black = pitch % 12 in BLACK_PCS
            p.fillRect(0, int(y), KEYBOARD_W - 1, ROW_H,
                       QColor(theme.PIANO_BLACK_KEY if is_black else theme.PIANO_WHITE_KEY))
            p.setPen(QPen(QColor(theme.PIANO_KEY_BORDER), 1))
            p.drawLine(0, int(y + ROW_H), KEYBOARD_W, int(y + ROW_H))
            if pitch % 12 == 0:
                p.setPen(QColor(theme.PIANO_OCTAVE_TEXT))
                p.drawText(QRectF(4, y, KEYBOARD_W - 8, ROW_H),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, note_name(pitch))
        p.setPen(QPen(QColor(theme.TRACK_BORDER), 1))
        p.drawLine(KEYBOARD_W - 1, 0, KEYBOARD_W - 1, h - sb)
        p.fillRect(0, 0, KEYBOARD_W, RULER_H, QColor(theme.RULER_BG))
        p.setPen(QPen(QColor(theme.TRACK_BORDER), 1))
        p.drawLine(0, RULER_H, KEYBOARD_W, RULER_H)

        # ---------- 底部力度条 ----------
        lane = self.velocity_lane_rect()
        if lane is not None:
            top = int(lane.top())
            p.fillRect(lane, QColor(theme.VELOCITY_LANE_BG))
            p.fillRect(QRectF(0, lane.top(), KEYBOARD_W, LANE_H), QColor(theme.RULER_BG))
            p.setPen(QPen(QColor(theme.TRACK_BORDER), 1))
            p.drawLine(KEYBOARD_W, top, KEYBOARD_W + vw, top)
            lane_font = QFont(self.font())
            lane_font.setPixelSize(11)
            lane_font.setBold(True)
            p.setFont(lane_font)
            p.setPen(QColor(theme.VELOCITY_LANE_TEXT))
            p.drawText(QRectF(0, lane.top(), KEYBOARD_W, LANE_H), Qt.AlignmentFlag.AlignCenter, t("力度"))
            p.save()
            p.setClipRect(lane)
            base_y, max_h = self._lane_values()
            for note in self.track.notes:
                nx = self._beat_to_x(note.start)
                nw = max(note.length * ppb, 3.0)
                if nx + nw < KEYBOARD_W or nx > KEYBOARD_W + vw:
                    continue
                bar_h = max(2.0, max_h * note.velocity / 127.0)
                rect = QRectF(nx, base_y - bar_h, max(nw - 1.0, 3.0), bar_h)
                selected = note in self._selected
                p.setPen(QPen(QColor(theme.NOTE_SELECTED_BG if selected else theme.NOTE_BORDER), 1))
                p.setBrush(QColor(theme.VELOCITY_BAR_SELECTED if selected else theme.VELOCITY_BAR))
                p.drawRect(rect)
            if KEYBOARD_W <= px <= KEYBOARD_W + vw:
                p.setPen(QPen(QColor(theme.PLAYHEAD), 2))
                p.drawLine(int(px), top, int(px), int(lane.bottom()))
            p.restore()

        # ---------- 控制器车道（弯音 / 调制，默认隐藏） ----------
        for kind in CTRL_LANE_KINDS:
            clane = self.controller_lane_rect(kind)
            if clane is None:
                continue
            target = self._controller_target(kind)
            ctop = int(clane.top())
            p.fillRect(clane, QColor(theme.CONTROLLER_LANE_BG))
            p.fillRect(QRectF(0, clane.top(), KEYBOARD_W, CTRL_LANE_H), QColor(theme.RULER_BG))
            p.setPen(QPen(QColor(theme.TRACK_BORDER), 1))
            p.drawLine(KEYBOARD_W, ctop, KEYBOARD_W + vw, ctop)
            lane_font = QFont(self.font())
            lane_font.setPixelSize(11)
            lane_font.setBold(True)
            p.setFont(lane_font)
            p.setPen(QColor(theme.CONTROLLER_LANE_TEXT))
            p.drawText(QRectF(0, clane.top(), KEYBOARD_W, CTRL_LANE_H), Qt.AlignmentFlag.AlignCenter, t(CTRL_LANE_LABELS[kind]))
            p.save()
            p.setClipRect(clane)
            mid_y = self.controller_value_to_y(kind, 0.0 if kind == "bend" else performance.MOD_MAX / 2.0)
            p.setPen(QPen(QColor(theme.CONTROLLER_GRID), 1, Qt.PenStyle.DashLine))
            p.drawLine(KEYBOARD_W, int(mid_y), KEYBOARD_W + vw, int(mid_y))
            if target is not None and target["points"]:
                color = QColor(theme.CONTROLLER_BEND if kind == "bend" else theme.CONTROLLER_MOD)
                coords: list[QPointF] = []
                for pt in target["points"]:
                    x_pt = self._beat_to_x(float(target["offset"]) + float(pt[0]))
                    y_pt = self.controller_value_to_y(kind, float(pt[1]))
                    coords.append(QPointF(x_pt, y_pt))
                if len(coords) > 1:
                    p.setPen(QPen(color, 2))
                    p.drawPolyline(coords)
                p.setPen(QPen(QColor(theme.CONTROLLER_POINT_BORDER), 1.2))
                p.setBrush(QColor(theme.CONTROLLER_POINT_FILL))
                for pt in coords:
                    p.drawEllipse(pt, 3.2, 3.2)
            if KEYBOARD_W <= px <= KEYBOARD_W + vw:
                p.setPen(QPen(QColor(theme.PLAYHEAD), 2))
                p.drawLine(int(px), ctop, int(px), int(clane.bottom()))
            p.restore()
        p.end()

    # ------------------------------------------------------------------ 命中测试
    def _note_at(self, x: float, y: float) -> Note | None:
        if self.track is None:
            return None
        pitch = self._y_to_pitch(y)
        if not (MIDI_MIN <= pitch <= MIDI_MAX):
            return None
        for note in reversed(self.track.notes):
            if note.pitch != pitch:
                continue
            nx = self._beat_to_x(note.start)
            nw = max(note.length * self.px_per_beat, 3.0)
            if nx <= x <= nx + nw + 1.0:
                return note
        return None

    def _notes_under_x(self, x: float) -> list[Note]:
        if self.track is None:
            return []
        result: list[Note] = []
        for note in self.track.notes:
            nx = self._beat_to_x(note.start)
            nw = max(note.length * self.px_per_beat, 3.0)
            if nx <= x <= nx + nw + 1.0:
                result.append(note)
        return result

    def _velocity_targets_at(self, x: float) -> list[Note]:
        under = self._notes_under_x(x)
        selected = [n for n in under if n in self._selected]
        return selected or under

    def _set_selection(self, notes, emit: bool = True) -> None:
        new = set(notes)
        if new == self._selected:
            return
        self._selected = new
        self.update()
        if emit:
            self.selectionChanged.emit()

    def _select(self, note: Note | None) -> None:
        self._set_selection({note} if note is not None else set())

    def _emit_notes_changed(self, kind: str | None = None) -> None:
        self.last_change_kind = kind
        self.notesChanged.emit()

    # ------------------------------------------------------------------ 编辑
    def delete_selected(self) -> bool:
        if not self._selected or self.track is None or self._drag is not None:
            return False
        removed = [n for n in self._selected if n in self.track.notes]
        if not removed:
            return False
        removed_ids = {id(n) for n in removed}
        self.track.notes = [n for n in self.track.notes if id(n) not in removed_ids]
        self._selected = set()
        self.update()
        self.selectionChanged.emit()
        self._emit_notes_changed()
        return True

    def select_all(self) -> bool:
        if self.track is None or self._drag is not None or not self.track.notes:
            return False
        self._set_selection(self.track.notes)
        return True

    def clear_selection(self) -> None:
        self._set_selection(set())

    def set_selected_velocity(self, velocity: int) -> bool:
        if self.track is None or self._drag is not None:
            return False
        velocity = int(_clamp(int(velocity), 1, 127))
        targets = [n for n in self._selected if n in self.track.notes]
        if not targets:
            return False
        changed = False
        for note in targets:
            if note.velocity != velocity:
                note.velocity = velocity
                changed = True
        if not changed:
            return False
        self.update()
        self._emit_notes_changed("velocity")
        return True

    def copy_selected(self) -> bool:
        if not self._selected:
            return False
        notes = sorted(self._selected, key=lambda n: (n.start, n.pitch))
        base = min(n.start for n in notes)
        self._clipboard = [self._note_payload(n, base) for n in notes]
        return True

    @staticmethod
    def _note_payload(note: Note, base: float) -> tuple:
        row = (
            int(note.pitch), round(float(note.start - base), 6), float(note.length),
            int(note.velocity), note.lyric,
        )
        if note.bend_points or note.mod_points:
            row = row + (
                [[float(p[0]), float(p[1])] for p in note.bend_points],
                [[float(p[0]), float(p[1])] for p in note.mod_points],
            )
        return row

    def cut_selected(self) -> bool:
        if not self._selected or self._drag is not None:
            return False
        if not self.copy_selected():
            return False
        return self.delete_selected()

    def _paste_payload(self, payload, base: float) -> list[Note]:
        if self.track is None or self.project is None or not payload:
            return []
        total = self.project.total_beats
        created: list[Note] = []
        for item in payload:
            pitch, rel, length, vel, lyric = item[:5]
            bend = item[5] if len(item) > 5 else []
            mod = item[6] if len(item) > 6 else []
            start = base + rel
            if start < 0.0:
                start = 0.0
            if start >= total - 1e-9:
                continue
            ln = min(float(length), total - start)
            if ln < 0.05:
                continue
            created.append(Note(pitch=int(pitch), start=round(start, 6), length=round(ln, 6),
                                velocity=int(vel), lyric=str(lyric or ""),
                                bend_points=[[float(p[0]), float(p[1])] for p in bend],
                                mod_points=[[float(p[0]), float(p[1])] for p in mod]))
        if not created:
            return []
        self.track.notes.extend(created)
        self._selected = set(created)
        self.update()
        self.selectionChanged.emit()
        self._emit_notes_changed()
        return created

    def paste_at(self, beat: float) -> list[Note]:
        if not self._clipboard or self._drag is not None:
            return []
        base = max(0.0, self._snap_beat(float(beat), floor=True))
        return self._paste_payload(self._clipboard, base)

    def duplicate_selected(self) -> bool:
        if not self._selected or self._drag is not None or self.track is None:
            return False
        notes = sorted(self._selected, key=lambda n: (n.start, n.pitch))
        base = min(n.start for n in notes)
        payload = [self._note_payload(n, base) for n in notes]
        end = round(max(n.start + n.length for n in notes), 6)
        return bool(self._paste_payload(payload, end))

    def _cancel_drag(self) -> None:
        d = self._drag
        self._drag = None
        if not d:
            return
        mode = d["mode"]
        if mode == "create":
            note: Note = d["note"]
            if self.track is not None and note in self.track.notes:
                self.track.notes = [n for n in self.track.notes if n is not note]
            self._selected.discard(note)
            self.selectionChanged.emit()
        elif mode == "resize":
            note = d["note"]
            note.start = d["orig_start"]
            note.length = d["orig_length"]
            note.pitch = d["orig_pitch"]
        elif mode == "move":
            for note, orig_start, orig_pitch in d["notes"]:
                note.start = orig_start
                note.pitch = orig_pitch
        elif mode == "velocity":
            for note in d["notes"]:
                orig = d["orig"].get(id(note))
                if orig is not None:
                    note.velocity = orig
        elif mode == "controller":
            target = d.get("target")
            if target is not None and "orig_points" in d:
                target["points"][:] = [[float(p[0]), float(p[1])] for p in d["orig_points"]]
        elif mode == "marquee":
            self._set_selection(d["base"])
        self.update()

    # ------------------------------------------------------------------ 鼠标
    def _in_velocity_lane(self, x: float, y: float) -> bool:
        lane = self.velocity_lane_rect()
        return lane is not None and lane.contains(x, y)

    def mousePressEvent(self, event) -> None:
        if self.project is None or self.track is None:
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.setFocus()
        x, y = event.position().x(), event.position().y()
        snap = self.snap
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if y < RULER_H and x >= KEYBOARD_W:
            self._scrubbing = True
            self.playheadRequested.emit(self._ruler_beat(x))
            return
        if self._in_velocity_lane(x, y):
            if x < KEYBOARD_W:
                return
            targets = self._velocity_targets_at(x)
            if targets:
                self._drag = {
                    "mode": "velocity",
                    "notes": targets,
                    "orig": {id(n): n.velocity for n in targets},
                    "changed": False,
                }
                vel = self._y_to_velocity(y)
                changed = False
                for note in targets:
                    if note.velocity != vel:
                        note.velocity = vel
                        changed = True
                self._drag["changed"] = changed
                self.update()
            return
        for kind in CTRL_LANE_KINDS:
            if self._in_controller_lane(kind, x, y):
                if x >= KEYBOARD_W:
                    self._controller_press(kind, x, y)
                return
        if x < KEYBOARD_W and y >= RULER_H:
            pitch = self._y_to_pitch(y)
            if MIDI_MIN <= pitch <= MIDI_MAX:
                self.previewRequested.emit(pitch, 100)
            return
        if x < KEYBOARD_W or y < RULER_H:
            return
        _, vh = self._viewport()
        if y > RULER_H + vh:
            return
        if shift:
            existing = self._note_at(x, y)
            if existing is not None:
                if existing in self._selected:
                    self._selected.discard(existing)
                    self.update()
                    self.selectionChanged.emit()
                else:
                    self._selected.add(existing)
                    self.previewRequested.emit(existing.pitch, existing.velocity)
                    self.update()
                    self.selectionChanged.emit()
                return
            self._drag = {
                "mode": "marquee",
                "x0": x, "y0": y, "x1": x, "y1": y,
                "base": set(self._selected),
            }
            self.update()
            return
        existing = self._note_at(x, y)
        if existing is not None:
            if existing not in self._selected:
                self._select(existing)
            self.previewRequested.emit(existing.pitch, existing.velocity)
            nx = self._beat_to_x(existing.start)
            nw = existing.length * self.px_per_beat
            if len(self._selected) == 1 and nw >= MIN_RESIZE_PX and x >= nx + nw - EDGE_PX:
                self._drag = {
                    "mode": "resize",
                    "note": existing,
                    "orig_start": existing.start,
                    "orig_length": existing.length,
                    "orig_pitch": existing.pitch,
                    "changed": False,
                }
            else:
                targets = list(self._selected)
                self._drag = {
                    "mode": "move",
                    "notes": [(n, n.start, n.pitch) for n in targets],
                    "primary": existing,
                    "press_beat": self._x_to_beat(x),
                    "press_pitch": self._y_to_pitch(y),
                    "last_preview_pitch": existing.pitch,
                    "changed": False,
                }
            self.update()
            return
        pitch = self._y_to_pitch(y)
        if not (MIDI_MIN <= pitch <= MIDI_MAX):
            return
        total = self.project.total_beats
        start = max(0.0, math.floor(self._x_to_beat(x) / snap) * snap)
        if start >= total - 1e-9:
            return
        note = Note(pitch=pitch, start=start, length=min(snap, total - start), velocity=100)
        self.track.notes.append(note)
        self._select(note)
        self.previewRequested.emit(note.pitch, note.velocity)
        self._drag = {
            "mode": "create",
            "note": note,
            "orig_start": note.start,
            "orig_length": note.length,
            "orig_pitch": note.pitch,
            "changed": True,
        }
        self.update()

    def mouseMoveEvent(self, event) -> None:
        if self.project is None or self.track is None:
            return
        x, y = event.position().x(), event.position().y()
        if self._scrubbing:
            self.playheadRequested.emit(self._ruler_beat(x))
            return
        d = self._drag
        if d is None:
            self._update_cursor(x, y)
            return
        snap = self.snap
        total = self.project.total_beats
        cur_beat = self._x_to_beat(x)
        mode = d["mode"]
        if mode == "create":
            note = d["note"]
            end = (math.floor(cur_beat / snap) + 1) * snap
            new_len = max(snap, end - note.start)
            new_len = min(new_len, max(snap, total - note.start))
            if abs(new_len - note.length) > 1e-9:
                note.length = new_len
                d["changed"] = True
                self.update()
        elif mode == "resize":
            note = d["note"]
            steps = round((cur_beat - note.start) / snap)
            new_len = max(1, steps) * snap
            new_len = min(new_len, max(snap, total - note.start))
            if abs(new_len - note.length) > 1e-9:
                note.length = new_len
                d["changed"] = True
                self.update()
        elif mode == "move":
            infos = d["notes"]
            cells = round((cur_beat - d["press_beat"]) / snap)
            delta_b = cells * snap
            min_start = min(s for _, s, _p in infos)
            max_end = max(s + n.length for n, s, _p in infos)
            delta_b = _clamp(delta_b, -min_start, max(0.0, total - max_end))
            cur_pitch = self._y_to_pitch(y)
            delta_p = cur_pitch - d["press_pitch"]
            min_p = min(p for _, _s, p in infos)
            max_p = max(p for _, _s, p in infos)
            delta_p = int(_clamp(delta_p, MIDI_MIN - min_p, MIDI_MAX - max_p))
            changed = False
            for note, orig_start, orig_pitch in infos:
                new_start = orig_start + delta_b
                new_pitch = orig_pitch + delta_p
                if abs(new_start - note.start) > 1e-9:
                    note.start = new_start
                    changed = True
                if new_pitch != note.pitch:
                    note.pitch = new_pitch
                    changed = True
            if changed:
                d["changed"] = True
                self.update()
            primary: Note = d["primary"]
            if primary.pitch != d["last_preview_pitch"]:
                d["last_preview_pitch"] = primary.pitch
                self.previewRequested.emit(primary.pitch, primary.velocity)
        elif mode == "velocity":
            vel = self._y_to_velocity(y)
            changed = False
            for note in d["notes"]:
                if note.velocity != vel:
                    note.velocity = vel
                    changed = True
            if changed:
                d["changed"] = True
                self.update()
        elif mode == "controller":
            target = d["target"]
            point = d["point"]
            stored_x = cur_beat - float(target["offset"])
            if snap > 0:
                stored_x = round(stored_x / snap) * snap
            stored_x = _clamp(stored_x, 0.0, float(target["max_x"]))
            value = self.controller_y_to_value(d["kind"], y)
            new_x = round(float(stored_x), 4)
            new_y = round(float(value), 4) if d["kind"] == "bend" else float(value)
            if abs(float(point[0]) - new_x) > 1e-5 or abs(float(point[1]) - new_y) > 1e-5:
                point[0] = new_x
                point[1] = new_y
                target["points"].sort(key=lambda q: float(q[0]))
                d["changed"] = True
                self.update()
        elif mode == "marquee":
            # 框选起点限制在内容区内
            d["x1"], d["y1"] = x, y
            mx0, mx1 = sorted((d["x0"], x))
            my0, my1 = sorted((d["y0"], y))
            new = set(d["base"])
            for note in self.track.notes:
                nx = self._beat_to_x(note.start)
                nw = max(note.length * self.px_per_beat, 3.0)
                ny = self._pitch_to_y(note.pitch)
                if nx <= mx1 and nx + nw >= mx0 and ny + ROW_H >= my0 and ny <= my1:
                    new.add(note)
            if new != self._selected:
                self._selected = new
                self.selectionChanged.emit()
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
            mode = d.get("mode")
            self._emit_notes_changed("velocity" if mode == "velocity" else ("controller" if mode == "controller" else None))
        self.update()

    def mouseDoubleClickEvent(self, event) -> None:
        # 空白处双击等同普通单击（创建音符）；音符上双击不处理
        self.mousePressEvent(event)

    def contextMenuEvent(self, event) -> None:
        if self.project is None or self.track is None:
            return
        for kind in CTRL_LANE_KINDS:
            if self._in_controller_lane(kind, event.pos().x(), event.pos().y()):
                hit = self._controller_point_at(kind, event.pos().x(), event.pos().y())
                if hit is not None:
                    index, target = hit
                    menu = QMenu(self)
                    act_remove = menu.addAction(t("删除控制点"))
                    if menu.exec(event.globalPos()) == act_remove and index < len(target["points"]):
                        del target["points"][index]
                        self.update()
                        self._emit_notes_changed("controller")
                return
        note = self._note_at(event.pos().x(), event.pos().y())
        if note is None:
            return
        if note not in self._selected:
            self._select(note)
        self.update()
        count = len(self._selected)
        menu = QMenu(self)
        act_lyrics = menu.addAction(t("编辑歌词…"))
        menu.addSeparator()
        act_delete = menu.addAction(
            t("删除所选 ({count})", count=count) if count > 1 else t("删除音符")
        )
        vel_menu = menu.addMenu(t("力度"))
        vel_actions: dict[object, int] = {}
        for preset, label in VELOCITY_PRESETS:
            act = vel_menu.addAction(label)
            vel_actions[act] = preset
        chosen = menu.exec(event.globalPos())
        if chosen == act_delete:
            self.delete_selected()
        elif chosen == act_lyrics:
            self.lyricsRequested.emit()
        elif chosen in vel_actions:
            self.set_selected_velocity(vel_actions[chosen])

    def wheelEvent(self, event) -> None:
        dy = event.angleDelta().y()
        dx = event.angleDelta().x()
        mods = event.modifiers()
        if mods & Qt.KeyboardModifier.ControlModifier:
            if dy > 0:
                self.zoom_in()
            elif dy < 0:
                self.zoom_out()
            event.accept()
            return
        if (mods & Qt.KeyboardModifier.ShiftModifier) and dx == 0:
            dx, dy = dy, 0
        if dx:
            self.hbar.setValue(self.hbar.value() - dx)
        if dy:
            self.vbar.setValue(self.vbar.value() - dy)
        event.accept()

    def _ruler_beat(self, x: float) -> float:
        beat = self._clamp_beat(self._x_to_beat(x))
        return min(self._clamp_beat(self._snap_beat(beat)), self.project.total_beats)

    def _update_cursor(self, x: float, y: float) -> None:
        if y < RULER_H:
            self.setCursor(
                Qt.CursorShape.PointingHandCursor if x >= KEYBOARD_W else Qt.CursorShape.ArrowCursor
            )
            return
        if self._in_velocity_lane(x, y):
            self.setCursor(Qt.CursorShape.PointingHandCursor if x >= KEYBOARD_W else Qt.CursorShape.ArrowCursor)
            return
        for kind in CTRL_LANE_KINDS:
            if self._in_controller_lane(kind, x, y):
                self.setCursor(Qt.CursorShape.PointingHandCursor if x >= KEYBOARD_W else Qt.CursorShape.ArrowCursor)
                return
        if x < KEYBOARD_W:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            return
        note = self._note_at(x, y)
        if note is not None:
            nx = self._beat_to_x(note.start)
            nw = max(note.length * self.px_per_beat, 3.0)
            if len(self._selected) == 1 and nw >= MIN_RESIZE_PX and x >= nx + nw - EDGE_PX:
                self.setCursor(Qt.CursorShape.SizeHorCursor)
            else:
                self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.setCursor(Qt.CursorShape.CrossCursor)

    # ------------------------------------------------------------------ 键盘
    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key == Qt.Key.Key_Escape:
            if self._drag is not None:
                self._cancel_drag()
            elif self._selected:
                self._set_selection(set())
            event.accept()
            return
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            if self.delete_selected():
                event.accept()
                return
        super().keyPressEvent(event)
