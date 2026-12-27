"""混音台视图：通道条（均衡 / 压缩开关、M/S、声像、推子、效果、发送、总线）、总线条、返回条、主输出条、电平表与通道设置对话框。"""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDial,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..i18n import t
from ..mixer import COMP_PRESETS, EQ_PRESETS, PRESET_KEYS, PRESET_LABELS
from ..model import (
    COMP_ATTACK_RANGE,
    COMP_MAKEUP_RANGE,
    COMP_RATIO_RANGE,
    COMP_RELEASE_RANGE,
    COMP_THRESHOLD_RANGE,
    DEFAULT_RETURN_LEVEL,
    EQ_GAIN_RANGE,
    EQ_HIGH_FREQ_RANGE,
    EQ_LOW_FREQ_RANGE,
    EQ_MID_FREQ_RANGE,
    EQ_MID_Q_RANGE,
    RETURN_IDS,
    SIDECHAIN_HP_MIN,
    SIDECHAIN_HP_RANGE,
    TRACK_EFFECTS,
    Bus,
    CompSettings,
    EQSettings,
    ReturnTrack,
    Track,
    default_returns,
    get_send,
    instrument_display_name,
    set_send,
)
from . import icons, theme
from .widgets import ComboBox

STRIP_WIDTH = 112
CLIP_HOLD_SECONDS = 3.0
CLIP_THRESHOLD = 0.98
METER_DECAY = 0.80

# (字段名, 标题, 最小值, 最大值, 步长, 小数位, 后缀)
EQ_ROWS: list[tuple[str, str, float, float, float, int, str]] = [
    ("low_gain", "低架增益（dB）", *EQ_GAIN_RANGE, 0.5, 1, " dB"),
    ("low_freq", "低架频率（Hz）", *EQ_LOW_FREQ_RANGE, 5.0, 0, " Hz"),
    ("mid_gain", "中频增益（dB）", *EQ_GAIN_RANGE, 0.5, 1, " dB"),
    ("mid_freq", "中频频率（Hz）", *EQ_MID_FREQ_RANGE, 10.0, 0, " Hz"),
    ("mid_q", "中频 Q 值", *EQ_MID_Q_RANGE, 0.05, 2, ""),
    ("high_gain", "高架增益（dB）", *EQ_GAIN_RANGE, 0.5, 1, " dB"),
    ("high_freq", "高架频率（Hz）", *EQ_HIGH_FREQ_RANGE, 50.0, 0, " Hz"),
]
COMP_ROWS: list[tuple[str, str, float, float, float, int, str]] = [
    ("threshold", "阈值（dB）", *COMP_THRESHOLD_RANGE, 0.5, 1, " dB"),
    ("ratio", "压缩比", *COMP_RATIO_RANGE, 0.1, 1, " : 1"),
    ("attack_ms", "启动时间（ms）", COMP_ATTACK_RANGE[0] * 1000.0, COMP_ATTACK_RANGE[1] * 1000.0, 1.0, 0, " ms"),
    ("release_ms", "释放时间（ms）", COMP_RELEASE_RANGE[0] * 1000.0, COMP_RELEASE_RANGE[1] * 1000.0, 5.0, 0, " ms"),
    ("makeup", "补偿增益（dB）", *COMP_MAKEUP_RANGE, 0.5, 1, " dB"),
]
_EQ_FIELDS = ("low_gain", "low_freq", "mid_gain", "mid_freq", "mid_q", "high_gain", "high_freq")
_RETURN_NAME_KEYS = {"reverb": "混响", "delay": "延迟"}
_RETURN_TITLE_KEYS = {"reverb": "返回 · 混响", "delay": "返回 · 延迟"}


def format_db(volume: float) -> str:
    value = max(0.0, min(1.0, float(volume)))
    if value <= 1e-4:
        return "-∞ dB"
    db = 20.0 * math.log10(value)
    if abs(db) < 0.05:
        return "0.0 dB"
    return f"{db:.1f} dB"


class LevelMeterBar(QWidget):
    """竖直电平表：峰值线 + RMS 柱 + 顶部削波指示（保持 3 秒）；仅显示，不影响音频。"""

    def __init__(self, tip_key: str = "通道电平表：峰值 / RMS，削波保持 3 秒", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._tip_key = tip_key
        self.peak = 0.0
        self.rms = 0.0
        self.clip_until = -1.0
        self.setObjectName("levelMeter")
        self.setFixedSize(12, 130)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setToolTip(t(tip_key))

    def feed(self, peak: float, rms: float, now: float | None = None) -> None:
        now = time.monotonic() if now is None else float(now)
        peak = max(0.0, float(peak))
        rms = max(0.0, float(rms))
        if not math.isfinite(peak):
            peak = 0.0
        if not math.isfinite(rms):
            rms = 0.0
        self.peak = max(min(1.0, peak), self.peak * METER_DECAY)
        self.rms = max(min(1.0, rms), self.rms * METER_DECAY)
        if peak >= CLIP_THRESHOLD:
            self.clip_until = now + CLIP_HOLD_SECONDS
        self.update()

    def reset(self) -> None:
        self.peak = 0.0
        self.rms = 0.0
        self.clip_until = -1.0
        self.update()

    def clip_active(self, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else float(now)
        return now < self.clip_until

    def retranslate(self) -> None:
        self.setToolTip(t(self._tip_key))

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.0, 0.0, -1.0, -1.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.METER_BG))
        p.drawRoundedRect(r, 2.0, 2.0)
        led_h = 4.0
        p.setBrush(QColor("#f85149" if self.clip_active() else ("#5b2a2a" if theme.is_dark() else "#7a3535")))
        p.drawRoundedRect(QRectF(r.left() + 1.5, r.top() + 1.5, r.width() - 3.0, led_h), 1.0, 1.0)
        top = r.top() + led_h + 3.0
        height = r.height() - led_h - 5.0
        if height <= 1.0:
            p.end()
            return

        def y_of(v: float) -> float:
            return top + height * (1.0 - max(0.0, min(1.0, v)))

        if self.rms > 0.001:
            color = "#3fb950" if self.rms < 0.7 else "#d29922"
            p.setBrush(QColor(color))
            y = y_of(self.rms)
            p.drawRect(QRectF(r.left() + 2.5, y, r.width() - 5.0, max(1.0, top + height - y)))
        if self.peak > 0.001:
            if self.peak >= CLIP_THRESHOLD:
                color = "#f85149"
            elif self.peak >= 0.7:
                color = "#e3b341"
            else:
                color = "#56d364"
            p.setBrush(QColor(color))
            p.drawRect(QRectF(r.left() + 1.0, y_of(self.peak) - 1.0, r.width() - 2.0, 2.0))
        p.end()


class ChannelStrip(QFrame):
    """混音台中的单轨通道条。"""

    selected = Signal(int)
    changed = Signal(int, str)  # index, 参数名
    editRequested = Signal(int)
    resetRequested = Signal(int)

    def __init__(
        self,
        track: Track,
        index: int,
        parent: QWidget | None = None,
        buses: list[Bus] | None = None,
        returns: list[ReturnTrack] | None = None,
    ) -> None:
        super().__init__(parent)
        self.track = track
        self.index = index
        self.buses = list(buses or [])
        self.returns = list(returns) if returns else default_returns()
        self._selected = False
        self.setObjectName("channelStrip")
        self.setFixedWidth(STRIP_WIDTH)
        self._build_ui()
        self._load_values()
        self.set_selected(False)
        self.refresh_icons()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(4)

        head = QHBoxLayout()
        head.setSpacing(2)
        self.number_label = QLabel(str(self.index + 1))
        self.number_label.setObjectName("stripMeta")
        self.name_label = QLabel()
        self.name_label.setStyleSheet("font-weight: bold;")
        self.reset_btn = QToolButton()
        self.reset_btn.setFixedSize(20, 20)
        self.reset_btn.setIconSize(QSize(12, 12))
        self.reset_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.reset_btn.setToolTip(t("复位该轨道的全部混音参数"))
        head.addWidget(self.number_label)
        head.addWidget(self.name_label, 1)
        head.addWidget(self.reset_btn)
        lay.addLayout(head)

        self.inst_label = QLabel()
        self.inst_label.setObjectName("stripMeta")
        lay.addWidget(self.inst_label)

        toggles = QHBoxLayout()
        toggles.setSpacing(4)
        self.eq_btn = QToolButton()
        self.eq_btn.setText("EQ")
        self.eq_btn.setCheckable(True)
        self.eq_btn.setFixedHeight(22)
        self.eq_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.eq_btn.setToolTip(t("三段均衡：低架 / 中频峰值 / 高架（开关）"))
        self.comp_btn = QToolButton()
        self.comp_btn.setText("COMP")
        self.comp_btn.setCheckable(True)
        self.comp_btn.setFixedHeight(22)
        self.comp_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.comp_btn.setToolTip(t("压缩器开关（阈值 / 压缩比 / 启动 / 释放）"))
        toggles.addWidget(self.eq_btn, 1)
        toggles.addWidget(self.comp_btn, 1)
        lay.addLayout(toggles)

        row = QHBoxLayout()
        row.setSpacing(4)
        self.mute_btn = QToolButton()
        self.mute_btn.setObjectName("muteBtn")
        self.mute_btn.setText("M")
        self.mute_btn.setCheckable(True)
        self.mute_btn.setFixedSize(26, 22)
        self.mute_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.mute_btn.setToolTip(t("静音（Mute）"))
        self.solo_btn = QToolButton()
        self.solo_btn.setObjectName("soloBtn")
        self.solo_btn.setText("S")
        self.solo_btn.setCheckable(True)
        self.solo_btn.setFixedSize(26, 22)
        self.solo_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.solo_btn.setToolTip(t("独奏（Solo）：只听独奏的轨道"))
        self.edit_btn = QToolButton()
        self.edit_btn.setFixedSize(26, 22)
        self.edit_btn.setIconSize(QSize(14, 14))
        self.edit_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.edit_btn.setToolTip(t("双击或点击此处打开均衡与压缩设置"))
        row.addWidget(self.mute_btn)
        row.addWidget(self.solo_btn)
        row.addStretch(1)
        row.addWidget(self.edit_btn)
        lay.addLayout(row)

        self.pan_slider = QSlider(Qt.Orientation.Horizontal)
        self.pan_slider.setRange(-100, 100)
        self.pan_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.pan_slider.setToolTip(t("通道声像：左 -100 ～ 居中 0 ～ 右 +100"))
        lay.addWidget(self.pan_slider)

        meter_row = QHBoxLayout()
        meter_row.setSpacing(4)
        self.volume_slider = QSlider(Qt.Orientation.Vertical)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setFixedHeight(130)
        self.volume_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.volume_slider.setToolTip(t("通道音量推子 0–100%"))
        self.meter = LevelMeterBar()
        meter_row.addStretch(1)
        meter_row.addWidget(self.volume_slider)
        meter_row.addWidget(self.meter)
        meter_row.addStretch(1)
        lay.addLayout(meter_row)

        self.db_label = QLabel()
        self.db_label.setObjectName("stripMeta")
        self.db_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.db_label)

        self.effect_combo = ComboBox()
        self.effect_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.effect_combo.setToolTip(t("轨道内置效果：无 / 延迟 / 混响"))
        for key, label in TRACK_EFFECTS:
            self.effect_combo.addItem(t(label), key)
        lay.addWidget(self.effect_combo)

        self.mix_slider = QSlider(Qt.Orientation.Horizontal)
        self.mix_slider.setRange(0, 100)
        self.mix_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.mix_slider.setToolTip(t("效果干湿（0 = 纯干声，100 = 默认湿度）"))
        lay.addWidget(self.mix_slider)

        self.bus_combo = ComboBox()
        self.bus_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.bus_combo.setToolTip(t("路由到总线（Bus）：主输出或某条总线"))
        self._fill_bus_combo()
        lay.addWidget(self.bus_combo)

        self.send_dials: dict[str, QDial] = {}
        self.send_db_labels: dict[str, QLabel] = {}
        self.send_pre_btns: dict[str, QToolButton] = {}
        for rid in RETURN_IDS:
            if any(ret.id == rid for ret in self.returns):
                lay.addLayout(self._build_send_row(rid))

        self.eq_btn.toggled.connect(self._on_eq)
        self.comp_btn.toggled.connect(self._on_comp)
        self.mute_btn.toggled.connect(self._on_mute)
        self.solo_btn.toggled.connect(self._on_solo)
        self.edit_btn.clicked.connect(lambda: self.editRequested.emit(self.index))
        self.reset_btn.clicked.connect(lambda: self.resetRequested.emit(self.index))
        self.pan_slider.valueChanged.connect(self._on_pan)
        self.volume_slider.valueChanged.connect(self._on_volume)
        self.effect_combo.currentIndexChanged.connect(self._on_effect)
        self.mix_slider.valueChanged.connect(self._on_mix)
        self.bus_combo.currentIndexChanged.connect(self._on_bus)

    def _fill_bus_combo(self) -> None:
        self.bus_combo.blockSignals(True)
        self.bus_combo.clear()
        self.bus_combo.addItem(t("主输出"), "")
        for bus in self.buses:
            self.bus_combo.addItem(bus.name, bus.id)
        self.bus_combo.blockSignals(False)

    def _send_tip(self, rid: str) -> str:
        return t("发送到返回轨「{name}」：−∞–0 dB（100 = 0 dB）", name=t(_RETURN_NAME_KEYS.get(rid, rid)))

    def _build_send_row(self, rid: str) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(4)
        dial = QDial()
        dial.setRange(0, 100)
        dial.setFixedSize(36, 36)
        dial.setNotchesVisible(False)
        dial.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        dial.setToolTip(self._send_tip(rid))
        col = QVBoxLayout()
        col.setSpacing(1)
        db_label = QLabel(format_db(0.0))
        db_label.setObjectName("stripMeta")
        db_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pre_btn = QToolButton()
        pre_btn.setCheckable(True)
        pre_btn.setFixedHeight(18)
        pre_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        pre_btn.setText(t("推子后"))
        pre_btn.setToolTip(t("发送取自推子前（Pre）还是推子后（Post）"))
        col.addWidget(db_label)
        col.addWidget(pre_btn)
        row.addWidget(dial)
        row.addLayout(col, 1)
        self.send_dials[rid] = dial
        self.send_db_labels[rid] = db_label
        self.send_pre_btns[rid] = pre_btn
        dial.valueChanged.connect(lambda v, r=rid: self._on_send_level(r, v))
        pre_btn.toggled.connect(lambda c, r=rid: self._on_send_pre(r, c))
        return row

    def _inst_text(self) -> str:
        if self.track.kind == "drum":
            return t("鼓组")
        return t(instrument_display_name(self.track.instrument))

    def _load_values(self) -> None:
        track = self.track
        widgets: list[QWidget] = [
            self.eq_btn, self.comp_btn, self.mute_btn, self.solo_btn,
            self.pan_slider, self.volume_slider, self.effect_combo,
            self.mix_slider, self.bus_combo,
        ]
        for dial in self.send_dials.values():
            widgets.append(dial)
        for btn in self.send_pre_btns.values():
            widgets.append(btn)
        for w in widgets:
            w.blockSignals(True)
        self.name_label.setText(self.name_label.fontMetrics().elidedText(track.name, Qt.TextElideMode.ElideRight, 64))
        self.inst_label.setText(self._inst_text())
        self.eq_btn.setChecked(bool(track.eq.enabled))
        self.comp_btn.setChecked(bool(track.comp.enabled))
        self.mute_btn.setChecked(bool(track.mute))
        self.solo_btn.setChecked(bool(track.solo))
        self.pan_slider.setValue(int(round(track.pan * 100)))
        self.volume_slider.setValue(int(round(track.volume * 100)))
        self.db_label.setText(format_db(track.volume))
        eff_idx = self.effect_combo.findData(getattr(track, "effect", "none"))
        self.effect_combo.setCurrentIndex(eff_idx if eff_idx >= 0 else 0)
        self.mix_slider.setValue(int(round(float(getattr(track, "effect_mix", 1.0)) * 100)))
        bus_idx = self.bus_combo.findData(getattr(track, "bus", "") or "")
        self.bus_combo.setCurrentIndex(bus_idx if bus_idx >= 0 else 0)
        for rid, dial in self.send_dials.items():
            send = get_send(track, rid)
            level = send.level if send is not None else 0.0
            dial.setValue(int(round(level * 100)))
            self.send_db_labels[rid].setText(format_db(level))
            pre = bool(send.pre) if send is not None else False
            self.send_pre_btns[rid].setChecked(pre)
            self.send_pre_btns[rid].setText(t("推子前") if pre else t("推子后"))
        for w in widgets:
            w.blockSignals(False)

    def refresh_values(self) -> None:
        self._fill_bus_combo()
        self._load_values()

    def refresh_icons(self) -> None:
        self.edit_btn.setIcon(icons.icon("pencil-line", size=14))
        self.reset_btn.setIcon(icons.icon("rotate-ccw", size=12))

    def refresh_theme(self) -> None:
        self.update()
        self.meter.update()

    def retranslate(self) -> None:
        self.eq_btn.setToolTip(t("三段均衡：低架 / 中频峰值 / 高架（开关）"))
        self.comp_btn.setToolTip(t("压缩器开关（阈值 / 压缩比 / 启动 / 释放）"))
        self.mute_btn.setToolTip(t("静音（Mute）"))
        self.solo_btn.setToolTip(t("独奏（Solo）：只听独奏的轨道"))
        self.edit_btn.setToolTip(t("双击或点击此处打开均衡与压缩设置"))
        self.reset_btn.setToolTip(t("复位该轨道的全部混音参数"))
        self.pan_slider.setToolTip(t("通道声像：左 -100 ～ 居中 0 ～ 右 +100"))
        self.volume_slider.setToolTip(t("通道音量推子 0–100%"))
        self.effect_combo.setToolTip(t("轨道内置效果：无 / 延迟 / 混响"))
        self.mix_slider.setToolTip(t("效果干湿（0 = 纯干声，100 = 默认湿度）"))
        self.bus_combo.setToolTip(t("路由到总线（Bus）：主输出或某条总线"))
        labels = dict(TRACK_EFFECTS)
        for i in range(self.effect_combo.count()):
            data = self.effect_combo.itemData(i)
            self.effect_combo.setItemText(i, t(labels.get(data, str(data))))
        self.bus_combo.setItemText(0, t("主输出"))
        for i in range(1, self.bus_combo.count()):
            if i - 1 < len(self.buses):
                self.bus_combo.setItemText(i, self.buses[i - 1].name)
        for rid, dial in self.send_dials.items():
            dial.setToolTip(self._send_tip(rid))
            btn = self.send_pre_btns[rid]
            btn.setToolTip(t("发送取自推子前（Pre）还是推子后（Post）"))
            btn.setText(t("推子前") if btn.isChecked() else t("推子后"))
        self.meter.retranslate()
        self.inst_label.setText(self._inst_text())

    def set_selected(self, selected: bool) -> None:
        selected = bool(selected)
        if selected == self._selected:
            return
        self._selected = selected
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        path = QPainterPath()
        path.addRoundedRect(rect, 8.0, 8.0)
        p.fillPath(path, QColor(theme.TRACK_SELECTED_BG if self._selected else theme.PANEL_BG))
        p.setPen(QPen(QColor(theme.ACCENT if self._selected else theme.TRACK_BORDER), 2))
        p.drawPath(path)

    # ---------------- 参数变化 ----------------
    def _on_eq(self, checked: bool) -> None:
        self.track.eq.enabled = bool(checked)
        self.changed.emit(self.index, "eq")

    def _on_comp(self, checked: bool) -> None:
        self.track.comp.enabled = bool(checked)
        self.changed.emit(self.index, "comp")

    def _on_mute(self, checked: bool) -> None:
        self.track.mute = bool(checked)
        self.changed.emit(self.index, "mute")

    def _on_solo(self, checked: bool) -> None:
        self.track.solo = bool(checked)
        self.changed.emit(self.index, "solo")

    def _on_pan(self, value: int) -> None:
        self.track.pan = value / 100.0
        self.changed.emit(self.index, "pan")

    def _on_volume(self, value: int) -> None:
        self.track.volume = value / 100.0
        self.db_label.setText(format_db(self.track.volume))
        self.changed.emit(self.index, "volume")

    def _on_effect(self, _idx: int) -> None:
        key = self.effect_combo.currentData()
        if key and key != getattr(self.track, "effect", "none"):
            self.track.effect = key
            self.changed.emit(self.index, "effect")

    def _on_mix(self, value: int) -> None:
        self.track.effect_mix = value / 100.0
        self.changed.emit(self.index, "effect_mix")

    def _on_bus(self, _idx: int) -> None:
        key = self.bus_combo.currentData() or ""
        if key != getattr(self.track, "bus", ""):
            self.track.bus = key
            self.changed.emit(self.index, "bus")

    def _on_send_level(self, rid: str, value: int) -> None:
        pre = self.send_pre_btns[rid].isChecked()
        set_send(self.track, rid, value / 100.0, pre)
        self.send_db_labels[rid].setText(format_db(value / 100.0))
        self.changed.emit(self.index, f"send:{rid}:level")

    def _on_send_pre(self, rid: str, checked: bool) -> None:
        self.send_pre_btns[rid].setText(t("推子前") if checked else t("推子后"))
        send = get_send(self.track, rid)
        if send is None:
            return
        send.pre = bool(checked)
        self.changed.emit(self.index, f"send:{rid}:pre")

    # ---------------- 鼠标 ----------------
    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.selected.emit(self.index)
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.editRequested.emit(self.index)


class BusStrip(QFrame):
    """总线（Bus）轨条：音量、声像、EQ、压缩、效果与删除。"""

    changed = Signal(int, str)
    editRequested = Signal(int)
    deleteRequested = Signal(int)

    def __init__(self, bus: Bus, index: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.bus = bus
        self.index = index
        self.setObjectName("busStrip")
        self.setFixedWidth(STRIP_WIDTH)
        self._build_ui()
        self.refresh_values()
        self.refresh_icons()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)

        head = QHBoxLayout()
        head.setSpacing(2)
        self.name_label = QLabel()
        self.name_label.setStyleSheet("font-weight: bold;")
        self.delete_btn = QToolButton()
        self.delete_btn.setFixedSize(20, 20)
        self.delete_btn.setIconSize(QSize(12, 12))
        self.delete_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.delete_btn.setToolTip(t("删除总线（其下轨道回到主输出）"))
        head.addWidget(self.name_label, 1)
        head.addWidget(self.delete_btn)
        lay.addLayout(head)

        self.meta_label = QLabel(t("总线"))
        self.meta_label.setObjectName("stripMeta")
        lay.addWidget(self.meta_label)

        toggles = QHBoxLayout()
        toggles.setSpacing(4)
        self.eq_btn = QToolButton()
        self.eq_btn.setText("EQ")
        self.eq_btn.setCheckable(True)
        self.eq_btn.setFixedHeight(22)
        self.eq_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.eq_btn.setToolTip(t("三段均衡：低架 / 中频峰值 / 高架（开关）"))
        self.comp_btn = QToolButton()
        self.comp_btn.setText("COMP")
        self.comp_btn.setCheckable(True)
        self.comp_btn.setFixedHeight(22)
        self.comp_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.comp_btn.setToolTip(t("压缩器开关（阈值 / 压缩比 / 启动 / 释放）"))
        toggles.addWidget(self.eq_btn, 1)
        toggles.addWidget(self.comp_btn, 1)
        lay.addLayout(toggles)

        row = QHBoxLayout()
        row.setSpacing(4)
        row.addStretch(1)
        self.edit_btn = QToolButton()
        self.edit_btn.setFixedSize(26, 22)
        self.edit_btn.setIconSize(QSize(14, 14))
        self.edit_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.edit_btn.setToolTip(t("双击或点击此处打开均衡与压缩设置"))
        row.addWidget(self.edit_btn)
        lay.addLayout(row)

        self.pan_slider = QSlider(Qt.Orientation.Horizontal)
        self.pan_slider.setRange(-100, 100)
        self.pan_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.pan_slider.setToolTip(t("通道声像：左 -100 ～ 居中 0 ～ 右 +100"))
        lay.addWidget(self.pan_slider)

        meter_row = QHBoxLayout()
        meter_row.setSpacing(4)
        self.volume_slider = QSlider(Qt.Orientation.Vertical)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setFixedHeight(130)
        self.volume_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.volume_slider.setToolTip(t("通道音量推子 0–100%"))
        self.meter = LevelMeterBar()
        meter_row.addStretch(1)
        meter_row.addWidget(self.volume_slider)
        meter_row.addWidget(self.meter)
        meter_row.addStretch(1)
        lay.addLayout(meter_row)

        self.db_label = QLabel()
        self.db_label.setObjectName("stripMeta")
        self.db_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.db_label)

        self.effect_combo = ComboBox()
        self.effect_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.effect_combo.setToolTip(t("轨道内置效果：无 / 延迟 / 混响"))
        for key, label in TRACK_EFFECTS:
            self.effect_combo.addItem(t(label), key)
        lay.addWidget(self.effect_combo)
        lay.addStretch(1)

        self.eq_btn.toggled.connect(self._on_eq)
        self.comp_btn.toggled.connect(self._on_comp)
        self.edit_btn.clicked.connect(lambda: self.editRequested.emit(self.index))
        self.delete_btn.clicked.connect(lambda: self.deleteRequested.emit(self.index))
        self.pan_slider.valueChanged.connect(self._on_pan)
        self.volume_slider.valueChanged.connect(self._on_volume)
        self.effect_combo.currentIndexChanged.connect(self._on_effect)

    def refresh_values(self) -> None:
        bus = self.bus
        widgets: list[QWidget] = [
            self.eq_btn, self.comp_btn, self.pan_slider, self.volume_slider, self.effect_combo,
        ]
        for w in widgets:
            w.blockSignals(True)
        self.name_label.setText(self.name_label.fontMetrics().elidedText(bus.name, Qt.TextElideMode.ElideRight, 64))
        self.eq_btn.setChecked(bool(bus.eq.enabled))
        self.comp_btn.setChecked(bool(bus.comp.enabled))
        self.pan_slider.setValue(int(round(bus.pan * 100)))
        self.volume_slider.setValue(int(round(bus.volume * 100)))
        self.db_label.setText(format_db(bus.volume))
        eff_idx = self.effect_combo.findData(bus.effect or "none")
        self.effect_combo.setCurrentIndex(eff_idx if eff_idx >= 0 else 0)
        for w in widgets:
            w.blockSignals(False)

    def refresh_icons(self) -> None:
        self.edit_btn.setIcon(icons.icon("pencil-line", size=14))
        self.delete_btn.setIcon(icons.icon("x", size=12))

    def refresh_theme(self) -> None:
        self.setStyleSheet(
            f"#busStrip {{ background: {theme.PANEL_BG}; border: 2px solid {theme.ACCENT_BORDER}; border-radius: 8px; }}"
        )
        self.meter.update()

    def retranslate(self) -> None:
        self.meta_label.setText(t("总线"))
        self.eq_btn.setToolTip(t("三段均衡：低架 / 中频峰值 / 高架（开关）"))
        self.comp_btn.setToolTip(t("压缩器开关（阈值 / 压缩比 / 启动 / 释放）"))
        self.edit_btn.setToolTip(t("双击或点击此处打开均衡与压缩设置"))
        self.delete_btn.setToolTip(t("删除总线（其下轨道回到主输出）"))
        self.pan_slider.setToolTip(t("通道声像：左 -100 ～ 居中 0 ～ 右 +100"))
        self.volume_slider.setToolTip(t("通道音量推子 0–100%"))
        self.effect_combo.setToolTip(t("轨道内置效果：无 / 延迟 / 混响"))
        labels = dict(TRACK_EFFECTS)
        for i in range(self.effect_combo.count()):
            data = self.effect_combo.itemData(i)
            self.effect_combo.setItemText(i, t(labels.get(data, str(data))))
        self.meter.retranslate()
        self.name_label.setText(self.name_label.fontMetrics().elidedText(self.bus.name, Qt.TextElideMode.ElideRight, 64))

    def _on_eq(self, checked: bool) -> None:
        self.bus.eq.enabled = bool(checked)
        self.changed.emit(self.index, "eq")

    def _on_comp(self, checked: bool) -> None:
        self.bus.comp.enabled = bool(checked)
        self.changed.emit(self.index, "comp")

    def _on_pan(self, value: int) -> None:
        self.bus.pan = value / 100.0
        self.changed.emit(self.index, "pan")

    def _on_volume(self, value: int) -> None:
        self.bus.volume = value / 100.0
        self.db_label.setText(format_db(self.bus.volume))
        self.changed.emit(self.index, "volume")

    def _on_effect(self, _idx: int) -> None:
        key = self.effect_combo.currentData()
        if key and key != (self.bus.effect or "none"):
            self.bus.effect = key
            self.changed.emit(self.index, "effect")

    def mouseDoubleClickEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.editRequested.emit(self.index)


class ReturnStrip(QFrame):
    """返回轨条：只输出发送信号经混响 / 延迟处理后的湿声，推子控制返回电平。"""

    changed = Signal(int, str)

    def __init__(self, return_track: ReturnTrack, index: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.return_track = return_track
        self.index = index
        self.setObjectName("returnStrip")
        self.setFixedWidth(STRIP_WIDTH)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)

        self.title_label = QLabel(t(_RETURN_TITLE_KEYS.get(return_track.id, "返回轨")))
        self.title_label.setStyleSheet("font-weight: bold;")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.title_label)

        self.meta_label = QLabel(t("返回轨"))
        self.meta_label.setObjectName("stripMeta")
        self.meta_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.meta_label)

        meter_row = QHBoxLayout()
        meter_row.setSpacing(4)
        self.volume_slider = QSlider(Qt.Orientation.Vertical)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setFixedHeight(130)
        self.volume_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.volume_slider.setToolTip(t("返回轨电平：只输出发送信号经混响 / 延迟处理后的湿声"))
        self.meter = LevelMeterBar()
        meter_row.addStretch(1)
        meter_row.addWidget(self.volume_slider)
        meter_row.addWidget(self.meter)
        meter_row.addStretch(1)
        lay.addLayout(meter_row)

        self.db_label = QLabel()
        self.db_label.setObjectName("stripMeta")
        self.db_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.db_label)
        lay.addStretch(1)

        self.volume_slider.valueChanged.connect(self._on_volume)
        self.refresh_values()

    def refresh_values(self) -> None:
        self.volume_slider.blockSignals(True)
        self.volume_slider.setValue(int(round(self.return_track.level * 100)))
        self.volume_slider.blockSignals(False)
        self.db_label.setText(format_db(self.return_track.level))

    def refresh_icons(self) -> None:
        """返回条没有线条图标。"""

    def refresh_theme(self) -> None:
        self.setStyleSheet(
            f"#returnStrip {{ background: {theme.PANEL_BG}; border: 2px solid {theme.TRACK_BORDER}; border-radius: 8px; }}"
        )
        self.meter.update()

    def retranslate(self) -> None:
        self.title_label.setText(t(_RETURN_TITLE_KEYS.get(self.return_track.id, "返回轨")))
        self.meta_label.setText(t("返回轨"))
        self.volume_slider.setToolTip(t("返回轨电平：只输出发送信号经混响 / 延迟处理后的湿声"))
        self.meter.retranslate()

    def _on_volume(self, value: int) -> None:
        self.return_track.level = value / 100.0
        self.db_label.setText(format_db(self.return_track.level))
        self.changed.emit(self.index, "level")


class MasterStrip(QFrame):
    """混音台右侧主输出条：主音量推子 + 主输出电平表 + 主输出限幅器开关。"""

    masterChanged = Signal(int)
    limiterToggled = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("masterStrip")
        self.setFixedWidth(STRIP_WIDTH)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)

        self.title_label = QLabel(t("主输出"))
        self.title_label.setStyleSheet("font-weight: bold;")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.title_label)

        self.limiter_btn = QToolButton()
        self.limiter_btn.setCheckable(True)
        self.limiter_btn.setFixedHeight(22)
        self.limiter_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.limiter_btn.setToolTip(t("主输出限幅器：超出 -1.9 dBFS 的峰值平滑压缩，不超过 0 dBFS"))
        lay.addWidget(self.limiter_btn)

        meter_row = QHBoxLayout()
        meter_row.setSpacing(4)
        self.volume_slider = QSlider(Qt.Orientation.Vertical)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setFixedHeight(130)
        self.volume_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.volume_slider.setToolTip(t("主音量推子 0–100%（与工具栏总音量同步）"))
        self.meter = LevelMeterBar("主输出电平表：峰值 / RMS，削波保持 3 秒")
        meter_row.addStretch(1)
        meter_row.addWidget(self.volume_slider)
        meter_row.addWidget(self.meter)
        meter_row.addStretch(1)
        lay.addLayout(meter_row)

        self.db_label = QLabel()
        self.db_label.setObjectName("stripMeta")
        self.db_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.db_label)
        lay.addStretch(1)

        self.volume_slider.valueChanged.connect(self._on_volume)
        self.limiter_btn.toggled.connect(self._on_limiter)
        self.retranslate()

    def retranslate(self) -> None:
        self.title_label.setText(t("主输出"))
        self.limiter_btn.setText(t("限幅"))
        self.limiter_btn.setToolTip(t("主输出限幅器：超出 -1.9 dBFS 的峰值平滑压缩，不超过 0 dBFS"))
        self.volume_slider.setToolTip(t("主音量推子 0–100%（与工具栏总音量同步）"))
        self.meter.retranslate()

    def refresh_theme(self) -> None:
        self.setStyleSheet(
            f"#masterStrip {{ background: {theme.PANEL_BG}; border: 2px solid {theme.ACCENT_BORDER}; border-radius: 8px; }}"
        )
        self.meter.update()

    def refresh_icons(self) -> None:
        """主输出条没有线条图标。"""

    def set_value(self, value: int) -> None:
        value = max(0, min(100, int(value)))
        self.volume_slider.blockSignals(True)
        self.volume_slider.setValue(value)
        self.volume_slider.blockSignals(False)
        self.db_label.setText(format_db(value / 100.0))

    def set_limiter(self, enabled: bool) -> None:
        self.limiter_btn.blockSignals(True)
        self.limiter_btn.setChecked(bool(enabled))
        self.limiter_btn.blockSignals(False)

    def refresh_values(self, project) -> None:
        self.set_value(int(round(project.master_volume * 100)))
        self.set_limiter(bool(project.master_limiter))

    def _on_volume(self, value: int) -> None:
        self.db_label.setText(format_db(value / 100.0))
        self.masterChanged.emit(int(value))

    def _on_limiter(self, checked: bool) -> None:
        self.limiterToggled.emit(bool(checked))


class MixerPanel(QWidget):
    """混音台页面：横向滚动的通道条（轨道 / 总线 / 返回轨）+ 固定的主输出条。"""

    trackSelected = Signal(int)
    trackChanged = Signal(int, str)
    editRequested = Signal(int)
    masterChanged = Signal(int)
    limiterToggled = Signal(bool)
    busChanged = Signal(int, str)
    busEditRequested = Signal(int)
    busDeleteRequested = Signal(int)
    returnChanged = Signal(int, str)
    addBusRequested = Signal()
    resetRequested = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("mixerPanel")
        self.strips: list[ChannelStrip] = []
        self.bus_strips: list[BusStrip] = []
        self.return_strips: list[ReturnStrip] = []
        self._buses: list[Bus] = []
        self._returns: list[ReturnTrack] = default_returns()
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        hint_row = QHBoxLayout()
        hint_row.setSpacing(8)
        self.hint = QLabel(t("点击通道条选中轨道 · 双击打开均衡与压缩设置"))
        self.hint.setObjectName("mixerHint")
        self.hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        hint_row.addWidget(self.hint, 1)
        self.add_bus_btn = QToolButton()
        self.add_bus_btn.setObjectName("addBusBtn")
        self.add_bus_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.add_bus_btn.setText(t("＋ 总线"))
        self.add_bus_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.add_bus_btn.setIconSize(QSize(14, 14))
        self.add_bus_btn.setToolTip(
            t("新建一条总线（Bus）轨，最多 8 条；把轨道路由到总线上统一控制音量、声像、EQ、压缩与效果")
        )
        self.add_bus_btn.clicked.connect(self.addBusRequested.emit)
        hint_row.addWidget(self.add_bus_btn, 0)
        root.addLayout(hint_row)

        body = QHBoxLayout()
        body.setSpacing(8)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("mixerScroll")
        self.scroll.viewport().setObjectName("mixerViewport")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.container = QWidget()
        self.container.setObjectName("mixerContainer")
        self.strips_layout = QHBoxLayout(self.container)
        self.strips_layout.setContentsMargins(0, 0, 0, 0)
        self.strips_layout.setSpacing(8)
        self.strips_layout.addStretch(1)
        self.scroll.setWidget(self.container)
        body.addWidget(self.scroll, 1)

        self.master = MasterStrip()
        self.master.masterChanged.connect(self.masterChanged)
        self.master.limiterToggled.connect(self.limiterToggled)
        body.addWidget(self.master, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(body, 1)

    def _clear_layout(self) -> None:
        while self.strips_layout.count():
            item = self.strips_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def set_project(
        self,
        tracks: list[Track],
        selected_index: int,
        buses: list[Bus] | None = None,
        returns: list[ReturnTrack] | None = None,
    ) -> None:
        for strip in self.strips:
            strip.setParent(None)
            strip.deleteLater()
        self.strips = []
        self.bus_strips = []
        self.return_strips = []
        self._clear_layout()
        self._buses = list(buses or [])
        self._returns = list(returns) if returns else default_returns()
        for i, track in enumerate(tracks):
            strip = ChannelStrip(track, i, buses=self._buses, returns=self._returns)
            strip.selected.connect(self.trackSelected)
            strip.changed.connect(self.trackChanged)
            strip.editRequested.connect(self.editRequested)
            strip.resetRequested.connect(self.resetRequested)
            self.strips_layout.addWidget(strip)
            self.strips.append(strip)
        for i, bus in enumerate(self._buses):
            bstrip = BusStrip(bus, i)
            bstrip.changed.connect(self.busChanged)
            bstrip.editRequested.connect(self.busEditRequested)
            bstrip.deleteRequested.connect(self.busDeleteRequested)
            self.strips_layout.addWidget(bstrip)
            self.bus_strips.append(bstrip)
        for i, ret in enumerate(self._returns):
            rstrip = ReturnStrip(ret, i)
            rstrip.changed.connect(self.returnChanged)
            self.strips_layout.addWidget(rstrip)
            self.return_strips.append(rstrip)
        self.strips_layout.addStretch(1)
        self.select(selected_index)

    def select(self, index: int) -> None:
        for i, strip in enumerate(self.strips):
            strip.set_selected(i == index)

    def refresh_values(self) -> None:
        for strip in self.strips:
            strip.refresh_values()
        for bstrip in self.bus_strips:
            bstrip.refresh_values()
        for rstrip in self.return_strips:
            rstrip.refresh_values()

    def refresh_theme(self) -> None:
        self.hint.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 11px;")
        self.container.setStyleSheet("#mixerContainer { background: transparent; }")
        self.scroll.viewport().setStyleSheet("#mixerViewport { background: transparent; }")
        for strip in self.strips:
            strip.refresh_theme()
        for bstrip in self.bus_strips:
            bstrip.refresh_theme()
        for rstrip in self.return_strips:
            rstrip.refresh_theme()
        self.master.refresh_theme()

    def refresh_icons(self) -> None:
        for strip in self.strips:
            strip.refresh_icons()
        for bstrip in self.bus_strips:
            bstrip.refresh_icons()
        for rstrip in self.return_strips:
            rstrip.refresh_icons()
        self.master.refresh_icons()
        self.add_bus_btn.setIcon(icons.icon("plus", size=14))

    def retranslate(self) -> None:
        self.hint.setText(t("点击通道条选中轨道 · 双击打开均衡与压缩设置"))
        self.add_bus_btn.setText(t("＋ 总线"))
        self.add_bus_btn.setToolTip(
            t("新建一条总线（Bus）轨，最多 8 条；把轨道路由到总线上统一控制音量、声像、EQ、压缩与效果")
        )
        for strip in self.strips:
            strip.retranslate()
        for bstrip in self.bus_strips:
            bstrip.retranslate()
        for rstrip in self.return_strips:
            rstrip.retranslate()
        self.master.retranslate()

    def set_master_value(self, value: int) -> None:
        self.master.set_value(value)

    def set_limiter(self, enabled: bool) -> None:
        self.master.set_limiter(enabled)

    def refresh_master(self, project) -> None:
        self.master.refresh_values(project)


class ChannelDialog(QDialog):
    """轨道 / 总线混音通道设置：均衡 + 压缩器 + 预设 + 侧链。"""

    def __init__(self, track: Track, parent: QWidget | None = None, *, other_tracks: list[Track] | None = None) -> None:
        super().__init__(parent)
        self.track = track
        self.other_tracks = list(other_tracks) if other_tracks is not None else None
        self.show_sidechain = self.other_tracks is not None and not isinstance(track, Bus)
        self.setWindowTitle(t("混音通道 — {name}", name=track.name))
        self.setModal(True)
        self.setMinimumWidth(480)
        self.eq_rows: dict[str, tuple[QSlider, QDoubleSpinBox]] = {}
        self.comp_rows: dict[str, tuple[QSlider, QDoubleSpinBox]] = {}
        self._meta: dict[str, tuple[float, float, float]] = {}
        self._build_ui()
        self._load_values()

    def _build_preset_row(self, tip_key: str) -> tuple[QHBoxLayout, QComboBox]:
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(QLabel(t("预设")))
        combo = ComboBox()
        combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        combo.addItem(t("选择预设…"), "")
        for key in PRESET_KEYS:
            combo.addItem(t(PRESET_LABELS[key]), key)
        combo.setToolTip(t(tip_key))
        row.addWidget(combo)
        row.addStretch(1)
        return row, combo

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(10)

        self.eq_group = QGroupBox(t("均衡（EQ）"))
        self.eq_enabled = QCheckBox(t("启用均衡（EQ）"))
        eq_box = QVBoxLayout(self.eq_group)
        eq_box.setContentsMargins(12, 16, 12, 10)
        eq_box.setSpacing(4)
        eq_box.addWidget(self.eq_enabled)
        preset_row, self.eq_preset_combo = self._build_preset_row("均衡预设：平直 / 人声 / 鼓组 / 贝斯 / 钢琴")
        eq_box.addLayout(preset_row)
        self._add_rows(eq_box, EQ_ROWS, self.eq_rows)
        root.addWidget(self.eq_group)

        self.comp_group = QGroupBox(t("压缩器"))
        self.comp_enabled = QCheckBox(t("启用压缩器"))
        comp_box = QVBoxLayout(self.comp_group)
        comp_box.setContentsMargins(12, 16, 12, 10)
        comp_box.setSpacing(4)
        comp_box.addWidget(self.comp_enabled)
        preset_row, self.comp_preset_combo = self._build_preset_row("压缩预设：平直 / 人声 / 鼓组 / 贝斯 / 钢琴")
        comp_box.addLayout(preset_row)
        self._add_rows(comp_box, COMP_ROWS, self.comp_rows)
        comp_box.addWidget(self._build_sidechain_widget())
        root.addWidget(self.comp_group)

        buttons = QHBoxLayout()
        self.reset_btn = QPushButton(t("重置"))
        self.reset_btn.setToolTip(t("重置均衡与压缩参数"))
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

        self.eq_preset_combo.currentIndexChanged.connect(self._on_eq_preset)
        self.comp_preset_combo.currentIndexChanged.connect(self._on_comp_preset)

    def _build_sidechain_widget(self) -> QWidget:
        holder = QWidget()
        grid = QGridLayout(holder)
        grid.setContentsMargins(0, 4, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        self.sidechain_combo = ComboBox()
        self.sidechain_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.sidechain_combo.addItem(t("无（自身）"), "")
        for other in self.other_tracks or []:
            if getattr(other, "id", "") == getattr(self.track, "id", ""):
                continue
            self.sidechain_combo.addItem(other.name, other.id)
        self.sidechain_combo.setToolTip(
            t("侧链压缩：用所选轨道的信号驱动压缩器，侧链信号本身不进入输出")
        )
        self.sidechain_hp_spin = QDoubleSpinBox()
        self.sidechain_hp_spin.setDecimals(0)
        self.sidechain_hp_spin.setRange(*SIDECHAIN_HP_RANGE)
        self.sidechain_hp_spin.setSingleStep(10.0)
        self.sidechain_hp_spin.setSuffix(" Hz")
        self.sidechain_hp_spin.setFixedWidth(100)
        self.sidechain_hp_spin.setKeyboardTracking(False)
        self.sidechain_hp_spin.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.sidechain_hp_spin.setToolTip(
            t("侧链高通滤波：0 = 关闭，开启后 80–300 Hz；只影响检测，不改变输出")
        )
        grid.addWidget(QLabel(t("侧链源")), 0, 0)
        grid.addWidget(self.sidechain_combo, 0, 1)
        grid.addWidget(QLabel(t("侧链高通（Hz，0 = 关闭）")), 1, 0)
        grid.addWidget(self.sidechain_hp_spin, 1, 1, Qt.AlignmentFlag.AlignLeft)
        grid.setColumnStretch(2, 1)
        holder.setVisible(bool(self.show_sidechain))
        self.sidechain_widget = holder
        return holder

    def _add_rows(self, parent_layout: QVBoxLayout, rows, table) -> None:
        holder = QWidget()
        grid = QGridLayout(holder)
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
            table[key] = (slider, spin)
            self._meta[key] = (lo, hi, step)
            grid.addWidget(QLabel(t(label)), r, 0)
            grid.addWidget(slider, r, 1)
            grid.addWidget(spin, r, 2)
            slider.valueChanged.connect(lambda pos, k=key: self._on_slider(k, pos))
            spin.valueChanged.connect(lambda val, k=key: self._on_spin(k, val))
        parent_layout.addWidget(holder)

    def _reset_preset_combos(self) -> None:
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
            self._set_row(self.eq_rows, field, float(spec[field]))

    def _on_comp_preset(self, _idx: int) -> None:
        key = self.comp_preset_combo.currentData()
        if not key or key not in COMP_PRESETS:
            return
        spec = COMP_PRESETS[key]
        self.comp_enabled.setChecked(bool(spec["enabled"]))
        self._set_row(self.comp_rows, "threshold", float(spec["threshold"]))
        self._set_row(self.comp_rows, "ratio", float(spec["ratio"]))
        self._set_row(self.comp_rows, "attack_ms", float(spec["attack"]) * 1000.0)
        self._set_row(self.comp_rows, "release_ms", float(spec["release"]) * 1000.0)
        self._set_row(self.comp_rows, "makeup", float(spec["makeup"]))

    def _set_row(self, table, key: str, value: float) -> None:
        slider, spin = table[key]
        lo, hi, step = self._meta[key]
        value = max(lo, min(hi, float(value)))
        slider.blockSignals(True)
        spin.blockSignals(True)
        spin.setValue(value)
        slider.setValue(int(round((value - lo) / step)))
        slider.blockSignals(False)
        spin.blockSignals(False)

    def _on_slider(self, key: str, pos: int) -> None:
        lo, _hi, step = self._meta[key]
        value = round(lo + pos * step, 4)
        table = self.eq_rows if key in self.eq_rows else self.comp_rows
        _slider, spin = table[key]
        self._reset_preset_combos()
        spin.blockSignals(True)
        spin.setValue(value)
        spin.blockSignals(False)

    def _on_spin(self, key: str, value: float) -> None:
        lo, _hi, step = self._meta[key]
        table = self.eq_rows if key in self.eq_rows else self.comp_rows
        slider, _spin = table[key]
        self._reset_preset_combos()
        slider.blockSignals(True)
        slider.setValue(int(round((value - lo) / step)))
        slider.blockSignals(False)

    def _load_values(self) -> None:
        eq = self.track.eq
        comp = self.track.comp
        for combo in (self.eq_preset_combo, self.comp_preset_combo):
            combo.blockSignals(True)
            combo.setCurrentIndex(0)
            combo.blockSignals(False)
        self.eq_enabled.setChecked(bool(eq.enabled))
        for key in _EQ_FIELDS:
            self._set_row(self.eq_rows, key, getattr(eq, key))
        self.comp_enabled.setChecked(bool(comp.enabled))
        self._set_row(self.comp_rows, "threshold", comp.threshold)
        self._set_row(self.comp_rows, "ratio", comp.ratio)
        self._set_row(self.comp_rows, "attack_ms", comp.attack * 1000.0)
        self._set_row(self.comp_rows, "release_ms", comp.release * 1000.0)
        self._set_row(self.comp_rows, "makeup", comp.makeup)
        self.sidechain_combo.blockSignals(True)
        sc_idx = self.sidechain_combo.findData(getattr(comp, "sidechain", "") or "")
        self.sidechain_combo.setCurrentIndex(sc_idx if sc_idx >= 0 else 0)
        self.sidechain_combo.blockSignals(False)
        self.sidechain_hp_spin.blockSignals(True)
        self.sidechain_hp_spin.setValue(float(getattr(comp, "sidechain_hp", 0.0)))
        self.sidechain_hp_spin.blockSignals(False)

    def reset(self) -> None:
        eq = EQSettings()
        comp = CompSettings()
        for combo in (self.eq_preset_combo, self.comp_preset_combo):
            combo.blockSignals(True)
            combo.setCurrentIndex(0)
            combo.blockSignals(False)
        self.eq_enabled.setChecked(False)
        for key in _EQ_FIELDS:
            self._set_row(self.eq_rows, key, getattr(eq, key))
        self.comp_enabled.setChecked(False)
        self._set_row(self.comp_rows, "threshold", comp.threshold)
        self._set_row(self.comp_rows, "ratio", comp.ratio)
        self._set_row(self.comp_rows, "attack_ms", comp.attack * 1000.0)
        self._set_row(self.comp_rows, "release_ms", comp.release * 1000.0)
        self._set_row(self.comp_rows, "makeup", comp.makeup)
        self.sidechain_combo.blockSignals(True)
        self.sidechain_combo.setCurrentIndex(0)
        self.sidechain_combo.blockSignals(False)
        self.sidechain_hp_spin.blockSignals(True)
        self.sidechain_hp_spin.setValue(0.0)
        self.sidechain_hp_spin.blockSignals(False)

    def values(self) -> tuple[EQSettings, CompSettings]:
        def val(table, key: str) -> float:
            return round(float(table[key][1].value()), 4)

        eq = EQSettings(
            enabled=self.eq_enabled.isChecked(),
            low_gain=val(self.eq_rows, "low_gain"),
            low_freq=val(self.eq_rows, "low_freq"),
            mid_gain=val(self.eq_rows, "mid_gain"),
            mid_freq=val(self.eq_rows, "mid_freq"),
            mid_q=val(self.eq_rows, "mid_q"),
            high_gain=val(self.eq_rows, "high_gain"),
            high_freq=val(self.eq_rows, "high_freq"),
        )
        hp = round(float(self.sidechain_hp_spin.value()), 1)
        if 0.0 < hp < SIDECHAIN_HP_MIN:
            hp = SIDECHAIN_HP_MIN
        comp = CompSettings(
            enabled=self.comp_enabled.isChecked(),
            threshold=val(self.comp_rows, "threshold"),
            ratio=val(self.comp_rows, "ratio"),
            attack=round(val(self.comp_rows, "attack_ms") / 1000.0, 4),
            release=round(val(self.comp_rows, "release_ms") / 1000.0, 4),
            makeup=val(self.comp_rows, "makeup"),
            sidechain=self.sidechain_combo.currentData() or "",
            sidechain_hp=hp,
        )
        return eq, comp
