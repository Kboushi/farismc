"""表现力工具对话框：节奏与量化工具（Swing / Groove / 量化 / 人性化）与和弦编辑器。"""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QGridLayout,
    QGroupBox,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .. import performance
from ..i18n import t
from ..model import Note, Project, Track
from .keyboard import note_name
from .widgets import ComboBox

_GRID_CHOICES: list[tuple[str, float]] = [("1/4", 1.0), ("1/8", 0.5), ("1/16", 0.25), ("1/32", 0.125)]
_SWING_GRID_CHOICES: list[tuple[str, float]] = [("1/8", 0.5), ("1/16", 0.25)]


class RhythmToolsDialog(QDialog):
    """节奏与量化工具：勾选要执行的操作并设置参数，确定后由主窗口一次性应用（可撤销）。"""

    def __init__(
        self,
        project: Project,
        track: Track,
        *,
        selection_range: tuple[int, int] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.project = project
        self.track = track
        self.extracted_template: dict | None = None
        self.setWindowTitle(t("节奏与量化工具"))
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)

        # ---------- 作用范围 ----------
        scope_box = QGroupBox(t("作用范围"))
        scope_layout = QGridLayout(scope_box)
        self.scope_all = QCheckBox(t("整轨"))
        self.scope_all.setChecked(selection_range is None)
        self.start_bar = QSpinBox(self)
        self.start_bar.setRange(1, max(1, project.bars))
        self.end_bar = QSpinBox(self)
        self.end_bar.setRange(1, max(1, project.bars))
        if selection_range is not None:
            start_bar, end_bar = selection_range
            self.start_bar.setValue(max(1, min(project.bars, int(start_bar) + 1)))
            self.end_bar.setValue(max(1, min(project.bars, int(end_bar))))
        else:
            self.start_bar.setValue(1)
            self.end_bar.setValue(project.bars)
        if self.end_bar.value() < self.start_bar.value():
            self.end_bar.setValue(self.start_bar.value())
        self._scope_start_label = QLabel(t("开始小节"))
        self._scope_end_label = QLabel(t("结束小节"))
        scope_layout.addWidget(self.scope_all, 0, 0, 1, 4)
        scope_layout.addWidget(self._scope_start_label, 1, 0)
        scope_layout.addWidget(self.start_bar, 1, 1)
        scope_layout.addWidget(self._scope_end_label, 1, 2)
        scope_layout.addWidget(self.end_bar, 1, 3)
        self.scope_all.toggled.connect(self._sync_scope)
        self.start_bar.valueChanged.connect(self._sync_scope)
        layout.addWidget(scope_box)

        # ---------- 量化 ----------
        quant_box = QGroupBox(t("量化"))
        quant_grid = QGridLayout(quant_box)
        self.quantize_enabled = QCheckBox(t("启用量化"))
        self.quantize_grid = ComboBox(self)
        for label, beats in _GRID_CHOICES:
            self.quantize_grid.addItem(label, float(beats))
        self.quantize_grid.setCurrentIndex(2)  # 1/16
        self.quantize_strength = QDoubleSpinBox(self)
        self.quantize_strength.setRange(0.0, 100.0)
        self.quantize_strength.setSingleStep(5.0)
        self.quantize_strength.setDecimals(0)
        self.quantize_strength.setSuffix(" %")
        self.quantize_strength.setValue(100.0)
        quant_grid.addWidget(self.quantize_enabled, 0, 0, 1, 4)
        quant_grid.addWidget(QLabel(t("网格")), 1, 0)
        quant_grid.addWidget(self.quantize_grid, 1, 1)
        quant_grid.addWidget(QLabel(t("强度")), 1, 2)
        quant_grid.addWidget(self.quantize_strength, 1, 3)
        layout.addWidget(quant_box)

        # ---------- Swing ----------
        swing_box = QGroupBox(t("Swing"))
        swing_grid = QGridLayout(swing_box)
        self.swing_enabled = QCheckBox(t("启用 Swing"))
        self.swing_grid = ComboBox(self)
        for label, beats in _SWING_GRID_CHOICES:
            self.swing_grid.addItem(label, float(beats))
        self.swing_percent = QDoubleSpinBox(self)
        self.swing_percent.setRange(50.0, 75.0)
        self.swing_percent.setSingleStep(1.0)
        self.swing_percent.setDecimals(1)
        self.swing_percent.setSuffix(" %")
        self.swing_percent.setValue(60.0)
        self.swing_strength = QDoubleSpinBox(self)
        self.swing_strength.setRange(0.0, 100.0)
        self.swing_strength.setSingleStep(5.0)
        self.swing_strength.setDecimals(0)
        self.swing_strength.setSuffix(" %")
        self.swing_strength.setValue(100.0)
        swing_grid.addWidget(self.swing_enabled, 0, 0, 1, 4)
        swing_grid.addWidget(QLabel(t("网格")), 1, 0)
        swing_grid.addWidget(self.swing_grid, 1, 1)
        swing_grid.addWidget(QLabel(t("Swing 比例")), 1, 2)
        swing_grid.addWidget(self.swing_percent, 1, 3)
        swing_grid.addWidget(QLabel(t("强度")), 2, 2)
        swing_grid.addWidget(self.swing_strength, 2, 3)
        layout.addWidget(swing_box)

        # ---------- 人性化 ----------
        human_box = QGroupBox(t("人性化"))
        human_grid = QGridLayout(human_box)
        self.humanize_enabled = QCheckBox(t("启用人性化"))
        self.humanize_time = QDoubleSpinBox(self)
        self.humanize_time.setRange(0.0, 0.25)
        self.humanize_time.setSingleStep(0.005)
        self.humanize_time.setDecimals(3)
        self.humanize_time.setSuffix(" " + t("拍"))
        self.humanize_time.setValue(0.02)
        self.humanize_velocity = QSpinBox(self)
        self.humanize_velocity.setRange(0, 40)
        self.humanize_velocity.setValue(10)
        self.humanize_length = QDoubleSpinBox(self)
        self.humanize_length.setRange(0.0, 50.0)
        self.humanize_length.setSingleStep(1.0)
        self.humanize_length.setDecimals(0)
        self.humanize_length.setSuffix(" %")
        self.humanize_length.setValue(8.0)
        human_grid.addWidget(self.humanize_enabled, 0, 0, 1, 4)
        human_grid.addWidget(QLabel(t("时间偏移")), 1, 0)
        human_grid.addWidget(self.humanize_time, 1, 1)
        human_grid.addWidget(QLabel(t("力度偏移")), 1, 2)
        human_grid.addWidget(self.humanize_velocity, 1, 3)
        human_grid.addWidget(QLabel(t("音长偏移")), 2, 0)
        human_grid.addWidget(self.humanize_length, 2, 1)
        layout.addWidget(human_box)

        # ---------- Groove ----------
        groove_box = QGroupBox(t("Groove 模板"))
        groove_grid = QGridLayout(groove_box)
        self.groove_enabled = QCheckBox(t("启用 Groove"))
        self.groove_combo = ComboBox(self)
        for key in ("straight8", "swing8_60", "swing8_66", "shuffle16", "laidback", "push16"):
            template = performance.GROOVE_BUILTINS[key]
            self.groove_combo.addItem(t(template["name"]), template)
        self.groove_combo.setCurrentIndex(1)
        self.groove_strength = QDoubleSpinBox(self)
        self.groove_strength.setRange(0.0, 100.0)
        self.groove_strength.setSingleStep(5.0)
        self.groove_strength.setDecimals(0)
        self.groove_strength.setSuffix(" %")
        self.groove_strength.setValue(100.0)
        self.extract_btn = QPushButton(t("从音符提取 Groove"))
        self.extract_btn.clicked.connect(self.extract_current)
        self.extract_label = QLabel(t("使用内置模板或从当前轨道提取"))
        self.extract_label.setWordWrap(True)
        groove_grid.addWidget(self.groove_enabled, 0, 0, 1, 4)
        groove_grid.addWidget(QLabel(t("模板")), 1, 0)
        groove_grid.addWidget(self.groove_combo, 1, 1, 1, 3)
        groove_grid.addWidget(QLabel(t("强度")), 2, 0)
        groove_grid.addWidget(self.groove_strength, 2, 1)
        groove_grid.addWidget(self.extract_btn, 2, 2, 1, 2)
        groove_grid.addWidget(self.extract_label, 3, 0, 1, 4)
        layout.addWidget(groove_box)

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(t("应用"))
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t("取消"))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self._sync_scope()

    def _sync_scope(self, *_args) -> None:
        all_track = bool(self.scope_all.isChecked())
        self.start_bar.setEnabled(not all_track)
        self.end_bar.setEnabled(not all_track)
        if not all_track and self.end_bar.value() < self.start_bar.value():
            self.end_bar.setValue(self.start_bar.value())

    def scope_bars(self) -> tuple[int, int] | None:
        """返回 0 基 [start_bar, end_bar) 小节范围；整轨时返回 None。"""
        if self.scope_all.isChecked():
            return None
        start = max(1, int(self.start_bar.value()))
        end = max(start, int(self.end_bar.value()))
        return start - 1, end

    def extract_current(self, *_args) -> dict:
        """从当前轨道（按作用范围）提取 Groove 模板并加入模板下拉框。"""
        scope = self.scope_bars()
        start_beat = end_beat = None
        if scope is not None:
            start_beat, end_beat = self.project.bar_range_beats(scope[0], scope[1])
        template = performance.extract_groove(
            self.track.notes, grid=0.25, steps=8,
            name=self.track.name or "Extracted",
            start_beat=start_beat, end_beat=end_beat,
        )
        self.extracted_template = template
        self.groove_combo.addItem(f"{t('提取')}: {template['name']}", template)
        self.groove_combo.setCurrentIndex(self.groove_combo.count() - 1)
        self.groove_enabled.setChecked(True)
        self.extract_label.setText(
            t("时间偏移") + ": " + ", ".join(f"{v:+.3f}" for v in template["timing"])
            + "   " + t("力度偏移") + ": " + ", ".join(f"{v:+d}" for v in template["velocity"])
        )
        return template

    def result_params(self) -> dict:
        """收集已勾选操作的参数；未勾选的操作为 None。"""
        quantize = None
        if self.quantize_enabled.isChecked():
            quantize = {
                "grid": float(self.quantize_grid.currentData() or 0.25),
                "strength": float(self.quantize_strength.value()) / 100.0,
            }
        swing = None
        if self.swing_enabled.isChecked():
            swing = {
                "grid": float(self.swing_grid.currentData() or 0.5),
                "percent": float(self.swing_percent.value()),
                "strength": float(self.swing_strength.value()) / 100.0,
            }
        humanize = None
        if self.humanize_enabled.isChecked():
            humanize = {
                "time": float(self.humanize_time.value()),
                "velocity": int(self.humanize_velocity.value()),
                "length": float(self.humanize_length.value()),
            }
        groove = None
        if self.groove_enabled.isChecked():
            template = self.groove_combo.currentData()
            if isinstance(template, dict):
                groove = {
                    "template": template,
                    "strength": float(self.groove_strength.value()) / 100.0,
                }
        return {
            "scope": self.scope_bars(),
            "quantize": quantize,
            "swing": swing,
            "humanize": humanize,
            "groove": groove,
        }


class ChordEditorDialog(QDialog):
    """和弦编辑器：选择小节与常用和弦，标记和弦或一键铺入所选轨道。"""

    markRequested = Signal(int, str)
    applyRequested = Signal(int, str, bool)
    clearRequested = Signal(int)

    def __init__(self, project: Project, track: Track | None = None, bar: int = 0,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project = project
        self.track = track
        self.setWindowTitle(t("和弦编辑器"))
        self.setMinimumWidth(380)
        layout = QVBoxLayout(self)

        grid = QGridLayout()
        grid.addWidget(QLabel(t("小节")), 0, 0)
        self.bar_spin = QSpinBox(self)
        self.bar_spin.setRange(1, max(1, project.bars))
        self.bar_spin.setValue(max(1, min(project.bars, int(bar) + 1)))
        grid.addWidget(self.bar_spin, 0, 1)
        grid.addWidget(QLabel(t("根音")), 0, 2)
        self.root_combo = ComboBox(self)
        for i, name in enumerate(performance.NOTE_NAMES):
            self.root_combo.addItem(name, i)
        grid.addWidget(self.root_combo, 0, 3)
        grid.addWidget(QLabel(t("和弦类型")), 1, 0)
        self.quality_combo = ComboBox(self)
        for key, label, _iv, _suffix in performance.CHORD_PRESETS:
            self.quality_combo.addItem(t(label), key)
        self.quality_combo.setCurrentIndex(8)  # 属七和弦
        grid.addWidget(self.quality_combo, 1, 1, 1, 3)
        layout.addLayout(grid)

        self.symbol_label = QLabel("")
        font = self.symbol_label.font()
        font.setPointSize(font.pointSize() + 4)
        font.setBold(True)
        self.symbol_label.setFont(font)
        layout.addWidget(self.symbol_label)
        self.pitches_label = QLabel("")
        layout.addWidget(self.pitches_label)
        self.marker_label = QLabel("")
        layout.addWidget(self.marker_label)
        self.chords_label = QLabel("")
        self.chords_label.setWordWrap(True)
        layout.addWidget(self.chords_label)

        self.replace_notes = QCheckBox(t("铺和弦时替换当前小节音符"))
        self.replace_notes.setChecked(True)
        layout.addWidget(self.replace_notes)
        self.apply_btn = QPushButton(t("铺和弦到当前小节"))
        self.apply_btn.clicked.connect(self._emit_apply)
        layout.addWidget(self.apply_btn)
        row = QGridLayout()
        self.mark_btn = QPushButton(t("标记当前小节"))
        self.mark_btn.clicked.connect(self._emit_mark)
        self.clear_btn = QPushButton(t("清除小节标记"))
        self.clear_btn.clicked.connect(self._emit_clear)
        row.addWidget(self.mark_btn, 0, 0)
        row.addWidget(self.clear_btn, 0, 1)
        layout.addLayout(row)
        close_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close_box.button(QDialogButtonBox.StandardButton.Close).setText(t("关闭"))
        close_box.rejected.connect(self.reject)
        close_box.accepted.connect(self.accept)
        layout.addWidget(close_box)

        self.bar_spin.valueChanged.connect(self._update_preview)
        self.root_combo.currentIndexChanged.connect(self._update_preview)
        self.quality_combo.currentIndexChanged.connect(self._update_preview)
        self._update_preview()

    def selected_bar(self) -> int:
        return int(self.bar_spin.value()) - 1

    def selected_root(self) -> int:
        data = self.root_combo.currentData()
        return int(data) if data is not None else 0

    def selected_quality(self) -> str:
        return str(self.quality_combo.currentData() or "major")

    def selected_symbol(self) -> str:
        return performance.chord_symbol(self.selected_root(), self.selected_quality())

    def selected_pitches(self, octave: int = 4) -> list[int]:
        return performance.chord_pitches(self.selected_root(), self.selected_quality(), octave=octave)

    def _update_preview(self, *_args) -> None:
        bar = self.selected_bar()
        symbol = self.selected_symbol()
        pitches = self.selected_pitches()
        self.symbol_label.setText(symbol)
        self.pitches_label.setText(" ".join(note_name(p) for p in pitches))
        existing = self.project.chord_at_bar(bar)
        self.marker_label.setText(
            t("当前小节标记：{symbol}", symbol=existing) if existing else t("当前小节尚未标记和弦")
        )
        entries = [
            f"{int(k) + 1}: {v}"
            for k, v in sorted(self.project.chords.items(), key=lambda kv: int(kv[0]))
            if str(v).strip()
        ]
        self.chords_label.setText((t("和弦进行：") + "   ".join(entries)) if entries else "")
        can_apply = self.track is not None and getattr(self.track, "kind", "melody") == "melody"
        self.apply_btn.setEnabled(bool(can_apply))

    def _emit_mark(self) -> None:
        self.markRequested.emit(self.selected_bar(), self.selected_symbol())
        self._update_preview()

    def _emit_apply(self) -> None:
        self.applyRequested.emit(self.selected_bar(), self.selected_symbol(), bool(self.replace_notes.isChecked()))
        self._update_preview()

    def _emit_clear(self) -> None:
        self.clearRequested.emit(self.selected_bar())
        self._update_preview()
