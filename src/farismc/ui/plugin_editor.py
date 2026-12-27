"""插件参数编辑窗口（v1.0 FR-X1）：暴露 AU / VST3 参数，支持预设保存、调用与删除。"""
from __future__ import annotations

import math

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QDoubleSpinBox,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .. import plugins
from ..i18n import t
from .widgets import ComboBox


def _param_decimals(lo: float, hi: float) -> int:
    span = max(1e-9, float(hi) - float(lo))
    if span >= 1000.0:
        return 1
    if span >= 20.0:
        return 2
    if span >= 1.0:
        return 3
    return 4


class PluginEditorDialog(QDialog):
    """参数编辑；参数变化时实时发出 paramsChanged（由主窗口更新模型并重渲染）。"""

    paramsChanged = Signal(dict)

    def __init__(self, slot, params: list[dict], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.slot = slot
        self._params = [p for p in (params or []) if isinstance(p, dict)]
        self._loading = False
        self._spins: dict[str, QDoubleSpinBox] = {}
        self._defaults: dict[str, float] = {}
        self._labels: dict[str, QLabel] = {}

        self.resize(460, 480)
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(8)

        self._title = QLabel()
        self._title.setStyleSheet("font-weight: 600;")
        root.addWidget(self._title)

        preset_row = QHBoxLayout()
        self._preset_label = QLabel(t("预设"))
        self.preset_combo = ComboBox(self)
        self.preset_combo.setMinimumWidth(160)
        self.preset_combo.activated.connect(self._on_preset_selected)
        self.save_preset_btn = QPushButton(t("保存预设…"))
        self.save_preset_btn.clicked.connect(self._save_preset)
        self.delete_preset_btn = QPushButton(t("删除预设"))
        self.delete_preset_btn.clicked.connect(self._delete_preset)
        preset_row.addWidget(self._preset_label)
        preset_row.addWidget(self.preset_combo, 1)
        preset_row.addWidget(self.save_preset_btn)
        preset_row.addWidget(self.delete_preset_btn)
        root.addLayout(preset_row)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        content = QWidget(scroll)
        scroll.setWidget(content)
        grid = QGridLayout(content)
        grid.setContentsMargins(2, 2, 8, 2)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(5)
        for row, param in enumerate(self._params):
            pid = str(param.get("id"))
            lo = float(param.get("min", 0.0))
            hi = float(param.get("max", 1.0))
            if not math.isfinite(lo) or not math.isfinite(hi) or hi <= lo:
                lo, hi = 0.0, 1.0
            try:
                default = float(param.get("default", lo))
            except (TypeError, ValueError):
                default = lo
            if not math.isfinite(default):
                default = lo
            default = max(lo, min(hi, default))
            self._defaults[pid] = default
            decimals = _param_decimals(lo, hi)
            spin = QDoubleSpinBox(self)
            spin.setRange(lo, hi)
            spin.setDecimals(decimals)
            spin.setSingleStep(max(10.0 ** (-decimals), (hi - lo) / 200.0))
            spin.setKeyboardTracking(False)
            spin.setMinimumWidth(120)
            flags = int(param.get("flags") or 0)
            # AU 参数含 IsWritable 位（1<<31）且未置位时只读；VST3 的 flags 为 0 视为可写
            if flags and not (flags & 0x80000000):
                spin.setEnabled(False)
            try:
                current = float((slot.params or {}).get(pid, param.get("value", default)))
            except (TypeError, ValueError):
                current = default
            if not math.isfinite(current):
                current = default
            spin.setValue(max(lo, min(hi, current)))
            spin.valueChanged.connect(lambda _v, p=pid: self._on_spin_changed(p))
            label = QLabel(str(param.get("name") or pid))
            label.setToolTip(str(param.get("name") or pid))
            grid.addWidget(label, row, 0)
            grid.addWidget(spin, row, 1)
            self._spins[pid] = spin
            self._labels[pid] = label
        if not self._params:
            self.empty_label = QLabel(t("该插件没有可编辑的参数"))
            self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            grid.addWidget(self.empty_label, 0, 0, 1, 2)
        grid.setRowStretch(len(self._params) + 1, 1)
        root.addWidget(scroll, 1)

        bottom = QHBoxLayout()
        self.reset_btn = QPushButton(t("恢复默认值"))
        self.reset_btn.clicked.connect(self._reset_defaults)
        self.reset_btn.setEnabled(bool(self._params))
        self.close_btn = QPushButton(t("关闭"))
        self.close_btn.clicked.connect(self.accept)
        bottom.addWidget(self.reset_btn)
        bottom.addStretch(1)
        bottom.addWidget(self.close_btn)
        root.addLayout(bottom)

        self._reload_presets()
        self._retranslate_texts()

    # ------------------------------------------------------------------ 参数
    def current_params(self) -> dict[str, float]:
        return {pid: round(float(spin.value()), 6) for pid, spin in self._spins.items()}

    def set_params(self, params: dict, *, emit: bool = True) -> None:
        self._loading = True
        try:
            for pid, spin in self._spins.items():
                if pid in params:
                    try:
                        value = float(params[pid])
                    except (TypeError, ValueError):
                        continue
                    if math.isfinite(value):
                        spin.setValue(max(spin.minimum(), min(spin.maximum(), value)))
        finally:
            self._loading = False
        if emit:
            self.paramsChanged.emit(self.current_params())

    def _on_spin_changed(self, _pid: str) -> None:
        if self._loading:
            return
        if self.preset_combo.count() > 0 and self.preset_combo.currentIndex() > 0:
            self.preset_combo.setCurrentIndex(0)
        self.paramsChanged.emit(self.current_params())

    def _reset_defaults(self) -> None:
        self.set_params(self._defaults)

    # ------------------------------------------------------------------ 预设
    def _reload_presets(self, select: str = "") -> None:
        self._loading = True
        try:
            self.preset_combo.clear()
            self.preset_combo.addItem(t("— 自定义 —"), "")
            presets = plugins.list_presets(self.slot.plugin_id)
            for name in sorted(presets):
                self.preset_combo.addItem(name, name)
            if select:
                idx = self.preset_combo.findData(select)
                if idx >= 0:
                    self.preset_combo.setCurrentIndex(idx)
            else:
                self.preset_combo.setCurrentIndex(0)
        finally:
            self._loading = False
        self.delete_preset_btn.setEnabled(bool(self.preset_combo.currentData()))

    def _on_preset_selected(self, index: int) -> None:
        if self._loading:
            return
        name = str(self.preset_combo.itemData(index) or "")
        self.delete_preset_btn.setEnabled(bool(name))
        if not name:
            return
        stored = plugins.list_presets(self.slot.plugin_id).get(name)
        if stored:
            self.set_params(stored)

    def _save_preset(self) -> None:
        current_name = str(self.preset_combo.currentData() or "")
        name, ok = QInputDialog.getText(self, t("保存预设"), t("预设名称："), text=current_name)
        if not ok:
            return
        name = " ".join(str(name or "").split())
        if not name:
            return
        if plugins.save_preset(self.slot.plugin_id, name, self.current_params()):
            self._reload_presets(select=name)
        else:
            self._set_hint(t("无法保存预设：参数为空或名称无效"))

    def _delete_preset(self) -> None:
        name = str(self.preset_combo.currentData() or "")
        if not name:
            return
        if plugins.delete_preset(self.slot.plugin_id, name):
            self._reload_presets()

    def _set_hint(self, text: str) -> None:
        self._title.setText(text)

    # ------------------------------------------------------------------ 语言
    def _retranslate_texts(self) -> None:
        name = getattr(self.slot, "name", "") or self.slot.plugin_id
        kind = t("乐器") if getattr(self.slot, "kind", "effect") == "instrument" else t("效果")
        fmt = str(getattr(self.slot, "format", "au")).upper()
        self.setWindowTitle(f"{t('插件参数')} — {name}")
        self._title.setText(f"{name}  ·  {kind}  ·  {fmt}")
        self._preset_label.setText(t("预设"))
        self.save_preset_btn.setText(t("保存预设…"))
        self.delete_preset_btn.setText(t("删除预设"))
        self.reset_btn.setText(t("恢复默认值"))
        self.close_btn.setText(t("关闭"))
        if self.preset_combo.count() > 0:
            self.preset_combo.setItemText(0, t("— 自定义 —"))
        if hasattr(self, "empty_label"):
            self.empty_label.setText(t("该插件没有可编辑的参数"))

    def retranslate(self) -> None:
        self._retranslate_texts()
