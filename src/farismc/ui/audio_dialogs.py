"""音频轨相关对话框：音频片段属性、麦克风录音、导出规格与母带处理。"""
from __future__ import annotations

import logging
import math
import os
import threading

import numpy as np
from PySide6.QtCore import QElapsedTimer, QLineF, QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .. import audio_io, mastering, renderer, synth
from ..audio import SAMPLE_RATE, list_input_devices, soft_limit
from ..audio_cleanup import (
    ADAPT_RANGE_PCT,
    DECLICK_RANGE_PCT,
    DEESS_RANGE_DB,
    GATE_ATTACK_RANGE_MS,
    GATE_HOLD_RANGE_MS,
    GATE_MARGIN_RANGE_DB,
    GATE_RANGE_RANGE_DB,
    GATE_RATIO_RANGE,
    GATE_RELEASE_RANGE_MS,
    HIGHPASS_ORDER_CHOICES,
    HIGHPASS_RANGE_HZ,
    HUM_HARMONICS_RANGE,
    MIX_RANGE_PCT,
    REDUCTION_RANGE_DB,
    SPECTRAL_FFT_CHOICES,
    NoiseSettings,
    analyze_recording,
    capture_noise_profile,
    PRESET_KEYS as NOISE_PRESET_KEYS,
    noise_floor_db,
    preset_settings,
    process_recording,
    resample_noise_profile,
    settings_active,
    suggest_settings,
)
from ..audio_io import RECORD_SAMPLE_RATES, resample_audio
from ..i18n import t
from ..mixer import COMP_PRESETS, EQ_PRESETS, PRESET_KEYS, PRESET_LABELS
from ..model import (
    AUDIO_GAIN_RANGE,
    AUDIO_MAX_LENGTH_BEATS,
    AUDIO_PITCH_RANGE,
    AUDIO_SOURCE_BPM_RANGE,
    AUDIO_STRETCH_EFFECTIVE_RANGE,
    AUDIO_STRETCH_RANGE,
    EQ_GAIN_RANGE,
    MASTER_CEILING_RANGE,
    MASTER_LOUDNESS_RANGE,
    MASTER_RELEASE_RANGE,
    MIN_CLIP_BEATS,
    AudioTake,
    is_valid_time_signature,
    time_signature_accent_every,
    time_signature_beats,
    time_signature_beat_unit,
    CompSettings,
    EQSettings,
    Project,
    audio_clip_comp_ranges,
    audio_clip_comp_segments,
    audio_clip_effective_stretch,
    audio_clip_source_bounds,
    audio_clip_source_offset,
    audio_clip_source_path,
    audio_clip_take_by_id,
    clear_audio_comp,
    normalize_audio_comp,
    remove_audio_take,
    resolve_audio_path,
    set_audio_comp_segment,
)
from . import theme
from .widgets import ComboBox, RotaryKnob
from .mixer import COMP_ROWS, EQ_ROWS

_EQ_FIELDS = ("low_gain", "low_freq", "mid_gain", "mid_freq", "mid_q", "high_gain", "high_freq")

NOISE_CAPTURE_SECONDS = 1.5
NOISE_PRESET_LABELS = {
    "off": "关闭（原始录音）",
    "vocal": "人声（唱歌 / 配音）",
    "speech": "语音（旁白 / 播客）",
    "instrument": "乐器（保留尾音）",
    "ambient": "环境 / 背景音（轻度净化）",
    "strong": "强力降噪（嘈杂环境）",
}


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
    """音频片段属性：位置 / 裁剪、增益、淡入淡出、静音、变调（±12 半音）、时间拉伸、跟随 BPM 与倒放 / 反相。"""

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
        form.setVerticalSpacing(6)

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

        proc_row = QHBoxLayout()
        proc_row.setSpacing(12)
        self.reverse_check = QCheckBox(t("倒放片段"))
        self.invert_check = QCheckBox(t("反相片段"))
        proc_row.addWidget(self.reverse_check)
        proc_row.addWidget(self.invert_check)
        proc_row.addStretch(1)
        form.addRow(t("片段处理："), proc_row)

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
            self.reverse_check.setChecked(bool(getattr(clip, "reverse", False)))
            self.invert_check.setChecked(bool(getattr(clip, "invert", False)))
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
            "reverse": bool(self.reverse_check.isChecked()),
            "invert": bool(self.invert_check.isChecked()),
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


def _format_clock(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    minutes = int(seconds // 60)
    return f"{minutes}:{seconds - minutes * 60:04.1f}"


class _LiveWaveView(QWidget):
    """实时录音波形：随录音从右向左铺开的最新峰值，空闲/预备拍时显示提示文字。"""

    HEIGHT = 88

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(self.HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._peaks = np.zeros(0, dtype=np.float32)
        self._seconds = 0.0
        self._window_s = 8.0
        self._active = False
        self._message = ""

    def clear(self, message: str = "") -> None:
        self._peaks = np.zeros(0, dtype=np.float32)
        self._seconds = 0.0
        self._window_s = 8.0
        self._active = False
        self._message = message
        self.update()

    def set_message(self, text: str) -> None:
        if text != self._message:
            self._message = text
            self.update()

    def set_active(self, active: bool) -> None:
        if bool(active) != self._active:
            self._active = bool(active)
            self.update()

    def set_waveform(self, peaks, seconds: float, window_s: float | None = None) -> None:
        arr = np.asarray(peaks, dtype=np.float32) if peaks is not None else np.zeros(0, dtype=np.float32)
        self._peaks = np.clip(arr, 0.0, 1.0)
        self._seconds = max(0.0, float(seconds))
        if window_s is not None and float(window_s) > 0.5:
            self._window_s = float(window_s)
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect().adjusted(0, 0, -1, -1)
        painter.fillRect(rect, QColor(theme.ROW_BLACK))
        painter.setPen(QColor(theme.TRACK_BORDER))
        painter.drawRect(rect)
        inner = rect.adjusted(8, 8, -8, -8)
        mid = inner.center().y()
        painter.setPen(QPen(QColor(theme.TRACK_BORDER), 1))
        painter.drawLine(QLineF(inner.left(), mid, inner.right(), mid))
        window = max(1.0, self._window_s)
        step = 1.0 if window <= 12 else (2.0 if window <= 24 else (5.0 if window <= 60 else 10.0))
        grid_pen = QPen(QColor(theme.TRACK_BORDER), 1, Qt.PenStyle.DotLine)
        painter.setPen(grid_pen)
        tick = step
        while tick < window - 1e-6:
            x = inner.left() + inner.width() * (tick / window)
            painter.drawLine(QLineF(x, inner.top(), x, inner.bottom()))
            tick += step
        n = len(self._peaks)
        if n > 0 and self._seconds > 0.0:
            cols = max(1, int(round(inner.width())))
            dt = self._seconds / n
            offset = max(0.0, self._seconds - window)
            times = np.arange(n, dtype=np.float64) * dt - offset
            keep = times >= 0.0
            if keep.any():
                xpos = np.minimum(cols - 1, (times[keep] / window * cols).astype(np.int64))
                col_peaks = np.zeros(cols, dtype=np.float32)
                np.maximum.at(col_peaks, xpos, self._peaks[keep])
            else:
                col_peaks = np.zeros(cols, dtype=np.float32)
            color = QColor("#e05a55") if self._active else QColor(theme.ACCENT)
            painter.setPen(QPen(color, 1.6))
            amp = inner.height() * 0.46
            for x in range(cols):
                p = float(col_peaks[x])
                if p <= 0.001:
                    continue
                h = max(1.0, (p ** 0.6) * amp)
                xx = inner.left() + x + 0.5
                painter.drawLine(QLineF(xx, mid - h, xx, mid + h))
        if self._message:
            painter.setPen(QColor(theme.TEXT_FAINT))
            font = painter.font()
            font.setPointSize(11)
            painter.setFont(font)
            painter.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), self._message)
        painter.end()


def _noise_preset_description(key: str) -> str:
    if key == "off":
        return t("不做任何处理，保留原始录音。")
    if key == "vocal":
        return t("适合唱歌、配音：去掉房间底噪、低频轰鸣和电源哼声，保留人声细节；安静间隙会自动压低。")
    if key == "speech":
        return t("适合旁白、播客：较强降噪并压低停顿噪声，让语音更干净清晰。")
    if key == "instrument":
        return t("适合吉他、钢琴等乐器：温和降噪，不启用噪声门，保留自然尾音和瞬态。")
    if key == "ambient":
        return t("适合采集环境声、背景音：只做轻度净化和滤波，尽量保留空间感。")
    if key == "strong":
        return t("适合嘈杂环境：更强的谱降噪和噪声门，尽量保住主体声音；过度使用可能让声音发闷。")
    return ""


class _TakeCompareView(QWidget):
    """原始 / 降噪后 波形包络对比（统一峰值缩放，直观看到噪声被压低的程度）。"""

    HEIGHT = 62

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._raw: tuple[np.ndarray, np.ndarray] | None = None
        self._proc: tuple[np.ndarray, np.ndarray] | None = None
        self.setFixedHeight(self.HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    @staticmethod
    def _envelope(audio, buckets: int = 360) -> tuple[np.ndarray, np.ndarray]:
        arr = np.asarray(audio, dtype=np.float32)
        if arr.ndim == 2:
            mono = arr.mean(axis=1)
        else:
            mono = arr
        n = len(mono)
        if n == 0:
            return np.zeros(buckets), np.zeros(buckets)
        if n < buckets:
            mono = np.pad(mono, (0, buckets - n))
            n = buckets
        edges = np.linspace(0, n, buckets + 1).astype(int)
        mins = np.empty(buckets, dtype=np.float64)
        maxs = np.empty(buckets, dtype=np.float64)
        for i in range(buckets):
            seg = mono[edges[i]:max(edges[i] + 1, edges[i + 1])]
            mins[i] = float(seg.min())
            maxs[i] = float(seg.max())
        return mins, maxs

    def clear(self) -> None:
        self._raw = None
        self._proc = None
        self.update()

    def set_take(self, raw, processed) -> None:
        self._raw = self._envelope(raw) if raw is not None else None
        self._proc = self._envelope(processed) if processed is not None else None
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        rect = self.rect().adjusted(0, 0, -1, -1)
        painter.setBrush(QColor(theme.PANEL_BG))
        painter.setPen(QColor(theme.TRACK_BORDER))
        painter.drawRoundedRect(rect, 6, 6)
        if self._raw is None or self._proc is None:
            return
        raw, proc = self._raw, self._proc
        peak = max(1e-6, float(np.max(np.abs(np.concatenate([raw[0], raw[1], proc[0], proc[1]])))))
        pad = 8
        label_w = 50
        lane_gap = 4
        inner = rect.adjusted(pad, pad, -pad, -pad)
        lane_h = (inner.height() - lane_gap) / 2.0
        left = inner.left() + label_w
        width = max(1, int(inner.width() - label_w))
        font = painter.font()
        font.setPointSize(9)
        painter.setFont(font)
        lanes = (
            (raw, t("原始"), QColor(theme.TEXT_DIM)),
            (proc, t("降噪后"), QColor(theme.ACCENT)),
        )
        for idx, (env, label, color) in enumerate(lanes):
            top = inner.top() + idx * (lane_h + lane_gap)
            mid = top + lane_h / 2.0
            amp = (lane_h / 2.0 - 2) / peak
            painter.setPen(QColor(theme.TEXT_DIM))
            painter.drawText(
                QRectF(inner.left(), mid - 8, label_w - 4, 16),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                label,
            )
            painter.setPen(color)
            mins, maxs = env
            for x in range(width):
                b = int(x * len(mins) / width)
                y1 = mid - maxs[b] * amp
                y2 = mid - mins[b] * amp
                if abs(y2 - y1) < 1.0:
                    y1 -= 0.5
                    y2 += 0.5
                painter.drawLine(QLineF(left + x, y1, left + x, y2))


class AudioRecordDialog(QDialog):
    """麦克风录音：输入设备 / 声道 / 采样率、输入监听、电平表、录制、降噪、对比试听与使用。"""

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
        self.setMinimumWidth(620)
        self.recorded_audio: np.ndarray | None = None
        self.recorded_sr: int = 44100
        self._recording = False
        self._elapsed = QElapsedTimer()
        self._playback_started = False
        self._playback_start = playback_callbacks[0] if playback_callbacks else None
        self._playback_stop = playback_callbacks[1] if playback_callbacks else None
        self._playback_scheduled = False
        self._stream_prestarted = False
        self._prestarted_sr = 44100
        self._input_overloaded = False
        self._devices = list_input_devices()
        self._raw_audio: np.ndarray | None = None
        self._raw_sr: int = 44100
        self._take_info: dict | None = None
        self.noise_profile: np.ndarray | None = None
        self._noise_profile_sr: int = 44100
        self._capturing = False
        self._capture_sr: int = 44100
        self._syncing_noise = False
        self._noise_knobs: list[RotaryKnob] = []
        self._active_tab = 0
        self._capture_timer = QTimer(self)
        self._capture_timer.setSingleShot(True)
        self._capture_timer.timeout.connect(self.finish_noise_capture)
        self._noise_timer = QTimer(self)
        self._noise_timer.setSingleShot(True)
        self._noise_timer.setInterval(120)
        self._noise_timer.timeout.connect(self._reprocess_recorded)
        self._counting_in = False
        self._count_in_seconds = 0.0
        self._count_in_total = 0
        self._target_seconds: float | None = None
        self._auto_stop_at: float | None = None
        self._auto_stop_triggered = False
        self._context: dict = {}

        self.target_label = QLabel(t("从播放头开始录制"))
        self.target_label.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 12px;")

        self.count_in_combo = ComboBox()
        self.count_in_combo.setToolTip(t("开始录音前先播放预备拍（节拍器咔哒声），帮你跟上速度"))
        self.count_in_combo.addItem(t("关闭"), 0)
        self.count_in_combo.addItem(t("1 小节"), 1)
        self.count_in_combo.addItem(t("2 小节"), 2)
        self.count_in_combo.setCurrentIndex(0)

        self.auto_stop_check = QCheckBox(t("录到工程末尾自动停止"))
        self.auto_stop_check.setChecked(True)
        self.auto_stop_check.setEnabled(False)
        self.auto_stop_check.setToolTip(t("录到工程末尾时自动停止录音，不需要手动按停止"))

        self.wave_view = _LiveWaveView()
        self.wave_view.clear(t("按「开始录音」后，这里会实时显示波形"))

        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(8)

        self.device_combo = ComboBox()
        self.device_combo.setMinimumWidth(220)
        for dev in self._devices:
            label = dev["name"] + (t("（系统默认）") if dev["default"] else "")
            self.device_combo.addItem(label, int(dev["index"]))
        if not self._devices:
            self.device_combo.addItem(t("未检测到音频输入设备"), None)
        self.device_combo.currentIndexChanged.connect(self._on_device_changed)
        form.addRow(t("输入设备："), self.device_combo)

        self.channels_combo = ComboBox()
        self.channels_combo.addItem(t("单声道（1 声道）"), 1)
        self.channels_combo.addItem(t("立体声（2 声道）"), 2)
        self.rate_combo = ComboBox()
        for sr in RECORD_SAMPLE_RATES:
            self.rate_combo.addItem(f"{sr} Hz", int(sr))
        chan_rate_row = QHBoxLayout()
        chan_rate_row.setContentsMargins(0, 0, 0, 0)
        chan_rate_row.setSpacing(8)
        chan_rate_row.addWidget(self.channels_combo, 1)
        chan_rate_row.addWidget(QLabel(t("采样率：")))
        chan_rate_row.addWidget(self.rate_combo, 1)
        form.addRow(t("通道："), chan_rate_row)

        self.monitor_check = QCheckBox(t("输入监听：录音时把输入直接送到输出"))
        self.monitor_check.setToolTip(t("低延迟监听（默认缓冲 16 ms）；请戴耳机，避免麦克风拾取扬声器产生啸叫"))
        self.monitor_latency_combo = ComboBox()
        self.monitor_latency_combo.addItem(t("低延迟（16 ms）"), 16)
        self.monitor_latency_combo.addItem(t("标准（32 ms）"), 32)
        self.monitor_latency_combo.addItem(t("稳定（64 ms）"), 64)
        self.monitor_latency_combo.setToolTip(t("监听缓冲越小延迟越低，但设备不稳定时更容易出现断续；推荐先用低延迟"))
        self.monitor_latency_combo.setEnabled(False)
        self.monitor_check.toggled.connect(self._update_monitor_hint)
        form.addRow(t("监听："), self.monitor_check)
        form.addRow(t("监听缓冲："), self.monitor_latency_combo)
        self.monitor_hint = QLabel(t("输入监听请戴耳机：用扬声器回放会形成啸叫（炸麦），失真时请关闭监听"))
        self.monitor_hint.setWordWrap(True)
        self.monitor_hint.setStyleSheet("color: #e0b23f; font-size: 11px;")
        self.monitor_hint.setVisible(False)

        self.playback_check = QCheckBox(t("录音时播放工程作为参考（从播放头开始）"))
        self.playback_check.setChecked(bool(has_project_audio and self._playback_start is not None))
        self.playback_check.setEnabled(self._playback_start is not None and has_project_audio)
        form.addRow(t("参考播放："), self.playback_check)

        self.noise_toggle_check = QCheckBox(t("录音后降噪处理（可选）"))
        self.noise_toggle_check.setToolTip(t("录音完成后自动去除底噪、电源哼声和低频轰鸣；默认使用人声预设"))
        self.noise_toggle_check.setChecked(False)

        self.noise_group = QGroupBox(t("噪音处理（录音设备）"))
        noise_layout = QVBoxLayout(self.noise_group)
        noise_layout.setContentsMargins(10, 8, 10, 8)
        noise_layout.setSpacing(6)

        preset_row = QHBoxLayout()
        preset_row.setSpacing(8)
        preset_row.addWidget(QLabel(t("场景预设：")))
        self.noise_preset_combo = ComboBox()
        self.noise_preset_combo.setMinimumWidth(220)
        self.noise_preset_combo.setToolTip(t("按录制内容选择方案；选择预设后仍可微调下方参数"))
        for key in NOISE_PRESET_KEYS:
            self.noise_preset_combo.addItem(t(NOISE_PRESET_LABELS[key]), key)
        preset_row.addWidget(self.noise_preset_combo, 1)
        noise_layout.addLayout(preset_row)

        self.noise_desc_label = QLabel("")
        self.noise_desc_label.setWordWrap(True)
        self.noise_desc_label.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 11px;")
        noise_layout.addWidget(self.noise_desc_label)

        self.noise_reduction_spin = QSpinBox()
        self.noise_reduction_spin.setRange(*REDUCTION_RANGE_DB)
        self.noise_reduction_spin.setSingleStep(1)
        self.noise_reduction_spin.setSuffix(" dB")
        self.noise_reduction_spin.setToolTip(
            t("谱降噪强度：越大越安静，但过大会让声音发闷、出现水声")
        )
        reduction_cell = self._make_knob_cell(self.noise_reduction_spin, label=t("降噪强度："), default=12)

        self.smart_btn = QPushButton(t("一键优化"))
        self.smart_btn.setAutoDefault(False)
        self.smart_btn.setToolTip(t("分析已录制音频的底噪、动态范围和电源哼声，自动调整预设参数"))
        self.smart_btn.setEnabled(False)
        self.smart_btn.clicked.connect(self._on_smart_optimize)
        self.smart_label = QLabel(t("录音后点击，自动检测底噪与电源哼声并调整参数"))
        self.smart_label.setWordWrap(True)
        self.smart_label.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 11px;")
        smart_row = QHBoxLayout()
        smart_row.setSpacing(8)
        smart_row.addWidget(self.smart_btn)
        smart_row.addWidget(self.smart_label, 1)

        self.capture_btn = QPushButton(t("采集环境底噪"))
        self.capture_btn.setAutoDefault(False)
        self.capture_btn.setToolTip(
            t("保持安静约 1.5 秒，采集房间设备底噪，用于更精准的降噪"
              "（可选；不采集时自动从录音中最安静的片段估计）")
        )
        self.capture_btn.clicked.connect(self.start_noise_capture)
        self.capture_label = QLabel(t("未采集（自动估计）"))
        self.capture_label.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 11px;")
        capture_row = QHBoxLayout()
        capture_row.setSpacing(8)
        capture_row.addWidget(self.capture_btn)
        capture_row.addWidget(self.capture_label, 1)
        actions_col = QVBoxLayout()
        actions_col.setContentsMargins(0, 0, 0, 0)
        actions_col.setSpacing(6)
        actions_col.addLayout(smart_row)
        actions_col.addLayout(capture_row)
        actions_row = QHBoxLayout()
        actions_row.setContentsMargins(0, 0, 0, 0)
        actions_row.setSpacing(10)
        actions_row.addWidget(reduction_cell, 0, Qt.AlignmentFlag.AlignTop)
        actions_row.addLayout(actions_col, 1)
        noise_layout.addLayout(actions_row)

        # ---------- 专业面板 ----------
        self.pro_panel = QWidget()
        pro_outer = QVBoxLayout(self.pro_panel)
        pro_outer.setContentsMargins(0, 0, 0, 0)
        pro_outer.setSpacing(8)
        pro_group = QGroupBox(t("噪音处理（录音设备）"))
        pro_layout = QVBoxLayout(pro_group)
        pro_layout.setContentsMargins(10, 8, 10, 8)
        pro_layout.setSpacing(6)

        self.pro_noise_toggle_check = QCheckBox(t("录音后降噪处理（可选）"))
        self.pro_noise_toggle_check.setToolTip(self.noise_toggle_check.toolTip())
        self.pro_noise_toggle_check.setChecked(False)
        self.pro_noise_preset_combo = ComboBox()
        self.pro_noise_preset_combo.setMinimumWidth(200)
        self.pro_noise_preset_combo.setToolTip(self.noise_preset_combo.toolTip())
        for key in NOISE_PRESET_KEYS:
            self.pro_noise_preset_combo.addItem(t(NOISE_PRESET_LABELS[key]), key)
        pro_header = QHBoxLayout()
        pro_header.setSpacing(8)
        pro_header.addWidget(self.pro_noise_toggle_check)
        pro_header.addStretch(1)
        pro_header.addWidget(QLabel(t("场景预设：")))
        pro_header.addWidget(self.pro_noise_preset_combo)
        pro_layout.addLayout(pro_header)
        self.pro_noise_desc_label = QLabel("")
        self.pro_noise_desc_label.setWordWrap(True)
        self.pro_noise_desc_label.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 11px;")
        pro_layout.addWidget(self.pro_noise_desc_label)

        self.pro_noise_reduction_spin = QSpinBox()
        self.pro_noise_reduction_spin.setRange(*REDUCTION_RANGE_DB)
        self.pro_noise_reduction_spin.setSingleStep(1)
        self.pro_noise_reduction_spin.setSuffix(" dB")
        self.pro_noise_reduction_spin.setToolTip(self.noise_reduction_spin.toolTip())

        self.noise_mix_spin = QSpinBox()
        self.noise_mix_spin.setRange(*MIX_RANGE_PCT)
        self.noise_mix_spin.setSingleStep(1)
        self.noise_mix_spin.setSuffix(" %")
        self.noise_mix_spin.setToolTip(t("干湿混合比例：0% 只保留原声，100% 完全使用处理结果"))
        self.noise_mix_spin.setValue(100)

        self.noise_adapt_spin = QSpinBox()
        self.noise_adapt_spin.setRange(*ADAPT_RANGE_PCT)
        self.noise_adapt_spin.setSingleStep(1)
        self.noise_adapt_spin.setSuffix(" %")
        self.noise_adapt_spin.setToolTip(
            t("适应底噪随时间变化（0% 只用固定底噪谱，100% 更积极跟随环境变化）")
        )
        self.noise_adapt_spin.setValue(0)

        self.noise_highpass_spin = QSpinBox()
        self.noise_highpass_spin.setRange(*HIGHPASS_RANGE_HZ)
        self.noise_highpass_spin.setSingleStep(10)
        self.noise_highpass_spin.setSuffix(" Hz")
        self.noise_highpass_spin.setSpecialValueText(t("不启用"))
        self.noise_highpass_spin.setToolTip(
            t("切除低频轰鸣（空调、桌面震动、近讲喷麦）；人声一般 80 Hz 左右，乐器 60 Hz 左右")
        )
        self.noise_highpass_spin.setValue(80)

        self.noise_hum_harmonics_spin = QSpinBox()
        self.noise_hum_harmonics_spin.setRange(*HUM_HARMONICS_RANGE)
        self.noise_hum_harmonics_spin.setToolTip(t("电源哼声消除的谐波次数（1 表示只消除基频，最多 8 次）"))
        self.noise_hum_harmonics_spin.setValue(4)

        self.noise_gate_spin = QSpinBox()
        self.noise_gate_spin.setRange(*GATE_MARGIN_RANGE_DB)
        self.noise_gate_spin.setSingleStep(1)
        self.noise_gate_spin.setSuffix(" dB")
        self.noise_gate_spin.setSpecialValueText(t("不启用"))
        self.noise_gate_spin.setToolTip(
            t("把低于「底噪 + 该值」的安静片段进一步压低，用于去掉人声间隙里的底噪；0 为关闭。"
              "底噪自动估计，若整段录音都是持续声音则自动不启用")
        )
        self.noise_gate_spin.setValue(6)
        gate_tip = t("噪声门参数：比例越大压得越狠；启动越快越不吞字头；保持用于保留尾音后再关闭；释放决定关闭速度；范围决定最多压低多少 dB")
        self.gate_ratio_spin = QDoubleSpinBox()
        self.gate_ratio_spin.setRange(*GATE_RATIO_RANGE)
        self.gate_ratio_spin.setDecimals(1)
        self.gate_ratio_spin.setSingleStep(0.1)
        self.gate_ratio_spin.setToolTip(gate_tip)
        self.gate_ratio_spin.setValue(3.5)
        self.gate_attack_spin = QDoubleSpinBox()
        self.gate_attack_spin.setRange(*GATE_ATTACK_RANGE_MS)
        self.gate_attack_spin.setDecimals(1)
        self.gate_attack_spin.setSingleStep(0.5)
        self.gate_attack_spin.setSuffix(" ms")
        self.gate_attack_spin.setToolTip(gate_tip)
        self.gate_attack_spin.setValue(3.0)
        self.gate_hold_spin = QSpinBox()
        self.gate_hold_spin.setRange(*GATE_HOLD_RANGE_MS)
        self.gate_hold_spin.setSingleStep(10)
        self.gate_hold_spin.setSuffix(" ms")
        self.gate_hold_spin.setToolTip(gate_tip)
        self.gate_hold_spin.setValue(0)
        self.gate_release_spin = QSpinBox()
        self.gate_release_spin.setRange(*GATE_RELEASE_RANGE_MS)
        self.gate_release_spin.setSingleStep(10)
        self.gate_release_spin.setSuffix(" ms")
        self.gate_release_spin.setToolTip(gate_tip)
        self.gate_release_spin.setValue(140)
        self.gate_range_spin = QSpinBox()
        self.gate_range_spin.setRange(*GATE_RANGE_RANGE_DB)
        self.gate_range_spin.setSingleStep(5)
        self.gate_range_spin.setSuffix(" dB")
        self.gate_range_spin.setToolTip(gate_tip)
        self.gate_range_spin.setValue(60)

        self.declick_spin = QSpinBox()
        self.declick_spin.setRange(*DECLICK_RANGE_PCT)
        self.declick_spin.setSingleStep(10)
        self.declick_spin.setSuffix(" %")
        self.declick_spin.setSpecialValueText(t("不启用"))
        self.declick_spin.setToolTip(t("去除麦克风磕碰、静电等短促咔哒声；0% 为关闭，过高可能损伤瞬态"))
        self.declick_spin.setValue(0)
        self.deess_spin = QSpinBox()
        self.deess_spin.setRange(*DEESS_RANGE_DB)
        self.deess_spin.setSingleStep(1)
        self.deess_spin.setSuffix(" dB")
        self.deess_spin.setSpecialValueText(t("不启用"))
        self.deess_spin.setToolTip(t("压制人声齿音（s/sh 等高频过强）的峰值；0 为关闭，一般 3~6 dB"))
        self.deess_spin.setValue(0)

        self.noise_fft_combo = ComboBox()
        self.noise_fft_combo.setToolTip(t("谱降噪的 FFT 窗长：越小瞬态越清晰，越大频率分辨率越高"))
        self.noise_fft_combo.addItem(t("1024（瞬态清晰）"), 1024)
        self.noise_fft_combo.addItem(t("2048（均衡）"), 2048)
        self.noise_fft_combo.addItem(t("4096（频率精细）"), 4096)
        self.noise_fft_combo.setMinimumWidth(150)
        self.stereo_link_check = QCheckBox(t("立体声联动（保持声像）"))
        self.stereo_link_check.setToolTip(t("左右声道共用同一降噪增益，保持声像稳定；关闭后各声道独立处理"))
        self.stereo_link_check.setChecked(True)
        self.noise_hp_order_combo = ComboBox()
        for order_val, label_text in ((2, "2 阶（12 dB/oct）"), (4, "4 阶（24 dB/oct）"), (6, "6 阶（36 dB/oct）")):
            self.noise_hp_order_combo.addItem(t(label_text), order_val)
        self.noise_hp_order_combo.setToolTip(t("高通滤波阶数：2 阶 12 dB/oct 更平缓，4 阶 24 dB/oct 常用，6 阶 36 dB/oct 更陡"))
        self.noise_hum_combo = ComboBox()
        self.noise_hum_combo.addItem(t("不启用"), "off")
        self.noise_hum_combo.addItem(t("自动"), "auto")
        self.noise_hum_combo.addItem("50 Hz", "50")
        self.noise_hum_combo.addItem("60 Hz", "60")
        self.noise_hum_combo.setToolTip(
            t("消除电源 50/60 Hz 交流哼声及其谐波；「自动」会根据录音判断")
        )
        self.noise_hum_combo.setMinimumWidth(110)

        pro_grid = QGridLayout()
        pro_grid.setContentsMargins(0, 2, 0, 2)
        pro_grid.setHorizontalSpacing(4)
        pro_grid.setVerticalSpacing(6)
        top_cells = (
            self._make_knob_cell(self.pro_noise_reduction_spin, label=t("降噪强度："), default=12),
            self._make_knob_cell(self.noise_mix_spin, label=t("干湿混合："), default=100),
            self._make_knob_cell(self.noise_adapt_spin, label=t("自适应底噪："), default=0),
            self._make_knob_cell(self.noise_highpass_spin, label=t("高通滤波："), default=80),
            self._make_knob_cell(self.noise_hum_harmonics_spin, label=t("谐波次数："), default=4),
        )
        for col, cell in enumerate(top_cells):
            pro_grid.addWidget(cell, 0, col)
        gate_title = QLabel(t("噪声门参数："))
        gate_title.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 11px;")
        pro_grid.addWidget(gate_title, 1, 0, 1, 5)
        gate_cells = (
            self._make_knob_cell(self.noise_gate_spin, label=t("门限（高于底噪）"), default=6),
            self._make_knob_cell(self.gate_ratio_spin, label=t("比例"), default=3.5),
            self._make_knob_cell(self.gate_attack_spin, label=t("启动"), default=3.0),
            self._make_knob_cell(self.gate_hold_spin, label=t("保持"), default=0),
            self._make_knob_cell(self.gate_release_spin, label=t("释放"), default=140),
        )
        for col, cell in enumerate(gate_cells):
            pro_grid.addWidget(cell, 2, col)
        repair_cells = (
            self._make_knob_cell(self.gate_range_spin, label=t("范围"), default=60),
            self._make_knob_cell(self.declick_spin, label=t("去咔哒："), default=0),
            self._make_knob_cell(self.deess_spin, label=t("去齿音："), default=0),
        )
        for col, cell in enumerate(repair_cells):
            pro_grid.addWidget(cell, 3, col)
        pro_layout.addLayout(pro_grid)

        spectral_row = QHBoxLayout()
        spectral_row.setSpacing(8)
        spectral_row.addWidget(QLabel(t("谱分析窗：")))
        spectral_row.addWidget(self.noise_fft_combo)
        spectral_row.addSpacing(6)
        spectral_row.addWidget(QLabel(t("阶数：")))
        spectral_row.addWidget(self.noise_hp_order_combo)
        spectral_row.addStretch(1)
        pro_layout.addLayout(spectral_row)

        hum_row = QHBoxLayout()
        hum_row.setSpacing(8)
        hum_row.addWidget(QLabel(t("电源哼声消除：")))
        hum_row.addWidget(self.noise_hum_combo)
        hum_row.addSpacing(10)
        hum_row.addWidget(self.stereo_link_check)
        hum_row.addStretch(1)
        pro_layout.addLayout(hum_row)

        pro_outer.addWidget(pro_group)
        self.pro_panel.setVisible(False)

        self.noise_toggle_check.toggled.connect(self._on_noise_toggle)
        self.noise_toggle_check.toggled.connect(self.pro_noise_toggle_check.setChecked)
        self.pro_noise_toggle_check.toggled.connect(self.noise_toggle_check.setChecked)
        self.noise_preset_combo.currentIndexChanged.connect(self._on_noise_preset_changed)
        self.pro_noise_preset_combo.currentIndexChanged.connect(self._on_pro_preset_changed)
        self.noise_reduction_spin.valueChanged.connect(self.pro_noise_reduction_spin.setValue)
        self.pro_noise_reduction_spin.valueChanged.connect(self.noise_reduction_spin.setValue)
        for w in (
            self.noise_reduction_spin,
            self.pro_noise_reduction_spin,
            self.noise_gate_spin,
            self.noise_highpass_spin,
            self.noise_hum_harmonics_spin,
            self.gate_hold_spin,
            self.gate_release_spin,
            self.gate_range_spin,
            self.declick_spin,
            self.deess_spin,
            self.noise_mix_spin,
            self.noise_adapt_spin,
        ):
            w.valueChanged.connect(self._on_noise_control_changed)
        for w in (self.gate_ratio_spin, self.gate_attack_spin):
            w.valueChanged.connect(self._on_noise_control_changed)
        for w in (self.noise_hum_combo, self.noise_fft_combo, self.noise_hp_order_combo):
            w.currentIndexChanged.connect(self._on_noise_control_changed)
        self.stereo_link_check.toggled.connect(self._on_noise_control_changed)
        self.noise_group.setVisible(False)

        self.permission_label = QLabel(t(
            "首次录音时 macOS 会弹出麦克风权限请求，请点「允许」。"
            "如果之前拒绝过，请到「系统设置 → 隐私与安全性 → 麦克风」中为 FarisMC 打开权限后再录音。"
        ))
        self.permission_label.setWordWrap(True)
        self.permission_label.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 11px;")

        level_row = QHBoxLayout()
        level_row.setSpacing(8)
        self.level_bar = _LevelBar()
        self.time_label = QLabel("0:00.0")
        self.time_label.setFixedWidth(130)
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        level_row.addWidget(self.level_bar, 1)
        level_row.addWidget(self.time_label)

        self.status_label = QLabel(t("未录音"))
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 11px;")

        self.take_group = QGroupBox(t("试听与对比"))
        take_layout = QVBoxLayout(self.take_group)
        take_layout.setContentsMargins(8, 6, 8, 6)
        take_layout.setSpacing(5)
        self.take_compare = _TakeCompareView()
        take_layout.addWidget(self.take_compare)
        preview_row = QHBoxLayout()
        preview_row.setSpacing(6)
        self.preview_raw_btn = QPushButton(t("▶ 原声"))
        self.preview_raw_btn.setAutoDefault(False)
        self.preview_raw_btn.setToolTip(t("试听原声"))
        self.preview_proc_btn = QPushButton(t("▶ 降噪后"))
        self.preview_proc_btn.setAutoDefault(False)
        self.preview_proc_btn.setToolTip(t("试听降噪后的结果"))
        self.preview_residual_btn = QPushButton(t("▶ 去除的噪音"))
        self.preview_residual_btn.setAutoDefault(False)
        self.preview_residual_btn.setToolTip(t("试听被去除的成分（残差），检查是否误伤主体"))
        self.preview_residual_btn.setVisible(False)
        self.preview_stop_btn = QPushButton(t("■ 停止"))
        self.preview_stop_btn.setAutoDefault(False)
        self.preview_stop_btn.setToolTip(t("停止试听"))
        self.preview_label = QLabel("")
        self.preview_label.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 11px;")
        preview_row.addWidget(self.preview_raw_btn)
        preview_row.addWidget(self.preview_proc_btn)
        preview_row.addWidget(self.preview_residual_btn)
        preview_row.addWidget(self.preview_stop_btn)
        preview_row.addWidget(self.preview_label, 1)
        take_layout.addLayout(preview_row)
        self.take_group.setVisible(False)
        self.preview_raw_btn.clicked.connect(lambda: self._preview_take("raw"))
        self.preview_proc_btn.clicked.connect(lambda: self._preview_take("proc"))
        self.preview_residual_btn.clicked.connect(lambda: self._preview_take("residual"))
        self.preview_stop_btn.clicked.connect(self._stop_preview)

        self.record_btn = QPushButton(t("开始录音"))
        self.record_btn.setMinimumHeight(self.wave_view.HEIGHT)
        self.record_btn.setMinimumWidth(148)
        self.record_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._style_record_button(False)
        self.record_btn.clicked.connect(self.toggle_record)

        top_row = QHBoxLayout()
        top_row.setSpacing(10)
        top_row.addWidget(self.record_btn)
        top_row.addWidget(self.wave_view, 1)

        record_panel = QFrame()
        record_panel.setObjectName("recordPanel")
        record_panel.setStyleSheet(
            f"QFrame#recordPanel {{ background: {theme.PANEL_BG}; border: 1px solid {theme.TRACK_BORDER};"
            " border-radius: 8px; }"
        )
        panel_layout = QVBoxLayout(record_panel)
        panel_layout.setContentsMargins(12, 10, 12, 10)
        panel_layout.setSpacing(8)
        panel_layout.addLayout(top_row)
        panel_layout.addLayout(level_row)
        panel_layout.addWidget(self.target_label)
        panel_layout.addWidget(self.status_label)

        self.device_summary = QLabel("")
        self.device_summary.setStyleSheet(f"color: {theme.TEXT_FAINT}; font-size: 11px;")
        self.channels_combo.currentIndexChanged.connect(self._update_device_summary)
        self.rate_combo.currentIndexChanged.connect(self._update_device_summary)

        self.normal_tab_btn = QPushButton(t("普通"))
        self.pro_tab_btn = QPushButton(t("专业"))
        tab_style = (
            "QPushButton { background: transparent; border: 1px solid transparent; border-radius: 6px;"
            f" padding: 5px 18px; color: {theme.TEXT_DIM}; font-size: 12px; font-weight: 600; }}"
            f"QPushButton:hover {{ background: {theme.TOOLBAR_HOVER_BG}; color: {theme.TEXT_STRONG}; }}"
            f"QPushButton:checked {{ background: {theme.TOOLBAR_CHECKED_BG}; color: {theme.ACCENT};"
            f" border-color: {theme.ACCENT}; }}"
        )
        for btn in (self.normal_tab_btn, self.pro_tab_btn):
            btn.setCheckable(True)
            btn.setAutoDefault(False)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setMinimumWidth(72)
            btn.setStyleSheet(tab_style)
        self.normal_tab_btn.setChecked(True)
        self.normal_tab_btn.setToolTip(t("普通设置：输入设备、监听、预备拍与常用降噪参数"))
        self.pro_tab_btn.setToolTip(t("专业设置：全部精细降噪参数与残差试听"))
        self.normal_tab_btn.clicked.connect(lambda: self._switch_tab(0))
        self.pro_tab_btn.clicked.connect(lambda: self._switch_tab(1))

        tab_row = QHBoxLayout()
        tab_row.setSpacing(6)
        tab_row.addWidget(self.normal_tab_btn)
        tab_row.addWidget(self.pro_tab_btn)
        tab_row.addStretch(1)
        tab_row.addWidget(self.device_summary)

        more_row = QHBoxLayout()
        more_row.setSpacing(8)
        more_row.addWidget(QLabel(t("预备拍：")))
        more_row.addWidget(self.count_in_combo)
        more_row.addSpacing(6)
        more_row.addWidget(self.auto_stop_check)
        more_row.addStretch(1)

        knob_hint_text = t("拖动旋钮或直接输入数值；滚轮微调，双击旋钮恢复默认值")

        self.normal_panel = QWidget()
        normal_layout = QVBoxLayout(self.normal_panel)
        normal_layout.setContentsMargins(0, 0, 0, 0)
        normal_layout.setSpacing(8)
        normal_layout.addLayout(more_row)
        normal_layout.addWidget(self.permission_label)
        normal_layout.addLayout(form)
        normal_layout.addWidget(self.monitor_hint)
        normal_layout.addWidget(self.noise_toggle_check)
        normal_layout.addWidget(self.noise_group)
        normal_hint = QLabel(knob_hint_text)
        normal_hint.setWordWrap(True)
        normal_hint.setStyleSheet(f"color: {theme.TEXT_FAINT}; font-size: 11px;")
        normal_layout.addWidget(normal_hint)

        pro_hint = QLabel(knob_hint_text)
        pro_hint.setWordWrap(True)
        pro_hint.setStyleSheet(f"color: {theme.TEXT_FAINT}; font-size: 11px;")
        self.pro_panel.layout().addWidget(pro_hint)

        self.panels = QWidget()
        panels_layout = QVBoxLayout(self.panels)
        panels_layout.setContentsMargins(0, 0, 0, 0)
        panels_layout.setSpacing(0)
        panels_layout.addWidget(self.normal_panel)
        panels_layout.addWidget(self.pro_panel)

        self.box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self._ok_btn = self.box.button(QDialogButtonBox.StandardButton.Ok)
        self._ok_btn.setText(t("使用录音"))
        self._ok_btn.setEnabled(False)
        self.box.button(QDialogButtonBox.StandardButton.Cancel).setText(t("取消"))
        self.box.accepted.connect(self.accept)
        self.box.rejected.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        buttons.addWidget(self.box)

        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(18, 10, 18, 6)
        root.setSpacing(8)
        root.addWidget(record_panel)
        root.addLayout(tab_row)
        root.addWidget(self.panels)
        root.addWidget(self.take_group)
        root.addStretch(1)

        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setAutoFillBackground(False)
        self._scroll.viewport().setAutoFillBackground(False)
        self._scroll.setWidget(content)
        self._content = content

        button_holder = QWidget()
        button_layout = QHBoxLayout(button_holder)
        button_layout.setContentsMargins(18, 4, 18, 8)
        button_layout.setSpacing(8)
        button_layout.addLayout(buttons)
        self._button_holder = button_holder

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._scroll, 1)
        outer.addWidget(button_holder)

        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._update_levels)
        self.noise_preset_combo.setCurrentIndex(max(0, self.noise_preset_combo.findData("vocal")))
        self._on_noise_preset_changed()
        self._on_device_changed()
        if not self._devices:
            self._set_status(t("当前环境没有可用的音频输入设备，无法录音"), error=True)
            self.record_btn.setEnabled(False)

    def _make_knob_cell(self, spin, *, label: str, default: float | None = None) -> QWidget:
        knob = RotaryKnob(self)
        knob.setRange(float(spin.minimum()), float(spin.maximum()))
        knob.setSingleStep(float(spin.singleStep()))
        if isinstance(spin, QDoubleSpinBox):
            knob.setDecimals(spin.decimals())
        else:
            knob.setDecimals(0)
        knob.setSuffix(spin.suffix())
        knob.setDefaultValue(float(spin.value()) if default is None else float(default))
        knob.setValue(float(spin.value()))
        knob.setToolTip(spin.toolTip())
        knob.setAccessibleName(label.rstrip("：:"))
        spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        spin.setMinimumWidth(76)
        spin.setMaximumWidth(94)
        spin.setKeyboardTracking(False)
        spin.valueChanged.connect(lambda v, k=knob: k.setValue(float(v)))
        if isinstance(spin, QDoubleSpinBox):
            knob.valueChanged.connect(spin.setValue)
        else:
            knob.valueChanged.connect(lambda v, sp=spin: sp.setValue(int(round(v))))
        self._noise_knobs.append(knob)
        cell = QWidget()
        cell.setFixedWidth(104)
        layout = QVBoxLayout(cell)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(1)
        lab = QLabel(label)
        lab.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
        lab.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 11px;")
        layout.addWidget(lab)
        knob_row = QHBoxLayout()
        knob_row.setContentsMargins(0, 0, 0, 0)
        knob_row.setSpacing(0)
        knob_row.addStretch(1)
        knob_row.addWidget(knob)
        knob_row.addStretch(1)
        layout.addLayout(knob_row)
        spin_row = QHBoxLayout()
        spin_row.setContentsMargins(0, 0, 0, 0)
        spin_row.setSpacing(0)
        spin_row.addStretch(1)
        spin_row.addWidget(spin)
        spin_row.addStretch(1)
        layout.addLayout(spin_row)
        cell.setToolTip(spin.toolTip())
        return cell

    def _switch_tab(self, index: int) -> None:
        index = 1 if int(index) == 1 else 0
        self._active_tab = index
        if (index == 1 and hasattr(self, "noise_toggle_check")
                and self.noise_toggle_check.isEnabled() and not self.noise_toggle_check.isChecked()):
            self.noise_toggle_check.setChecked(True)
        if hasattr(self, "normal_tab_btn"):
            self.normal_tab_btn.setChecked(index == 0)
            self.pro_tab_btn.setChecked(index == 1)
        if hasattr(self, "normal_panel"):
            self.normal_panel.setVisible(index == 0)
            self.pro_panel.setVisible(index == 1)
        if hasattr(self, "preview_residual_btn"):
            self.preview_residual_btn.setVisible(index == 1)
        if self.isVisible():
            QTimer.singleShot(0, self._fit_to_screen)

    def _fit_to_screen(self) -> None:
        if not hasattr(self, "_scroll") or not hasattr(self, "_content"):
            return
        self._content.layout().activate()
        desired_h = self._content.sizeHint().height() + self._button_holder.sizeHint().height()
        desired_w = max(int(self.minimumWidth()), self._content.sizeHint().width())
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            limit_h = max(420, avail.height() - 60)
            limit_w = max(int(self.minimumWidth()), avail.width() - 40)
            desired_h = min(desired_h, limit_h)
            desired_w = min(desired_w, limit_w)
        self.resize(desired_w, max(320, desired_h))

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not getattr(self, "_initial_fit_done", False):
            self._initial_fit_done = True
            self._fit_to_screen()
            QTimer.singleShot(0, self._fit_to_screen)

    def _style_record_button(self, active: bool) -> None:
        if active:
            bg, hover, border = "#a8322e", "#bf3a35", "#7f2522"
        else:
            bg, hover, border = "#d9534f", "#e26863", "#b23c38"
        self.record_btn.setStyleSheet(
            "QPushButton {"
            f" background: {bg}; color: #ffffff; font-weight: 600; font-size: 14px;"
            f" border: 1px solid {border}; border-radius: 6px; padding: 7px 18px; }}"
            f"QPushButton:hover {{ background: {hover}; }}"
            "QPushButton:disabled { background: #6d6d6d; color: #d0d0d0; border-color: #5a5a5a; }"
        )

    def _reset_record_button(self) -> None:
        self.record_btn.setText(t("开始录音"))
        self._style_record_button(False)

    def _idle_time_text(self) -> str:
        if self._target_seconds is not None:
            return f"0:00.0 / {_format_clock(self._target_seconds)}"
        return "0:00.0"

    def set_context(
        self,
        *,
        track_name: str = "",
        start_s: float = 0.0,
        end_s: float = 0.0,
        bpm: float = 120.0,
        beats_per_bar: float = 4,
        numerator: int | None = None,
        denominator: int | None = None,
    ) -> None:
        """由主窗口传入录制目标（轨道、播放头位置、工程末尾、速度、拍号）。"""
        bpm = float(bpm) if bpm and float(bpm) > 0 else 120.0
        if numerator is not None and denominator is not None and is_valid_time_signature(numerator, denominator):
            num, den = int(numerator), int(denominator)
        else:
            num, den = max(1, int(round(float(beats_per_bar or 4)))), 4
        bar_beats = time_signature_beats(num, den)
        start_s = max(0.0, float(start_s))
        end_s = max(start_s, float(end_s or 0.0))
        self._context = {
            "bpm": bpm,
            "beats_per_bar": bar_beats,
            "numerator": num,
            "denominator": den,
            "start_s": start_s,
            "end_s": end_s,
        }
        remaining = end_s - start_s
        self._target_seconds = remaining if remaining > 0.5 else None
        name = track_name or t("音频轨")
        if self._target_seconds is not None:
            self.target_label.setText(t(
                "{track} · 从 {start} 录到 {end}",
                track=name,
                start=_format_clock(start_s),
                end=_format_clock(end_s),
            ))
            self.target_label.setToolTip(t("从播放头开始录音，录到工程末尾自动停止"))
        else:
            self.target_label.setText(t("{track} · 从 {start} 开始", track=name, start=_format_clock(start_s)))
            self.target_label.setToolTip(t("从播放头开始录音，需要手动按停止"))
        if not self._recording and not self._counting_in and not self._capturing:
            self.auto_stop_check.setEnabled(self._target_seconds is not None)
            self.time_label.setText(self._idle_time_text())
        if self._playback_start is not None and callable(getattr(self.engine, "play_preview", None)):
            idx = self.count_in_combo.findData(1)
            if idx >= 0 and not self.count_in_combo.currentData():
                self.count_in_combo.setCurrentIndex(idx)

    def _update_monitor_hint(self, *_args) -> None:
        checked = bool(self.monitor_check.isChecked())
        self.monitor_hint.setVisible(checked)
        if hasattr(self, "monitor_latency_combo"):
            self.monitor_latency_combo.setEnabled(checked)
        if self.isVisible():
            QTimer.singleShot(0, self._fit_to_screen)

    def monitor_latency_ms(self) -> int:
        combo = getattr(self, "monitor_latency_combo", None)
        if combo is None:
            return 16
        try:
            return int(combo.currentData() or 16)
        except (TypeError, ValueError):
            return 16

    def _update_device_summary(self, *_args) -> None:
        dev = self._current_device()
        name = str(dev["name"]) if dev else t("未检测到音频输入设备")
        channels = int(self.channels_combo.currentData() or 1)
        ch_label = t("立体声") if channels >= 2 else t("单声道")
        rate = int(self.rate_combo.currentData() or 44100)
        khz = f"{rate / 1000.0:.1f}".rstrip("0").rstrip(".")
        self.device_summary.setText(f"{name} · {ch_label} · {khz} kHz")

    def _on_noise_toggle(self, checked: bool) -> None:
        self.noise_group.setVisible(bool(checked))
        if self.isVisible():
            QTimer.singleShot(0, self._fit_to_screen)

    def _wave_window(self, seconds: float, *, live: bool = False) -> float:
        # 录音中滚动显示最近 12 秒（目标更短时按目标），录完后整段显示
        if live:
            if self._target_seconds is not None:
                return max(4.0, min(12.0, float(self._target_seconds)))
            return 12.0
        return max(4.0, float(seconds))

    def _build_count_in_clicks(self, bars: int) -> tuple[np.ndarray, float, float] | None:
        bpm = float(self._context.get("bpm") or 120.0)
        num = int(self._context.get("numerator") or 4)
        den = int(self._context.get("denominator") or 4)
        if not is_valid_time_signature(num, den):
            num, den = 4, 4
        unit = time_signature_beat_unit(num, den)
        accent_every = time_signature_accent_every(num, den)
        bar_beats = time_signature_beats(num, den)
        beat_s = 60.0 / max(1.0, bpm)
        bar_count = max(1, int(bars))
        total_beats = bar_count * bar_beats
        total_s = total_beats * beat_s
        sr = int(synth.SAMPLE_RATE)
        total_frames = int(round(total_s * sr))
        if total_frames <= 0:
            return None
        buf = np.zeros(total_frames, dtype=np.float32)
        accent = np.asarray(synth.render_click(True), dtype=np.float32)
        normal = np.asarray(synth.render_click(False), dtype=np.float32)
        for bar in range(bar_count):
            bar_start = bar * bar_beats
            for k in range(num):
                click = accent if k % accent_every == 0 else normal
                pos = int(round((bar_start + k * unit) * beat_s * sr))
                n = min(len(click), total_frames - pos)
                if n > 0:
                    buf[pos:pos + n] += click[:n]
        buf = np.clip(buf, -1.0, 1.0)
        stereo = np.ascontiguousarray(np.stack([buf, buf], axis=1), dtype=np.float32)
        return stereo, total_s, total_beats

    def _render_take_waveform(self) -> None:
        raw = self._raw_audio
        if raw is None or len(raw) == 0:
            return
        arr = np.asarray(raw, dtype=np.float32)
        mono = arr.mean(axis=1) if arr.ndim == 2 else arr
        if len(mono) == 0:
            return
        sr = int(self._raw_sr or self.recorded_sr or SAMPLE_RATE)
        seconds = len(mono) / float(max(1, sr))
        buckets = 1200
        if len(mono) > buckets:
            edges = np.linspace(0, len(mono), buckets + 1).astype(int)
            peaks = np.array([
                float(np.max(np.abs(mono[edges[i]:max(edges[i] + 1, edges[i + 1])])))
                for i in range(buckets)
            ], dtype=np.float32)
        else:
            peaks = np.abs(mono).astype(np.float32)
        self.wave_view.set_waveform(peaks, seconds, self._wave_window(seconds))
        self.wave_view.set_message("")
        self.wave_view.set_active(False)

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
        self._update_device_summary()

    def _current_device(self) -> dict | None:
        idx = self.device_combo.currentData()
        for dev in self._devices:
            if dev["index"] == idx:
                return dev
        return None

    def _set_controls_enabled(self, enabled: bool) -> None:
        for w in (
            self.device_combo,
            self.channels_combo,
            self.rate_combo,
            self.monitor_check,
            self.playback_check,
            self.count_in_combo,
        ):
            w.setEnabled(enabled)
        if enabled and self._playback_start is None:
            self.playback_check.setEnabled(False)
        self.auto_stop_check.setEnabled(bool(enabled) and self._target_seconds is not None)
        if enabled:
            self._on_device_changed()
        self._update_noise_controls_enabled(enabled)

    def _update_noise_controls_enabled(self, base_enabled: bool | None = None) -> None:
        if base_enabled is None:
            base_enabled = not self._recording and not self._capturing and not self._counting_in
        preset = str(self.noise_preset_combo.currentData() or "off")
        active = bool(base_enabled) and preset != "off"
        for w in (self.noise_preset_combo, self.pro_noise_preset_combo,
                  self.noise_toggle_check, self.pro_noise_toggle_check):
            w.setEnabled(bool(base_enabled))
        controls = [
            self.noise_reduction_spin,
            self.pro_noise_reduction_spin,
            self.noise_gate_spin,
            self.noise_highpass_spin,
            self.noise_hum_combo,
            self.capture_btn,
            self.noise_mix_spin,
            self.noise_adapt_spin,
            self.noise_fft_combo,
            self.stereo_link_check,
            self.noise_hp_order_combo,
            self.noise_hum_harmonics_spin,
            self.gate_ratio_spin,
            self.gate_attack_spin,
            self.gate_hold_spin,
            self.gate_release_spin,
            self.gate_range_spin,
            self.declick_spin,
            self.deess_spin,
        ]
        for w in controls:
            w.setEnabled(active)
        for knob in self._noise_knobs:
            knob.setEnabled(active)
        has_take = self._raw_audio is not None and len(self._raw_audio) > 0
        self.smart_btn.setEnabled(active and has_take)
        self._update_preview_enabled(base_enabled)

    def _update_preview_enabled(self, base_enabled: bool | None = None) -> None:
        if base_enabled is None:
            base_enabled = not self._recording and not self._capturing and not self._counting_in
        ready = bool(base_enabled) and self._raw_audio is not None and len(self._raw_audio) > 0
        for btn in (self.preview_raw_btn, self.preview_proc_btn, self.preview_residual_btn, self.preview_stop_btn):
            btn.setEnabled(ready)

    def _apply_noise_settings(self, settings: NoiseSettings) -> None:
        self._syncing_noise = True
        try:
            self.noise_reduction_spin.setValue(int(round(settings.reduction_db)))
            self.noise_gate_spin.setValue(int(round(settings.gate_margin_db)))
            self.noise_highpass_spin.setValue(int(round(settings.highpass_hz)))
            self.noise_mix_spin.setValue(int(round(settings.mix * 100.0)))
            self.noise_adapt_spin.setValue(int(round(settings.adapt * 100.0)))
            self.noise_hum_harmonics_spin.setValue(int(round(settings.hum_harmonics)))
            self.gate_ratio_spin.setValue(float(settings.gate_ratio))
            self.gate_attack_spin.setValue(float(settings.gate_attack_ms))
            self.gate_hold_spin.setValue(int(round(settings.gate_hold_ms)))
            self.gate_release_spin.setValue(int(round(settings.gate_release_ms)))
            self.gate_range_spin.setValue(int(round(settings.gate_range_db)))
            self.declick_spin.setValue(int(round(settings.declick * 100.0)))
            self.deess_spin.setValue(int(round(settings.deess_db)))
            for combo, data in (
                (self.noise_hum_combo, settings.hum_mode),
                (self.noise_fft_combo, int(settings.spectral_fft)),
                (self.noise_hp_order_combo, int(settings.highpass_order)),
            ):
                idx = combo.findData(data)
                if idx >= 0:
                    combo.setCurrentIndex(idx)
            self.stereo_link_check.setChecked(bool(settings.stereo_link))
        finally:
            self._syncing_noise = False
        self._update_noise_controls_enabled()
        self._on_noise_control_changed()

    def _sync_preset_combo(self, combo, index: int) -> None:
        if combo.currentIndex() == index:
            return
        combo.blockSignals(True)
        combo.setCurrentIndex(index)
        combo.blockSignals(False)

    def _on_pro_preset_changed(self, *_args) -> None:
        if self._syncing_noise:
            return
        index = self.pro_noise_preset_combo.currentIndex()
        if index >= 0 and index != self.noise_preset_combo.currentIndex():
            self.noise_preset_combo.setCurrentIndex(index)

    def _on_noise_preset_changed(self, *_args) -> None:
        key = str(self.noise_preset_combo.currentData() or "off")
        desc = _noise_preset_description(key)
        self.noise_desc_label.setText(desc)
        if hasattr(self, "pro_noise_desc_label"):
            self.pro_noise_desc_label.setText(desc)
        if hasattr(self, "pro_noise_preset_combo"):
            self._sync_preset_combo(self.pro_noise_preset_combo, self.noise_preset_combo.currentIndex())
        self._apply_noise_settings(preset_settings(key))
        self._update_smart_hint()

    def _on_noise_control_changed(self, *_args) -> None:
        if self._syncing_noise or self._recording or self._capturing:
            return
        if self._raw_audio is not None and len(self._raw_audio) > 0:
            self._noise_timer.start()

    def noise_settings(self) -> NoiseSettings:
        key = str(self.noise_preset_combo.currentData() or "off")
        if key == "off":
            return preset_settings("off")
        return NoiseSettings(
            preset=key,
            highpass_hz=float(self.noise_highpass_spin.value()),
            hum_mode=str(self.noise_hum_combo.currentData() or "off"),
            reduction_db=float(self.noise_reduction_spin.value()),
            gate_margin_db=float(self.noise_gate_spin.value()),
            mix=float(self.noise_mix_spin.value()) / 100.0,
            highpass_order=int(self.noise_hp_order_combo.currentData() or 4),
            hum_harmonics=int(self.noise_hum_harmonics_spin.value()),
            spectral_fft=int(self.noise_fft_combo.currentData() or 2048),
            stereo_link=bool(self.stereo_link_check.isChecked()),
            adapt=float(self.noise_adapt_spin.value()) / 100.0,
            gate_ratio=float(self.gate_ratio_spin.value()),
            gate_attack_ms=float(self.gate_attack_spin.value()),
            gate_hold_ms=float(self.gate_hold_spin.value()),
            gate_release_ms=float(self.gate_release_spin.value()),
            gate_range_db=float(self.gate_range_spin.value()),
            declick=float(self.declick_spin.value()) / 100.0,
            deess_db=float(self.deess_spin.value()),
        )

    def _set_take_status(self, settings: NoiseSettings, before_db: float | None, after_db: float | None) -> None:
        if self.recorded_audio is None:
            return
        dur = len(self.recorded_audio) / float(max(1, self.recorded_sr))
        ch_label = t("立体声") if self.recorded_audio.ndim > 1 and self.recorded_audio.shape[1] >= 2 else t("单声道")
        if settings.preset == "off" or before_db is None or after_db is None:
            self._set_status(t("已录制 {dur:.2f} 秒（{sr} Hz · {ch}）", dur=dur, sr=self.recorded_sr, ch=ch_label))
            return
        self._set_status(t(
            "已录制 {dur:.2f} 秒（{sr} Hz · {ch}）· {preset}：底噪 {before:.0f} → {after:.0f} dBFS",
            dur=dur,
            sr=self.recorded_sr,
            ch=ch_label,
            preset=self.noise_preset_combo.currentText(),
            before=before_db,
            after=after_db,
        ))

    def _update_smart_hint(self, prefix: str | None = None) -> None:
        if self._raw_audio is None or len(self._raw_audio) == 0:
            self.smart_label.setText(t("录音后点击，自动检测底噪与电源哼声并调整参数"))
            return
        info = self._take_info
        if info is None:
            info = analyze_recording(self._raw_audio, int(self._raw_sr or self.recorded_sr))
            self._take_info = info
        hum = int(info.get("hum_hz") or 0)
        hum_text = t("检测到 {hz} Hz 电源哼声", hz=hum) if hum in (50, 60) else t("未检测到明显电源哼声")
        if prefix:
            self.smart_label.setText(t(
                "{prefix}：底噪 {floor:.0f} dBFS · 动态范围 {dr:.0f} dB · {hum}",
                prefix=prefix,
                floor=float(info["floor_db"]),
                dr=float(info["dynamic_range_db"]),
                hum=hum_text,
            ))
        else:
            self.smart_label.setText(t(
                "底噪 {floor:.0f} dBFS · 动态范围 {dr:.0f} dB · {hum}；点击「一键优化」自动调整",
                floor=float(info["floor_db"]),
                dr=float(info["dynamic_range_db"]),
                hum=hum_text,
            ))

    def _on_smart_optimize(self) -> None:
        raw = self._raw_audio
        if raw is None or len(raw) == 0:
            return
        key = str(self.noise_preset_combo.currentData() or "off")
        if key == "off":
            return
        sr = int(self._raw_sr or self.recorded_sr)
        info = analyze_recording(raw, sr)
        self._take_info = info
        tuned = suggest_settings(raw, sr, key)
        self._apply_noise_settings(tuned)
        self._update_smart_hint(prefix=t("已优化"))
        self._reprocess_recorded()
        if self.isVisible():
            QTimer.singleShot(0, self._fit_to_screen)

    def _reprocess_recorded(self) -> None:
        raw = self._raw_audio
        if raw is None or len(raw) == 0:
            return
        self._noise_timer.stop()
        self._stop_preview()
        settings = self.noise_settings()
        sr = int(self._raw_sr or self.recorded_sr)
        processed = raw
        before: float | None = None
        after: float | None = None
        if settings_active(settings):
            profile = self.noise_profile
            if profile is not None and self._noise_profile_sr and int(self._noise_profile_sr) != sr:
                profile = resample_noise_profile(profile, int(self._noise_profile_sr), sr)
            try:
                processed = process_recording(raw, sr, settings, noise_profile=profile)
                processed = soft_limit(np.asarray(processed, dtype=np.float32))
                before = noise_floor_db(raw, sr)
                after = noise_floor_db(processed, sr)
            except Exception:
                logging.getLogger("farismc.ui").warning("录音降噪处理失败", exc_info=True)
                processed = raw
                before = after = None
                settings = preset_settings("off")
        processed = soft_limit(np.asarray(processed, dtype=np.float32))
        self.recorded_audio = np.asarray(processed, dtype=np.float32)
        self.recorded_sr = sr
        self.take_compare.set_take(raw, self.recorded_audio)
        self._render_take_waveform()
        if hasattr(self, "noise_toggle_check") and not self.noise_toggle_check.isChecked():
            self.noise_toggle_check.setChecked(True)
        self.take_group.setVisible(True)
        self.permission_label.setVisible(False)
        self._set_take_status(settings, before, after)
        self._update_noise_controls_enabled()
        if self.isVisible():
            QTimer.singleShot(0, self._fit_to_screen)

    def _to_stereo_preview(self, audio, sr: int) -> np.ndarray | None:
        arr = np.asarray(audio, dtype=np.float32)
        if arr.ndim == 1:
            arr = np.stack([arr, arr], axis=1)
        elif arr.ndim == 2 and arr.shape[1] == 1:
            arr = np.repeat(arr, 2, axis=1)
        elif arr.ndim == 2 and arr.shape[1] > 2:
            arr = arr[:, :2]
        if arr.ndim != 2 or arr.shape[0] == 0 or arr.shape[1] < 2:
            return None
        if sr and int(sr) != int(SAMPLE_RATE):
            arr = resample_audio(arr, int(sr), int(SAMPLE_RATE))
        arr = np.nan_to_num(np.asarray(arr, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)
        return np.ascontiguousarray(np.clip(arr, -1.0, 1.0), dtype=np.float32)

    def _preview_take(self, kind: str) -> None:
        self._stop_preview()
        raw = self._raw_audio
        proc = self.recorded_audio
        if raw is None or proc is None or len(raw) == 0 or len(proc) == 0:
            return
        if kind == "raw":
            audio, sr, label = raw, self._raw_sr, t("正在试听：原声")
        elif kind == "proc":
            audio, sr, label = proc, self.recorded_sr, t("正在试听：降噪后")
        else:
            if np.shape(raw) != np.shape(proc):
                return
            audio = np.asarray(raw, dtype=np.float32) - np.asarray(proc, dtype=np.float32)
            sr, label = self._raw_sr, t("正在试听：去除的噪音")
        buf = self._to_stereo_preview(audio, sr)
        play = getattr(self.engine, "play_preview", None)
        ok = False
        if buf is not None and callable(play):
            try:
                ok = bool(play(buf))
            except Exception:
                logging.getLogger("farismc.ui").warning("试听录音失败", exc_info=True)
                ok = False
        self.preview_label.setText(label if ok else t("无法试听（没有可用的音频输出）"))

    def _stop_preview(self) -> None:
        stop = getattr(self.engine, "stop_preview", None)
        if callable(stop):
            try:
                stop()
            except Exception:
                pass
        if hasattr(self, "preview_label"):
            self.preview_label.setText("")

    def start_noise_capture(self) -> bool:
        if self._recording or self._capturing or self._counting_in:
            return False
        if str(self.noise_preset_combo.currentData() or "off") == "off":
            return False
        self._stop_preview()
        device = self.device_combo.currentData()
        channels = int(self.channels_combo.currentData() or 1)
        sr = int(self.rate_combo.currentData() or 44100)
        try:
            actual_sr = self.engine.start_recording(device=device, channels=channels, samplerate=sr, monitor=False)
        except Exception as exc:
            self._set_status(t("采集环境底噪失败：{error}", error=exc), error=True)
            return False
        self._capturing = True
        self._capture_sr = int(actual_sr)
        self._set_controls_enabled(False)
        self.record_btn.setEnabled(False)
        self.capture_btn.setText(t("正在采集…"))
        self.level_bar.set_levels(0.0, 0.0)
        self._elapsed.start()
        self._timer.start()
        self._capture_timer.start(int(NOISE_CAPTURE_SECONDS * 1000))
        self._set_status(t("正在采集环境底噪… 请保持安静"))
        return True

    def finish_noise_capture(self) -> None:
        if not self._capturing:
            return
        self._capturing = False
        self._timer.stop()
        self._capture_timer.stop()
        try:
            audio, sr = self.engine.stop_recording()
        except Exception:
            logging.getLogger("farismc.ui").warning("停止底噪采集失败", exc_info=True)
            audio, sr = None, self._capture_sr
        try:
            self.engine.set_monitor(False)
        except Exception:
            pass
        self.capture_btn.setText(t("采集环境底噪"))
        self.record_btn.setEnabled(True)
        self.level_bar.set_levels(0.0, 0.0)
        self.time_label.setText("0.0 s")
        self._set_controls_enabled(True)
        if audio is None or len(audio) == 0:
            self._set_status(t("没有采集到底噪数据"), error=True)
            return
        sr = int(sr or self._capture_sr or self.recorded_sr)
        self.noise_profile = capture_noise_profile(audio, sr)
        self._noise_profile_sr = sr
        level = noise_floor_db(audio, sr)
        self.capture_label.setText(t("已采集（底噪 {level:.0f} dBFS）", level=level))
        if self._raw_audio is not None and len(self._raw_audio) > 0:
            self._reprocess_recorded()
        self._set_status(t("已采集环境底噪（{level:.0f} dBFS），录音将据此降噪", level=level))

    def _abort_capture(self) -> None:
        if not self._capturing:
            return
        self._capturing = False
        self._capture_timer.stop()
        self._timer.stop()
        try:
            self.engine.stop_recording()
        except Exception:
            pass
        try:
            self.engine.set_monitor(False)
        except Exception:
            pass
        self.capture_btn.setText(t("采集环境底噪"))
        self.record_btn.setEnabled(bool(self._devices))
        self.level_bar.set_levels(0.0, 0.0)
        self.time_label.setText("0.0 s")
        self._set_controls_enabled(True)

    def _set_status(self, text: str, *, error: bool = False) -> None:
        self.status_label.setText(text)
        color = "#d9534f" if error else theme.TEXT_DIM
        self.status_label.setStyleSheet(f"color: {color}; font-size: 11px;")

    def start_recording(self) -> bool:
        if self._recording or self._counting_in:
            return True
        self._noise_timer.stop()
        self._stop_preview()
        self._playback_scheduled = False
        self._stream_prestarted = False
        self._input_overloaded = False
        bars = int(self.count_in_combo.currentData() or 0)
        play_preview = getattr(self.engine, "play_preview", None)
        if bars > 0 and self._playback_start is not None and callable(play_preview):
            built = self._build_count_in_clicks(bars)
            if built is not None:
                stereo, total_s, total_beats = built
                started = False
                try:
                    started = bool(play_preview(stereo))
                except Exception:
                    logging.getLogger("farismc.ui").warning("预备拍播放失败", exc_info=True)
                if started:
                    if self._prestart_capture() is None:
                        return False
                    self._counting_in = True
                    self._count_in_seconds = float(total_s)
                    self._count_in_total = round(float(total_beats), 4)
                    self._auto_stop_triggered = False
                    self._elapsed.start()
                    self._timer.start()
                    self.record_btn.setText(t("取消预备拍"))
                    self._style_record_button(True)
                    self._ok_btn.setEnabled(False)
                    self._set_controls_enabled(False)
                    self.wave_view.clear(t("预备拍…"))
                    self.wave_view.set_active(True)
                    self.time_label.setText(_format_clock(self._count_in_seconds))
                    self._set_status(t("预备拍… 共 {bars} 小节，录音即将开始", bars=bars))
                    if self.isVisible():
                        QTimer.singleShot(0, self._fit_to_screen)
                    return True
        return self._begin_recording_stream()

    def _prestart_capture(self) -> bool | None:
        """预备拍期间提前开流并等待音乐开始；返回 True/False，开流失败返回 None。"""
        schedule = getattr(self.engine, "play_after_preview", None)
        if not (
            self.playback_check.isChecked()
            and self._playback_start is not None
            and callable(schedule)
            and int(getattr(self.engine, "buffer_length", 0) or 0) > 0
        ):
            return False
        try:
            if not schedule():
                return False
        except Exception:
            logging.getLogger("farismc.ui").debug("安排预备拍后自动播放失败", exc_info=True)
            return False
        device = self.device_combo.currentData()
        channels = int(self.channels_combo.currentData() or 1)
        sr = int(self.rate_combo.currentData() or 44100)
        monitor = bool(self.monitor_check.isChecked())
        try:
            try:
                started_sr = self.engine.start_recording(
                    device=device, channels=channels, samplerate=sr, monitor=monitor, wait_for_playback=True,
                    monitor_latency_ms=self.monitor_latency_ms(),
                )
            except TypeError:
                return False
        except Exception as exc:
            self._stop_preview()
            self._show_start_error(exc)
            return None
        self._playback_scheduled = True
        self._stream_prestarted = True
        self._prestarted_sr = int(started_sr)
        return True

    def _show_start_error(self, exc: Exception) -> None:
        self._timer.stop()
        self._reset_record_button()
        self._set_controls_enabled(True)
        self.wave_view.clear(t("按「开始录音」后，这里会实时显示波形"))
        self.time_label.setText(self._idle_time_text())
        self._set_status(t("录音失败：{error}", error=exc), error=True)
        QMessageBox.warning(self, t("无法录音"), str(exc))

    def _begin_recording_stream(self) -> bool:
        self._counting_in = False
        scheduled = self._playback_scheduled
        self._playback_scheduled = False
        device = self.device_combo.currentData()
        channels = int(self.channels_combo.currentData() or 1)
        sr = int(self.rate_combo.currentData() or 44100)
        monitor = bool(self.monitor_check.isChecked())
        if self._stream_prestarted:
            self._stream_prestarted = False
            actual_sr = self._prestarted_sr
        else:
            scheduled = False
            try:
                actual_sr = self.engine.start_recording(
                    device=device, channels=channels, samplerate=sr, monitor=monitor,
                    monitor_latency_ms=self.monitor_latency_ms(),
                )
            except Exception as exc:
                self._show_start_error(exc)
                return False
        self._recording = True
        self._raw_audio = None
        self._take_info = None
        self.recorded_audio = None
        self.recorded_sr = int(actual_sr)
        self._input_overloaded = False
        self._playback_started = False
        self._auto_stop_triggered = False
        if self._target_seconds is not None and self.auto_stop_check.isChecked():
            self._auto_stop_at = float(self._target_seconds)
        else:
            self._auto_stop_at = None
        if self.playback_check.isChecked() and self._playback_start is not None:
            self._playback_started = True
            if not scheduled:
                try:
                    self._playback_start()
                except Exception:
                    self._playback_started = False
        self.take_group.setVisible(False)
        self.take_compare.clear()
        self._update_smart_hint()
        if self.isVisible():
            QTimer.singleShot(0, self._fit_to_screen)
        self._elapsed.start()
        self._timer.start()
        self.record_btn.setText(t("停止录音"))
        self._style_record_button(True)
        self._ok_btn.setEnabled(False)
        self._set_controls_enabled(False)
        self.wave_view.clear("")
        self.wave_view.set_active(True)
        if self._auto_stop_at is not None:
            self.time_label.setText(f"0:00.0 / {_format_clock(self._auto_stop_at)}")
        else:
            self.time_label.setText("0:00.0")
        self._set_status(t("正在录音… 0.0 秒"))
        return True

    def _cancel_count_in(self) -> bool:
        if not self._counting_in:
            return False
        self._counting_in = False
        self._timer.stop()
        self._stop_preview()
        scheduled = self._playback_scheduled
        self._playback_scheduled = False
        if self._stream_prestarted:
            self._stream_prestarted = False
            try:
                self.engine.stop_recording()
            except Exception:
                pass
            try:
                self.engine.set_monitor(False)
            except Exception:
                pass
        if scheduled and self._playback_stop is not None and bool(getattr(self.engine, "is_playing", False)):
            try:
                self._playback_stop()
            except Exception:
                pass
        self._input_overloaded = False
        self._reset_record_button()
        self._set_controls_enabled(True)
        self.record_btn.setEnabled(bool(self._devices))
        self.level_bar.set_levels(0.0, 0.0)
        self.wave_view.clear(t("按「开始录音」后，这里会实时显示波形"))
        self.time_label.setText(self._idle_time_text())
        self._set_status(t("已取消预备拍"))
        return True

    def stop_recording(self) -> bool:
        if self._counting_in:
            return self._cancel_count_in()
        if self._capturing:
            self._abort_capture()
        if not self._recording:
            return False
        self._recording = False
        self._stream_prestarted = False
        self._playback_scheduled = False
        self._timer.stop()
        clip_fn = getattr(self.engine, "recording_clip_count", None)
        if callable(clip_fn):
            try:
                if int(clip_fn() or 0) > 0:
                    self._input_overloaded = True
            except Exception:
                pass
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
            self._stop_preview()
            try:
                self._playback_stop()
            except Exception:
                pass
        self._reset_record_button()
        self._set_controls_enabled(True)
        self.level_bar.set_levels(0.0, 0.0)
        self.wave_view.set_active(False)
        if audio is None or len(audio) == 0:
            self._raw_audio = None
            self._take_info = None
            self.recorded_audio = None
            self.take_group.setVisible(False)
            self.take_compare.clear()
            self.wave_view.clear(t("没有录到音频，请检查麦克风后重试"))
            self.time_label.setText(self._idle_time_text())
            self._auto_stop_at = None
            self._set_status(t("没有录到音频数据"), error=True)
            self._ok_btn.setEnabled(False)
            self._update_noise_controls_enabled()
            return False
        self._raw_audio = np.asarray(audio, dtype=np.float32)
        self._raw_sr = int(sr or self.recorded_sr)
        self.recorded_sr = self._raw_sr
        self.recorded_audio = self._raw_audio
        self._take_info = None
        seconds = len(self._raw_audio) / float(max(1, self._raw_sr))
        if self._auto_stop_at is not None:
            self.time_label.setText(f"{_format_clock(seconds)} / {_format_clock(self._auto_stop_at)}")
        else:
            self.time_label.setText(_format_clock(seconds))
        self._auto_stop_at = None
        raw_peak = float(np.max(np.abs(self._raw_audio))) if self._raw_audio.size else 0.0
        if raw_peak >= 0.99:
            self._input_overloaded = True
        self._reprocess_recorded()
        self._update_smart_hint()
        self._ok_btn.setEnabled(True)
        if self._auto_stop_triggered:
            self._auto_stop_triggered = False
            self._set_status(t("已到工程末尾，自动停止：{status}", status=self.status_label.text()))
        if self._input_overloaded:
            self._set_status(
                self.status_label.text() + " · " + t("输入过载：已限幅保护，建议降低麦克风音量后重录")
            )
        return True

    def log_stop_error(self) -> None:
        try:
            import logging

            logging.getLogger("farismc.ui").warning("停止录音失败", exc_info=True)
        except Exception:
            pass

    def toggle_record(self) -> None:
        if self._recording or self._counting_in:
            self.stop_recording()
        else:
            self.start_recording()

    def _update_levels(self) -> None:
        if self._counting_in:
            seconds = self._elapsed.elapsed() / 1000.0 if self._elapsed.isValid() else 0.0
            remaining = max(0.0, self._count_in_seconds - seconds)
            bpm = float(self._context.get("bpm") or 120.0)
            beat_s = 60.0 / max(1.0, bpm)
            remaining_beats = int(math.ceil(remaining / beat_s - 1e-6)) if remaining > 1e-6 else 0
            self.level_bar.set_levels(0.0, 0.0)
            self.time_label.setText(_format_clock(remaining))
            self.wave_view.set_message(t("预备拍… {n}", n=max(1, remaining_beats)) if remaining_beats > 0 else t("预备拍…"))
            self._set_status(t("预备拍… 还剩 {n} 拍，录音即将开始", n=max(1, remaining_beats)))
            if seconds >= self._count_in_seconds:
                self._begin_recording_stream()
            return
        if self._capturing:
            try:
                peak, rms = self.engine.recording_levels()
            except Exception:
                peak, rms = 0.0, 0.0
            self.level_bar.set_levels(peak, rms)
            elapsed = self._elapsed.elapsed() / 1000.0 if self._elapsed.isValid() else 0.0
            remaining = max(0.0, NOISE_CAPTURE_SECONDS - elapsed)
            self.time_label.setText(f"{remaining:.1f} s")
            self._set_status(t("正在采集环境底噪… 请保持安静（剩余 {time:.1f} 秒）", time=remaining))
            return
        if not self._recording:
            return
        try:
            peak, rms = self.engine.recording_levels()
        except Exception:
            peak, rms = 0.0, 0.0
        self.level_bar.set_levels(peak, rms)
        seconds = self._elapsed.elapsed() / 1000.0 if self._elapsed.isValid() else 0.0
        wave_fn = getattr(self.engine, "recording_waveform", None)
        if callable(wave_fn):
            try:
                peaks = wave_fn()
            except Exception:
                peaks = None
            if peaks is not None and len(peaks) > 0:
                self.wave_view.set_waveform(peaks, seconds, self._wave_window(seconds, live=True))
                self.wave_view.set_message("")
        self.wave_view.set_active(True)
        if self._auto_stop_at is not None:
            self.time_label.setText(f"{_format_clock(seconds)} / {_format_clock(self._auto_stop_at)}")
        else:
            self.time_label.setText(_format_clock(seconds))
        clip_fn = getattr(self.engine, "recording_clip_count", None)
        if callable(clip_fn):
            try:
                if int(clip_fn() or 0) > 0:
                    self._input_overloaded = True
            except Exception:
                pass
        if peak >= 0.99:
            self._input_overloaded = True
        if self._input_overloaded:
            self._set_status(
                t("正在录音… {time:.1f} 秒 · 输入过载！请降低麦克风音量或离远一点", time=seconds), error=True
            )
        else:
            self._set_status(t("正在录音… {time:.1f} 秒", time=seconds))
        if self._auto_stop_at is not None and seconds >= self._auto_stop_at - 0.002:
            self._auto_stop_triggered = True
            self.stop_recording()

    def accept(self) -> None:
        self._stop_preview()
        self._abort_capture()
        if self._recording or self._counting_in:
            self.stop_recording()
        if self._noise_timer.isActive():
            self._reprocess_recorded()
        if self.recorded_audio is None or len(self.recorded_audio) == 0:
            return
        super().accept()

    def reject(self) -> None:
        self._stop_preview()
        self._abort_capture()
        if self._recording or self._counting_in:
            self.stop_recording()
        self.recorded_audio = None
        self._raw_audio = None
        self._take_info = None
        self.take_compare.clear()
        self.take_group.setVisible(False)
        self.wave_view.clear(t("按「开始录音」后，这里会实时显示波形"))
        self._reset_record_button()
        self.time_label.setText(self._idle_time_text())
        self._set_status(t("未录音"))
        super().reject()

    def closeEvent(self, event) -> None:
        self._stop_preview()
        self._abort_capture()
        if self._recording or self._counting_in:
            self.stop_recording()
        super().closeEvent(event)


# ====================================================================== 导出
class _AnalysisBridge(QObject):
    finished = Signal(int, dict)
    failed = Signal(int, str)


class ExportProgressBridge(QObject):
    """后台导出线程 → 主线程的信号桥（跨线程自动排队到主线程）。"""

    progress = Signal(float, str)
    finished = Signal(object)
    failed = Signal(str)
    cancelled = Signal()


class ExportProgressDialog(QDialog):
    """导出进度框：阶段文本 + 进度条 + 取消按钮；取消/关闭窗口会请求中断导出，等待后台确认后才关闭。"""

    cancel_requested = Signal()

    def __init__(self, parent: QWidget | None = None, *, title: str = "") -> None:
        super().__init__(parent)
        self._done = False
        self.setWindowTitle(title or t("正在导出…"))
        self.setModal(True)
        self.setMinimumWidth(440)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.label = QLabel(t("准备导出…"))
        self.label.setWordWrap(True)
        self.label.setMinimumHeight(36)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setValue(0)
        self.bar.setTextVisible(True)
        self.bar.setFormat("%p%")
        self.cancel_btn = QPushButton(t("取消"))
        self.cancel_btn.setAutoDefault(False)
        self.cancel_btn.setDefault(False)
        self.cancel_btn.clicked.connect(self.request_cancel)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.cancel_btn)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 14)
        root.setSpacing(10)
        root.addWidget(self.label)
        root.addWidget(self.bar)
        root.addLayout(row)

    def set_progress(self, fraction: float, text: str = "") -> None:
        if self._done:
            return
        value = int(round(max(0.0, min(1.0, float(fraction))) * 1000))
        if value > self.bar.value():
            self.bar.setValue(value)
        if text:
            self.label.setText(text)

    def request_cancel(self) -> None:
        if self._done:
            return
        self.cancel_btn.setEnabled(False)
        self.label.setText(t("正在取消…"))
        self.cancel_requested.emit()

    def reject(self) -> None:  # noqa: N802
        if self._done:
            super().reject()
        else:
            self.request_cancel()

    def finish_ok(self) -> None:
        if self._done:
            return
        self._done = True
        self.accept()

    def finish_aborted(self) -> None:
        if self._done:
            return
        self._done = True
        QDialog.reject(self)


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

        self.format_combo = ComboBox()
        self.format_combo.addItem(t("WAV（无损 PCM / 浮点）"), "wav")
        if renderer.export_format_available("flac"):
            self.format_combo.addItem(t("FLAC（无损压缩）"), "flac")
            self.format_combo.addItem(t("AIFF（无损 PCM）"), "aiff")
            self.format_combo.addItem(t("OGG Vorbis（有损压缩）"), "ogg")
        self.mp3_available = bool(renderer.mp3_encoder_available())
        if self.mp3_available:
            self.format_combo.addItem(t("MP3（有损压缩）"), "mp3")
        self.format_combo.currentIndexChanged.connect(self._on_format_changed)
        form.addRow(t("格式："), self.format_combo)

        self.depth_combo = ComboBox()
        self._fill_depth_combo("wav")
        self.depth_combo.currentIndexChanged.connect(lambda *_a: self._on_format_changed())
        form.addRow(t("位深："), self.depth_combo)

        self.rate_combo = ComboBox()
        for sr in (44100, 48000, 96000):
            self.rate_combo.addItem(f"{sr} Hz", sr)
        form.addRow(t("采样率："), self.rate_combo)

        self.bitrate_combo = ComboBox()
        for kbps in (128, 192, 256, 320):
            self.bitrate_combo.addItem(f"{kbps} kbps", kbps)
        self.bitrate_combo.setCurrentIndex(self.bitrate_combo.findData(320))
        self.bitrate_combo.setToolTip(t("仅用于 MP3 / OGG 有损格式；无损格式忽略此项"))
        self.bitrate_combo.currentIndexChanged.connect(lambda *_a: self._update_target_label())
        form.addRow(t("码率："), self.bitrate_combo)

        self.oversample_combo = ComboBox()
        self.oversample_combo.addItem(t("关闭（原始采样率）"), 1)
        self.oversample_combo.addItem(t("2× 过采样（更平滑的高频）"), 2)
        self.oversample_combo.addItem(t("4× 过采样（最高精度）"), 4)
        self.oversample_combo.setToolTip(t("导出前先升频到 2× / 4× 做真峰值限幅与抗混叠降采样，减少高频混叠与削波；导出时间会变长"))
        self.oversample_combo.currentIndexChanged.connect(lambda *_a: self._on_format_changed())
        self.oversample_combo.currentIndexChanged.connect(lambda *_a: self.refresh_analysis())
        form.addRow(t("过采样："), self.oversample_combo)

        self.dither_check = QCheckBox(t("TPDF 抖动（消除量化失真，推荐开启）"))
        self.dither_check.setChecked(True)
        self.dither_check.setToolTip(t("在 16/24-bit PCM 转低比特时加入极轻微三角抖动，让弱音与尾音更平滑；32-bit 浮点与 MP3 不需要"))
        self.dither_check.toggled.connect(lambda _v: self._update_target_label())
        form.addRow(t("抖动："), self.dither_check)

        self.range_combo = ComboBox()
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
        if self.dither_enabled():
            parts.append(t("TPDF 抖动"))
        if self.oversample() > 1:
            parts.append(t("过采样 {n}×", n=self.oversample()))
        self.target_label.setText(" · ".join(parts) if parts else t("未启用母带处理（可在「文件 → 母带处理…」中设置）"))

    _DEPTH_CHOICES = {"wav": (16, 24, 32), "aiff": (16, 24), "flac": (16, 24), "mp3": (16,), "ogg": (16,)}

    def _fill_depth_combo(self, fmt: str, preferred: int | None = None) -> None:
        allowed = self._DEPTH_CHOICES.get(fmt, (16, 24))
        current = preferred if preferred is not None else self.depth_combo.currentData()
        existing = tuple(self.depth_combo.itemData(i) for i in range(self.depth_combo.count()))
        if existing == allowed and current in allowed:
            return
        self.depth_combo.blockSignals(True)
        self.depth_combo.clear()
        for depth in allowed:
            if depth == 32:
                label = t("32-bit 浮点")
            elif depth == 24:
                label = t("24-bit PCM")
            else:
                label = t("16-bit PCM")
            self.depth_combo.addItem(label, depth)
        if current in allowed:
            target = current
        elif isinstance(current, int):
            target = max((d for d in allowed if d <= current), default=allowed[0])
        else:
            target = allowed[0]
        self.depth_combo.setCurrentIndex(max(0, self.depth_combo.findData(target)))
        self.depth_combo.blockSignals(False)

    def _on_format_changed(self, *_args) -> None:
        fmt = self.format_name()
        lossy = fmt in renderer.EXPORT_LOSSY_FORMATS
        self._fill_depth_combo(fmt, preferred=16 if lossy else None)
        if not hasattr(self, "oversample_combo"):
            return
        self.depth_combo.setEnabled(not lossy)
        self.rate_combo.setEnabled(not lossy)
        if hasattr(self, "bitrate_combo"):
            self.bitrate_combo.setEnabled(lossy)
        self.oversample_combo.setEnabled(not lossy)
        if fmt == "ogg":
            self.oversample_combo.setToolTip(t("OGG 固定按 44.1 kHz 编码，过采样仅用于 WAV / 分轨导出"))
        elif fmt == "mp3":
            self.oversample_combo.setToolTip(t("MP3 固定按 44.1 kHz 编码，过采样仅用于 WAV / 分轨导出"))
        else:
            self.oversample_combo.setToolTip(t("导出前先升频到 2× / 4× 做真峰值限幅与抗混叠降采样，减少高频混叠与削波；导出时间会变长"))
        if not hasattr(self, "dither_check"):
            return
        if lossy:
            self.depth_combo.setToolTip(t("有损格式固定为 16-bit 编码"))
            self.rate_combo.setToolTip(t("有损格式固定按 44.1 kHz 编码"))
            self.dither_check.setEnabled(False)
            self.dither_check.setToolTip(t("有损格式由编码器内部处理量化，不需要抖动"))
        else:
            self.depth_combo.setToolTip("")
            self.rate_combo.setToolTip("")
            self.dither_check.setEnabled(self.bit_depth() != 32)
            self.dither_check.setToolTip(t("在 16/24-bit PCM 转低比特时加入极轻微三角抖动，让弱音与尾音更平滑；32-bit 浮点与 MP3 不需要"))
        self._update_target_label()

    def format_name(self) -> str:
        return str(self.format_combo.currentData() or "wav")

    def is_lossy(self) -> bool:
        return self.format_name() in renderer.EXPORT_LOSSY_FORMATS

    def bit_depth(self) -> int:
        if self.is_lossy():
            return 16
        return int(self.depth_combo.currentData() or 16)

    def sample_rate(self) -> int:
        if self.is_lossy():
            return 44100
        return int(self.rate_combo.currentData() or 44100)

    def bitrate_kbps(self) -> int:
        widget = getattr(self, "bitrate_combo", None)
        if widget is None:
            return 320
        try:
            return int(widget.currentData() or 320)
        except (TypeError, ValueError):
            return 320

    def export_range(self) -> str:
        return str(self.range_combo.currentData() or "all")

    def include_stems(self) -> bool:
        return bool(self.stems_check.isChecked())

    def dither_enabled(self) -> bool:
        return bool(self.dither_check.isEnabled() and self.dither_check.isChecked() and self.bit_depth() != 32)

    def oversample(self) -> int:
        widget = getattr(self, "oversample_combo", None)
        if widget is None or not widget.isEnabled():
            return 1
        try:
            return int(widget.currentData() or 1)
        except (TypeError, ValueError):
            return 1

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
        params = dict(self.range_params())
        if self.oversample() > 1:
            params["oversample"] = self.oversample()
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
class _MatchBridge(QObject):
    finished = Signal(int, dict)
    failed = Signal(int, str)


class SpectrumMatchWidget(QWidget):
    """参考匹配曲线：叠加显示当前混音（灰）与参考音频（强调色）的对数频谱轮廓。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._cur: list[float] = []
        self._ref: list[float] = []
        self.setMinimumHeight(132)
        self.setToolTip(t("频谱轮廓对比：横轴 40 Hz – 16 kHz，纵轴为相对电平（dB）"))

    def set_profiles(self, current: list[float], reference: list[float]) -> None:
        self._cur = [float(v) for v in current]
        self._ref = [float(v) for v in reference]
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.fillRect(self.rect(), QColor(theme.PANEL_BG))
        p.setPen(QPen(QColor(theme.TRACK_BORDER), 1.0))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        if not self._cur or not self._ref:
            p.setPen(QColor(theme.TEXT_DIM))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, t("选择参考音频后显示频谱对比"))
            p.end()
            return
        r = self.rect().adjusted(34, 12, -12, -20)
        cur, ref = self._cur, self._ref
        count = min(len(cur), len(ref))
        if count < 2:
            p.end()
            return
        cur, ref = cur[:count], ref[:count]
        lo = min(min(cur), min(ref)) - 1.5
        hi = max(max(cur), max(ref)) + 1.5
        if hi - lo < 6.0:
            mid = 0.5 * (hi + lo)
            lo, hi = mid - 3.0, mid + 3.0

        def pt(i: int, v: float) -> QPointF:
            x = r.left() + i / (count - 1) * r.width()
            y = r.bottom() - (v - lo) / (hi - lo) * r.height()
            return QPointF(x, y)

        p.setPen(QPen(QColor(theme.GRID_BEAT), 1.0))
        for level in range(int(math.ceil(lo / 6.0)) * 6, int(hi) + 1, 6):
            y = r.bottom() - (level - lo) / (hi - lo) * r.height()
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            p.setPen(QColor(theme.TEXT_DIM))
            p.drawText(QRectF(0, y - 8, 30, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{level:+d}")
            p.setPen(QPen(QColor(theme.GRID_BEAT), 1.0))
        for freq, label in ((100, "100"), (1000, "1k"), (5000, "5k"), (10000, "10k")):
            pos = math.log(max(40.0, freq) / 40.0) / math.log(16000.0 / 40.0)
            x = r.left() + pos * r.width()
            p.setPen(QPen(QColor(theme.GRID_BEAT), 1.0, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
            p.setPen(QColor(theme.TEXT_DIM))
            p.drawText(QRectF(x - 14, r.bottom() + 2, 34, 14), Qt.AlignmentFlag.AlignLeft, label)
        p.setPen(QPen(QColor(theme.TEXT_DIM), 1.8))
        p.drawPolyline(QPolygonF([pt(i, v) for i, v in enumerate(cur)]))
        accent = QColor(theme.ACCENT)
        pen = QPen(accent, 2.2)
        p.setPen(pen)
        p.drawPolyline(QPolygonF([pt(i, v) for i, v in enumerate(ref)]))
        p.setPen(QPen(accent, 2.0))
        p.drawText(QRectF(r.left() + 6, r.top() + 2, 90, 14), Qt.AlignmentFlag.AlignLeft, t("参考"))
        p.setPen(QPen(QColor(theme.TEXT_DIM), 2.0))
        p.drawText(QRectF(r.left() + 56, r.top() + 2, 90, 14), Qt.AlignmentFlag.AlignLeft, t("当前混音"))
        p.end()


class MasteringDialog(QDialog):
    """母带处理：主均衡、总线压缩、砖墙限幅器（上限 / 释放）与响度目标（-14 / -16 / -23 LUFS 预设）。"""

    def __init__(self, project: Project, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project = project
        self._match_token = 0
        self._match_bridge = _MatchBridge(self)
        self._match_bridge.finished.connect(self._on_match_finished)
        self._match_bridge.failed.connect(self._on_match_failed)
        self._match_result: dict | None = None
        self._reference_path = ""
        self.setWindowTitle(t("母带处理"))
        self.setModal(True)
        self.setMinimumWidth(600)
        self.resize(640, 740)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(10)
        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 4, 0)
        body_layout.setSpacing(10)
        root.addWidget(self._scroll, 1)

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
        self.eq_preset_combo = ComboBox()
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
        body_layout.addWidget(self.eq_group)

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
        self.comp_preset_combo = ComboBox()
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
        body_layout.addWidget(self.comp_group)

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
        body_layout.addWidget(self.limiter_group)

        # ---- 响度目标 ----
        self.loudness_group = QGroupBox(t("响度目标（自动增益）"))
        ld_grid = QGridLayout(self.loudness_group)
        ld_grid.setContentsMargins(12, 16, 12, 10)
        ld_grid.setHorizontalSpacing(10)
        ld_grid.setVerticalSpacing(6)
        self.loudness_combo = ComboBox()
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
        body_layout.addWidget(self.loudness_group)

        # ---- 参考匹配 ----
        self.ref_group = QGroupBox(t("参考匹配（参考音频频谱与响度）"))
        rf = QVBoxLayout(self.ref_group)
        rf.setContentsMargins(12, 16, 12, 10)
        rf.setSpacing(6)
        ref_row = QHBoxLayout()
        self.ref_btn = QPushButton(t("选择参考音频…"))
        self.ref_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.ref_btn.setToolTip(t("选择一首母带成品作为参考，自动比较频谱轮廓与响度"))
        self.ref_label = QLabel(t("尚未选择参考音频"))
        self.ref_label.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 11px;")
        self.ref_label.setWordWrap(True)
        ref_row.addWidget(self.ref_btn)
        ref_row.addWidget(self.ref_label, 1)
        rf.addLayout(ref_row)
        self.match_widget = SpectrumMatchWidget(self)
        rf.addWidget(self.match_widget)
        self.match_label = QLabel(t("选择参考音频后，可一键把频谱修正写入主均衡，并把响度目标对齐到参考音频。"))
        self.match_label.setWordWrap(True)
        self.match_label.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 11px;")
        rf.addWidget(self.match_label)
        self.apply_match_btn = QPushButton(t("应用匹配到主均衡与响度目标"))
        self.apply_match_btn.setEnabled(False)
        self.apply_match_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        apply_row = QHBoxLayout()
        apply_row.addWidget(self.apply_match_btn)
        apply_row.addStretch(1)
        rf.addLayout(apply_row)
        body_layout.addWidget(self.ref_group)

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
        self._scroll.setWidget(body)
        root.addLayout(buttons)

        self.eq_rows.changed.connect(self._reset_preset_combos)
        self.comp_rows.changed.connect(self._reset_preset_combos)
        self.eq_preset_combo.currentIndexChanged.connect(self._on_eq_preset)
        self.comp_preset_combo.currentIndexChanged.connect(self._on_comp_preset)
        self.loudness_combo.currentIndexChanged.connect(self._on_loudness_preset)
        self.ref_btn.clicked.connect(self.choose_reference)
        self.apply_match_btn.clicked.connect(self.apply_reference_match)
        self._load()

    def choose_reference(self) -> bool:
        path, _filter = QFileDialog.getOpenFileName(
            self, t("选择参考音频"), "", t("音频文件 (*.wav *.aif *.aiff *.flac *.mp3 *.m4a)"),
        )
        if not path:
            return False
        return self.analyze_reference(path)

    def analyze_reference(self, path: str, *, sync: bool = False) -> bool:
        """分析参考音频与当前工程的频谱/响度差异（可在后台线程运行）。"""
        if not path:
            return False
        self._reference_path = str(path)
        self._match_token += 1
        token = self._match_token
        self._match_result = None
        self.apply_match_btn.setEnabled(False)
        self.ref_label.setText(t("正在分析：{name}", name=os.path.basename(str(path))))
        self.match_label.setText(t("正在分析参考音频与当前混音…"))
        project = self.project

        def compute() -> dict:
            ref_audio, ref_sr = audio_io.load_audio(str(path))
            cur_audio = renderer.render_range(
                project, 0.0, project.total_beats, master_volume=project.master_volume,
            )
            return mastering.reference_match_analysis(cur_audio, renderer.SAMPLE_RATE, ref_audio, ref_sr)

        if sync:
            try:
                result = compute()
            except Exception as exc:  # noqa: BLE001
                self._on_match_failed(token, str(exc))
                return False
            self._on_match_finished(token, result)
            return self._match_result is not None

        def worker() -> None:
            try:
                result = compute()
            except Exception as exc:  # noqa: BLE001
                try:
                    self._match_bridge.failed.emit(token, str(exc))
                except RuntimeError:
                    pass
                return
            try:
                self._match_bridge.finished.emit(token, result)
            except RuntimeError:
                pass

        threading.Thread(target=worker, name="farismc-reference-match", daemon=True).start()
        return True

    def _on_match_failed(self, token: int, message: str) -> None:
        if token != self._match_token:
            return
        self._match_result = None
        self.apply_match_btn.setEnabled(False)
        self.ref_label.setText(t("尚未选择参考音频"))
        self.match_label.setText(t("无法分析参考音频：{error}", error=message))

    def _on_match_finished(self, token: int, result: dict) -> None:
        if token != self._match_token:
            return
        self._match_result = dict(result)
        name = os.path.basename(self._reference_path) if self._reference_path else t("参考音频")
        self.ref_label.setText(t("参考：{name}", name=name))
        self.match_widget.set_profiles(result.get("cur_profile") or [], result.get("ref_profile") or [])
        cur_lufs = float(result.get("current_lufs", float("-inf")))
        ref_lufs = float(result.get("reference_lufs", float("-inf")))
        cur_txt = _fmt_db(cur_lufs) + " LUFS" if math.isfinite(cur_lufs) and cur_lufs > -119.9 else t("无声")
        ref_txt = _fmt_db(ref_lufs) + " LUFS" if math.isfinite(ref_lufs) and ref_lufs > -119.9 else t("无声")
        self.match_label.setText(t(
            "当前 {cur} → 参考 {ref} · 建议主均衡 低频 {low:+.1f} dB / 中频 {mid:+.1f} dB / 高频 {high:+.1f} dB",
            cur=cur_txt, ref=ref_txt,
            low=float(result.get("low_gain", 0.0)),
            mid=float(result.get("mid_gain", 0.0)),
            high=float(result.get("high_gain", 0.0)),
        ))
        self.apply_match_btn.setEnabled(True)

    def apply_reference_match(self) -> bool:
        """把参考匹配建议叠加到主均衡三段增益，并把响度目标对齐参考音频。"""
        result = self._match_result
        if not result:
            return False
        self.eq_enabled.setChecked(True)
        for field, key in (("low_gain", "low_gain"), ("mid_gain", "mid_gain"), ("high_gain", "high_gain")):
            current = float(self.eq_rows.value(field))
            value = _clamp(current + float(result.get(key, 0.0)), *EQ_GAIN_RANGE)
            self.eq_rows.set_value(field, round(value, 1))
        target = float(result.get("loudness_target", 0.0))
        if target < -0.001:
            target = round(_clamp(target, *MASTER_LOUDNESS_RANGE), 1)
            combo_idx = self.loudness_combo.findData(target if target in (-14.0, -16.0, -23.0) else "custom")
            self.loudness_combo.blockSignals(True)
            self.loudness_combo.setCurrentIndex(max(0, combo_idx))
            self.loudness_combo.blockSignals(False)
            self.loudness_spin.blockSignals(True)
            self.loudness_spin.setValue(target)
            self.loudness_spin.blockSignals(False)
            self.loudness_spin.setEnabled(self.loudness_combo.currentData() == "custom")
        self.match_label.setText(t("已应用参考匹配：主均衡增益与响度目标已更新，点击「确定」生效。"))
        return True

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
        self._match_token += 1
        self._match_result = None
        self._reference_path = ""
        self.apply_match_btn.setEnabled(False)
        self.match_widget.set_profiles([], [])
        self.ref_label.setText(t("尚未选择参考音频"))
        self.match_label.setText(t("选择参考音频后，可一键把频谱修正写入主均衡，并把响度目标对齐到参考音频。"))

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


# ====================================================================== Take 拼接
class _TakeCompCanvas(QWidget):
    """Take 拼接画布：顶部为拼接结果波形，下面每行是一条 take 的波形；在行上拖动选取时间段。"""

    ROW_LABEL_W = 118.0
    COMPOSITE_H = 46.0
    ROW_H = 42.0
    PAD = 8.0

    rangeChosen = Signal(str, float, float)  # take_id（空 = 原始）, 起始拍, 结束拍
    rangeCleared = Signal(float)  # 相对拍：点击位置

    def __init__(self, project: Project, clip, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project = project
        self.clip = clip
        self.snap = 0.25
        self._drag_row: int | None = None
        self._drag_start = 0.0
        self._drag_cur = 0.0
        self._env_cache: dict = {}
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._update_height()

    def _row_ids(self) -> list[str]:
        return [""] + [take.id for take in self.clip.takes]

    def _row_count(self) -> int:
        return 1 + len(self.clip.takes)

    def _content_height(self) -> int:
        return int(self.PAD * 2 + self.COMPOSITE_H + 6 + self._row_count() * self.ROW_H)

    def _update_height(self) -> None:
        self.setMinimumHeight(self._content_height())
        self.updateGeometry()

    def _plot_geometry(self) -> tuple[float, float, float]:
        left = self.ROW_LABEL_W + self.PAD
        width = max(10.0, self.width() - left - self.PAD)
        return left, width, width

    def _beat_to_x(self, rel_beat: float) -> float:
        left, width, _ = self._plot_geometry()
        length = max(1e-6, float(self.clip.length))
        return left + max(0.0, min(rel_beat, length)) / length * width

    def _x_to_beat(self, x: float) -> float:
        left, width, _ = self._plot_geometry()
        length = max(1e-6, float(self.clip.length))
        return max(0.0, min(length, (x - left) / width * length))

    def _snap(self, beat: float) -> float:
        step = float(self.snap) if self.snap and self.snap > 0 else 0.0
        if step <= 0:
            return round(beat, 4)
        return round(round(beat / step) * step, 4)

    def _row_index_at(self, y: float) -> int | None:
        top = self.PAD + self.COMPOSITE_H + 6.0
        if y < top:
            return None
        idx = int((y - top) // self.ROW_H)
        return idx if 0 <= idx < self._row_count() else None

    def _row_rect(self, row: int) -> QRectF:
        left = self.PAD
        width = max(10.0, self.width() - left * 2)
        if row < 0:
            top = self.PAD
            height = self.COMPOSITE_H
        else:
            top = self.PAD + self.COMPOSITE_H + 6.0 + row * self.ROW_H
            height = self.ROW_H - 2.0
        return QRectF(left, top, width, height)

    def _row_take_id(self, row: int) -> str:
        ids = self._row_ids()
        return ids[row] if 0 <= row < len(ids) else ""

    def _file_path(self, take_id: str) -> str:
        rel = audio_clip_source_path(self.clip, take_id)
        try:
            return resolve_audio_path(self.project.base_dir, rel)
        except Exception:
            return rel

    def _envelope(self, abs_path: str, offset_s: float, end_s: float, buckets: int):
        try:
            st = os.stat(abs_path)
            stat_key = (int(st.st_mtime_ns), int(st.st_size))
        except OSError:
            return None
        end_s = max(offset_s + 1e-4, end_s)
        key = (abs_path, stat_key, round(offset_s, 4), round(end_s, 4), buckets)
        if key in self._env_cache:
            return self._env_cache[key]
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
        if len(self._env_cache) > 160:
            self._env_cache.clear()
        self._env_cache[key] = env
        return env

    def _draw_env(self, painter: QPainter, env, rect: QRectF, color: QColor) -> None:
        if env is None or len(env) == 0 or rect.width() <= 0:
            return
        mid = rect.center().y()
        half = max(1.0, rect.height() / 2.0 - 2.0)
        step = rect.width() / float(len(env))
        painter.setPen(QPen(color, 1.2))
        for idx in range(len(env)):
            x = rect.left() + (idx + 0.5) * step
            h = max(0.5, min(1.0, float(env[idx])) * half)
            painter.drawLine(QPointF(x, mid - h), QPointF(x, mid + h))

    def _segment_source_range(self, take_id: str, rel_a: float, rel_b: float) -> tuple[float, float]:
        bpm = max(1.0, float(self.project.bpm_at_beat(self.clip.start)))
        stretch = audio_clip_effective_stretch(self.clip, bpm)
        offset = audio_clip_source_offset(self.clip, take_id)
        a = offset + rel_a * 60.0 / bpm * stretch
        b = offset + rel_b * 60.0 / bpm * stretch
        return max(0.0, a), max(0.0, b)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.fillRect(self.rect(), QColor(theme.PANEL_BG))
        length = max(1e-6, float(self.clip.length))
        font = painter.font()
        font.setPointSize(9)
        painter.setFont(font)

        # 顶部：拼接结果
        comp_rect = self._row_rect(-1)
        painter.setPen(QPen(QColor(theme.TRACK_BORDER), 1))
        painter.setBrush(QColor(theme.WINDOW_BG))
        painter.drawRoundedRect(comp_rect, 5, 5)
        painter.setPen(QColor(theme.ACCENT_BORDER))
        painter.drawText(
            QRectF(comp_rect.left() + 8, comp_rect.top(), self.ROW_LABEL_W - 10, comp_rect.height()),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, t("拼接结果"),
        )
        plot_left, plot_w, _ = self._plot_geometry()
        plot = QRectF(plot_left, comp_rect.top() + 4, plot_w, comp_rect.height() - 8)
        segments = audio_clip_comp_segments(self.clip)
        for sa, sb, tid in segments:
            x1 = max(plot.left(), self._beat_to_x(sa))
            x2 = min(plot.right(), self._beat_to_x(sb))
            if x2 - x1 < 0.5:
                continue
            sub = QRectF(x1, plot.top(), x2 - x1, plot.height())
            used = bool(tid)
            painter.fillRect(sub, QColor(255, 196, 84, 110 if used else 34))
            take_path = self._file_path(tid)
            src_a, src_b = self._segment_source_range(tid, sa, sb)
            if tid:
                take = audio_clip_take_by_id(self.clip, tid)
                if take is not None and take.duration > 0:
                    src_b = min(src_b, float(take.duration))
            buckets = max(6, min(560, int(sub.width() / 2.0)))
            env = self._envelope(take_path, src_a, src_b, buckets)
            self._draw_env(painter, env, sub.adjusted(0, 2, 0, -2), QColor(theme.ACCENT))
            if used:
                painter.setPen(QPen(QColor(theme.ACCENT_BORDER), 1.6))
                painter.drawLine(QPointF(x1 + 0.5, sub.top()), QPointF(x1 + 0.5, sub.bottom()))

        # 每条 take 一行
        bpm = max(1.0, float(self.project.bpm_at_beat(self.clip.start)))
        stretch = audio_clip_effective_stretch(self.clip, bpm)
        ranges = audio_clip_comp_ranges(self.clip)
        for row in range(self._row_count()):
            take_id = self._row_take_id(row)
            rect = self._row_rect(row)
            painter.setPen(QPen(QColor(theme.TRACK_BORDER), 1))
            painter.setBrush(QColor(theme.WINDOW_BG))
            painter.drawRoundedRect(rect, 5, 5)
            take = audio_clip_take_by_id(self.clip, take_id)
            label = take.name if take is not None else t("原始")
            missing = False
            if take is not None:
                missing = not os.path.isfile(self._file_path(take_id))
            painter.setPen(QColor(theme.TEXT_DIM))
            painter.drawText(
                QRectF(rect.left() + 8, rect.top(), self.ROW_LABEL_W - 10, rect.height()),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                label if len(label) <= 16 else label[:15] + "…",
            )
            sub = QRectF(plot_left, rect.top() + 3, plot_w, rect.height() - 6)
            # 该 take 已被用于拼接的区间高亮
            for sa, sb, tid in ranges:
                if tid == take_id:
                    painter.fillRect(
                        QRectF(self._beat_to_x(sa), sub.top(), max(1.0, self._beat_to_x(sb) - self._beat_to_x(sa)), sub.height()),
                        QColor(255, 196, 84, 85),
                    )
            if missing:
                painter.setPen(QColor("#d9534f"))
                painter.drawText(sub, Qt.AlignmentFlag.AlignCenter, t("文件缺失"))
                continue
            if take is not None:
                src_a = float(take.offset)
                src_b = src_a + length * 60.0 / bpm * stretch
                if take.duration > 0:
                    src_b = min(src_b, float(take.duration))
            else:
                src_a, src_b = audio_clip_source_bounds(self.clip, bpm)
            buckets = max(8, min(600, int(sub.width() / 2.0)))
            env = self._envelope(self._file_path(take_id), src_a, src_b, buckets)
            if getattr(self.clip, "reverse", False):
                env = env[::-1] if env is not None else None
            self._draw_env(painter, env, sub, QColor(theme.ACCENT_STRONG if take_id else theme.TEXT_DIM))
            # 拖动选区
            if self._drag_row == row:
                xa = self._beat_to_x(min(self._drag_start, self._drag_cur))
                xb = self._beat_to_x(max(self._drag_start, self._drag_cur))
                if xb - xa >= 1.0:
                    painter.fillRect(QRectF(xa, sub.top(), xb - xa, sub.height()), QColor(27, 79, 216, 70))
                    painter.setPen(QPen(QColor(theme.ACCENT_BORDER), 2))
                    painter.drawRect(QRectF(xa, sub.top(), xb - xa, sub.height()))

        # 底部提示
        painter.setPen(QColor(theme.TEXT_FAINT))
        hint = t("在某个 take 行上拖动选择使用区间；右键点击拼接结果可清除该段")
        painter.drawText(
            QRectF(self.PAD, self.height() - 18, self.width() - self.PAD * 2, 16),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, hint,
        )

    def mousePressEvent(self, event) -> None:
        pos = event.position()
        row = self._row_index_at(pos.y())
        beat = self._snap(self._x_to_beat(pos.x()))
        if event.button() == Qt.MouseButton.RightButton:
            if row is None:
                self.rangeCleared.emit(beat)
                event.accept()
                return
            if row >= 0:
                self.rangeCleared.emit(beat)
                event.accept()
                return
        if event.button() == Qt.MouseButton.LeftButton and row is not None:
            self._drag_row = row
            self._drag_start = beat
            self._drag_cur = beat
            self.setCursor(Qt.CursorShape.CrossCursor)
            self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_row is not None:
            self._drag_cur = self._snap(self._x_to_beat(event.position().x()))
            self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._drag_row is not None and event.button() == Qt.MouseButton.LeftButton:
            row = self._drag_row
            a = min(self._drag_start, self._drag_cur)
            b = max(self._drag_start, self._drag_cur)
            take_id = self._row_take_id(row)
            self._drag_row = None
            self.unsetCursor()
            self.update()
            if b - a >= 1e-3:
                self.rangeChosen.emit(take_id, round(a, 4), round(b, 4))
            event.accept()
            return
        super().mouseReleaseEvent(event)


class TakeCompDialog(QDialog):
    """Take 拼接编辑器：为片段录制多条 take，并在波形上拖动选择每段使用哪条录音。"""

    def __init__(self, project: Project, clip, parent: QWidget | None = None, *, record_callback=None) -> None:
        super().__init__(parent)
        self.project = project
        self._source = clip
        self.clip = clip.copy()
        self._record_callback = record_callback
        self._updating = False
        self._last_recorded_take: str = ""
        self._new_recordings: list[str] = []
        self.setWindowTitle(t("Take 拼接 — {name}", name=clip.name))
        self.setModal(True)
        self.setMinimumWidth(760)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(8)

        self.hint_label = QLabel(t(
            "录制多条 take 后，在上方选择每段使用哪条录音：在 take 行上拖动选择时间段，未选择的区域播放原始音频。"
        ))
        self.hint_label.setWordWrap(True)
        self.hint_label.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 12px;")
        root.addWidget(self.hint_label)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(QLabel(t("吸附网格：")))
        self.snap_combo = ComboBox()
        self.snap_combo.addItem(t("1/16 拍"), 0.25)
        self.snap_combo.addItem(t("1/8 拍"), 0.5)
        self.snap_combo.addItem(t("1/4 拍"), 1.0)
        sig = project.signature_at_beat(clip.start) if hasattr(project, "signature_at_beat") else (4, 4)
        if sig and is_valid_time_signature(sig[0], sig[1]):
            beats_per_bar = time_signature_beats(sig[0], sig[1])
        else:
            beats_per_bar = 4.0
        self.snap_combo.addItem(t("1 小节（{n} 拍）", n=f"{beats_per_bar:g}"), float(beats_per_bar))
        self.snap_combo.addItem(t("不吸附"), 0.0)
        bar.addWidget(self.snap_combo)
        bar.addStretch(1)
        self.info_label = QLabel("")
        self.info_label.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 11px;")
        bar.addWidget(self.info_label)
        root.addLayout(bar)

        self.canvas = _TakeCompCanvas(project, self.clip)
        self.canvas.rangeChosen.connect(self._on_range_chosen)
        self.canvas.rangeCleared.connect(self._on_range_cleared)
        self.snap_combo.currentIndexChanged.connect(self._on_snap_changed)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidget(self.canvas)
        self.scroll.setMinimumHeight(230)
        self.scroll.setMaximumHeight(360)
        root.addWidget(self.scroll, 1)

        manage = QHBoxLayout()
        manage.setSpacing(8)
        manage.addWidget(QLabel(t("Take：", )))
        self.take_combo = ComboBox()
        self.take_combo.setMinimumWidth(180)
        manage.addWidget(self.take_combo, 1)
        self.delete_take_btn = QPushButton(t("删除所选 Take"))
        self.delete_take_btn.setToolTip(t("删除这条 take，并把用到它的拼接分段恢复为原始音频"))
        self.delete_take_btn.clicked.connect(self._on_delete_take)
        manage.addWidget(self.delete_take_btn)
        self.record_btn = QPushButton(t("录制新 Take…"))
        self.record_btn.setToolTip(t("从片段起点开始一边播放工程一边录音，完成后回到这里选择使用区间"))
        self.record_btn.clicked.connect(self._on_record_take)
        self.record_btn.setVisible(record_callback is not None)
        manage.addWidget(self.record_btn)
        self.clear_btn = QPushButton(t("清除全部拼接"))
        self.clear_btn.clicked.connect(self._on_clear_all)
        manage.addWidget(self.clear_btn)
        root.addLayout(manage)

        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 11px;")
        root.addWidget(self.status_label)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(t("确定"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t("取消"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self._refresh()

    def _refresh(self) -> None:
        self.canvas._update_height()
        self.take_combo.blockSignals(True)
        self.take_combo.clear()
        for idx, take in enumerate(self.clip.takes, start=1):
            self.take_combo.addItem(f"{idx}. {take.name}", take.id)
        self.take_combo.blockSignals(False)
        has_takes = bool(self.clip.takes)
        self.take_combo.setEnabled(has_takes)
        self.delete_take_btn.setEnabled(has_takes)
        comp_count = len(audio_clip_comp_ranges(self.clip))
        self.clear_btn.setEnabled(bool(self.clip.comp))
        self.info_label.setText(t("片段长 {beats:g} 拍 · {takes} 条 Take · {segs} 段拼接", beats=float(self.clip.length), takes=len(self.clip.takes), segs=comp_count))
        self.canvas.update()

    def _on_snap_changed(self, *_args) -> None:
        self.canvas.snap = float(self.snap_combo.currentData() or 0.0)

    def _on_range_chosen(self, take_id: str, a: float, b: float) -> None:
        if set_audio_comp_segment(self.clip, a, b, take_id):
            self._refresh()
            name = t("原始")
            take = audio_clip_take_by_id(self.clip, take_id)
            if take is not None:
                name = take.name
            self.status_label.setText(t("已选择「{name}」：{a:.2f} – {b:.2f} 拍", name=name, a=a, b=b))
        else:
            self.status_label.setText(t("该区间已经使用这条录音"))

    def _on_range_cleared(self, rel_beat: float) -> None:
        beat = float(rel_beat)
        for a, b, _tid in audio_clip_comp_ranges(self.clip):
            if a - 1e-6 <= beat <= b + 1e-6:
                if set_audio_comp_segment(self.clip, a, b, ""):
                    self._refresh()
                    self.status_label.setText(t("已清除该区间拼接，恢复原始音频"))
                return
        self.status_label.setText(t("此处没有拼接分段"))

    def _on_clear_all(self) -> None:
        if clear_audio_comp(self.clip):
            self._refresh()
            self.status_label.setText(t("已清除全部拼接，片段恢复为原始音频"))

    def _on_delete_take(self) -> None:
        take_id = self.take_combo.currentData()
        if not take_id:
            return
        if remove_audio_take(self.clip, str(take_id)):
            self._refresh()
            self.status_label.setText(t("已删除该 Take，用到它的区间已恢复为原始音频"))

    def _on_record_take(self) -> None:
        if self._record_callback is None:
            return
        self._last_recorded_take = ""
        try:
            result = self._record_callback()
        except Exception as exc:
            logging.getLogger("farismc.ui").warning("录制 Take 失败", exc_info=True)
            self.status_label.setText(t("录制失败：{error}", error=exc))
            return
        if not result:
            return
        path = str(result.get("path") or "")
        if not path:
            return
        existing = {tk.name for tk in self.clip.takes}
        take_name = " ".join(str(result.get("name") or t("录音")).split())[:60] or t("录音")
        if take_name in existing:
            n = 2
            while f"{take_name} ({n})" in existing:
                n += 1
            take_name = f"{take_name} ({n})"[:60]
        take = AudioTake(
            name=take_name,
            path=path,
            duration=round(max(0.0, float(result.get("duration") or 0.0)), 4),
        )
        self.clip.takes.append(take)
        abs_new = str(result.get("abs_path") or "")
        if abs_new:
            self._new_recordings.append(abs_new)
        self._last_recorded_take = take.id
        self._refresh()
        idx = self.take_combo.findData(take.id)
        if idx >= 0:
            self.take_combo.setCurrentIndex(idx)
        self.status_label.setText(t("已录制「{name}」（{dur:.2f} 秒），在对应行上拖动选择要使用的区间", name=take.name, dur=take.duration))

    def reject(self) -> None:
        for path in self._new_recordings:
            try:
                os.remove(path)
            except OSError:
                pass
        self._new_recordings = []
        super().reject()

    def values(self) -> dict:
        normalize_audio_comp(self.clip)
        return {
            "takes": [take.copy() for take in self.clip.takes],
            "comp": [list(seg) for seg in self.clip.comp],
        }
