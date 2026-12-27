"""自动化曲线编辑器：参数选择、线性 / 保持插值、网格吸附、节点添加 / 拖动 / 删除。"""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ..i18n import t
from ..model import (
    AUTOMATION_MODES,
    AUTOMATION_PARAMS,
    AUTOMATION_SPECS,
    BEZIER_HANDLE_RANGE,
    DEFAULT_BEZIER,
    MASTER_AUTOMATION_PARAMS,
    bezier_curve_y,
    get_lane,
    is_valid_time_signature,
    time_signature_beat_unit,
)
from . import theme
from .widgets import ComboBox

SNAP_OPTIONS: list[tuple[str, float]] = [
    ("无吸附", 0.0),
    ("1/4", 1.0),
    ("1/8", 0.5),
    ("1/16", 0.25),
    ("1/32", 0.125),
]
PAD_LEFT = 48.0
PAD_RIGHT = 12.0
PAD_TOP = 10.0
PAD_BOTTOM = 22.0
HIT_RADIUS = 7.0


def format_value(param: str, value: float) -> str:
    if param in ("volume", "master_volume", "effect_mix"):
        return f"{value * 100:.0f}%"
    if param == "pan":
        return f"{value:+.2f}"
    if param == "comp.threshold":
        return f"{value:.1f} dB"
    return f"{value:+.1f} dB"


class AutomationCanvas(QWidget):
    """自动化曲线画布：网格、曲线、节点与播放头。"""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("automationCanvas")
        self.param = "volume"
        self.mode = "linear"
        self.points: list[list[float]] = []
        self.beziers: list[list[float]] = []
        self.snap = 0.25
        self.total_beats = 32.0
        self.playhead = 0.0
        self.selected = -1
        self._drag = -1
        self._bezier_drag: tuple[int, int] | None = None
        self.bar_starts: list[float] | None = None
        self.beat_marks: list[float] | None = None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(False)
        self.setMinimumHeight(160)

    # ---------------- 数据 ----------------
    def _spec(self) -> tuple[str, str, float, float, float]:
        return AUTOMATION_SPECS.get(self.param, AUTOMATION_SPECS["volume"])

    @staticmethod
    def _make_beziers(raw, count: int) -> list[list[float]]:
        result: list[list[float]] = []
        items = raw if isinstance(raw, (list, tuple)) else []
        lo, hi = BEZIER_HANDLE_RANGE
        for i in range(max(0, int(count))):
            pair = items[i] if i < len(items) else None
            if isinstance(pair, (list, tuple)) and len(pair) >= 2:
                try:
                    h1, h2 = float(pair[0]), float(pair[1])
                except (TypeError, ValueError):
                    h1, h2 = DEFAULT_BEZIER
            else:
                h1, h2 = DEFAULT_BEZIER
            if not math.isfinite(h1):
                h1 = DEFAULT_BEZIER[0]
            if not math.isfinite(h2):
                h2 = DEFAULT_BEZIER[1]
            result.append([round(max(lo, min(hi, h1)), 4), round(max(lo, min(hi, h2)), 4)])
        return result

    @staticmethod
    def _remap_beziers(old_pts, old_bez, new_pts) -> list[list[float]]:
        old_map: dict[tuple[int, int], list[float]] = {}
        for i in range(max(0, len(old_pts) - 1)):
            pair = old_bez[i] if i < len(old_bez) else list(DEFAULT_BEZIER)
            old_map[(id(old_pts[i]), id(old_pts[i + 1]))] = list(pair)
        result: list[list[float]] = []
        for i in range(max(0, len(new_pts) - 1)):
            result.append(list(old_map.get((id(new_pts[i]), id(new_pts[i + 1])), DEFAULT_BEZIER)))
        return result

    def set_data(
        self,
        param: str,
        points,
        mode: str,
        total_beats: float,
        beziers=None,
        bar_starts: list[float] | None = None,
        beat_marks: list[float] | None = None,
    ) -> None:
        self.param = param if param in AUTOMATION_SPECS else "volume"
        self.mode = mode if mode in AUTOMATION_MODES else "linear"
        self.points = [[round(float(b), 4), round(float(v), 4)] for b, v in points]
        self.beziers = self._make_beziers(beziers, max(0, len(self.points) - 1))
        self.total_beats = max(1.0, float(total_beats))
        self.bar_starts = [float(b) for b in bar_starts] if bar_starts else None
        self.beat_marks = [float(b) for b in beat_marks] if beat_marks is not None else None
        self.selected = -1
        self._drag = -1
        self._bezier_drag = None
        self.update()

    def beziers_data(self) -> list[list[float]]:
        return [list(p) for p in self._make_beziers(self.beziers, max(0, len(self.points) - 1))]

    def set_param(self, param: str) -> None:
        if param in AUTOMATION_SPECS:
            self.param = param
            self.update()

    def set_mode(self, mode: str) -> None:
        if mode in AUTOMATION_MODES and mode != self.mode:
            self.mode = mode
            self.update()

    def set_snap(self, snap: float) -> None:
        self.snap = max(0.0, float(snap))

    def set_playhead(self, beats: float) -> None:
        self.playhead = float(beats)
        self.update()

    # ---------------- 坐标换算 ----------------
    def plot_rect(self) -> QRectF:
        w = max(10.0, self.width() - PAD_LEFT - PAD_RIGHT)
        h = max(10.0, self.height() - PAD_TOP - PAD_BOTTOM)
        return QRectF(PAD_LEFT, PAD_TOP, w, h)

    def pos_for(self, beat: float, value: float) -> QPointF:
        _key, _label, lo, hi, _default = self._spec()
        r = self.plot_rect()
        fx = max(0.0, min(1.0, float(beat) / self.total_beats))
        fy = max(0.0, min(1.0, (float(value) - lo) / (hi - lo))) if hi > lo else 0.0
        return QPointF(r.left() + fx * r.width(), r.bottom() - fy * r.height())

    def beat_value_at(self, pos: QPointF) -> tuple[float, float]:
        _key, _label, lo, hi, _default = self._spec()
        r = self.plot_rect()
        fx = max(0.0, min(1.0, (pos.x() - r.left()) / r.width()))
        fy = max(0.0, min(1.0, (r.bottom() - pos.y()) / r.height()))
        return fx * self.total_beats, lo + fy * (hi - lo)

    def snap_beat(self, beat: float) -> float:
        beat = max(0.0, min(self.total_beats, float(beat)))
        if self.snap > 0:
            beat = round(beat / self.snap) * self.snap
        return round(max(0.0, min(self.total_beats, beat)), 4)

    def _clamp_value(self, value: float) -> float:
        _key, _label, lo, hi, _default = self._spec()
        value = max(lo, min(hi, float(value)))
        if not math.isfinite(value):
            value = _default
        return round(value, 4)

    def point_at(self, pos: QPointF) -> int:
        best = -1
        best_d = HIT_RADIUS
        for i, (b, v) in enumerate(self.points):
            p = self.pos_for(b, v)
            d = math.hypot(p.x() - pos.x(), p.y() - pos.y())
            if d <= best_d:
                best = i
                best_d = d
        return best

    def bezier_handles(self) -> list[tuple[int, int, QPointF]]:
        """当前贝塞尔模式下每段的两个控制柄位置 (段序号, 0/1, 画布坐标)。"""
        result: list[tuple[int, int, QPointF]] = []
        if self.mode != "bezier" or len(self.points) < 2:
            return result
        curves = self._make_beziers(self.beziers, len(self.points) - 1)
        for i in range(len(self.points) - 1):
            b0, v0 = self.points[i]
            b1, v1 = self.points[i + 1]
            h1, h2 = curves[i]
            result.append((i, 0, self.pos_for(b0 + (b1 - b0) / 3.0, v0 + (v1 - v0) * h1)))
            result.append((i, 1, self.pos_for(b0 + (b1 - b0) * 2.0 / 3.0, v0 + (v1 - v0) * h2)))
        return result

    def bezier_handle_at(self, pos: QPointF) -> tuple[int, int] | None:
        best: tuple[int, int] | None = None
        best_d = HIT_RADIUS
        for seg, which, pt in self.bezier_handles():
            d = math.hypot(pt.x() - pos.x(), pt.y() - pos.y())
            if d <= best_d:
                best = (seg, which)
                best_d = d
        return best

    def set_bezier_handle(self, seg: int, which: int, h: float, *, emit: bool = True) -> bool:
        if not (0 <= seg < len(self.points) - 1) or which not in (0, 1):
            return False
        curves = self._make_beziers(self.beziers, len(self.points) - 1)
        lo, hi = BEZIER_HANDLE_RANGE
        if not math.isfinite(float(h)):
            return False
        value = round(max(lo, min(hi, float(h))), 4)
        if abs(curves[seg][which] - value) < 1e-9:
            return False
        curves[seg][which] = value
        self.beziers = curves
        self.update()
        if emit:
            self.changed.emit()
        return True

    # ---------------- 节点编辑（程序接口） ----------------
    def select_point(self, index: int) -> None:
        self.selected = index if 0 <= index < len(self.points) else -1
        self.update()

    def add_point(self, beat: float, value: float, *, emit: bool = True) -> int:
        beat = self.snap_beat(beat)
        value = self._clamp_value(value)
        for i, p in enumerate(self.points):
            if abs(p[0] - beat) <= 1e-6:
                p[1] = value
                self.selected = i
                self.update()
                if emit:
                    self.changed.emit()
                return i
        old_pts = self.points
        new_point = [beat, value]
        pts = list(old_pts)
        pts.append(new_point)
        pts.sort(key=lambda p: p[0])
        self.beziers = self._remap_beziers(old_pts, self.beziers, pts)
        self.points = [[float(p[0]), float(p[1])] for p in pts]
        self.selected = next(i for i, p in enumerate(self.points) if abs(p[0] - beat) <= 1e-6)
        self.update()
        if emit:
            self.changed.emit()
        return self.selected

    def move_point(self, index: int, beat: float, value: float, *, emit: bool = True) -> int:
        if not (0 <= index < len(self.points)):
            return -1
        beat = round(max(0.0, min(self.total_beats, float(beat))), 4)
        value = self._clamp_value(value)
        old = self.points[index]
        if abs(old[0] - beat) <= 1e-9 and abs(old[1] - value) <= 1e-9:
            return index
        old_pts = self.points
        moved = [beat, value]
        rest = [p for i, p in enumerate(old_pts) if i != index and abs(old_pts[i][0] - beat) > 1e-6]
        rest.append(moved)
        rest.sort(key=lambda p: p[0])
        self.beziers = self._remap_beziers(old_pts, self.beziers, rest)
        self.points = [[float(p[0]), float(p[1])] for p in rest]
        self.selected = next(i for i, p in enumerate(self.points) if abs(p[0] - beat) <= 1e-6)
        self.update()
        if emit:
            self.changed.emit()
        return self.selected

    def delete_point(self, index: int, *, emit: bool = True) -> None:
        if not (0 <= index < len(self.points)):
            return
        old_pts = self.points
        rest = [p for i, p in enumerate(old_pts) if i != index]
        self.beziers = self._remap_beziers(old_pts, self.beziers, rest)
        self.points = [[float(p[0]), float(p[1])] for p in rest]
        if self.selected == index:
            self.selected = min(index, len(self.points) - 1)
        elif self.selected > index:
            self.selected -= 1
        if self._drag == index:
            self._drag = -1
        elif self._drag > index:
            self._drag -= 1
        self._bezier_drag = None
        self.update()
        if emit:
            self.changed.emit()

    # ---------------- 鼠标 / 键盘 ----------------
    def mousePressEvent(self, e) -> None:
        pos = e.position()
        if e.button() == Qt.MouseButton.LeftButton:
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self._bezier_drag = None
            handle = self.bezier_handle_at(pos) if self.mode == "bezier" else None
            if handle is not None:
                self._bezier_drag = handle
                self._drag = -1
                e.accept()
                return
            idx = self.point_at(pos)
            if idx >= 0:
                self.select_point(idx)
                self._drag = idx
            elif self.plot_rect().contains(pos):
                beat, value = self.beat_value_at(pos)
                idx = self.add_point(beat, value)
                self._drag = idx
            e.accept()
        elif e.button() == Qt.MouseButton.RightButton:
            idx = self.point_at(pos)
            if idx >= 0:
                self.delete_point(idx)
            e.accept()
        else:
            super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        if self._bezier_drag is not None and (e.buttons() & Qt.MouseButton.LeftButton):
            seg, which = self._bezier_drag
            if 0 <= seg < len(self.points) - 1:
                _beat, value = self.beat_value_at(e.position())
                v0 = float(self.points[seg][1])
                v1 = float(self.points[seg + 1][1])
                span = v1 - v0
                if abs(span) > 1e-9:
                    self.set_bezier_handle(seg, which, (value - v0) / span)
            e.accept()
            return
        if self._drag >= 0 and (e.buttons() & Qt.MouseButton.LeftButton):
            beat, value = self.beat_value_at(e.position())
            self._drag = self.move_point(self._drag, self.snap_beat(beat), value)
            e.accept()
        else:
            super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag = -1
            self._bezier_drag = None
            e.accept()
        else:
            super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            idx = self.point_at(e.position())
            if idx >= 0:
                self.delete_point(idx)
            e.accept()
        else:
            super().mouseDoubleClickEvent(e)

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and 0 <= self.selected < len(self.points):
            self.delete_point(self.selected)
            e.accept()
        else:
            super().keyPressEvent(e)

    # ---------------- 绘制 ----------------
    def _curve_path(self) -> QPainterPath:
        path = QPainterPath()
        pts = self.points
        if not pts:
            return path
        if self.mode == "hold":
            path.moveTo(self.pos_for(0.0, pts[0][1]))
            path.lineTo(self.pos_for(pts[0][0], pts[0][1]))
            for i in range(len(pts) - 1):
                v0 = pts[i][1]
                b1, v1 = pts[i + 1]
                path.lineTo(self.pos_for(b1, v0))
                path.lineTo(self.pos_for(b1, v1))
            path.lineTo(self.pos_for(self.total_beats, pts[-1][1]))
        elif self.mode in ("ease", "bezier"):
            curves = self._make_beziers(self.beziers, max(0, len(pts) - 1))
            path.moveTo(self.pos_for(0.0, pts[0][1]))
            if pts[0][0] > 0:
                path.lineTo(self.pos_for(pts[0][0], pts[0][1]))
            for i in range(len(pts) - 1):
                b0, v0 = pts[i]
                b1, v1 = pts[i + 1]
                steps = max(8, min(44, int((b1 - b0) * 8) + 8))
                h1, h2 = curves[i] if i < len(curves) else DEFAULT_BEZIER
                for k in range(1, steps + 1):
                    t = k / steps
                    if self.mode == "ease":
                        s = t * t * (3.0 - 2.0 * t)
                    else:
                        s = bezier_curve_y(t, h1, h2)
                    path.lineTo(self.pos_for(b0 + (b1 - b0) * t, v0 + (v1 - v0) * s))
            path.lineTo(self.pos_for(self.total_beats, pts[-1][1]))
        else:
            path.moveTo(self.pos_for(0.0, pts[0][1]))
            for b, v in pts:
                path.lineTo(self.pos_for(b, v))
            path.lineTo(self.pos_for(self.total_beats, pts[-1][1]))
        return path

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.fillRect(self.rect(), QColor(theme.WINDOW_BG))
        r = self.plot_rect()
        p.fillRect(r, QColor(theme.PANEL_BG))
        spec = self._spec()
        lo, hi, default = spec[2], spec[3], spec[4]

        small_font = p.font()
        small_font.setPointSizeF(9.0)
        p.setFont(small_font)

        # 纵向网格：拍 / 小节 / 吸附细分
        px_per_beat = r.width() / max(1.0, self.total_beats)
        fine = self.snap if 0 < self.snap < 1.0 else 0.0
        if fine > 0 and px_per_beat * fine >= 5.0:
            p.setPen(QPen(QColor(theme.GRID_FINE), 1.0))
            n_fine = int(round(self.total_beats / fine))
            for i in range(n_fine + 1):
                beat = i * fine
                if abs(beat - round(beat)) <= 1e-6:
                    continue
                x = r.left() + beat * px_per_beat
                p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
        p.setPen(QPen(QColor(theme.GRID_BEAT), 1.0))
        if self.beat_marks is not None:
            for beat in self.beat_marks:
                if beat > self.total_beats + 1e-6:
                    continue
                x = r.left() + max(0.0, beat) * px_per_beat
                p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
        else:
            n_beats = int(math.ceil(self.total_beats))
            for i in range(n_beats + 1):
                x = r.left() + i * px_per_beat
                p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
        if self.bar_starts:
            bar_positions = [b for b in self.bar_starts if -1e-9 <= b <= self.total_beats + 1e-6]
        else:
            bar_step = 4
            bar_count = max(1, int(math.ceil(self.total_beats / bar_step)))
            bar_positions = [b * bar_step for b in range(bar_count + 1) if b * bar_step <= self.total_beats + 1e-6]
        bars = max(1, len(bar_positions) - 1)
        avg_bar_px = r.width() / max(1, bars)
        label_every = max(1, int(math.ceil(34.0 / max(1.0, avg_bar_px))))
        for idx, beat in enumerate(bar_positions):
            x = r.left() + beat * px_per_beat
            p.setPen(QPen(QColor(theme.GRID_BAR), 1.0))
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
            if idx % label_every == 0:
                p.setPen(QColor(theme.TEXT_DIM))
                p.drawText(QRectF(x - 14.0, r.bottom() + 2.0, 28.0, 16.0), Qt.AlignmentFlag.AlignCenter, str(idx + 1))

        # 横向数值网格与标签
        for i in range(5):
            frac = i / 4.0
            value = lo + frac * (hi - lo)
            y = r.bottom() - frac * r.height()
            strong = lo < 0.0 < hi and abs(value) < (hi - lo) * 0.125
            p.setPen(QPen(QColor(theme.GRID_BAR if strong else theme.GRID_FINE), 1.0))
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            p.setPen(QColor(theme.TEXT_DIM))
            p.drawText(QRectF(0.0, y - 8.0, PAD_LEFT - 6.0, 16.0),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, format_value(self.param, value))

        p.setPen(QPen(QColor(theme.TRACK_BORDER), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(r)

        # 曲线
        if not self.points:
            y = self.pos_for(0.0, default).y()
            pen = QPen(QColor(theme.GRID_BEAT), 1.2, Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
        else:
            pen = QPen(QColor(theme.ACCENT), 2.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.save()
            p.setClipRect(r.adjusted(-1.0, -1.0, 1.0, 1.0))
            p.drawPath(self._curve_path())
            p.restore()

        # 贝塞尔控制柄
        if self.mode == "bezier" and len(self.points) >= 2:
            p.save()
            p.setClipRect(r.adjusted(-1.0, -1.0, 1.0, 1.0))
            for seg, which, hp in self.bezier_handles():
                b0, v0 = self.points[seg]
                b1, v1 = self.points[seg + 1]
                anchor = self.pos_for(b0 if which == 0 else b1, v0 if which == 0 else v1)
                pen = QPen(QColor(theme.ACCENT_BORDER), 1.1, Qt.PenStyle.DotLine)
                p.setPen(pen)
                p.drawLine(anchor, hp)
                p.setPen(QPen(QColor(theme.ACCENT_BORDER), 1.4))
                p.setBrush(QColor(theme.NOTE_SELECTED_BG))
                p.drawRect(QRectF(hp.x() - 3.2, hp.y() - 3.2, 6.4, 6.4))
            p.restore()

        # 播放头
        if 0.0 <= self.playhead <= self.total_beats:
            x = self.pos_for(self.playhead, lo).x()
            p.setPen(QPen(QColor(theme.PLAYHEAD), 1.5))
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))

        # 节点
        for i, (b, v) in enumerate(self.points):
            c = self.pos_for(b, v)
            sel = i == self.selected
            radius = 5.5 if sel else 4.0
            p.setPen(QPen(QColor(theme.NOTE_SELECTED_BORDER if sel else theme.ACCENT_BORDER), 1.5))
            p.setBrush(QColor(theme.NOTE_SELECTED_BG if sel else theme.ACCENT))
            p.drawEllipse(c, radius, radius)
        p.end()


class AutomationEditor(QWidget):
    """自动化视图：参数 / 插值 / 吸附选择条 + 曲线画布。"""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("automationEditor")
        self.project = None
        self.track = None
        self._param = "volume"
        self._snap = 0.25
        self._playhead = 0.0
        self._loading = False
        self._build_ui()
        self._load_lane()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        bar = QWidget()
        bar.setObjectName("autoBar")
        h = QHBoxLayout(bar)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        self.title_label = QLabel(t("自动化曲线"))
        self.title_label.setObjectName("autoTitle")
        h.addWidget(self.title_label)
        h.addSpacing(10)

        self.param_label = QLabel(t("参数"))
        h.addWidget(self.param_label)
        self.param_combo = ComboBox()
        self.param_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.param_combo.setMinimumWidth(130)
        self.param_combo.setToolTip(t("自动化曲线：让音量、声像、EQ 增益、压缩阈值、效果干湿与主音量随时间变化"))
        for key, label, _lo, _hi, _default in AUTOMATION_PARAMS:
            self.param_combo.addItem(t(label), key)
        for key, label, _lo, _hi, _default in MASTER_AUTOMATION_PARAMS:
            self.param_combo.addItem(t("主音量（工程）"), key)
        h.addWidget(self.param_combo)
        h.addSpacing(6)

        self.mode_label = QLabel(t("插值"))
        h.addWidget(self.mode_label)
        self.mode_combo = ComboBox()
        self.mode_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.mode_combo.addItem(t("线性"), "linear")
        self.mode_combo.addItem(t("保持"), "hold")
        self.mode_combo.addItem(t("缓入缓出"), "ease")
        self.mode_combo.addItem(t("贝塞尔"), "bezier")
        self.mode_combo.setToolTip(t("插值：线性 / 保持 / 缓入缓出（S 形平滑过渡）/ 贝塞尔（拖动控制柄调整曲线）"))
        h.addWidget(self.mode_combo)
        h.addSpacing(6)

        self.snap_label = QLabel(t("吸附"))
        h.addWidget(self.snap_label)
        self.snap_combo = ComboBox()
        self.snap_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for label, value in SNAP_OPTIONS:
            self.snap_combo.addItem(t(label) if label == "无吸附" else label, value)
        snap_idx = self.snap_combo.findData(self._snap)
        self.snap_combo.setCurrentIndex(snap_idx if snap_idx >= 0 else 0)
        self.snap_combo.setToolTip(t("参数自动化：单击空白添加节点 · 拖动移动 · 右键 / 双击删除 · Delete 删除选中 · 吸附到网格"))
        h.addWidget(self.snap_combo)
        h.addStretch(1)
        root.addWidget(bar)

        self.hint = QLabel(t("参数自动化：单击空白添加节点 · 拖动移动 · 右键 / 双击删除 · Delete 删除选中 · 吸附到网格"))
        self.hint.setObjectName("autoHint")
        self.hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        root.addWidget(self.hint)

        self.canvas = AutomationCanvas()
        root.addWidget(self.canvas, 1)

        self.param_combo.currentIndexChanged.connect(self._on_param_changed)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        self.snap_combo.currentIndexChanged.connect(self._on_snap_changed)
        self.canvas.changed.connect(self._on_canvas_changed)

    # ---------------- 数据同步 ----------------
    def _holder(self):
        if self._param == "master_volume":
            return self.project
        return self.track

    def _load_lane(self) -> None:
        prev = self._loading
        self._loading = True
        try:
            holder = self._holder()
            lane = get_lane(holder, self._param) if holder is not None else None
            points = [list(p) for p in lane.points] if lane is not None else []
            mode = lane.mode if lane is not None else "linear"
            beziers = [list(p) for p in lane.beziers] if lane is not None else []
            total = self.project.total_beats if self.project is not None else 32.0
            bar_starts = None
            beat_marks = None
            if self.project is not None:
                bar_starts = [self.project.bar_start_beat(b) for b in range(self.project.bars + 1)]
                beat_marks = []
                for b in range(self.project.bars):
                    sig = self.project.signature_at_bar(b)
                    num, den = int(sig[0]), int(sig[1])
                    if not is_valid_time_signature(num, den):
                        num, den = 4, 4
                    unit = time_signature_beat_unit(num, den)
                    start = self.project.bar_start_beat(b)
                    for k in range(1, num):
                        beat_marks.append(start + k * unit)
            self.canvas.set_data(
                self._param, points, mode, total, beziers,
                bar_starts=bar_starts, beat_marks=beat_marks,
            )
            self.canvas.set_snap(self._snap)
            self.canvas.set_playhead(self._playhead)
            self.param_combo.blockSignals(True)
            idx = self.param_combo.findData(self._param)
            self.param_combo.setCurrentIndex(idx if idx >= 0 else 0)
            self.param_combo.blockSignals(False)
            self.mode_combo.blockSignals(True)
            mi = self.mode_combo.findData(mode)
            self.mode_combo.setCurrentIndex(mi if mi >= 0 else 0)
            self.mode_combo.blockSignals(False)
        finally:
            self._loading = prev

    def set_project(self, project, track, param: str | None = None) -> None:
        self.project = project
        self.track = track
        if param is not None and param in AUTOMATION_SPECS:
            self._param = param
        self._load_lane()

    def set_param(self, key: str) -> bool:
        if key not in AUTOMATION_SPECS:
            return False
        self._param = key
        self._load_lane()
        return True

    def param(self) -> str:
        return self._param

    def mode(self) -> str:
        return self.canvas.mode

    def points(self) -> list[list[float]]:
        return [[float(b), float(v)] for b, v in self.canvas.points]

    def beziers(self) -> list[list[float]]:
        return self.canvas.beziers_data()

    def set_playhead(self, beats: float) -> None:
        self._playhead = float(beats)
        self.canvas.set_playhead(self._playhead)

    def ensure_beat_visible(self, beats: float) -> None:
        """自动化视图始终显示整段工程，无需滚动。"""

    # ---------------- 界面刷新 ----------------
    def refresh_theme(self) -> None:
        self.hint.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 11px;")
        self.canvas.update()

    def refresh_icons(self) -> None:
        """自动化视图没有线条图标。"""

    def retranslate(self) -> None:
        self.title_label.setText(t("自动化曲线"))
        self.param_label.setText(t("参数"))
        self.mode_label.setText(t("插值"))
        self.snap_label.setText(t("吸附"))
        self.param_combo.setToolTip(
            t("自动化曲线：让音量、声像、EQ 增益、压缩阈值、效果干湿与主音量随时间变化")
        )
        for i in range(self.param_combo.count()):
            key = self.param_combo.itemData(i)
            if key == "master_volume":
                self.param_combo.setItemText(i, t("主音量（工程）"))
            elif key in AUTOMATION_SPECS:
                self.param_combo.setItemText(i, t(AUTOMATION_SPECS[key][1]))
        for i in range(self.mode_combo.count()):
            data = self.mode_combo.itemData(i)
            if data == "linear":
                text = t("线性")
            elif data == "hold":
                text = t("保持")
            elif data == "ease":
                text = t("缓入缓出")
            elif data == "bezier":
                text = t("贝塞尔")
            else:
                text = str(data)
            self.mode_combo.setItemText(i, text)
        self.mode_combo.setToolTip(t("插值：线性 / 保持 / 缓入缓出（S 形平滑过渡）/ 贝塞尔（拖动控制柄调整曲线）"))
        for i in range(self.snap_combo.count()):
            if float(self.snap_combo.itemData(i) or 0.0) == 0.0:
                self.snap_combo.setItemText(i, t("无吸附"))
        tip = t("参数自动化：单击空白添加节点 · 拖动移动 · 右键 / 双击删除 · Delete 删除选中 · 吸附到网格")
        self.hint.setText(tip)
        self.snap_combo.setToolTip(tip)
        self._load_lane()

    # ---------------- 信号 ----------------
    def _on_param_changed(self, _idx: int) -> None:
        if self._loading:
            return
        key = self.param_combo.currentData()
        if key and key != self._param:
            self._param = key
            self._load_lane()

    def _on_mode_changed(self, _idx: int) -> None:
        if self._loading:
            return
        mode = self.mode_combo.currentData()
        if mode not in AUTOMATION_MODES:
            return
        self.canvas.set_mode(mode)
        if self.canvas.points:
            self.changed.emit()

    def _on_snap_changed(self, _idx: int) -> None:
        if self._loading:
            return
        try:
            self._snap = float(self.snap_combo.currentData() or 0.0)
        except (TypeError, ValueError):
            self._snap = 0.0
        self.canvas.set_snap(self._snap)

    def _on_canvas_changed(self) -> None:
        if self._loading:
            return
        self.changed.emit()
