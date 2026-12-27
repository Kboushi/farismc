"""歌词面板（旋律轨常驻显示主唱 / 背景和声 / 翻译 / 叠加声部 +「编辑歌词…」按钮）与歌词编辑对话框。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..i18n import t
from ..lrc import LyricLine, build_lrc, format_length, format_time, parse_lrc, split_lyric_tokens
from ..model import VOCAL_INSTRUMENTS, Project, Track, lyric_is_background
from . import icons, theme

LYRICS_HINT = "还没有歌词 — 点上方「编辑歌词…」按音符顺序填词"
EDIT_LYRICS_TOOLTIP = "按音符顺序填写歌词（空格分隔音节），背景和声用括号括起来，如 (ooh)；也可以在钢琴卷帘里右键音符打开"
LYRICS_DIALOG_HINT = (
    "每个小节一行：按音符顺序用空格分隔音节（英文按音节拆开，如 Sum mer、yes ter day；日文按假名一拍一音，如 き み を お も う），"
    "右侧填写该小节翻译，留空不显示。\n"
    "只有人声类音色（内置的「人声 Vocal」「男声 Vocal」以及已安装的扩展人声音色）会按歌词演唱；"
    "背景和声用括号括起来，如 (ooh) (ah)，会唱得更轻；同一小节叠放多个音符就是和声 / 复合人声。\n"
    "「音符」列显示已填 / 全部音节：黄色表示不足（未填的音符哼“啊”），红色表示超出（多余的词会被忽略）。"
    "点选行或点 ▶ 可从该小节试听；支持导入 / 导出 LRC 同步歌词。"
)


def ordered_notes(track: Track):
    return sorted(track.notes, key=lambda n: (n.start, n.pitch))


def _bar_window(bar: int, beats_per_bar: float, project: Project | None) -> tuple[float, float]:
    if project is not None and 0 <= bar < max(1, project.bars):
        return project.bar_range_beats(bar, bar + 1)
    start = float(bar * beats_per_bar)
    return start, start + float(beats_per_bar)


def bar_tokens(track: Track, bar: int, beats_per_bar: float, *, project: Project | None = None) -> list[str]:
    start, end = _bar_window(bar, beats_per_bar, project)
    return [
        n.lyric
        for n in ordered_notes(track)
        if n.lyric and start - 1e-9 <= n.start < end - 1e-9
    ]


def bar_lead_tokens(track: Track, bar: int, beats_per_bar: float, *, project: Project | None = None) -> list[str]:
    """该小节的主唱歌词（不含背景和声）。"""
    return [tok for tok in bar_tokens(track, bar, beats_per_bar, project=project) if not lyric_is_background(tok)]


def bar_backing_tokens(track: Track, bar: int, beats_per_bar: float, *, project: Project | None = None) -> list[str]:
    """该小节的背景和声歌词（括号包起来的音节）。"""
    return [tok for tok in bar_tokens(track, bar, beats_per_bar, project=project) if lyric_is_background(tok)]


def bar_translation(track: Track, bar: int, beats_per_bar: float, *, project: Project | None = None) -> str:
    """该小节的翻译；当前小节没填时沿续句往前找，遇到另一句主唱歌词就停。"""
    text = (track.translation.get(str(bar)) or "").strip()
    if text:
        return text
    for b in range(bar - 1, -1, -1):
        text = (track.translation.get(str(b)) or "").strip()
        if text:
            return text
        if bar_lead_tokens(track, b, beats_per_bar, project=project):
            return ""
    return ""


def compound_layers(project: Project | None, owner: Track, bar: int, beats_per_bar: float) -> list[tuple[str, list[str]]]:
    """同一小节里其它旋律轨同时唱的歌词（叠加的复合人声 / 背景和声层，含括号歌词）。"""
    layers: list[tuple[str, list[str]]] = []
    if project is None:
        return layers
    for track in project.tracks:
        if track is owner or track.kind != "melody" or not track.notes:
            continue
        tokens = bar_tokens(track, bar, beats_per_bar, project=project)
        if tokens:
            layers.append((track.name, tokens))
    return layers


def lyrics_owner(project: Project | None, track: Track | None) -> Track | None:
    """当前旋律轨有歌词（或是人声轨）就用它；否则自动改用工程里另一条带歌词的旋律轨。"""
    if track is None or track.kind != "melody":
        return None
    if track.instrument in VOCAL_INSTRUMENTS or any(n.lyric for n in track.notes):
        return track
    if project is not None:
        for t in project.tracks:
            if t is not track and t.kind == "melody" and any(n.lyric for n in t.notes):
                return t
    return track


def _set_hint_mode(label: QLabel, on: bool) -> None:
    if bool(label.property("hint")) == on:
        return
    label.setProperty("hint", on)
    style = label.style()
    style.unpolish(label)
    style.polish(label)


class LyricsPanel(QWidget):
    """编辑器下方常驻的歌词卡片：上一句 / 当前主唱句（随播放位置高亮）/ 背景和声 / 翻译 / 叠加声部 / 下一句。"""

    editRequested = Signal(object)  # 需要打开歌词编辑的 Track

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("lyricsBar")
        self.setFixedWidth(420)
        self.setFixedHeight(160)
        self._project: Project | None = None
        self._track: Track | None = None
        self._owner: Track | None = None
        self._beats = 0.0
        self._bar_fraction = 0.0

        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 10, 16, 20)
        outer.setSpacing(1)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.tag = QLabel(t("歌词"))
        self.tag.setObjectName("lyricsTag")
        self.info = QLabel("")
        self.info.setObjectName("lyricsHint")
        self.edit_button = QPushButton(t("编辑歌词…"))
        self.edit_button.setObjectName("lyricsEdit")
        self.edit_button.setIconSize(QSize(13, 13))
        self.edit_button.setToolTip(t(EDIT_LYRICS_TOOLTIP))
        self.edit_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.edit_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.edit_button.clicked.connect(self._on_edit_clicked)
        head.addWidget(self.tag)
        head.addWidget(self.info, 1)
        head.addWidget(self.edit_button)
        outer.addLayout(head)

        self.prev = QLabel("")
        self.prev.setObjectName("lyricsSide")
        self.text = QLabel("")
        self.text.setObjectName("lyricsText")
        self.backing = QLabel("")
        self.backing.setObjectName("lyricsBacking")
        self.translation = QLabel("")
        self.translation.setObjectName("lyricsTranslation")
        self.compound = QLabel("")
        self.compound.setObjectName("lyricsCompound")
        self.next = QLabel("")
        self.next.setObjectName("lyricsSide")
        for lbl in (self.prev, self.text, self.backing, self.translation, self.compound, self.next):
            lbl.setTextFormat(Qt.TextFormat.PlainText)
            lbl.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
            lbl.setWordWrap(False)
            lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.text.setWordWrap(True)
        outer.addWidget(self.prev)
        outer.addWidget(self.text, 1)
        outer.addWidget(self.backing)
        outer.addWidget(self.translation)
        outer.addWidget(self.compound)
        outer.addWidget(self.next)
        self._refresh_edit_icon()

    # ------------------------------------------------------------------ 绘制
    def paintEvent(self, event) -> None:  # noqa: N802 - Qt 接口
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(6, 6, -6, -6)
        gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
        gradient.setColorAt(0.0, QColor(theme.LYRICS_CARD_TOP))
        gradient.setColorAt(1.0, QColor(theme.LYRICS_CARD_BOTTOM))
        card = QPainterPath()
        card.addRoundedRect(rect, 12, 12)
        painter.fillPath(card, gradient)
        painter.setPen(QPen(QColor(theme.TRACK_BORDER), 1))
        painter.drawPath(card)
        # 左侧强调竖条
        stripe = QRectF(rect.left() + 8, rect.top() + 12, 3.5, rect.height() - 24)
        stripe_grad = QLinearGradient(stripe.topLeft(), stripe.bottomLeft())
        stripe_grad.setColorAt(0.0, QColor(theme.ACCENT_STRONG))
        stripe_grad.setColorAt(1.0, QColor(theme.ACCENT))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(stripe_grad)
        painter.drawRoundedRect(stripe, 1.75, 1.75)
        # 底部小节进度线
        track = QRectF(rect.left() + 22, rect.bottom() - 11, rect.width() - 38, 3)
        painter.setBrush(QColor(theme.LYRICS_PROGRESS_TRACK))
        painter.drawRoundedRect(track, 1.5, 1.5)
        fraction = max(0.0, min(1.0, self._bar_fraction))
        if fraction > 0.0:
            painter.setBrush(QColor(theme.ACCENT))
            painter.drawRoundedRect(
                QRectF(track.left(), track.top(), max(3.0, track.width() * fraction), track.height()), 1.5, 1.5
            )
        painter.end()

    # ------------------------------------------------------------------ 状态
    def set_state(self, project: Project | None, track: Track | None, beats: float) -> None:
        self._project = project
        self._track = track
        self._beats = float(beats)
        self._owner = lyrics_owner(project, track)
        self.setVisible(self._visible_for(track))
        self._refresh()

    def set_playhead(self, beats: float) -> None:
        beats = float(beats)
        project = self._project
        if project is not None and project.total_beats > 0:
            old_bar = project.bar_at_beat(min(max(0.0, self._beats), project.total_beats - 1e-6))
            new_bar = project.bar_at_beat(min(max(0.0, beats), project.total_beats - 1e-6))
            same_bar = old_bar == new_bar
        else:
            bpb = project.beats_per_bar if project is not None else 4
            same_bar = int(beats // bpb) == int(self._beats // bpb)
        self._beats = beats
        if same_bar:
            if project is not None and project.total_beats > 0:
                clamped = min(max(0.0, beats), project.total_beats - 1e-6)
                bar = project.bar_at_beat(clamped)
                bb = max(0.25, project.bar_beats(bar))
                self._bar_fraction = max(0.0, min(1.0, (beats - project.bar_start_beat(bar)) / bb))
            else:
                bpb = project.beats_per_bar if project is not None else 4
                self._bar_fraction = (beats % bpb) / max(1, bpb)
            self.update()
            return
        if not self.isHidden():
            self._refresh()

    def refresh(self) -> None:
        self._owner = lyrics_owner(self._project, self._track)
        self.setVisible(self._visible_for(self._track))
        self._refresh()

    @staticmethod
    def _visible_for(track: Track | None) -> bool:
        return track is not None and track.kind == "melody"

    def retranslate(self) -> None:
        self.tag.setText(t("歌词"))
        self.edit_button.setText(t("编辑歌词…"))
        self.edit_button.setToolTip(t(EDIT_LYRICS_TOOLTIP))
        self._refresh()

    def refresh_icons(self) -> None:
        self._refresh_edit_icon()
        self.update()

    def _refresh_edit_icon(self) -> None:
        self.edit_button.setIcon(icons.icon("pencil-line", color=theme.ACCENT, size=13))

    def _on_edit_clicked(self) -> None:
        owner = self._owner if self._owner is not None else self._track
        if owner is not None:
            self.editRequested.emit(owner)

    def _refresh(self) -> None:
        track, project, owner = self._track, self._project, self._owner
        if track is None or project is None or owner is None or not self._visible_for(track):
            return
        self.edit_button.setEnabled(bool(owner.notes))
        bpb = project.beats_per_bar
        if project.total_beats > 0:
            bar = project.bar_at_beat(min(max(0.0, self._beats), project.total_beats - 1e-6))
        else:
            bar = 0
        bar = max(0, min(bar, project.bars - 1))
        bb = max(0.25, project.bar_beats(bar))
        self._bar_fraction = max(0.0, min(1.0, (max(0.0, self._beats) - project.bar_start_beat(bar)) / bb))
        total = len(owner.notes)
        filled = sum(1 for n in owner.notes if n.lyric)
        backing_count = sum(1 for n in owner.notes if n.lyric and lyric_is_background(n.lyric))
        if owner is not track:
            source = t("「{name}」的歌词 · ", name=owner.name)
        elif owner.instrument not in VOCAL_INSTRUMENTS:
            source = t("换成 Vocal 音色才会唱 · ")
        else:
            source = ""
        info_text = t("第 {bar} 小节 · {source}{filled}/{total} 字",
                      bar=bar + 1, source=source, filled=filled, total=total)
        if backing_count:
            info_text += t(" · 和声 {count}", count=backing_count)
        self.info.setText(info_text)
        if filled == 0:
            self.prev.setText("")
            _set_hint_mode(self.text, True)
            self.text.setText(t(LYRICS_HINT))
            for lbl in (self.backing, self.translation, self.compound, self.next):
                lbl.setText("")
                lbl.setVisible(False)
            self.update()
            return
        _set_hint_mode(self.text, False)
        lines = {
            b: " ".join(toks)
            for b in range(project.bars)
            if (toks := bar_lead_tokens(owner, b, bpb, project=project))
        }
        prev_bar = max((b for b in lines if b < bar), default=None)
        next_bar = min((b for b in lines if b > bar), default=None)
        self.prev.setText(lines[prev_bar] if prev_bar is not None else "")
        self.text.setText(lines.get(bar, "♪"))
        backing = bar_backing_tokens(owner, bar, bpb, project=project)
        self.backing.setText(" ".join(backing))
        self.backing.setVisible(bool(backing))
        translation = bar_translation(owner, bar, bpb, project=project)
        self.translation.setText(translation)
        self.translation.setVisible(bool(translation))
        layers = compound_layers(project, owner, bar, bpb)
        compound_text = ""
        if layers:
            compound_text = t("叠加「{name}」：{tokens}", name=layers[0][0], tokens=" ".join(layers[0][1]))
            if len(layers) > 1:
                compound_text += t("  +{count} 层", count=len(layers) - 1)
        self.compound.setText(compound_text)
        self.compound.setVisible(bool(layers))
        self.next.setText(lines[next_bar] if next_bar is not None else "")
        self.next.setVisible(True)
        self.update()



_STATUS_OK = "#2f9e68"
_STATUS_WARN = "#c98a12"
_STATUS_ERROR = "#e5484d"


class _TextAdapter:
    """兼容旧版 dlg.editor / dlg.translation_editor 的 toPlainText()/setPlainText() 接口。"""

    def __init__(self, dialog: "LyricsDialog", kind: str) -> None:
        self._dialog = dialog
        self._kind = kind

    def toPlainText(self) -> str:
        if self._kind == "translation":
            return self._dialog._translation_text()
        return self._dialog._bar_text()

    def setPlainText(self, text: str) -> None:
        if self._kind == "translation":
            self._dialog._set_translation_text(text)
        else:
            self._dialog._set_bar_text(text)

    def text(self) -> str:
        return self.toPlainText()


class LyricsDialog(QDialog):
    """按小节结构化编辑歌词与翻译：时间码、音节对齐校验、逐小节试听、LRC 导入导出。"""

    COL_BAR, COL_TIME, COL_COUNT, COL_LYRIC, COL_TRANSLATION, COL_PLAY = range(6)

    def __init__(
        self,
        track: Track,
        beats_per_bar: float,
        parent: QWidget | None = None,
        *,
        project: Project | None = None,
        bpm: int | None = None,
        on_seek=None,
        on_audition=None,
        start_dir: str | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(t("编辑歌词 — {name}", name=track.name))
        self.resize(860, 580)
        self._track = track
        self._bpb = max(0.25, float(beats_per_bar))
        self._project = project if project is not None else getattr(parent, "project", None)
        bpm_value = bpm if bpm else getattr(self._project, "bpm", None)
        self._bpm = int(bpm_value) if bpm_value else None
        self._on_seek = on_seek
        self._on_audition = on_audition
        self._start_dir = start_dir or ""
        self._loading = True
        self._notes = ordered_notes(track)
        self._bar_notes: dict[int, list] = {}
        for note in self._notes:
            if self._project is not None:
                bar_index = self._project.bar_at_beat(note.start)
            else:
                bar_index = int(note.start // self._bpb)
            self._bar_notes.setdefault(bar_index, []).append(note)
        self._bars = sorted(self._bar_notes)
        self._rows: dict[int, dict] = {}
        self._edit_bar: dict[QWidget, int] = {}

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(8)

        head = QHBoxLayout()
        head.setSpacing(8)
        self.stats = QLabel(self._stats_text())
        stats_font = self.stats.font()
        stats_font.setBold(True)
        self.stats.setFont(stats_font)
        head.addWidget(self.stats, 1)
        self.btn_import = QPushButton(t("导入 LRC…"))
        self.btn_import.setToolTip(t("从 LRC 文件导入逐小节歌词与翻译（支持 Enhanced LRC 逐字时间戳）"))
        self.btn_export = QPushButton(t("导出 LRC…"))
        self.btn_export.setToolTip(t("导出 Enhanced LRC 同步歌词：逐字时间戳 + 双语翻译行"))
        self.btn_import.clicked.connect(self._on_import_clicked)
        self.btn_export.clicked.connect(self._on_export_clicked)
        head.addWidget(self.btn_import)
        head.addWidget(self.btn_export)
        lay.addLayout(head)

        hint = QLabel(t(LYRICS_DIALOG_HINT))
        hint.setWordWrap(True)
        lay.addWidget(hint)

        self.table = QTableWidget(len(self._bars), 6, self)
        self.table.setHorizontalHeaderLabels([
            t("小节"), t("时间"), t("音符"), t("歌词"), t("翻译"), t("试听"),
        ])
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setDefaultSectionSize(36)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(self.COL_LYRIC, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(self.COL_TRANSLATION, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(self.COL_BAR, 52)
        self.table.setColumnWidth(self.COL_TIME, 86)
        self.table.setColumnWidth(self.COL_COUNT, 64)
        self.table.setColumnWidth(self.COL_PLAY, 46)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.cellClicked.connect(self._on_cell_clicked)

        for row, bar in enumerate(self._bars):
            notes = self._bar_notes[bar]
            self.table.setItem(row, self.COL_BAR, self._make_item(str(bar + 1)))
            self.table.setItem(row, self.COL_TIME, self._make_item(self._bar_time_text(bar)))
            count_item = self._make_item("")
            self.table.setItem(row, self.COL_COUNT, count_item)

            tokens = [note.lyric for note in notes if note.lyric]
            lyric_edit = QLineEdit(" ".join(tokens))
            lyric_edit.setPlaceholderText(t("每音一个音节，用空格分隔"))
            lyric_edit.setClearButtonEnabled(True)
            trans_edit = QLineEdit((track.translation.get(str(bar)) or "").strip())
            trans_edit.setPlaceholderText(t("该小节翻译（可留空）"))
            trans_edit.setClearButtonEnabled(True)
            for edit in (lyric_edit, trans_edit):
                edit.installEventFilter(self)
                self._edit_bar[edit] = bar
            lyric_edit.textChanged.connect(lambda _text, b=bar: self._on_lyric_changed(b))
            lyric_edit.returnPressed.connect(lambda b=bar: self._focus_next(b))
            trans_edit.returnPressed.connect(lambda b=bar: self._focus_next(b))
            self.table.setCellWidget(row, self.COL_LYRIC, self._padded(lyric_edit))
            self.table.setCellWidget(row, self.COL_TRANSLATION, self._padded(trans_edit))

            play = QToolButton()
            play.setText("▶")
            play.setAutoRaise(True)
            play.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            play.setToolTip(t("从本小节起点播放 / 暂停试听"))
            play.setEnabled(self._on_audition is not None)
            play.clicked.connect(lambda _checked=False, b=bar: self._audition(b))
            self.table.setCellWidget(row, self.COL_PLAY, self._padded(play, 2, 4))

            self._rows[bar] = {
                "row": row,
                "notes": notes,
                "lyric": lyric_edit,
                "translation": trans_edit,
                "count_item": count_item,
                "play": play,
            }
        lay.addWidget(self.table, 1)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.notice = QLabel("")
        foot.addWidget(self.status, 1)
        foot.addWidget(self.notice, 0)
        lay.addLayout(foot)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(t("确定"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t("取消"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

        self.editor = _TextAdapter(self, "lyrics")
        self.translation_editor = _TextAdapter(self, "translation")

        self._loading = False
        self._refresh_all()

    # ------------------------------------------------------------------ 基本信息 / 时间
    def _stats_text(self) -> str:
        parts = [
            t("「{name}」", name=self._track.name),
            t("{count} 个音符", count=len(self._notes)),
        ]
        bar_count = self._project.bars if self._project is not None else len(self._bars)
        parts.append(t("{count} 小节", count=bar_count))
        if self._bpm:
            parts.append(f"{self._bpm} BPM")
            length = self._project.song_seconds() if self._project is not None else bar_count * self._bpb * 60.0 / self._bpm
            parts.append(t("全长 {length}", length=format_length(length)))
        return " · ".join(parts)

    def _bar_start_seconds(self, bar: int) -> float:
        if self._project is not None:
            return self._project.beat_to_seconds(self._project.bar_start_beat(bar))
        if not self._bpm:
            return 0.0
        return bar * self._bpb * 60.0 / self._bpm

    def _beats_seconds(self, beats: float) -> float:
        if not self._bpm:
            return 0.0
        return float(beats) * 60.0 / self._bpm

    def _bar_time_text(self, bar: int) -> str:
        if not self._bpm:
            return "—"
        return format_time(self._bar_start_seconds(bar))

    @staticmethod
    def _make_item(text: str) -> QTableWidgetItem:
        item = QTableWidgetItem(text)
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        item.setTextAlignment(int(Qt.AlignmentFlag.AlignCenter))
        return item

    @staticmethod
    def _padded(widget: QWidget, margin_h: int = 4, margin_v: int = 4) -> QWidget:
        box = QWidget()
        box_lay = QHBoxLayout(box)
        box_lay.setContentsMargins(margin_h, margin_v, margin_h, margin_v)
        box_lay.addWidget(widget)
        return box

    # ------------------------------------------------------------------ 数据读写
    def _line_bars(self) -> list[int | None]:
        """兼容旧接口：歌词文本每一行对应的小节序号；相邻小节之间空一行（None）。"""
        out: list[int | None] = []
        prev: int | None = None
        for bar in self._bars:
            if prev is not None and bar - prev > 1:
                out.append(None)
            out.append(bar)
            prev = bar
        return out

    def _bar_text(self) -> str:
        return "\n".join(
            "" if bar is None else " ".join(self._rows[bar]["lyric"].text().split())
            for bar in self._line_bars()
        )

    def _set_bar_text(self, text: str) -> None:
        lines = (text or "").split("\n")
        assigned: set[int] = set()
        self._loading = True
        for bar, line in zip(self._line_bars(), lines):
            if bar is None:
                continue
            self._rows[bar]["lyric"].setText(" ".join(line.split()))
            assigned.add(bar)
        for bar in self._bars:
            if bar not in assigned:
                self._rows[bar]["lyric"].setText("")
        self._loading = False
        self._refresh_all()

    def _translation_text(self) -> str:
        return "\n".join(
            "" if bar is None else " ".join(self._rows[bar]["translation"].text().split())
            for bar in self._line_bars()
        )

    def _set_translation_text(self, text: str) -> None:
        lines = (text or "").split("\n")
        assigned: set[int] = set()
        for bar, line in zip(self._line_bars(), lines):
            if bar is None:
                continue
            self._rows[bar]["translation"].setText(" ".join(line.split()))
            assigned.add(bar)
        for bar in self._bars:
            if bar not in assigned:
                self._rows[bar]["translation"].setText("")

    def lyrics_text(self) -> str:
        return "\n".join(" ".join(self._rows[bar]["lyric"].text().split()) for bar in self._bars)

    def tokens(self) -> list[str]:
        return [tok for bar in self._bars for tok in self._rows[bar]["lyric"].text().split()]

    def translations(self) -> dict[str, str]:
        mapping: dict[str, str] = {}
        for bar in self._bars:
            text = " ".join(self._rows[bar]["translation"].text().split())
            if text:
                mapping[str(bar)] = text
        return mapping

    # ------------------------------------------------------------------ 校验与状态
    def _row_state(self, bar: int) -> tuple[str, int, int]:
        filled = len(self._rows[bar]["lyric"].text().split())
        total = len(self._rows[bar]["notes"])
        if filled > total:
            return "error", filled, total
        if filled < total:
            return "warn", filled, total
        return "ok", filled, total

    def overflow_bars(self) -> list[int]:
        return [bar for bar in self._bars if self._row_state(bar)[0] == "error"]

    def short_bars(self) -> list[int]:
        return [bar for bar in self._bars if self._row_state(bar)[0] == "warn"]

    def _on_lyric_changed(self, bar: int) -> None:
        if self._loading or bar not in self._rows:
            return
        self._refresh_row(bar)
        self._refresh_status()
        if self.notice.text():
            self.notice.setText("")

    def _refresh_all(self) -> None:
        for bar in self._bars:
            self._refresh_row(bar)
        self._refresh_status()

    def _refresh_row(self, bar: int) -> None:
        info = self._rows[bar]
        state, filled, total = self._row_state(bar)
        edit: QLineEdit = info["lyric"]
        info["count_item"].setText(f"{filled}/{total}")
        if state == "error":
            color = QColor(_STATUS_ERROR)
            tip = t("多 {extra} 个音节：保存时多余的会被忽略", extra=filled - total)
            edit.setStyleSheet(f"QLineEdit {{ border: 1px solid {_STATUS_ERROR}; border-radius: 4px; }}")
        elif state == "warn":
            color = QColor(_STATUS_WARN)
            tip = t("少 {missing} 个音节：缺少的音符只会哼“啊”", missing=total - filled)
            edit.setStyleSheet(f"QLineEdit {{ border: 1px solid {_STATUS_WARN}; border-radius: 4px; }}")
        else:
            color = QColor(_STATUS_OK)
            tip = t("已填满：{filled} / {total} 个音节", filled=filled, total=total)
            edit.setStyleSheet("")
        info["count_item"].setForeground(color)
        info["count_item"].setToolTip(tip)
        edit.setToolTip(tip)

    def _refresh_status(self) -> None:
        total = sum(len(self._rows[bar]["notes"]) for bar in self._bars)
        filled = sum(len(self._rows[bar]["lyric"].text().split()) for bar in self._bars)
        issues: list[str] = []
        has_overflow = False
        for bar in self._bars:
            state, row_filled, row_total = self._row_state(bar)
            if state == "error":
                has_overflow = True
                issues.append(t("第 {bar} 小节多 {extra} 个音节", bar=bar + 1, extra=row_filled - row_total))
            elif state == "warn":
                issues.append(t("第 {bar} 小节少 {missing} 个音节", bar=bar + 1, missing=row_total - row_filled))
        if issues:
            shown = "; ".join(issues[:3])
            if len(issues) > 3:
                shown += t(" 等 {count} 处", count=len(issues))
            self.status.setText(t("⚠ {issues}（不足的音符哼“啊”，多余的会被忽略）", issues=shown))
            self.status.setStyleSheet(f"color: {_STATUS_ERROR if has_overflow else _STATUS_WARN};")
        else:
            self.status.setText(t("✓ 全部对齐：{filled} / {total} 个音节已填词", filled=filled, total=total))
            self.status.setStyleSheet(f"color: {_STATUS_OK};")

    def accept(self) -> None:
        overflow = self.overflow_bars()
        if overflow:
            names = "; ".join(t("第 {bar} 小节", bar=bar + 1) for bar in overflow[:3])
            if len(overflow) > 3:
                names += t(" 等 {count} 处", count=len(overflow))
            answer = QMessageBox.question(
                self,
                t("有多余的音节"),
                t("{bars} 填写的音节多于音符，保存时多余的会被忽略。仍要保存吗？", bars=names),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        super().accept()

    # ------------------------------------------------------------------ 交互：定位 / 试听
    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.FocusIn and not self._loading:
            bar = self._edit_bar.get(watched)
            if bar is not None:
                self._seek_bar(bar)
        return super().eventFilter(watched, event)

    def _on_cell_clicked(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._bars):
            self._seek_bar(self._bars[row])

    def _seek_bar(self, bar: int) -> None:
        if self._on_seek is not None:
            if self._project is not None:
                self._on_seek(float(self._project.bar_start_beat(bar)))
            else:
                self._on_seek(float(bar * self._bpb))

    def _audition(self, bar: int) -> None:
        if self._on_audition is None:
            return
        self.table.selectRow(self._rows[bar]["row"])
        self._on_audition(bar)

    def _focus_next(self, bar: int) -> None:
        """回车跳到下一个小节的歌词输入框，方便连续录入。"""
        if bar not in self._rows:
            return
        row = self._rows[bar]["row"]
        if row + 1 < len(self._bars):
            target = self._rows[self._bars[row + 1]]["lyric"]
            target.setFocus()
            target.selectAll()

    # ------------------------------------------------------------------ LRC 导入 / 导出
    def export_lrc_text(self) -> str:
        lines: list[LyricLine] = []
        for bar in self._bars:
            info = self._rows[bar]
            notes = info["notes"]
            tokens = info["lyric"].text().split()
            bar_seconds = self._bar_start_seconds(bar)
            words: list[tuple[float, str]] = []
            line_end: float | None = None
            last_time = bar_seconds
            for i, tok in enumerate(tokens):
                note = notes[i] if i < len(notes) else None
                if note is not None:
                    start_s = self._beats_seconds(note.start)
                    end_s = self._beats_seconds(note.start + note.length)
                else:
                    start_s = last_time
                    end_s = last_time
                last_time = end_s
                words.append((start_s, tok))
                line_end = end_s
            if not words:
                continue
            lines.append(
                LyricLine(
                    time=bar_seconds,
                    text=" ".join(tok for _, tok in words),
                    tokens=[tok for _, tok in words],
                    words=words,
                    end=line_end,
                    translation=" ".join(info["translation"].text().split()),
                )
            )
        title = ""
        bar_count = 0
        if self._project is not None:
            title = (getattr(self._project, "title", "") or "").strip()
            bar_count = int(getattr(self._project, "bars", 0) or 0)
        length = None
        if self._project is not None:
            length = self._project.song_seconds()
        elif self._bpm and bar_count:
            length = bar_count * self._bpb * 60.0 / self._bpm
        return build_lrc(
            lines,
            title=title or self._track.name,
            artist="FarisMC",
            length=length,
        )

    def export_lrc(self, path: str) -> str:
        Path(path).write_text(self.export_lrc_text(), encoding="utf-8")
        self._set_notice(t("已导出 LRC：{name}", name=Path(path).name))
        return path

    def import_lrc_text(self, text: str) -> int:
        parsed = parse_lrc(text)
        if not parsed or not self._bars:
            return 0
        buckets: dict[int, list[str]] = {}
        trans: dict[int, str] = {}
        used: set[int] = set()
        mapped = 0
        for line in parsed:
            tokens = list(line.tokens) or split_lyric_tokens(line.text)
            if not tokens and not line.translation:
                continue
            target: int | None = None
            if self._project is not None:
                # LRC 时间码精确到 0.01 秒，加一个小容差避免小节线前的时间落回上一小节
                beat = self._project.seconds_to_beat(max(0.0, line.time + 0.011))
                bar = self._project.bar_at_beat(max(0.0, beat))
                in_range = 0 <= bar < self._project.bars
                if not in_range:
                    bar = self._project.bars - 1
                if bar in self._rows:
                    target = bar
                else:
                    later = [b for b in self._bars if b > bar and b not in used]
                    earlier = [b for b in reversed(self._bars) if b < bar and b not in used]
                    target = later[0] if later else (earlier[0] if earlier else None)
            elif self._bpm:
                # LRC 时间码精确到 0.01 秒，加一个小容差避免小节线前的时间向下取整到上一小节
                bar = int((line.time + 0.011) * self._bpm / (60.0 * self._bpb))
                if bar in self._rows:
                    target = bar
                else:
                    later = [b for b in self._bars if b > bar and b not in used]
                    earlier = [b for b in reversed(self._bars) if b < bar and b not in used]
                    target = later[0] if later else (earlier[0] if earlier else None)
            else:
                remaining = [b for b in self._bars if b not in used]
                target = remaining[0] if remaining else None
            if target is None:
                continue
            used.add(target)
            buckets.setdefault(target, []).extend(tokens)
            if line.translation and target not in trans:
                trans[target] = " ".join(line.translation.split())
            mapped += 1
        self._loading = True
        for bar in self._bars:
            self._rows[bar]["lyric"].setText(" ".join(buckets.get(bar, [])))
            self._rows[bar]["translation"].setText(trans.get(bar, ""))
        self._loading = False
        self._refresh_all()
        return mapped

    def import_lrc(self, path: str) -> int:
        raw = Path(path).read_bytes()
        text: str | None = None
        for encoding in ("utf-8-sig", "utf-16", "gb18030"):
            try:
                text = raw.decode(encoding)
                break
            except (UnicodeError, LookupError):
                continue
        if text is None:
            text = raw.decode("utf-8", errors="replace")
        return self.import_lrc_text(text)

    def _suggested_lrc_name(self) -> str:
        title = ""
        if self._project is not None:
            title = (getattr(self._project, "title", "") or "").strip()
        base = f"{title} - {self._track.name}" if title else self._track.name
        for ch in '/\\:*?"<>|':
            base = base.replace(ch, "_")
        return (base.strip() or "lyrics") + ".lrc"

    def _set_notice(self, text: str) -> None:
        self.notice.setText(text)

    def _on_import_clicked(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, t("导入 LRC 歌词"), self._start_dir, t("LRC 歌词 (*.lrc);;所有文件 (*)")
        )
        if not path:
            return
        try:
            count = self.import_lrc(path)
        except OSError as exc:
            QMessageBox.warning(self, t("导入 LRC 歌词"), t("无法读取文件：{error}", error=str(exc)))
            return
        if count <= 0:
            QMessageBox.warning(self, t("导入 LRC 歌词"), t("没有在文件中找到带时间码的歌词行"))
            return
        self._start_dir = str(Path(path).parent)
        self._set_notice(t("已从 LRC 导入 {count} 行歌词，请检查对齐后点「确定」保存", count=count))

    def _on_export_clicked(self) -> None:
        default_name = self._suggested_lrc_name()
        suggested = str(Path(self._start_dir) / default_name) if self._start_dir else default_name
        path, _ = QFileDialog.getSaveFileName(self, t("导出 LRC 歌词"), suggested, t("LRC 歌词 (*.lrc)"))
        if not path:
            return
        if not path.lower().endswith(".lrc"):
            path += ".lrc"
        try:
            self.export_lrc(path)
        except OSError as exc:
            QMessageBox.warning(self, t("导出 LRC 歌词"), t("无法写入文件：{error}", error=str(exc)))
            return
        self._start_dir = str(Path(path).parent)
