"""左侧轨道列表。"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QSlider,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..i18n import t
from ..model import AUDIO_KIND, DRUM_INSTRUMENT, TRACK_EFFECTS, Track, instrument_choices
from . import icons, theme
from .widgets import ComboBox, InstrumentComboBox
from .browser import accept_library_drag, mime_ids


class TrackItem(QFrame):
    selected = Signal(int)
    changed = Signal(int, str)  # index, 参数名
    renameRequested = Signal(int)
    deleteRequested = Signal(int)
    duplicateRequested = Signal(int)
    moveUpRequested = Signal(int)
    moveDownRequested = Signal(int)

    def __init__(self, track: Track, index: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.track = track
        self.index = index
        self.is_first = index == 0
        self.is_last = False
        self._selected = False
        self.setObjectName("trackItem")
        self._build_ui()
        self._load_values()
        self.set_selected(False)
        self.refresh_theme()

    def _build_ui(self) -> None:
        self.setToolTip(t("单击选中 · 双击重命名 · 右键更多操作"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(11, 6, 8, 9)
        layout.setSpacing(4)

        head = QHBoxLayout()
        head.setSpacing(6)
        self.number_label = QLabel(str(self.index + 1))
        self.number_label.setFixedWidth(14)
        self.number_label.setStyleSheet("font-size:11px;")
        self.name_label = QLabel(self.track.name)
        self.name_label.setToolTip(t("双击重命名"))
        self.kind_label = QLabel(self._kind_text())
        self.kind_label.setStyleSheet("font-size:11px;")
        head.addWidget(self.number_label)
        head.addWidget(self.name_label, 1)
        head.addWidget(self.kind_label)
        layout.addLayout(head)

        row2 = QHBoxLayout()
        row2.setSpacing(4)
        self.mute_btn = QToolButton()
        self.mute_btn.setObjectName("muteBtn")
        self.mute_btn.setText("M")
        self.mute_btn.setCheckable(True)
        self.mute_btn.setToolTip(t("静音（Mute）"))
        self.mute_btn.setFixedSize(24, 22)
        self.mute_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.solo_btn = QToolButton()
        self.solo_btn.setObjectName("soloBtn")
        self.solo_btn.setText("S")
        self.solo_btn.setCheckable(True)
        self.solo_btn.setToolTip(t("独奏（Solo）：只听独奏的轨道"))
        self.solo_btn.setFixedSize(24, 22)
        self.solo_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.instrument_combo = InstrumentComboBox()
        self.instrument_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.instrument_combo.setToolTip(t("音色"))
        if self.track.kind == "drum":
            self.instrument_combo.addItem(t("鼓组"), DRUM_INSTRUMENT)
            self.instrument_combo.setEnabled(False)
        elif self.track.kind == AUDIO_KIND:
            self.instrument_combo.addItem(t("音频"), AUDIO_KIND)
            self.instrument_combo.setEnabled(False)
        else:
            for key, label in instrument_choices():
                self.instrument_combo.addItem(t(label), key)
        row2.addWidget(self.mute_btn)
        row2.addWidget(self.solo_btn)
        row2.addWidget(self.instrument_combo, 1)
        layout.addLayout(row2)

        row3 = QHBoxLayout()
        row3.setSpacing(6)
        self.volume_label = QLabel(t("音量"))
        self.volume_label.setFixedWidth(46)
        self.volume_label.setStyleSheet("font-size:11px;")
        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.volume_slider.setToolTip(t("轨道音量 0–100%"))
        row3.addWidget(self.volume_label)
        row3.addWidget(self.volume_slider, 1)
        layout.addLayout(row3)

        row4 = QHBoxLayout()
        row4.setSpacing(6)
        self.pan_label = QLabel(t("声像"))
        self.pan_label.setFixedWidth(46)
        self.pan_label.setStyleSheet("font-size:11px;")
        self.pan_slider = QSlider(Qt.Orientation.Horizontal)
        self.pan_slider.setRange(-100, 100)
        self.pan_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.pan_slider.setToolTip(t("声像：左 -100 ～ 居中 0 ～ 右 +100"))
        row4.addWidget(self.pan_label)
        row4.addWidget(self.pan_slider, 1)
        layout.addLayout(row4)

        row5 = QHBoxLayout()
        row5.setSpacing(6)
        self.effect_label = QLabel(t("效果"))
        self.effect_label.setFixedWidth(46)
        self.effect_label.setStyleSheet("font-size:11px;")
        self.effect_combo = ComboBox()
        self.effect_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.effect_combo.setToolTip(t("轨道内置效果：无 / 延迟 / 混响"))
        for key, label in TRACK_EFFECTS:
            self.effect_combo.addItem(t(label), key)
        row5.addWidget(self.effect_label)
        row5.addWidget(self.effect_combo, 1)
        layout.addLayout(row5)

        self.mute_btn.toggled.connect(self._on_mute)
        self.solo_btn.toggled.connect(self._on_solo)
        self.instrument_combo.currentIndexChanged.connect(self._on_instrument)
        self.volume_slider.valueChanged.connect(self._on_volume)
        self.pan_slider.valueChanged.connect(self._on_pan)
        self.effect_combo.currentIndexChanged.connect(self._on_effect)

    def _kind_text(self) -> str:
        if self.track.kind == "melody":
            return t("旋律")
        if self.track.kind == "drum":
            return t("鼓机")
        return t("音频")

    def _load_values(self) -> None:
        track = self.track
        widgets = (self.mute_btn, self.solo_btn, self.instrument_combo, self.volume_slider,
                   self.pan_slider, self.effect_combo)
        for w in widgets:
            w.blockSignals(True)
        self.mute_btn.setChecked(bool(track.mute))
        self.solo_btn.setChecked(bool(track.solo))
        if track.kind == "melody":
            idx = self.instrument_combo.findData(track.instrument)
            if idx >= 0:
                self.instrument_combo.setCurrentIndex(idx)
        self.volume_slider.setValue(int(round(track.volume * 100)))
        self.pan_slider.setValue(int(round(track.pan * 100)))
        eff_idx = self.effect_combo.findData(getattr(track, "effect", "none"))
        self.effect_combo.setCurrentIndex(eff_idx if eff_idx >= 0 else 0)
        for w in widgets:
            w.blockSignals(False)

    def refresh_values(self) -> None:
        """外部（混音台）修改参数后刷新控件显示。"""
        self._load_values()

    def refresh_instruments(self) -> None:
        """扩展包导入 / 卸载后重建音色下拉项（保留当前选中音色）。"""
        if self.track.kind != "melody":
            return
        self.instrument_combo.blockSignals(True)
        self.instrument_combo.clear()
        for key, label in instrument_choices():
            self.instrument_combo.addItem(t(label), key)
        idx = self.instrument_combo.findData(self.track.instrument)
        if idx < 0 and self.instrument_combo.count():
            idx = 0
        if idx >= 0:
            self.instrument_combo.setCurrentIndex(idx)
        self.instrument_combo.blockSignals(False)

    def refresh_theme(self) -> None:
        dim = f"color:{theme.TEXT_FAINT}; font-size:11px;"
        for label in (self.number_label, self.kind_label, self.volume_label, self.pan_label, self.effect_label):
            label.setStyleSheet(dim)
        self.update()

    def refresh_icons(self) -> None:
        """轨道条目内的 M / S 等文字按钮不随主题换图标。"""

    def retranslate(self) -> None:
        self.setToolTip(t("单击选中 · 双击重命名 · 右键更多操作"))
        self.name_label.setToolTip(t("双击重命名"))
        self.kind_label.setText(self._kind_text())
        self.mute_btn.setToolTip(t("静音（Mute）"))
        self.solo_btn.setToolTip(t("独奏（Solo）：只听独奏的轨道"))
        self.instrument_combo.setToolTip(t("音色"))
        melody_labels = dict(instrument_choices())
        for i in range(self.instrument_combo.count()):
            data = self.instrument_combo.itemData(i)
            if data == DRUM_INSTRUMENT:
                self.instrument_combo.setItemText(i, t("鼓组"))
            elif data == AUDIO_KIND:
                self.instrument_combo.setItemText(i, t("音频"))
            else:
                self.instrument_combo.setItemText(i, t(melody_labels.get(data, str(data))))
        self.volume_label.setText(t("音量"))
        self.volume_slider.setToolTip(t("轨道音量 0–100%"))
        self.pan_label.setText(t("声像"))
        self.pan_slider.setToolTip(t("声像：左 -100 ～ 居中 0 ～ 右 +100"))
        self.effect_label.setText(t("效果"))
        self.effect_combo.setToolTip(t("轨道内置效果：无 / 延迟 / 混响"))
        effect_labels = dict(TRACK_EFFECTS)
        for i in range(self.effect_combo.count()):
            data = self.effect_combo.itemData(i)
            self.effect_combo.setItemText(i, t(effect_labels.get(data, str(data))))

    def set_selected(self, selected: bool) -> None:
        selected = bool(selected)
        if selected == self._selected:
            return
        self._selected = selected
        font = self.name_label.font()
        font.setBold(selected)
        self.name_label.setFont(font)
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        p = QPainter(self)
        if self._selected:
            p.fillRect(self.rect(), QColor(theme.TRACK_SELECTED_BG))
            p.fillRect(0, 0, 3, self.height(), QColor(theme.ACCENT))
        p.setPen(QPen(QColor(theme.TRACK_BORDER), 1))
        p.drawLine(0, self.height() - 1, self.width(), self.height() - 1)

    # ---------------- 参数变化 ----------------
    def _on_mute(self, checked: bool) -> None:
        self.track.mute = bool(checked)
        self.changed.emit(self.index, "mute")

    def _on_solo(self, checked: bool) -> None:
        self.track.solo = bool(checked)
        self.changed.emit(self.index, "solo")

    def _on_instrument(self, _idx: int) -> None:
        key = self.instrument_combo.currentData()
        if self.track.kind == "melody" and key and key != self.track.instrument:
            self.track.instrument = key
            self.changed.emit(self.index, "instrument")

    def _on_volume(self, value: int) -> None:
        self.track.volume = value / 100.0
        self.changed.emit(self.index, "volume")

    def _on_pan(self, value: int) -> None:
        self.track.pan = value / 100.0
        self.changed.emit(self.index, "pan")

    def _on_effect(self, _idx: int) -> None:
        key = self.effect_combo.currentData()
        if key and key != getattr(self.track, "effect", "none"):
            self.track.effect = key
            self.changed.emit(self.index, "effect")

    # ---------------- 鼠标 ----------------
    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.selected.emit(self.index)
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.renameRequested.emit(self.index)

    def contextMenuEvent(self, e) -> None:
        menu = QMenu(self)
        act_rename = menu.addAction(t("重命名…"))
        act_duplicate = menu.addAction(t("复制轨道"))
        act_up = menu.addAction(t("上移"))
        act_up.setEnabled(not self.is_first)
        act_down = menu.addAction(t("下移"))
        act_down.setEnabled(not self.is_last)
        menu.addSeparator()
        act_delete = menu.addAction(t("删除轨道"))
        chosen = menu.exec(e.globalPos())
        if chosen is None:
            return
        if chosen == act_rename:
            self.renameRequested.emit(self.index)
        elif chosen == act_duplicate:
            self.duplicateRequested.emit(self.index)
        elif chosen == act_up and not self.is_first:
            self.moveUpRequested.emit(self.index)
        elif chosen == act_down and not self.is_last:
            self.moveDownRequested.emit(self.index)
        elif chosen == act_delete:
            self.deleteRequested.emit(self.index)


class TrackListPanel(QWidget):
    trackSelected = Signal(int)
    trackChanged = Signal(int, str)
    addRequested = Signal(str)
    renameRequested = Signal(int)
    deleteRequested = Signal(int)
    duplicateRequested = Signal(int)
    moveUpRequested = Signal(int)
    moveDownRequested = Signal(int)
    libraryDropRequested = Signal(str, int)  # 素材 id, 轨道序号（-1 = 无）

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setMinimumWidth(240)
        self.setMaximumWidth(340)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.header = QLabel(t("轨道"))
        layout.addWidget(self.header)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.container = QWidget()
        self.container.setObjectName("trackListContainer")
        self.vbox = QVBoxLayout(self.container)
        self.vbox.setContentsMargins(0, 0, 0, 0)
        self.vbox.setSpacing(0)
        self.scroll.setWidget(self.container)
        layout.addWidget(self.scroll, 1)

        holder = QWidget()
        h = QHBoxLayout(holder)
        h.setContentsMargins(8, 8, 8, 8)
        self.add_btn = QPushButton(t("添加轨道"))
        self.add_btn.setObjectName("addTrackBtn")
        self.add_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.add_btn.setIconSize(QSize(14, 14))
        self.add_btn.setMinimumHeight(30)
        self.add_btn.setToolTip(t("添加旋律轨、鼓组轨或音频轨（最多 16 条）"))
        self.add_btn.clicked.connect(self._show_add_menu)
        h.addWidget(self.add_btn)
        layout.addWidget(holder)

        self.items: list[TrackItem] = []
        self.refresh_icons()
        self.refresh_theme()

    # ------------------------------------------------------------------ 素材库拖入（v1.0 FR-X2）
    def dragEnterEvent(self, event) -> None:
        if accept_library_drag(event):
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if accept_library_drag(event):
            return
        super().dragMoveEvent(event)

    def _drop_track_index(self, pos) -> int:
        pt = self.container.mapFrom(self, pos.toPoint())
        for i, item in enumerate(self.items):
            if item.geometry().contains(pt):
                return i
        return -1

    def dropEvent(self, event) -> None:
        ids = mime_ids(event.mimeData())
        if not ids:
            super().dropEvent(event)
            return
        index = self._drop_track_index(event.position())
        event.acceptProposedAction()
        self.libraryDropRequested.emit(ids[0], index)

    def refresh_theme(self) -> None:
        self.header.setStyleSheet(f"padding: 6px 10px 4px 10px; color: {theme.TEXT_DIM}; font-size: 12px;")
        self.container.setStyleSheet(f"#trackListContainer {{ background: {theme.SIDEBAR_BG}; }}")
        for item in self.items:
            item.refresh_theme()

    def refresh_icons(self) -> None:
        self.add_btn.setIcon(icons.icon("plus", size=14))
        for item in self.items:
            item.refresh_icons()

    def retranslate(self) -> None:
        self.header.setText(t("轨道"))
        self.add_btn.setText(t("添加轨道"))
        self.add_btn.setToolTip(t("添加旋律轨、鼓组轨或音频轨（最多 16 条）"))
        for item in self.items:
            item.retranslate()

    def refresh_instruments(self) -> None:
        for item in self.items:
            item.refresh_instruments()

    def _show_add_menu(self) -> None:
        menu = QMenu(self)
        act_melody = menu.addAction(icons.icon("music", size=16), t("旋律轨（钢琴卷帘）"))
        act_drum = menu.addAction(icons.icon("drum", size=16), t("鼓组轨（步进鼓机）"))
        act_audio = menu.addAction(icons.icon("file-audio", size=16), t("音频轨（录音 / 导入音频）"))
        pos = self.add_btn.mapToGlobal(self.add_btn.rect().bottomLeft())
        chosen = menu.exec(pos)
        if chosen == act_melody:
            self.addRequested.emit("melody")
        elif chosen == act_drum:
            self.addRequested.emit("drum")
        elif chosen == act_audio:
            self.addRequested.emit("audio")

    def set_tracks(self, tracks: list[Track], selected_index: int) -> None:
        while self.vbox.count():
            item = self.vbox.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.items = []
        n = len(tracks)
        for i, track in enumerate(tracks):
            item = TrackItem(track, i)
            item.is_first = i == 0
            item.is_last = i == n - 1
            item.selected.connect(self.trackSelected)
            item.changed.connect(self.trackChanged)
            item.renameRequested.connect(self.renameRequested)
            item.deleteRequested.connect(self.deleteRequested)
            item.duplicateRequested.connect(self.duplicateRequested)
            item.moveUpRequested.connect(self.moveUpRequested)
            item.moveDownRequested.connect(self.moveDownRequested)
            self.vbox.addWidget(item)
            self.items.append(item)
        self.vbox.addStretch(1)
        self.select(selected_index)

    def select(self, index: int) -> None:
        for i, item in enumerate(self.items):
            item.set_selected(i == index)
