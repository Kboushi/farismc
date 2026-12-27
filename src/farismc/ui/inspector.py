"""右侧乐器参数检查器：合成器宏参数、琶音器、音阶锁定与采样器设置。"""
from __future__ import annotations

import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .. import performance, synth
from ..i18n import t
from ..model import Project, Track, instrument_display_name
from .widgets import ComboBox

PARAM_LABELS: dict[str, str] = {
    "attack": "起音 Attack",
    "decay": "衰减 Decay",
    "sustain": "延音 Sustain",
    "release": "释音 Release",
    "cutoff": "截止频率 Cutoff",
    "resonance": "共振 Resonance",
    "detune": "失谐 Detune",
    "tone": "音色明暗 Tone",
    "vibrato": "颤音 Vibrato",
    "vibrato_rate": "颤音速率 Vibrato Rate",
    "mix": "干湿比 Mix",
    "natural": "自然变化 Natural",
}
_PARAM_STEPS: dict[str, tuple[float, int, str]] = {
    "attack": (0.01, 2, " s"),
    "decay": (0.01, 2, " s"),
    "sustain": (0.01, 2, ""),
    "release": (0.01, 2, " s"),
    "cutoff": (50.0, 0, " Hz"),
    "resonance": (0.1, 1, ""),
    "detune": (1.0, 0, " ct"),
    "tone": (0.05, 2, ""),
    "vibrato": (1.0, 0, " ct"),
    "vibrato_rate": (0.1, 1, " Hz"),
    "mix": (0.01, 2, ""),
    "natural": (5.0, 0, " %"),
}


class InspectorPanel(QWidget):
    synthParamsChanged = Signal(dict)
    arpChanged = Signal(dict)
    scaleChanged = Signal(dict)
    samplerChanged = Signal(dict)
    sampleLoadRequested = Signal()
    pluginInstrumentChanged = Signal(str)
    pluginEffectAddRequested = Signal()
    pluginEffectEditRequested = Signal(int)
    pluginEffectRemoveRequested = Signal(int)
    pluginEffectToggled = Signal(int, bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project: Project | None = None
        self.track: Track | None = None
        self._loading = False
        self._plugin_loading = False
        self._instrument_plugins: list[dict] = []
        self.setObjectName("InspectorPanel")
        self.setMinimumWidth(204)
        self.setMaximumWidth(380)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self._title = QLabel(t("检查器"))
        self._title.setContentsMargins(10, 8, 10, 4)
        self._title.setStyleSheet("font-weight: 600;")
        outer.addWidget(self._title)
        self._track_label = QLabel("")
        self._track_label.setContentsMargins(10, 0, 10, 6)
        self._track_label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        outer.addWidget(self._track_label)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget(scroll)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)
        root = QVBoxLayout(content)
        root.setContentsMargins(8, 4, 8, 10)
        root.setSpacing(8)

        # ---------- 合成器宏参数 ----------
        self._synth_title = QLabel(t("乐器参数"))
        self._synth_title.setStyleSheet("font-weight: 600;")
        root.addWidget(self._synth_title)
        synth_grid = QGridLayout()
        synth_grid.setHorizontalSpacing(6)
        synth_grid.setVerticalSpacing(4)
        self.param_spins: dict[str, QDoubleSpinBox] = {}
        self._param_labels: dict[str, QLabel] = {}
        for row, (name, lo, hi, default) in enumerate(synth.SYNTH_PARAM_SPECS):
            label = QLabel(t(PARAM_LABELS[name]))
            label.setToolTip(t(PARAM_LABELS[name]))
            spin = QDoubleSpinBox(self)
            spin.setRange(float(lo), float(hi))
            step, decimals, suffix = _PARAM_STEPS[name]
            spin.setSingleStep(step)
            spin.setDecimals(decimals)
            if suffix:
                spin.setSuffix(suffix)
            spin.setValue(float(default))
            spin.setKeyboardTracking(False)
            spin.setMinimumWidth(96)
            spin.valueChanged.connect(self._emit_synth_params)
            synth_grid.addWidget(label, row, 0)
            synth_grid.addWidget(spin, row, 1)
            self.param_spins[name] = spin
            self._param_labels[name] = label
        root.addLayout(synth_grid)
        self.reset_btn = QPushButton(t("重置音色参数"))
        self.reset_btn.clicked.connect(self._reset_synth_params)
        root.addWidget(self.reset_btn)

        # ---------- 插件（AU / VST3） ----------
        self._plugin_title = QLabel(t("乐器插件"))
        self._plugin_title.setStyleSheet("font-weight: 600;")
        root.addWidget(self._plugin_title)
        self.plugin_instrument_combo = ComboBox(self)
        self.plugin_instrument_combo.setToolTip(t("用 AU / VST3 乐器插件替代内置合成器（插件在隔离的子进程中运行）"))
        self.plugin_instrument_combo.currentIndexChanged.connect(self._emit_plugin_instrument)
        root.addWidget(self.plugin_instrument_combo)
        self._fx_title = QLabel(t("插入效果"))
        self._fx_title.setStyleSheet("font-weight: 600;")
        root.addWidget(self._fx_title)
        self.plugin_effect_list = QListWidget(self)
        self.plugin_effect_list.setMaximumHeight(92)
        self.plugin_effect_list.itemChanged.connect(self._on_effect_item_changed)
        self.plugin_effect_list.currentRowChanged.connect(lambda *_: self._update_effect_buttons())
        root.addWidget(self.plugin_effect_list)
        fx_row = QHBoxLayout()
        fx_row.setSpacing(4)
        self.plugin_add_btn = QPushButton(t("添加…"))
        self.plugin_add_btn.setToolTip(t("为当前轨道添加 AU / VST3 插入效果插件"))
        self.plugin_add_btn.clicked.connect(self.pluginEffectAddRequested.emit)
        self.plugin_edit_btn = QPushButton(t("参数…"))
        self.plugin_edit_btn.clicked.connect(self._emit_edit_effect)
        self.plugin_remove_btn = QPushButton(t("移除"))
        self.plugin_remove_btn.clicked.connect(self._emit_remove_effect)
        fx_row.addWidget(self.plugin_add_btn)
        fx_row.addWidget(self.plugin_edit_btn)
        fx_row.addWidget(self.plugin_remove_btn)
        root.addLayout(fx_row)

        # ---------- 琶音器 ----------
        self._arp_title = QLabel(t("琶音器"))
        self._arp_title.setStyleSheet("font-weight: 600;")
        root.addWidget(self._arp_title)
        arp_grid = QGridLayout()
        arp_grid.setHorizontalSpacing(6)
        arp_grid.setVerticalSpacing(4)
        self.arp_enabled = QCheckBox(t("启用琶音器"))
        self.arp_enabled.toggled.connect(self._emit_arp)
        arp_grid.addWidget(self.arp_enabled, 0, 0, 1, 2)
        self._arp_mode_label = QLabel(t("模式"))
        self.arp_mode = ComboBox(self)
        for key, label in performance.ARP_MODES:
            self.arp_mode.addItem(t(label), key)
        self.arp_mode.currentIndexChanged.connect(self._emit_arp)
        arp_grid.addWidget(self._arp_mode_label, 1, 0)
        arp_grid.addWidget(self.arp_mode, 1, 1)
        self._arp_rate_label = QLabel(t("步长"))
        self.arp_rate = ComboBox(self)
        for label, beats in performance.ARP_RATES:
            self.arp_rate.addItem(label, float(beats))
        self.arp_rate.currentIndexChanged.connect(self._emit_arp)
        arp_grid.addWidget(self._arp_rate_label, 2, 0)
        arp_grid.addWidget(self.arp_rate, 2, 1)
        self._arp_gate_label = QLabel(t("门限"))
        self.arp_gate = QDoubleSpinBox(self)
        self.arp_gate.setRange(0.05, 1.0)
        self.arp_gate.setSingleStep(0.05)
        self.arp_gate.setDecimals(2)
        self.arp_gate.setKeyboardTracking(False)
        self.arp_gate.valueChanged.connect(self._emit_arp)
        arp_grid.addWidget(self._arp_gate_label, 3, 0)
        arp_grid.addWidget(self.arp_gate, 3, 1)
        self._arp_oct_label = QLabel(t("八度范围"))
        self.arp_octaves = QSpinBox(self)
        self.arp_octaves.setRange(1, 4)
        self.arp_octaves.valueChanged.connect(self._emit_arp)
        arp_grid.addWidget(self._arp_oct_label, 4, 0)
        arp_grid.addWidget(self.arp_octaves, 4, 1)
        root.addLayout(arp_grid)

        # ---------- 音阶锁定 ----------
        self._scale_title = QLabel(t("音阶锁定"))
        self._scale_title.setStyleSheet("font-weight: 600;")
        root.addWidget(self._scale_title)
        scale_grid = QGridLayout()
        scale_grid.setHorizontalSpacing(6)
        scale_grid.setVerticalSpacing(4)
        self.scale_enabled = QCheckBox(t("启用音阶锁定"))
        self.scale_enabled.toggled.connect(self._emit_scale)
        scale_grid.addWidget(self.scale_enabled, 0, 0, 1, 2)
        self._scale_root_label = QLabel(t("主音"))
        self.scale_root = ComboBox(self)
        for i, name in enumerate(performance.NOTE_NAMES):
            self.scale_root.addItem(name, i)
        self.scale_root.currentIndexChanged.connect(self._emit_scale)
        scale_grid.addWidget(self._scale_root_label, 1, 0)
        scale_grid.addWidget(self.scale_root, 1, 1)
        self._scale_mode_label = QLabel(t("音阶"))
        self.scale_mode = ComboBox(self)
        for key, label, _iv in performance.SCALE_MODES:
            self.scale_mode.addItem(t(label), key)
        self.scale_mode.currentIndexChanged.connect(self._emit_scale)
        scale_grid.addWidget(self._scale_mode_label, 2, 0)
        scale_grid.addWidget(self.scale_mode, 2, 1)
        root.addLayout(scale_grid)

        # ---------- 采样器 ----------
        self._sampler_title = QLabel(t("采样器"))
        self._sampler_title.setStyleSheet("font-weight: 600;")
        root.addWidget(self._sampler_title)
        self.sampler_label = QLabel(t("未载入采样"))
        self.sampler_label.setWordWrap(True)
        root.addWidget(self.sampler_label)
        self.sampler_load_btn = QPushButton(t("载入采样…"))
        self.sampler_load_btn.clicked.connect(self.sampleLoadRequested.emit)
        root.addWidget(self.sampler_load_btn)
        sampler_grid = QGridLayout()
        sampler_grid.setHorizontalSpacing(6)
        sampler_grid.setVerticalSpacing(4)
        self._sampler_root_label = QLabel(t("根音"))
        self.sampler_root = QSpinBox(self)
        self.sampler_root.setRange(0, 127)
        self.sampler_root.setValue(60)
        self.sampler_root.valueChanged.connect(self._emit_sampler)
        sampler_grid.addWidget(self._sampler_root_label, 0, 0)
        sampler_grid.addWidget(self.sampler_root, 0, 1)
        self._sampler_low_label = QLabel(t("最低音"))
        self.sampler_low = QSpinBox(self)
        self.sampler_low.setRange(0, 127)
        self.sampler_low.setValue(24)
        self.sampler_low.valueChanged.connect(self._emit_sampler)
        sampler_grid.addWidget(self._sampler_low_label, 1, 0)
        sampler_grid.addWidget(self.sampler_low, 1, 1)
        self._sampler_high_label = QLabel(t("最高音"))
        self.sampler_high = QSpinBox(self)
        self.sampler_high.setRange(0, 127)
        self.sampler_high.setValue(96)
        self.sampler_high.valueChanged.connect(self._emit_sampler)
        sampler_grid.addWidget(self._sampler_high_label, 2, 0)
        sampler_grid.addWidget(self.sampler_high, 2, 1)
        self.sampler_loop_enabled = QCheckBox(t("启用循环"))
        self.sampler_loop_enabled.toggled.connect(self._emit_sampler)
        sampler_grid.addWidget(self.sampler_loop_enabled, 3, 0, 1, 2)
        self._sampler_loop_start_label = QLabel(t("循环起点"))
        self.sampler_loop_start = QDoubleSpinBox(self)
        self.sampler_loop_start.setRange(0.0, 600.0)
        self.sampler_loop_start.setSingleStep(0.01)
        self.sampler_loop_start.setDecimals(3)
        self.sampler_loop_start.setSuffix(" s")
        self.sampler_loop_start.setKeyboardTracking(False)
        self.sampler_loop_start.valueChanged.connect(self._emit_sampler)
        sampler_grid.addWidget(self._sampler_loop_start_label, 4, 0)
        sampler_grid.addWidget(self.sampler_loop_start, 4, 1)
        self._sampler_loop_end_label = QLabel(t("循环终点"))
        self.sampler_loop_end = QDoubleSpinBox(self)
        self.sampler_loop_end.setRange(0.0, 600.0)
        self.sampler_loop_end.setSingleStep(0.01)
        self.sampler_loop_end.setDecimals(3)
        self.sampler_loop_end.setSuffix(" s")
        self.sampler_loop_end.setKeyboardTracking(False)
        self.sampler_loop_end.valueChanged.connect(self._emit_sampler)
        sampler_grid.addWidget(self._sampler_loop_end_label, 5, 0)
        sampler_grid.addWidget(self.sampler_loop_end, 5, 1)
        root.addLayout(sampler_grid)
        root.addStretch(1)
        self.set_track(None, None)

    # ------------------------------------------------------------------ 数据同步
    def set_project(self, project: Project | None, track: Track | None) -> None:
        self.project = project
        self.set_track(project, track)

    def set_track(self, project: Project | None, track: Track | None) -> None:
        self.project = project
        self.track = track
        self.refresh()

    def refresh(self) -> None:
        self._loading = True
        try:
            track = self.track
            if track is None:
                self._track_label.setText(t("未选中轨道"))
                self._refresh_plugins(None)
                return
            name = instrument_display_name(track.instrument)
            self._track_label.setText(f"{track.name} · {t(name)}")
            resolved = dict(synth.SYNTH_PARAM_DEFAULTS)
            resolved.update(synth.sanitize_synth_params(getattr(track, "synth_params", {})))
            for key, spin in self.param_spins.items():
                spin.setValue(float(resolved.get(key, synth.SYNTH_PARAM_DEFAULTS[key])))
            arp = getattr(track, "arp", None)
            self.arp_enabled.setChecked(bool(getattr(arp, "enabled", False)))
            mode = getattr(arp, "mode", "up")
            idx = self.arp_mode.findData(mode)
            self.arp_mode.setCurrentIndex(idx if idx >= 0 else 0)
            rate = float(getattr(arp, "rate", 0.25))
            best = 0
            for i in range(self.arp_rate.count()):
                if abs(float(self.arp_rate.itemData(i)) - rate) < 1e-6:
                    best = i
                    break
            self.arp_rate.setCurrentIndex(best)
            self.arp_gate.setValue(float(getattr(arp, "gate", 0.8)))
            self.arp_octaves.setValue(int(getattr(arp, "octaves", 1)))
            scale = getattr(track, "scale", None)
            self.scale_enabled.setChecked(bool(getattr(scale, "enabled", False)))
            root = int(getattr(scale, "root", 0)) % 12
            self.scale_root.setCurrentIndex(self.scale_root.findData(root) if self.scale_root.findData(root) >= 0 else 0)
            smode = str(getattr(scale, "mode", "major"))
            sidx = self.scale_mode.findData(smode)
            self.scale_mode.setCurrentIndex(sidx if sidx >= 0 else 0)
            sampler = getattr(track, "sampler", None)
            path = str(getattr(sampler, "path", "") or "")
            self.sampler_label.setText(os.path.basename(path.replace("\\", "/")) if path else t("未载入采样"))
            self.sampler_label.setToolTip(path)
            self.sampler_root.setValue(int(getattr(sampler, "root_note", 60)))
            self.sampler_low.setValue(int(getattr(sampler, "low_note", 24)))
            self.sampler_high.setValue(int(getattr(sampler, "high_note", 96)))
            self.sampler_loop_enabled.setChecked(bool(getattr(sampler, "loop_enabled", False)))
            self.sampler_loop_start.setValue(float(getattr(sampler, "loop_start", 0.0)))
            self.sampler_loop_end.setValue(float(getattr(sampler, "loop_end", 0.0)))
            self._refresh_plugins(track)
        finally:
            self._loading = False

    def set_plugin_choices(self, instruments: list[dict]) -> None:
        """设置可选乐器插件列表（来自插件管理器扫描结果）。"""
        self._instrument_plugins = list(instruments or [])
        self.refresh()

    def _refresh_plugins(self, track: Track | None) -> None:
        self._plugin_loading = True
        try:
            self.plugin_instrument_combo.clear()
            self.plugin_instrument_combo.addItem(t("内置合成器"), "")
            seen: set[str] = set()
            for entry in self._instrument_plugins:
                pid = str(entry.get("id") or "")
                if not pid or pid in seen:
                    continue
                seen.add(pid)
                name = entry.get("name") or pid
                self.plugin_instrument_combo.addItem(f"{name} ({str(entry.get('format', 'au')).upper()})", pid)
            slot = getattr(track, "plugin_instrument", None) if (track is not None and track.kind == "melody") else None
            if slot is not None and slot.plugin_id not in seen:
                name = slot.name or slot.plugin_id
                self.plugin_instrument_combo.addItem(f"{name} ({str(slot.format).upper()})", slot.plugin_id)
            current_id = slot.plugin_id if slot is not None else ""
            idx = self.plugin_instrument_combo.findData(current_id)
            self.plugin_instrument_combo.setCurrentIndex(idx if idx >= 0 else 0)
            melody = track is not None and track.kind == "melody"
            self._plugin_title.setVisible(melody)
            self.plugin_instrument_combo.setVisible(melody)
            self.plugin_effect_list.clear()
            slots = list(getattr(track, "plugin_effects", None) or []) if track is not None else []
            for i, fx in enumerate(slots):
                name = fx.name or fx.plugin_id
                item = QListWidgetItem(f"{name} ({str(fx.format).upper()})")
                item.setToolTip(fx.plugin_id)
                item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if fx.enabled else Qt.CheckState.Unchecked)
                item.setData(Qt.ItemDataRole.UserRole, i)
                self.plugin_effect_list.addItem(item)
            if self.plugin_effect_list.count() > 0:
                self.plugin_effect_list.setCurrentRow(0)
        finally:
            self._plugin_loading = False
        self._update_effect_buttons()

    # ------------------------------------------------------------------ 信号发射
    def synth_params(self) -> dict[str, float]:
        return {key: float(spin.value()) for key, spin in self.param_spins.items()}

    def _emit_synth_params(self, *_args) -> None:
        if self._loading:
            return
        self.synthParamsChanged.emit(self.synth_params())

    def _emit_plugin_instrument(self, *_args) -> None:
        if self._loading or self._plugin_loading:
            return
        self.pluginInstrumentChanged.emit(str(self.plugin_instrument_combo.currentData() or ""))

    def _on_effect_item_changed(self, item: QListWidgetItem) -> None:
        if self._loading or self._plugin_loading:
            return
        index = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(index, int):
            self.pluginEffectToggled.emit(index, item.checkState() == Qt.CheckState.Checked)

    def _emit_edit_effect(self) -> None:
        row = self.plugin_effect_list.currentRow()
        if row >= 0:
            self.pluginEffectEditRequested.emit(int(row))

    def _emit_remove_effect(self) -> None:
        row = self.plugin_effect_list.currentRow()
        if row >= 0:
            self.pluginEffectRemoveRequested.emit(int(row))

    def _update_effect_buttons(self) -> None:
        row = self.plugin_effect_list.currentRow()
        has = row >= 0
        self.plugin_edit_btn.setEnabled(has)
        self.plugin_remove_btn.setEnabled(has)

    def _reset_synth_params(self) -> None:
        self._loading = True
        try:
            for key, spin in self.param_spins.items():
                spin.setValue(float(synth.SYNTH_PARAM_DEFAULTS[key]))
        finally:
            self._loading = False
        self.synthParamsChanged.emit({})

    def _emit_arp(self, *_args) -> None:
        if self._loading:
            return
        self.arpChanged.emit({
            "enabled": bool(self.arp_enabled.isChecked()),
            "mode": str(self.arp_mode.currentData() or "up"),
            "rate": float(self.arp_rate.currentData() or 0.25),
            "gate": float(self.arp_gate.value()),
            "octaves": int(self.arp_octaves.value()),
        })

    def _emit_scale(self, *_args) -> None:
        if self._loading:
            return
        self.scaleChanged.emit({
            "enabled": bool(self.scale_enabled.isChecked()),
            "root": int(self.scale_root.currentData() or 0),
            "mode": str(self.scale_mode.currentData() or "major"),
        })

    def _emit_sampler(self, *_args) -> None:
        if self._loading:
            return
        self.samplerChanged.emit({
            "root_note": int(self.sampler_root.value()),
            "low_note": int(self.sampler_low.value()),
            "high_note": int(self.sampler_high.value()),
            "loop_enabled": bool(self.sampler_loop_enabled.isChecked()),
            "loop_start": float(self.sampler_loop_start.value()),
            "loop_end": float(self.sampler_loop_end.value()),
        })

    # ------------------------------------------------------------------ 语言切换
    def retranslate(self) -> None:
        self._title.setText(t("检查器"))
        self._synth_title.setText(t("乐器参数"))
        for key, label in self._param_labels.items():
            label.setText(t(PARAM_LABELS[key]))
        self.reset_btn.setText(t("重置音色参数"))
        self._arp_title.setText(t("琶音器"))
        self.arp_enabled.setText(t("启用琶音器"))
        self._arp_mode_label.setText(t("模式"))
        self._arp_rate_label.setText(t("步长"))
        self._arp_gate_label.setText(t("门限"))
        self._arp_oct_label.setText(t("八度范围"))
        for i, (key, label) in enumerate(performance.ARP_MODES):
            self.arp_mode.setItemText(i, t(label))
        self._scale_title.setText(t("音阶锁定"))
        self.scale_enabled.setText(t("启用音阶锁定"))
        self._scale_root_label.setText(t("主音"))
        self._scale_mode_label.setText(t("音阶"))
        for i, (_key, label, _iv) in enumerate(performance.SCALE_MODES):
            self.scale_mode.setItemText(i, t(label))
        self._sampler_title.setText(t("采样器"))
        self.sampler_load_btn.setText(t("载入采样…"))
        self._sampler_root_label.setText(t("根音"))
        self._sampler_low_label.setText(t("最低音"))
        self._sampler_high_label.setText(t("最高音"))
        self.sampler_loop_enabled.setText(t("启用循环"))
        self._sampler_loop_start_label.setText(t("循环起点"))
        self._sampler_loop_end_label.setText(t("循环终点"))
        self._plugin_title.setText(t("乐器插件"))
        self.plugin_instrument_combo.setToolTip(t("用 AU / VST3 乐器插件替代内置合成器（插件在隔离的子进程中运行）"))
        self._fx_title.setText(t("插入效果"))
        self.plugin_add_btn.setText(t("添加…"))
        self.plugin_add_btn.setToolTip(t("为当前轨道添加 AU / VST3 插入效果插件"))
        self.plugin_edit_btn.setText(t("参数…"))
        self.plugin_remove_btn.setText(t("移除"))
        self.refresh()
