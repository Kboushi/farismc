"""底部虚拟钢琴键盘与鼓垫。"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QApplication, QLabel, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget

from ..i18n import t
from ..model import DRUM_LANES
from . import theme

# 电脑键盘字母 → 相对当前八度起始音的半音数（C 到高音 C，共 13 个音）
LETTER_NOTES: list[tuple[str, int]] = [
    ("A", 0), ("W", 1), ("S", 2), ("E", 3), ("D", 4), ("F", 5), ("T", 6),
    ("G", 7), ("Y", 8), ("H", 9), ("U", 10), ("J", 11), ("K", 12),
]
LETTER_SEMITONES: dict[str, int] = dict(LETTER_NOTES)
PAD_LETTERS: list[str] = [
    "A", "S", "D", "F", "G", "H", "J", "K",
    "W", "E", "T", "Y", "U", "I", "O", "P",
    "1", "2", "3", "4", "5", "6", "7", "8",
]
PAD_COLUMNS = 8
OCTAVE_BASES: list[int] = [24, 36, 48, 60]  # C1 / C2 / C3 / C4
DEFAULT_OCTAVE_BASE = 48  # C3
BLACK_PCS = {1, 3, 6, 8, 10}
_NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def note_name(midi: int) -> str:
    return f"{_NOTE_NAMES[midi % 12]}{midi // 12 - 1}"


class PianoKeys(QWidget):
    """两个八度的屏幕钢琴（起始音为 base，显示 base – base+24）。"""

    notePressed = Signal(int, int)  # midi, velocity
    noteReleased = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._base = DEFAULT_OCTAVE_BASE
        self._pressed: set[int] = set()
        self._mouse_midi: int | None = None
        self.setMinimumHeight(96)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(t("点击琴键或用电脑键盘弹奏；Z / X 切换八度"))

    @property
    def base(self) -> int:
        return self._base

    def set_base(self, base: int) -> None:
        base = max(OCTAVE_BASES[0], min(OCTAVE_BASES[-1], int(base)))
        if base == self._base:
            return
        self.release_all()
        self._base = base
        self.update()

    def release_all(self) -> None:
        for midi in list(self._pressed):
            self.release_midi(midi)
        self._mouse_midi = None

    def press_midi(self, midi: int, velocity: int = 100) -> None:
        if midi in self._pressed:
            return
        self._pressed.add(midi)
        self.notePressed.emit(int(midi), int(velocity))
        self.update()

    def release_midi(self, midi: int) -> None:
        if midi not in self._pressed:
            return
        self._pressed.discard(midi)
        self.noteReleased.emit(int(midi))
        self.update()

    # ---------------- 布局 ----------------
    def _white_midis(self) -> list[int]:
        return [m for m in range(self._base, self._base + 25) if m % 12 not in BLACK_PCS]

    def _black_midis(self) -> list[int]:
        return [m for m in range(self._base, self._base + 25) if m % 12 in BLACK_PCS]

    def _layouts(self) -> tuple[list[tuple[int, QRectF]], list[tuple[int, QRectF]]]:
        whites = self._white_midis()
        wk = self.width() / max(1, len(whites))
        h = float(self.height())
        white_rects = [(m, QRectF(i * wk, 0.0, wk, h)) for i, m in enumerate(whites)]
        bw = wk * 0.62
        bh = h * 0.62
        black_rects: list[tuple[int, QRectF]] = []
        for m in self._black_midis():
            idx = sum(1 for w in whites if w < m)
            black_rects.append((m, QRectF(idx * wk - bw / 2.0, 0.0, bw, bh)))
        return white_rects, black_rects

    def _midi_at(self, x: float, y: float) -> int | None:
        whites, blacks = self._layouts()
        for m, r in blacks:
            if r.contains(x, y):
                return m
        for m, r in whites:
            if r.contains(x, y):
                return m
        return None

    # ---------------- 绘制 ----------------
    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.fillRect(self.rect(), QColor(theme.KEYBOARD_PANEL_BG))
        whites, blacks = self._layouts()
        letter_by_semi = {semi: letter for letter, semi in LETTER_NOTES}
        font = QFont(self.font())
        font.setPixelSize(10)
        p.setFont(font)
        for m, r in whites:
            pressed = m in self._pressed
            p.setPen(QPen(QColor(theme.KEY_WHITE_BORDER), 1))
            p.setBrush(QColor(theme.KEY_PRESSED if pressed else theme.KEY_WHITE))
            p.drawRoundedRect(r.adjusted(0.5, 0.0, -0.5, -0.5), 4, 4)
            label = letter_by_semi.get(m - self._base)
            if label:
                p.setPen(QColor(theme.KEY_LABEL_ACTIVE if pressed else theme.KEY_LABEL))
                p.drawText(r.adjusted(0, 0, 0, -5), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom, label)
            if m % 12 == 0:
                p.setPen(QColor(theme.KEY_OCTAVE_LABEL))
                p.drawText(r.adjusted(0, 0, 0, -21), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom, note_name(m))
        for m, r in blacks:
            pressed = m in self._pressed
            p.setPen(QPen(QColor(theme.KEY_BLACK_BORDER), 1))
            p.setBrush(QColor(theme.KEY_PRESSED_DARK if pressed else theme.KEY_BLACK))
            p.drawRoundedRect(r, 3, 3)
            label = letter_by_semi.get(m - self._base)
            if label:
                p.setPen(QColor(theme.KEY_BLACK_LABEL))
                p.drawText(r.adjusted(0, 0, 0, -5), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom, label)
        p.end()

    # ---------------- 鼠标 ----------------
    def mousePressEvent(self, e) -> None:
        if e.button() != Qt.MouseButton.LeftButton:
            return
        midi = self._midi_at(e.position().x(), e.position().y())
        if midi is None:
            return
        self._mouse_midi = midi
        self.press_midi(midi, 100)

    def mouseMoveEvent(self, e) -> None:
        if self._mouse_midi is None:
            return
        if not (e.buttons() & Qt.MouseButton.LeftButton):
            self._release_mouse()
            return
        midi = self._midi_at(e.position().x(), e.position().y())
        if midi is not None and midi != self._mouse_midi:
            old = self._mouse_midi
            self._mouse_midi = midi
            self.release_midi(old)
            self.press_midi(midi, 100)

    def mouseReleaseEvent(self, e) -> None:
        self._release_mouse()

    def leaveEvent(self, e) -> None:
        if self._mouse_midi is not None and not (QApplication.mouseButtons() & Qt.MouseButton.LeftButton):
            self._release_mouse()
        super().leaveEvent(e)

    def _release_mouse(self) -> None:
        if self._mouse_midi is not None:
            midi = self._mouse_midi
            self._mouse_midi = None
            self.release_midi(midi)


class DrumPads(QWidget):
    """鼓垫模式：全部鼓音色的按钮网格（每行 8 个）。"""

    padTriggered = Signal(int)  # 鼓 pitch

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._flash_index: int | None = None
        self._flash_timer = QTimer(self)
        self._flash_timer.setSingleShot(True)
        self._flash_timer.timeout.connect(self._clear_flash)
        self.setMinimumHeight(96)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(t("点击鼓垫或用电脑键盘触发（每行依次对应 A–K / W–P / 1–8）"))

    def _rects(self) -> list[QRectF]:
        n = len(DRUM_LANES)
        cols = min(PAD_COLUMNS, max(1, n))
        rows = max(1, (n + cols - 1) // cols)
        margin = 6.0
        gap = 5.0
        w = max(1.0, (self.width() - 2 * margin - gap * (cols - 1)) / cols)
        h = max(1.0, (self.height() - 2 * margin - gap * (rows - 1)) / rows)
        rects: list[QRectF] = []
        for i in range(n):
            row, col = divmod(i, cols)
            rects.append(QRectF(margin + col * (w + gap), margin + row * (h + gap), w, h))
        return rects

    def trigger(self, index: int) -> None:
        if not (0 <= index < len(DRUM_LANES)):
            return
        self._flash_index = index
        self._flash_timer.start(140)
        self.update()
        self.padTriggered.emit(DRUM_LANES[index][0])

    def _clear_flash(self) -> None:
        self._flash_index = None
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.fillRect(self.rect(), QColor(theme.KEYBOARD_PANEL_BG))
        name_font = QFont(self.font())
        name_font.setPixelSize(12)
        name_font.setBold(True)
        key_font = QFont(self.font())
        key_font.setPixelSize(9)
        for i, ((_pitch, name), letter, rect) in enumerate(zip(DRUM_LANES, PAD_LETTERS, self._rects())):
            active = i == self._flash_index
            p.setPen(QPen(QColor(theme.ACCENT_BORDER if active else theme.PAD_BORDER), 1.5))
            p.setBrush(QColor(theme.ACCENT if active else theme.PAD_BG))
            p.drawRoundedRect(rect, 7, 7)
            p.setFont(name_font)
            p.setPen(QColor(theme.PAD_ACTIVE_TEXT if active else theme.PAD_TEXT))
            p.drawText(QRectF(rect.left(), rect.top() + rect.height() * 0.06, rect.width(), rect.height() * 0.52),
                       Qt.AlignmentFlag.AlignCenter, t(name))
            p.setFont(key_font)
            p.setPen(QColor(theme.PAD_ACTIVE_TEXT if active else theme.PAD_SUB_TEXT))
            p.drawText(QRectF(rect.left(), rect.top() + rect.height() * 0.54, rect.width(), rect.height() * 0.42),
                       Qt.AlignmentFlag.AlignCenter, t("键 {letter}", letter=letter))
        p.end()

    def mousePressEvent(self, e) -> None:
        if e.button() != Qt.MouseButton.LeftButton:
            return
        for i, rect in enumerate(self._rects()):
            if rect.contains(e.position()):
                self.trigger(i)
                break


class KeyboardPanel(QWidget):
    """底部面板：旋律轨显示虚拟钢琴，鼓轨显示鼓垫。"""

    notePressed = Signal(int, int)
    noteReleased = Signal(int)
    padTriggered = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("keyboardPanel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 3, 8, 8)
        layout.setSpacing(2)
        self.hint = QLabel()
        self.hint.setObjectName("keyboardHint")
        layout.addWidget(self.hint)
        self.stack = QStackedWidget()
        self.piano = PianoKeys()
        self.pads = DrumPads()
        self.stack.addWidget(self.piano)
        self.stack.addWidget(self.pads)
        layout.addWidget(self.stack, 1)
        self.piano.notePressed.connect(self.notePressed)
        self.piano.noteReleased.connect(self.noteReleased)
        self.pads.padTriggered.connect(self.padTriggered)
        self._mode = "melody"
        self._instrument_label = t("电钢琴")
        self._update_hint()
        self.setFixedHeight(160)

    @property
    def mode(self) -> str:
        return self._mode

    def set_mode(self, mode: str, instrument_label: str = "") -> None:
        mode = "drum" if mode == "drum" else "melody"
        if instrument_label:
            self._instrument_label = instrument_label
        if mode == self._mode:
            self._update_hint()
            return
        self.piano.release_all()
        self._mode = mode
        self.stack.setCurrentWidget(self.pads if mode == "drum" else self.piano)
        self._update_hint()

    def shift_octave(self, delta: int) -> bool:
        if self._mode != "melody":
            return False
        idx = OCTAVE_BASES.index(self.piano.base)
        new_idx = max(0, min(len(OCTAVE_BASES) - 1, idx + delta))
        if new_idx == idx:
            return False
        self.piano.set_base(OCTAVE_BASES[new_idx])
        self._update_hint()
        return True

    def _update_hint(self) -> None:
        if self._mode == "drum":
            self.hint.setText(t("鼓垫  ·  电脑键盘 A S D F G H J K / W E T Y U I O P / 1–8 触发  ·  鼠标点击也可以"))
        else:
            lo = self.piano.base
            self.hint.setText(t(
                "虚拟钢琴  ·  音色：{instrument}  ·  {lo} – {hi}  ·  电脑键盘 A W S E D F T G Y H U J K 弹奏  ·  Z / X 切换八度",
                instrument=self._instrument_label,
                lo=note_name(lo),
                hi=note_name(lo + 24),
            ))

    def retranslate(self) -> None:
        self.piano.setToolTip(t("点击琴键或用电脑键盘弹奏；Z / X 切换八度"))
        self.pads.setToolTip(t("点击鼓垫或用电脑键盘触发（每行依次对应 A–K / W–P / 1–8）"))
        self._update_hint()
        self.piano.update()
        self.pads.update()
