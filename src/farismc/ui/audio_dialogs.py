"""音频轨相关对话框：音频片段属性、麦克风录音、导出规格与母带处理。"""
from __future__ import annotations

import math
import os
import threading

import numpy as np
from PySide6.QtCore import QElapsedTimer, QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from .. import renderer
from ..audio import list_input_devices
from ..audio_io import RECORD_SAMPLE_RATES
from ..i18n import t
from ..mixer import COMP_PRESETS, EQ_PRESETS, PRESET_KEYS, PRESET_LABELS
from ..model import (
    AUDIO_GAIN_RANGE,
    AUDIO_MAX_LENGTH_BEATS,
    AUDIO_PITCH_RANGE,
    AUDIO_SOURCE_BPM_RANGE,
    AUDIO_STRETCH_EFFECTIVE_RANGE,
    AUDIO_STRETCH_RANGE,
    MASTER_CEILING_RANGE,
    MASTER_LOUDNESS_RANGE,
    MASTER_RELEASE_RANGE,
    MIN_CLIP_BEATS,
    CompSettings,
    EQSettings,
    Project,
)
from . import theme
from .mixer import COMP_ROWS, EQ_ROWS

_EQ_FIELDS = ("low_gain", "low_freq", "mid_gain", "mid_freq", "mid_q", "high_gain", "high_freq")


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(value)))


def _fmt_db(value: float) -> str:
    if not math.isfinite(value) or value <= -119.9:
        return "-∞"
    return f"{value:.2f}"


def _fmt_clock(seconds: float) -> str:
    total = max(0.0, float(seconds))
    minutes = int(total // 60)
    secs = total - minutes * 60
    return f"{minutes}:{secs:05.2f}"


class _SliderRows(QWidget):
    """一列「标签 + 滑块 + 数值框」参数行（供母带均衡 / 压缩复用）。"""

    changed = Signal(str)

    def __init__(self, rows, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._meta: dict[str, tuple[float, float, float]] = {}
        self._rows: dict[str, tuple[QSlider, QDoubleSpinBox]] = {}
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 4, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        for r, (key, label, lo, hi, step, decimals, suffix) in enumerate(rows):
            slider = QSlider(Qt.Orientation.Horizontal)
            steps = max(1, int(round((hi - lo) / step)))
            slider.setRange(0, steps)
            slider.setMinimumWidth(170)
            slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            spin = QDoubleSpinBox()
            spin.setDecimals(decimals)
            spin.setRange(lo, hi)
            spin.setSingleStep(step)
            spin.setSuffix(suffix)
            spin.setFixedWidth(100)
            spin.setKeyboardTracking(False)
            spin.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self._rows[key] = (slider, spin)
            self._meta[key] = (lo, hi, step)
            grid.addWidget(QLabel(t(label)), r, 0)
            grid.addWidget(slider, r, 1)
            grid.addWidget(spin, r, 2)
            slider.valueChanged.connect(lambda pos, k=key: self._from_slider(k, pos))
            spin.valueChanged.connect(lambda val, k=key: self._from_spin(k, val))

    def _from_slider(self, key: str, pos: int) -> None:
        lo, _hi, step = self._meta[key]
        value = round(lo + pos * step, 4)
        spin = self._rows[key][1]
        spin.blockSignals(True)
        spin.setValue(value)
        spin.blockSignals(False)
        self.changed.emit(key)

    def _from_spin(self, key: str, value: float) -> None:
        lo, _hi, step = self._meta[key]
        slider = self._rows[key][0]
        slider.blockSignals(True)
        slider.setValue(int(round((value - lo) / step)))
        slider.blockSignals(False)
        self.changed.emit(key)

    def set_value(self, key: str, value: float) -> None:
        slider, spin = self._rows[key]
        lo, hi, step = self._meta[key]
        value = _clamp(value, lo, hi)
        slider.blockSignals(True)
        spin.blockSignals(True)
        spin.setValue(value)
        slider.setValue(int(round((value - lo) / step)))
        slider.blockSignals(False)
        spin.blockSignals(False)

    def value(self, key: str) -> float:
        return round(float(self._rows[key][1].value()), 4)


# ====================================================================== 音频片段
class AudioClipDialog(QDialog):
    """音频片段属性：位置 / 裁剪、增益、淡入淡出、静音、变调（±12 半音）、时间拉伸与跟随 BPM。"""

    def __init__(self, project: Project, track, clip, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project = project
        self.track = track
        self.clip = clip
        self._updating = False
        self.setWindowTitle(t("音频片段 — {name}", name=clip.name))
        self.setModal(True)
        self.setMinimumWidth(470)
        total = max(MIN_CLIP_BEATS, float(project.total_beats))
        duration = float(clip.duration)

        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(8)

        self.name_edit = QLineEdit(clip.name)
        self.name_edit.setMaxLength(60)
        self.name_edit.setMinimumWidth(240)
        form.addRow(t("片段名称："), self.name_edit)

        self.start_spin = QDoubleSpinBox()
        self.start_spin.setDecimals(3)
        self.start_spin.setRange(0.0, max(0.0, total - MIN_CLIP_BEATS))
        self.start_spin.setSingleStep(0.25)
        self.start_spin.setSuffix(t(" 拍"))
        form.addRow(t("起始位置："), self.start_spin)

        self.length_spin = QDoubleSpinBox()
        self.length_spin.setDecimals(3)
        self.length_spin.setRange(MIN_CLIP_BEATS, AUDIO_MAX_LENGTH_BEATS)
        self.length_spin.setSingleStep(0.25)
        self.length_spin.setSuffix(t(" 拍"))
        form.addRow(t("长度："), self.length_spin)

        self.offset_spin = QDoubleSpinBox()
        self.offset_spin.setDecimals(3)
        self.offset_spin.setRange(0.0, max(0.0, duration - 0.01) if duration > 0 else 0.0)
        self.offset_spin.setSingleStep(0.05)
        self.offset_spin.setSuffix(" s")
        self.offset_spin.setEnabled(duration > 0)
        form.addRow(t("起始偏移（原音频）："), self.offset_spin)

        self.gain_spin = QDoubleSpinBox()
        self.gain_spin.setDecimals(2)
        self.gain_spin.setRange(*AUDIO_GAIN_RANGE)
        self.gain_spin.setSingleStep(0.5)
        self.gain_spin.setSuffix(" dB")
        form.addRow(t("增益："), self.gain_spin)

        fades = QHBoxLayout()
        fades.setSpacing(8)
        self.fade_in_spin = QDoubleSpinBox()
        self.fade_in_spin.setDecimals(2)
        self.fade_in_spin.setRange(0.0, AUDIO_MAX_LENGTH_BEATS)
        self.fade_in_spin.setSingleStep(0.25)
        self.fade_in_spin.setSuffix(t(" 拍"))
        self.fade_out_spin = QDoubleSpinBox()
        self.fade_out_spin.setDecimals(2)
        self.fade_out_spin.setRange(0.0, AUDIO_MAX_LENGTH_BEATS)
        self.fade_out_spin.setSingleStep(0.25)
        self.fade_out_spin.setSuffix(t(" 拍"))
        fades.addWidget(QLabel(t("淡入：")))
        fades.addWidget(self.fade_in_spin, 1)
        fades.addWidget(QLabel(t("淡出：")))
        fades.addWidget(self.fade_out_spin, 1)
        form.addRow(t("淡入淡出："), fades)

        self.pitch_spin = QDoubleSpinBox()
        self.pitch_spin.setDecimals(2)
        self.pitch_spin.setRange(*AUDIO_PITCH_RANGE)
        self.pitch_spin.setSingleStep(0.5)
        self.pitch_spin.setSuffix(t(" 半音"))
        form.addRow(t("变调："), self.pitch_spin)

        stretch_row = QHBoxLayout()
        stretch_row.setSpacing(8)
        self.stretch_spin = QDoubleSpinBox()
        self.stretch_spin.setDecimals(2)
        self.stretch_spin.setRange(*AUDIO_STRETCH_RANGE)
        self.stretch_spin.setSingleStep(0.05)
        self.stretch_spin.setSuffix("×")
        stretch_row.addWidget(self.stretch_spin, 1)
        self.follow_check = QCheckBox(t("跟随工程 BPM（原速度："))
        stretch_row.addWidget(self.follow_check)
        self.source_bpm_spin = QDoubleSpinBox()
        self.source_bpm_spin.setDecimals(1)
        self.source_bpm_spin.setRange(*AUDIO_SOURCE_BPM_RANGE)
        self.source_bpm_spin.setSingleStep(1.0)
        self.source_bpm_spin.setSuffix(" BPM）")
        self.source_bpm_spin.setFixedWidth(120)
        stretch_row.addWidget(self.source_bpm_spin)
        form.addRow(t("时间拉伸："), stretch_row)

        self.muted_check = QCheckBox(t("静音此片段（不参与播放与导出）"))
        form.addRow("", self.muted_check)

        self.info_label = QLabel("")
        self.info_label.setWordWrap(True)
        self.info_label.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 11px;")
        self.path_label = QLabel(clip.path)
        self.path_label.setWordWrap(True)
        self.path_label.setStyleSheet(f"color: {theme.TEXT_FAINT}; font-size: 11px;")

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(t("确定"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t("取消"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(8)
        root.addLayout(form)
        root.addWidget(self.info_label)
        root.addWidget(self.path_label)
        root.addSpacing(4)
        root.addWidget(buttons)

        self._load()
        for spin in (self.start_spin, self.length_spin, self.offset_spin, self.fade_in_spin,
                     self.fade_out_spin, self.pitch_spin, self.stretch_spin, self.source_bpm_spin):
            spin.valueChanged.connect(self._on_value_changed)
        self.follow_check.toggled.connect(self._on_value_changed)
        self._update_limits()

    def _load(self) -> None:
        clip = self.clip
        self._updating = True
        try:
            self.start_spin.setValue(float(clip.start))
            self.length_spin.setValue(float(clip.length))
            self.offset_spin.setValue(float(clip.offset))
            self.gain_spin.setValue(float(clip.gain_db))
            self.fade_in_spin.setMaximum(max(MIN_CLIP_BEATS, float(clip.length)))
            self.fade_out_spin.setMaximum(max(MIN_CLIP_BEATS, float(clip.length)))
            self.fade_in_spin.setValue(float(clip.fade_in))
            self.fade_out_spin.setValue(float(clip.fade_out))
            self.pitch_spin.setValue(float(clip.pitch))
            self.stretch_spin.setValue(float(clip.stretch))
            self.follow_check.setChecked(bool(clip.follow_bpm))
            self.source_bpm_spin.setValue(float(clip.source_bpm) if clip.source_bpm > 0 else 120.0)
            self.source_bpm_spin.setEnabled(bool(clip.follow_bpm))
            self.muted_check.setChecked(bool(clip.muted))
        finally:
            self._updating = False

    def _effective_stretch(self, bpm: float) -> float:
        stretch = _clamp(float(self.stretch_spin.value()), *AUDIO_STRETCH_RANGE)
        if self.follow_check.isChecked() and bpm > 0:
            stretch *= float(self.source_bpm_spin.value()) / bpm
        return _clamp(stretch, *AUDIO_STRETCH_EFFECTIVE_RANGE)

    def _on_value_changed(self, *_args) -> None:
        if self._updating:
            return
        self.source_bpm_spin.setEnabled(self.follow_check.isChecked())
        self._update_limits()

    def _update_limits(self) -> None:
        if self._updating:
            return
        self._updating = True
        try:
            total = max(MIN_CLIP_BEATS, float(self.project.total_beats))
            bpm = max(1.0, float(self.project.bpm_at_beat(float(self.start_spin.value()))))
            eff = self._effective_stretch(bpm)
            duration = float(self.clip.duration)
            if duration > 0:
                offset_max = max(0.0, duration - 0.01)
                off = min(float(self.offset_spin.value()), offset_max)
                self.offset_spin.blockSignals(True)
                self.offset_spin.setMaximum(offset_max)
                self.offset_spin.setValue(off)
                self.offset_spin.blockSignals(False)
                max_len = max(MIN_CLIP_BEATS, (duration - off) * eff * bpm / 60.0)
            else:
                max_len = AUDIO_MAX_LENGTH_BEATS
            start = float(self.start_spin.value())
            max_len = min(AUDIO_MAX_LENGTH_BEATS, max_len, max(MIN_CLIP_BEATS, total - start))
            self.length_spin.blockSignals(True)
            self.length_spin.setMaximum(max_len)
            if self.length_spin.value() > max_len:
                self.length_spin.setValue(max_len)
            self.length_spin.blockSignals(False)
            length = float(self.length_spin.value())
            for spin in (self.fade_in_spin, self.fade_out_spin):
                spin.blockSignals(True)
                spin.setMaximum(max(MIN_CLIP_BEATS, length))
                if spin.value() > length:
                    spin.setValue(length)
                spin.blockSignals(False)
        finally:
            self._updating = False
        self._update_info()

    def _update_info(self) -> None:
        bpm = max(1.0, float(self.project.bpm_at_beat(float(self.start_spin.value()))))
        eff = self._effective_stretch(bpm)
        length = float(self.length_spin.value())
        out_seconds = length * 60.0 / bpm
        src_seconds = out_seconds / eff
        duration = float(self.clip.duration)
        if duration > 0:
            text = t(
                "有效拉伸 ×{stretch:.2f} · 片段播放 {out:.2f} 秒 · 消耗原音频 {src:.2f} 秒（共 {total:.2f} 秒）",
                stretch=eff, out=out_seconds, src=src_seconds, total=duration,
            )
        else:
            text = t("有效拉伸 ×{stretch:.2f} · 片段播放 {out:.2f} 秒", stretch=eff, out=out_seconds)
        pitch = float(self.pitch_spin.value())
        gain = float(self.gain_spin.value())
        parts = [text, t("增益 {gain:+.1f} dB · 变调 {pitch:+.1f} 半音", gain=gain, pitch=pitch)]
        if abs(pitch) > 1e-9 or abs(float(self.stretch_spin.value()) - 1.0) > 1e-9 or self.follow_check.isChecked():
            parts.append(t("变调与时间拉伸（WSOLA）在渲染时处理，较长片段可能需要数秒。"))
        self.info_label.setText("\n".join(parts))

    def values(self) -> dict:
        name = " ".join(self.name_edit.text().split())[:60]
        if not name:
            name = os.path.splitext(os.path.basename(self.clip.path))[0][:60] or t("音频")
        length = round(float(self.length_spin.value()), 4)
        follow = bool(self.follow_check.isChecked()) and float(self.source_bpm_spin.value()) > 0
        return {
            "name": name,
            "start": round(float(self.start_spin.value()), 4),
            "length": length,
            "offset": round(float(self.offset_spin.value()), 4),
            "gain_db": round(float(self.gain_spin.value()), 2),
            "fade_in": round(min(float(self.fade_in_spin.value()), length), 4),
            "fade_out": round(min(float(self.fade_out_spin.value()), length), 4),
            "muted": bool(self.muted_check.isChecked()),
            "pitch": round(float(self.pitch_spin.value()), 2),
            "stretch": round(float(self.stretch_spin.value()), 4),
            "follow_bpm": follow,
            "source_bpm": round(float(self.source_bpm_spin.value()), 2) if follow else 0.0,
        }


# ====================================================================== 录音
class _LevelBar(QWidget):
    """录音电平表：RMS 柱 + 峰值指针（0..1）。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(20)
        self.setMinimumWidth(240)
        self._peak = 0.0
        self._rms = 0.0

    def set_levels(self, peak: float, rms: float) -> None:
        self._peak = _clamp(peak, 0.0, 1.0)
        self._rms = _clamp(rms, 0.0, 1.0)
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        rect = self.rect().adjusted(0, 1, -1, -2)
        painter.fillRect(rect, QColor(theme.ROW_BLACK))
        painter.setPen(QColor(theme.TRACK_BORDER))
        painter.drawRect(rect)
        inner = rect.adjusted(2, 2, -2, -2)
        segments = 32
        gap = 2.0
        seg_w = max(2.0, (inner.width() - gap * (segments - 1)) / segments)
        rms_pos = int(round((self._rms ** 0.5) * segments))
        peak_pos = int(round((self._peak ** 0.5) * segments))
        for i in range(segments):
            x = inner.left() + i * (seg_w + gap)
            seg_rect = QRectF(x, inner.top(), seg_w, inner.height())
            if i < rms_pos:
                frac = i / max(1, segments - 1)
                color = QColor("#d9534f") if frac > 0.9 else (QColor("#e0b23f") if frac > 0.72 else QColor("#3bb273"))
            elif i < peak_pos:
                color = QColor("#f2f2f2")
            else:
                color = QColor(theme.TRACK_BORDER)
                color.setAlpha(110)
            painter.fillRect(seg_rect, color)


class AudioRecordDialog(QDialog):
    """麦克风录音：输入设备 / 声道 / 采样率、输入监听、电平表、录制与使用。"""

    def __init__(
        self,
        engine,
        parent: QWidget | None = None,
        *,
        playback_callbacks: tuple | None = None,
        has_project_audio: bool = True,
    ) -> None:
        super().__init__(parent)
        self.engine = engine
        self.setWindowTitle(t("录制音频"))
        self.setModal(True)
        self.setMinimumWidth(470)
        self.recorded_audio: np.ndarray | None = None
        self.recorded_sr: int = 44100
        self._recording = False
        self._elapsed = QElapsedTimer()
        self._playback_started = False
        self._playback_start = playback_callbacks[0] if playback_callbacks else None
        self._playback_stop = playback_callbacks[1] if playback_callbacks else None
        self._devices = list_input_devices()

        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(8)

        self.device_combo = QComboBox()
        self.device_combo.setMinimumWidth(220)
        for dev in self._devices:
            label = dev["name"] + (t("（系统默认）") if dev["default"] else "")
            self.device_combo.addItem(label, int(dev["index"]))
        if not self._devices:
            self.device_combo.addItem(t("未检测到音频输入设备"), None)
        self.device_combo.currentIndexChanged.connect(self._on_device_changed)
        form.addRow(t("输入设备："), self.device_combo)

        self.channels_combo = QComboBox()
        self.channels_combo.addItem(t("单声道（1 声道）"), 1)
        self.channels_combo.addItem(t("立体声（2 声道）"), 2)
        form.addRow(t("通道："), self.channels_combo)

        self.rate_combo = QComboBox()
        for sr in RECORD_SAMPLE_RATES:
            self.rate_combo.addItem(f"{sr} Hz", int(sr))
        form.addRow(t("采样率："), self.rate_combo)

        self.monitor_check = QCheckBox(t("输入监听：录音时把输入直接送到输出"))
        self.monitor_check.setToolTip(t("监听会有延迟；请戴耳机，避免麦克风拾取扬声器产生啸叫"))
        form.addRow(t("监听："), self.monitor_check)

        self.playback_check = QCheckBox(t("录音时播放工程作为参考（从播放头开始）"))
        self.playback_check.setChecked(bool(has_project_audio and self._playback_start is not None))
        self.playback_check.setEnabled(self._playback_start is not None and has_project_audio)
        form.addRow(t("参考播放："), self.playback_check)

        self.permission_label = QLabel(t(
            "首次录音时 macOS 会弹出麦克风权限请求，请点「允许」。"
            "如果之前拒绝过，请到「系统设置 → 隐私与安全性 → 麦克风」中为 FarisMC 打开权限后再录音。"
        ))
        self.permission_label.setWordWrap(True)
        self.permission_label.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 11px;")

        level_row = QHBoxLayout()
        level_row.setSpacing(8)
        self.level_bar = _LevelBar()
        self.time_label = QLabel("0.0 s")
        self.time_label.setFixedWidth(56)
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        level_row.addWidget(self.level_bar, 1)
        level_row.addWidget(self.time_label)

        self.status_label = QLabel(t("未录音"))
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 11px;")

        self.record_btn = QPushButton(t("开始录音"))
        self.record_btn.setMinimumHeight(30)
        self.record_btn.clicked.connect(self.toggle_record)
        self.box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self._ok_btn = self.box.button(QDialogButtonBox.StandardButton.Ok)
        self._ok_btn.setText(t("使用录音"))
        self._ok_btn.setEnabled(False)
        self.box.button(QDialogButtonBox.StandardButton.Cancel).setText(t("取消"))
        self.box.accepted.connect(self.accept)
        self.box.rejected.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addWidget(self.record_btn)
        buttons.addStretch(1)
        buttons.addWidget(self.box)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(10)
        root.addLayout(form)
        root.addWidget(self.permission_label)
        root.addLayout(level_row)
        root.addWidget(self.status_label)
        root.addLayout(buttons)

        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._update_levels)
        self._on_device_changed()
        if not self._devices:
            self._set_status(t("当前环境没有可用的音频输入设备，无法录音"), error=True)
            self.record_btn.setEnabled(False)

    def _on_device_changed(self, *_args) -> None:
        dev = self._current_device()
        idx = self.channels_combo.findData(2)
        if idx >= 0:
            enabled = dev is None or int(dev.get("max_channels", 1)) >= 2
            item = self.channels_combo.model().item(idx)
            if item is not None:
                item.setEnabled(enabled)
            if not enabled and self.channels_combo.currentIndex() == idx:
                self.channels_combo.setCurrentIndex(self.channels_combo.findData(1))

    def _current_device(self) -> dict | None:
        idx = self.device_combo.currentData()
        for dev in self._devices:
            if dev["index"] == idx:
                return dev
        return None

    def _set_controls_enabled(self, enabled: bool) -> None:
        for w in (self.device_combo, self.channels_combo, self.rate_combo, self.monitor_check, self.playback_check):
            w.setEnabled(enabled)
        if enabled and self._playback_start is None:
            self.playback_check.setEnabled(False)
        if enabled:
            self._on_device_changed()

    def _set_status(self, text: str, *, error: bool = False) -> None:
        self.status_label.setText(text)
        color = "#d9534f" if error else theme.TEXT_DIM
        self.status_label.setStyleSheet(f"color: {color}; font-size: 11px;")

    def start_recording(self) -> bool:
        if self._recording:
            return True
        device = self.device_combo.currentData()
        channels = int(self.channels_combo.currentData() or 1)
        sr = int(self.rate_combo.currentData() or 44100)
        monitor = bool(self.monitor_check.isChecked())
        try:
            actual_sr = self.engine.start_recording(
                device=device, channels=channels, samplerate=sr, monitor=monitor
            )
        except Exception as exc:
            self._set_status(t("录音失败：{error}", error=exc), error=True)
            QMessageBox.warning(self, t("无法录音"), str(exc))
            return False
        self._recording = True
        self.recorded_audio = None
        self.recorded_sr = int(actual_sr)
        self._playback_started = False
        if self.playback_check.isChecked() and self._playback_start is not None:
            self._playback_started = True
            try:
                self._playback_start()
            except Exception:
                self._playback_started = False
        self._elapsed.start()
        self._timer.start()
        self.record_btn.setText(t("停止录音"))
        self._ok_btn.setEnabled(False)
        self._set_controls_enabled(False)
        self._set_status(t("正在录音… 0.0 秒"))
        return True

    def stop_recording(self) -> bool:
        if not self._recording:
            return False
        self._recording = False
        self._timer.stop()
        try:
            audio, sr = self.engine.stop_recording()
        except Exception:
            self.log_stop_error()
            audio, sr = np.zeros((0, 1), dtype=np.float32), self.recorded_sr
        try:
            self.engine.set_monitor(False)
        except Exception:
            pass
        if self._playback_started and self._playback_stop is not None:
            self._playback_started = False
            try:
                self._playback_stop()
            except Exception:
                pass
        self.record_btn.setText(t("开始录音"))
        self._set_controls_enabled(True)
        self.level_bar.set_levels(0.0, 0.0)
        if audio is None or len(audio) == 0:
            self.recorded_audio = None
            self._set_status(t("没有录到音频数据"), error=True)
            self._ok_btn.setEnabled(False)
            return False
        self.recorded_audio = np.asarray(audio, dtype=np.float32)
        self.recorded_sr = int(sr or self.recorded_sr)
        dur = len(self.recorded_audio) / float(max(1, self.recorded_sr))
        ch_label = t("立体声") if self.recorded_audio.ndim > 1 and self.recorded_audio.shape[1] >= 2 else t("单声道")
        self._set_status(t("已录制 {dur:.2f} 秒（{sr} Hz · {ch}）", dur=dur, sr=self.recorded_sr, ch=ch_label))
        self._ok_btn.setEnabled(True)
        return True

    def log_stop_error(self) -> None:
        try:
            import logging

            logging.getLogger("farismc.ui").warning("停止录音失败", exc_info=True)
        except Exception:
            pass

    def toggle_record(self) -> None:
        if self._recording:
            self.stop_recording()
        else:
            self.start_recording()

    def _update_levels(self) -> None:
        if not self._recording:
            return
        try:
            peak, rms = self.engine.recording_levels()
        except Exception:
            peak, rms = 0.0, 0.0
        self.level_bar.set_levels(peak, rms)
        seconds = self._elapsed.elapsed() / 1000.0 if self._elapsed.isValid() else 0.0
        self.time_label.setText(f"{seconds:.1f} s")
        self._set_status(t("正在录音… {time:.1f} 秒", time=seconds))

    def accept(self) -> None:
        if self._recording:
            self.stop_recording()
        if self.recorded_audio is None or len(self.recorded_audio) == 0:
            return
        super().accept()

    def reject(self) -> None:
        if self._recording:
            self.stop_recording()
        self.recorded_audio = None
        super().reject()

    def closeEvent(self, event) -> None:
        if self._recording:
            self.stop_recording()
        super().closeEvent(event)


# ====================================================================== 导出
class _AnalysisBridge(QObject):
    finished = Signal(int, dict)
    failed = Signal(int, str)


class AudioExportDialog(QDialog):
    """导出音频：位深 / 采样率 / 导出范围 / 分轨导出，并在导出前显示峰值、真峰值与积分响度。"""

    def __init__(
        self,
        project: Project,
        parent: QWidget | None = None,
        *,
        selection_range: tuple[int, int] | None = None,
    ) -> None:
        super().__init__(parent)
        self.project = project
        self._selection_range = selection_range
        self.setWindowTitle(t("导出音频"))
        self.setModal(True)
        self.setMinimumWidth(500)
        self._bridge = _AnalysisBridge(self)
        self._bridge.finished.connect(self._on_analysis)
        self._bridge.failed.connect(self._on_analysis_failed)
        self._analysis_token = 0
        self._analysis_running = False
        self._analysis_result: dict | None = None

        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(8)

        self.format_combo = QComboBox()
        self.format_combo.addItem(t("WAV（无损 PCM / 浮点）"), "wav")
        self.mp3_available = bool(renderer.mp3_encoder_available())
        if self.mp3_available:
            self.format_combo.addItem(t("MP3（320 kbps，外置编码器）"), "mp3")
        self.format_combo.currentIndexChanged.connect(self._on_format_changed)
        form.addRow(t("格式："), self.format_combo)

        self.depth_combo = QComboBox()
        for label, value in ((t("16-bit PCM"), 16), (t("24-bit PCM"), 24), (t("32-bit 浮点"), 32)):
            self.depth_combo.addItem(label, value)
        form.addRow(t("位深："), self.depth_combo)

        self.rate_combo = QComboBox()
        for sr in (44100, 48000, 96000):
            self.rate_combo.addItem(f"{sr} Hz", sr)
        form.addRow(t("采样率："), self.rate_combo)

        self.range_combo = QComboBox()
        self.range_combo.addItem(t("整首"), "all")
        if project.loop.enabled and project.loop.end_bar > project.loop.start_bar:
            self.range_combo.addItem(
                t("循环区间（第 {start}–{end} 小节）", start=project.loop.start_bar + 1, end=project.loop.end_bar),
                "loop",
            )
        if selection_range is not None and selection_range[1] > selection_range[0]:
            self.range_combo.addItem(
                t("所选小节（第 {start}–{end} 小节）", start=selection_range[0] + 1, end=selection_range[1]),
                "bars",
            )
        self.range_combo.currentIndexChanged.connect(lambda *_a: self.refresh_analysis())
        form.addRow(t("范围："), self.range_combo)

        self.stems_check = QCheckBox(t("同时导出分轨（每条轨道一个 WAV + 总混音，保存到同名文件夹）"))
        self.stems_check.setToolTip(t("分轨包含轨道效果与自动化，不含主总线 / 母带；分轨始终为 WAV 格式"))
        form.addRow(t("分轨："), self.stems_check)

        self.target_label = QLabel("")
        self.target_label.setWordWrap(True)
        self.target_label.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 11px;")

        analysis_group = QGroupBox(t("导出前分析（含母带链）"))
        a_box = QVBoxLayout(analysis_group)
        a_box.setContentsMargins(12, 14, 12, 10)
        a_box.setSpacing(6)
        self.analysis_label = QLabel(t("正在分析…"))
        self.analysis_label.setWordWrap(True)
        self.analysis_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.refresh_btn = QPushButton(t("重新分析"))
        self.refresh_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.refresh_btn.clicked.connect(lambda: self.refresh_analysis())
        a_row = QHBoxLayout()
        a_row.addWidget(self.analysis_label, 1)
        a_row.addWidget(self.refresh_btn, 0, Qt.AlignmentFlag.AlignTop)
        a_box.addLayout(a_row)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(t("导出"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t("取消"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(10)
        root.addLayout(form)
        root.addWidget(self.target_label)
        root.addWidget(analysis_group)
        root.addWidget(buttons)

        self._update_target_label()
        self._on_format_changed()
        self.refresh_analysis()

    def _update_target_label(self) -> None:
        master = self.project.master
        target = float(getattr(master, "loudness_target", 0.0))
        limiter = bool(getattr(self.project, "master_limiter", True))
        parts = []
        if not master.is_default():
            parts.append(t("母带处理已启用"))
        if target < -0.001:
            parts.append(t("响度目标 {target:g} LUFS（自动增益）", target=target))
        if limiter:
            parts.append(t("砖墙限幅上限 {ceiling:g} dBFS", ceiling=float(master.ceiling_db)))
        self.target_label.setText(" · ".join(parts) if parts else t("未启用母带处理（可在「文件 → 母带处理…」中设置）"))

    def _on_format_changed(self, *_args) -> None:
        is_mp3 = self.format_name() == "mp3"
        self.depth_combo.setEnabled(not is_mp3)
        self.rate_combo.setEnabled(not is_mp3)
        if is_mp3:
            self.depth_combo.setToolTip(t("MP3 由外置编码器编码为 16-bit 有损格式"))
            self.rate_combo.setToolTip(t("MP3 固定按 44.1 kHz 编码"))
        else:
            self.depth_combo.setToolTip("")
            self.rate_combo.setToolTip("")

    def format_name(self) -> str:
        return str(self.format_combo.currentData() or "wav")

    def bit_depth(self) -> int:
        return int(self.depth_combo.currentData() or 16)

    def sample_rate(self) -> int:
        return int(self.rate_combo.currentData() or 44100)

    def export_range(self) -> str:
        return str(self.range_combo.currentData() or "all")

    def include_stems(self) -> bool:
        return bool(self.stems_check.isChecked())

    def range_params(self) -> dict:
        kind = self.export_range()
        loop = self.project.loop
        if kind == "loop" and loop.enabled and loop.end_bar > loop.start_bar:
            return {"loop_only": True}
        if kind == "bars" and self._selection_range is not None:
            s, e = self._selection_range
            s = max(0, min(int(s), self.project.bars - 1))
            e = max(s + 1, min(int(e), self.project.bars))
            return {"loop_only": False, "start_beat": self.project.bar_start_beat(s), "end_beat": self.project.bar_start_beat(e)}
        return {"loop_only": False}

    def refresh_analysis(self, *, sync: bool = False) -> None:
        self._analysis_token += 1
        token = self._analysis_token
        self._analysis_running = True
        self._analysis_result = None
        self.analysis_label.setText(t("正在分析…"))
        self.refresh_btn.setEnabled(False)
        params = self.range_params()
        project = self.project

        def worker() -> None:
            try:
                result = renderer.analyze_export(project, **params)
            except Exception as exc:
                try:
                    self._bridge.failed.emit(token, str(exc))
                except RuntimeError:
                    pass
                return
            try:
                self._bridge.finished.emit(token, result)
            except RuntimeError:
                pass

        if sync:
            try:
                result = renderer.analyze_export(project, **params)
            except Exception as exc:
                self._on_analysis_failed(token, str(exc))
            else:
                self._on_analysis(token, result)
            return
        threading.Thread(target=worker, name="farismc-export-analysis", daemon=True).start()

    def _on_analysis_failed(self, token: int, message: str) -> None:
        if token != self._analysis_token:
            return
        self._analysis_running = False
        self._analysis_result = None
        self.refresh_btn.setEnabled(True)
        self.analysis_label.setText(t("无法分析：{error}", error=message))

    def _on_analysis(self, token: int, result: dict) -> None:
        if token != self._analysis_token:
            return
        self._analysis_running = False
        self._analysis_result = dict(result)
        self.refresh_btn.setEnabled(True)
        peak = float(result.get("peak_db", -120.0))
        tp = float(result.get("true_peak_db", -120.0))
        lufs = float(result.get("lufs", float("-inf")))
        dur = float(result.get("duration", 0.0))
        lufs_txt = _fmt_db(lufs) + " LUFS" if math.isfinite(lufs) and lufs > -119.9 else t("无声")
        lines = [
            t(
                "时长 {dur} · 峰值 {peak} dBFS · 真峰值 {tp} dBTP · 积分响度 {lufs}",
                dur=_fmt_clock(dur), peak=_fmt_db(peak), tp=_fmt_db(tp), lufs=lufs_txt,
            )
        ]
        target = float(getattr(self.project.master, "loudness_target", 0.0))
        if target < -0.001 and math.isfinite(lufs) and lufs > -119.9:
            lines.append(t("母带响度目标 {target:g} LUFS（当前相差 {delta:+.2f} LU）", target=target, delta=target - lufs))
        if tp > -0.1:
            lines.append(t("提示：真峰值超过 -0.1 dBTP，建议在「母带处理」中启用砖墙限幅器（上限 -1 dBFS）"))
        self.analysis_label.setText("\n".join(lines))


# ====================================================================== 母带处理
class MasteringDialog(QDialog):
    """母带处理：主均衡、总线压缩、砖墙限幅器（上限 / 释放）与响度目标（-14 / -16 / -23 LUFS 预设）。"""

    def __init__(self, project: Project, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project = project
        self.setWindowTitle(t("母带处理"))
        self.setModal(True)
        self.setMinimumWidth(520)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(10)

        # ---- 主均衡 ----
        self.eq_group = QGroupBox(t("主均衡（Master EQ）"))
        eq_box = QVBoxLayout(self.eq_group)
        eq_box.setContentsMargins(12, 16, 12, 10)
        eq_box.setSpacing(4)
        self.eq_enabled = QCheckBox(t("启用主均衡"))
        eq_box.addWidget(self.eq_enabled)
        preset_row = QHBoxLayout()
        preset_row.setSpacing(6)
        preset_row.addWidget(QLabel(t("预设")))
        self.eq_preset_combo = QComboBox()
        self.eq_preset_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.eq_preset_combo.addItem(t("选择预设…"), "")
        for key in PRESET_KEYS:
            self.eq_preset_combo.addItem(t(PRESET_LABELS[key]), key)
        self.eq_preset_combo.setToolTip(t("均衡预设：平直 / 人声 / 鼓组 / 贝斯 / 钢琴"))
        preset_row.addWidget(self.eq_preset_combo)
        preset_row.addStretch(1)
        eq_box.addLayout(preset_row)
        self.eq_rows = _SliderRows(EQ_ROWS)
        eq_box.addWidget(self.eq_rows)
        root.addWidget(self.eq_group)

        # ---- 总线压缩 ----
        self.comp_group = QGroupBox(t("总线压缩（Bus Compressor）"))
        comp_box = QVBoxLayout(self.comp_group)
        comp_box.setContentsMargins(12, 16, 12, 10)
        comp_box.setSpacing(4)
        self.comp_enabled = QCheckBox(t("启用总线压缩"))
        comp_box.addWidget(self.comp_enabled)
        preset_row = QHBoxLayout()
        preset_row.setSpacing(6)
        preset_row.addWidget(QLabel(t("预设")))
        self.comp_preset_combo = QComboBox()
        self.comp_preset_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.comp_preset_combo.addItem(t("选择预设…"), "")
        for key in PRESET_KEYS:
            self.comp_preset_combo.addItem(t(PRESET_LABELS[key]), key)
        self.comp_preset_combo.setToolTip(t("压缩预设：平直 / 人声 / 鼓组 / 贝斯 / 钢琴"))
        preset_row.addWidget(self.comp_preset_combo)
        preset_row.addStretch(1)
        comp_box.addLayout(preset_row)
        self.comp_rows = _SliderRows(COMP_ROWS)
        comp_box.addWidget(self.comp_rows)
        root.addWidget(self.comp_group)

        # ---- 砖墙限幅 ----
        self.limiter_group = QGroupBox(t("砖墙限幅器（Brickwall Limiter）"))
        l_grid = QGridLayout(self.limiter_group)
        l_grid.setContentsMargins(12, 16, 12, 10)
        l_grid.setHorizontalSpacing(10)
        l_grid.setVerticalSpacing(6)
        self.limiter_enabled = QCheckBox(t("启用砖墙限幅（导出真峰值 ≤ 0 dBTP）"))
        self.limiter_enabled.setToolTip(t("关闭后不做母带限幅；导出仍会做 0 dBTP 真峰值安全保护"))
        l_grid.addWidget(self.limiter_enabled, 0, 0, 1, 3)
        self.ceiling_spin = QDoubleSpinBox()
        self.ceiling_spin.setDecimals(1)
        self.ceiling_spin.setRange(*MASTER_CEILING_RANGE)
        self.ceiling_spin.setSingleStep(0.1)
        self.ceiling_spin.setSuffix(" dBFS")
        self.ceiling_spin.setFixedWidth(110)
        self.ceiling_spin.setKeyboardTracking(False)
        self.ceiling_spin.setToolTip(t("上限（天花板）：允许的最大输出电平，-6.0 至 -0.1 dBFS"))
        self.release_spin = QDoubleSpinBox()
        self.release_spin.setDecimals(0)
        self.release_spin.setRange(*MASTER_RELEASE_RANGE)
        self.release_spin.setSingleStep(5.0)
        self.release_spin.setSuffix(" ms")
        self.release_spin.setFixedWidth(110)
        self.release_spin.setKeyboardTracking(False)
        self.release_spin.setToolTip(t("释放时间：增益恢复快慢，10 至 1000 ms"))
        l_grid.addWidget(QLabel(t("上限（天花板）")), 1, 0)
        l_grid.addWidget(self.ceiling_spin, 1, 1, Qt.AlignmentFlag.AlignLeft)
        l_grid.addWidget(QLabel(t("释放时间")), 1, 2)
        l_grid.addWidget(self.release_spin, 1, 3, Qt.AlignmentFlag.AlignLeft)
        lim_hint = QLabel(t("采样峰值严格不超过上限，并对 4× 过采样真峰值做安全缩放，保证导出真峰值 ≤ 0 dBTP。"))
        lim_hint.setWordWrap(True)
        lim_hint.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 11px;")
        l_grid.addWidget(lim_hint, 2, 0, 1, 4)
        l_grid.setColumnStretch(4, 1)
        root.addWidget(self.limiter_group)

        # ---- 响度目标 ----
        self.loudness_group = QGroupBox(t("响度目标（自动增益）"))
        ld_grid = QGridLayout(self.loudness_group)
        ld_grid.setContentsMargins(12, 16, 12, 10)
        ld_grid.setHorizontalSpacing(10)
        ld_grid.setVerticalSpacing(6)
        self.loudness_combo = QComboBox()
        self.loudness_combo.addItem(t("关闭（不做响度归一化）"), 0.0)
        self.loudness_combo.addItem(t("-14 LUFS（流媒体）"), -14.0)
        self.loudness_combo.addItem(t("-16 LUFS（播客 / Apple Music）"), -16.0)
        self.loudness_combo.addItem(t("-23 LUFS（广播 EBU R128）"), -23.0)
        self.loudness_combo.addItem(t("自定义…"), "custom")
        self.loudness_combo.setToolTip(t("导出时自动调整整体增益，把积分响度对齐到目标值，再由限幅器控制峰值"))
        self.loudness_spin = QDoubleSpinBox()
        self.loudness_spin.setDecimals(1)
        self.loudness_spin.setRange(*MASTER_LOUDNESS_RANGE)
        self.loudness_spin.setSingleStep(0.5)
        self.loudness_spin.setSuffix(" LUFS")
        self.loudness_spin.setFixedWidth(110)
        self.loudness_spin.setKeyboardTracking(False)
        ld_grid.addWidget(QLabel(t("目标响度")), 0, 0)
        ld_grid.addWidget(self.loudness_combo, 0, 1)
        ld_grid.addWidget(self.loudness_spin, 0, 2)
        ld_hint = QLabel(t("推荐：在线音乐平台 -14 LUFS，播客 -16 LUFS，广播 -23 LUFS；响度归一化后再由砖墙限幅控制峰值。"))
        ld_hint.setWordWrap(True)
        ld_hint.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 11px;")
        ld_grid.addWidget(ld_hint, 1, 0, 1, 4)
        ld_grid.setColumnStretch(3, 1)
        root.addWidget(self.loudness_group)

        buttons = QHBoxLayout()
        self.reset_btn = QPushButton(t("重置"))
        self.reset_btn.setToolTip(t("重置主均衡、总线压缩、限幅器与响度目标"))
        self.reset_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.reset_btn.clicked.connect(self.reset)
        buttons.addWidget(self.reset_btn)
        buttons.addStretch(1)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        box.button(QDialogButtonBox.StandardButton.Ok).setText(t("确定"))
        box.button(QDialogButtonBox.StandardButton.Cancel).setText(t("取消"))
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        buttons.addWidget(box)
        root.addLayout(buttons)

        self.eq_rows.changed.connect(self._reset_preset_combos)
        self.comp_rows.changed.connect(self._reset_preset_combos)
        self.eq_preset_combo.currentIndexChanged.connect(self._on_eq_preset)
        self.comp_preset_combo.currentIndexChanged.connect(self._on_comp_preset)
        self.loudness_combo.currentIndexChanged.connect(self._on_loudness_preset)
        self._load()

    def _reset_preset_combos(self, *_args) -> None:
        for combo in (self.eq_preset_combo, self.comp_preset_combo):
            combo.blockSignals(True)
            combo.setCurrentIndex(0)
            combo.blockSignals(False)

    def _on_eq_preset(self, _idx: int) -> None:
        key = self.eq_preset_combo.currentData()
        if not key or key not in EQ_PRESETS:
            return
        spec = EQ_PRESETS[key]
        self.eq_enabled.setChecked(bool(spec["enabled"]))
        for field in _EQ_FIELDS:
            self.eq_rows.set_value(field, float(spec[field]))

    def _on_comp_preset(self, _idx: int) -> None:
        key = self.comp_preset_combo.currentData()
        if not key or key not in COMP_PRESETS:
            return
        spec = COMP_PRESETS[key]
        self.comp_enabled.setChecked(bool(spec["enabled"]))
        self.comp_rows.set_value("threshold", float(spec["threshold"]))
        self.comp_rows.set_value("ratio", float(spec["ratio"]))
        self.comp_rows.set_value("attack_ms", float(spec["attack"]) * 1000.0)
        self.comp_rows.set_value("release_ms", float(spec["release"]) * 1000.0)
        self.comp_rows.set_value("makeup", float(spec["makeup"]))

    def _on_loudness_preset(self, _idx: int) -> None:
        value = self.loudness_combo.currentData()
        self.loudness_spin.setEnabled(value == "custom")
        if value != "custom":
            self.loudness_spin.blockSignals(True)
            self.loudness_spin.setValue(float(value or 0.0))
            self.loudness_spin.blockSignals(False)

    def _load(self) -> None:
        master = self.project.master
        eq = master.eq
        comp = master.comp
        for combo in (self.eq_preset_combo, self.comp_preset_combo):
            combo.blockSignals(True)
            combo.setCurrentIndex(0)
            combo.blockSignals(False)
        self.eq_enabled.setChecked(bool(eq.enabled))
        for key in _EQ_FIELDS:
            self.eq_rows.set_value(key, float(getattr(eq, key)))
        self.comp_enabled.setChecked(bool(comp.enabled))
        self.comp_rows.set_value("threshold", float(comp.threshold))
        self.comp_rows.set_value("ratio", float(comp.ratio))
        self.comp_rows.set_value("attack_ms", float(comp.attack) * 1000.0)
        self.comp_rows.set_value("release_ms", float(comp.release) * 1000.0)
        self.comp_rows.set_value("makeup", float(comp.makeup))
        self.limiter_enabled.setChecked(bool(getattr(self.project, "master_limiter", True)))
        self.ceiling_spin.setValue(float(master.ceiling_db))
        self.release_spin.setValue(float(master.release_ms))
        target = float(master.loudness_target)
        self.loudness_combo.blockSignals(True)
        idx = self.loudness_combo.findData(target if target in (-14.0, -16.0, -23.0) else ("custom" if target < -0.001 else 0.0))
        if idx < 0:
            idx = self.loudness_combo.findData("custom")
        self.loudness_combo.setCurrentIndex(max(0, idx))
        self.loudness_combo.blockSignals(False)
        self.loudness_spin.blockSignals(True)
        self.loudness_spin.setValue(target if target < -0.001 else -14.0)
        self.loudness_spin.blockSignals(False)
        self.loudness_spin.setEnabled(self.loudness_combo.currentData() == "custom")

    def reset(self) -> None:
        eq = EQSettings()
        comp = CompSettings()
        for combo in (self.eq_preset_combo, self.comp_preset_combo):
            combo.blockSignals(True)
            combo.setCurrentIndex(0)
            combo.blockSignals(False)
        self.eq_enabled.setChecked(False)
        for key in _EQ_FIELDS:
            self.eq_rows.set_value(key, float(getattr(eq, key)))
        self.comp_enabled.setChecked(False)
        for key in ("threshold", "ratio", "attack_ms", "release_ms", "makeup"):
            field = "attack" if key == "attack_ms" else ("release" if key == "release_ms" else key)
            value = float(getattr(comp, field))
            if key in ("attack_ms", "release_ms"):
                value *= 1000.0
            self.comp_rows.set_value(key, value)
        self.limiter_enabled.setChecked(True)
        self.ceiling_spin.setValue(-1.0)
        self.release_spin.setValue(80.0)
        self.loudness_combo.blockSignals(True)
        self.loudness_combo.setCurrentIndex(0)
        self.loudness_combo.blockSignals(False)
        self.loudness_spin.setValue(-14.0)
        self.loudness_spin.setEnabled(False)

    def values(self) -> dict:
        eq = EQSettings(
            enabled=self.eq_enabled.isChecked(),
            low_gain=self.eq_rows.value("low_gain"),
            low_freq=self.eq_rows.value("low_freq"),
            mid_gain=self.eq_rows.value("mid_gain"),
            mid_freq=self.eq_rows.value("mid_freq"),
            mid_q=self.eq_rows.value("mid_q"),
            high_gain=self.eq_rows.value("high_gain"),
            high_freq=self.eq_rows.value("high_freq"),
        )
        comp = CompSettings(
            enabled=self.comp_enabled.isChecked(),
            threshold=self.comp_rows.value("threshold"),
            ratio=self.comp_rows.value("ratio"),
            attack=round(self.comp_rows.value("attack_ms") / 1000.0, 4),
            release=round(self.comp_rows.value("release_ms") / 1000.0, 4),
            makeup=self.comp_rows.value("makeup"),
        )
        data = self.loudness_combo.currentData()
        if data == "custom":
            target = round(float(self.loudness_spin.value()), 2)
        else:
            target = float(data or 0.0)
        if target >= -0.001:
            target = 0.0
        elif target > MASTER_LOUDNESS_RANGE[1] or target < MASTER_LOUDNESS_RANGE[0]:
            target = _clamp(target, *MASTER_LOUDNESS_RANGE)
        return {
            "eq": eq,
            "comp": comp,
            "ceiling_db": round(_clamp(float(self.ceiling_spin.value()), *MASTER_CEILING_RANGE), 2),
            "release_ms": round(_clamp(float(self.release_spin.value()), *MASTER_RELEASE_RANGE), 1),
            "loudness_target": round(target, 2),
            "master_limiter": bool(self.limiter_enabled.isChecked()),
        }
