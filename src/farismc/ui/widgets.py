"""共享基础控件。"""
from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QLineF, QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..i18n import t
from ..model import instrument_categories
from . import theme


class ComboBox(QComboBox):
    """下拉框。

    macOS 的菜单式弹窗宽度按控件宽度计算（还会扣除下拉箭头宽度），选项文字较长时会
    被截断；弹出前按所有选项的文字宽度补足弹窗最小宽度。
    """

    _POPUP_EXTRA_WIDTH = 44  # 勾选标记列与左右内边距

    def showPopup(self) -> None:
        self._fit_popup_width()
        super().showPopup()

    def _fit_popup_width(self) -> None:
        metrics = self.fontMetrics()
        text_width = 0
        for index in range(self.count()):
            text_width = max(text_width, metrics.horizontalAdvance(self.itemText(index)))
        self.view().setMinimumWidth(max(self.width(), text_width + self._POPUP_EXTRA_WIDTH))


class ShortcutSpinBox(QSpinBox):
    """数值输入框：编辑时独占回车键，避免被窗口级快捷键（如「回到起点」）拦截。"""

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.ShortcutOverride and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.accept()
            return True
        return super().event(event)


class _InstrumentPopup(QFrame):
    """按分类折叠的乐器选择弹层：同时只展开一个分类（手风琴），避免一次列出全部音色。"""

    def __init__(self, combo: "InstrumentComboBox") -> None:
        super().__init__(None, Qt.WindowType.Popup)
        self._combo = combo
        self._groups: list[tuple[str, str, list[tuple[int, str, str]]]] = []
        self._expanded: str | None = None
        self._selected_key = ""
        self._row_buttons: list[QPushButton] = []
        self._active = -1
        self.category_buttons: dict[str, QPushButton] = {}
        self.item_buttons: dict[str, QPushButton] = {}
        self.setObjectName("instrumentPickerPopup")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.scroll = QScrollArea(self)
        self.scroll.setObjectName("instrumentPickerScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(self.scroll)
        self._content = QWidget()
        self._content.setObjectName("instrumentPickerContent")
        self._vbox = QVBoxLayout(self._content)
        self._vbox.setContentsMargins(4, 4, 4, 4)
        self._vbox.setSpacing(1)
        self.scroll.setWidget(self._content)
        self.setStyleSheet(self._qss())

    def _qss(self) -> str:
        rtl = self.layoutDirection() == Qt.LayoutDirection.RightToLeft
        align = "right" if rtl else "left"
        item_pad = "padding: 4px 22px 4px 8px;" if rtl else "padding: 4px 8px 4px 22px;"
        return f"""
        #instrumentPickerPopup {{ background: {theme.PANEL_BG}; border: 1px solid {theme.TRACK_BORDER}; }}
        #instrumentPickerPopup #instrumentPickerScroll, #instrumentPickerPopup #instrumentPickerContent {{
            background: transparent; border: 0;
        }}
        QPushButton#instrumentCategory {{
            text-align: {align}; background: transparent; border: 0; border-radius: 4px;
            padding: 5px 8px; color: {theme.TEXT_DIM}; font-size: 11px; font-weight: bold;
        }}
        QPushButton#instrumentCategory:hover {{ background: {theme.TOOLBAR_HOVER_BG}; color: {theme.TEXT_STRONG}; }}
        QPushButton#instrumentCategory[expanded="true"] {{ color: {theme.TEXT_STRONG}; }}
        QPushButton#instrumentCategory[active="true"] {{
            background: {theme.TOOLBAR_HOVER_BG}; color: {theme.TEXT_STRONG};
        }}
        QPushButton#instrumentItem {{
            text-align: {align}; background: transparent; border: 0; border-radius: 4px;
            {item_pad} color: {theme.TEXT_STRONG}; font-size: 12px;
        }}
        QPushButton#instrumentItem[selected="true"] {{ color: {theme.ACCENT}; font-weight: bold; }}
        QPushButton#instrumentItem:hover, QPushButton#instrumentItem[active="true"] {{
            background: {theme.ACCENT}; color: #ffffff;
        }}
        """

    def populate(self, groups: list[tuple[str, str, list[tuple[int, str, str]]]], expanded: str | None,
                 selected_key: str) -> None:
        self._groups = groups
        self._selected_key = selected_key
        valid = {cat_key for cat_key, _label, _entries in groups}
        self._expanded = expanded if expanded in valid else (groups[0][0] if groups else None)
        self._rebuild()

    def _clear(self) -> None:
        while self._vbox.count():
            item = self._vbox.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.category_buttons = {}
        self.item_buttons = {}
        self._row_buttons = []
        self._active = -1

    def _rebuild(self) -> None:
        self._clear()
        for gi, (cat_key, cat_label, entries) in enumerate(self._groups):
            if gi:
                self._vbox.addSpacing(2)
            expanded = cat_key == self._expanded
            arrow = "▾" if expanded else "▸"
            header = QPushButton(f"{arrow} {cat_label}  ·  {len(entries)}")
            header.setObjectName("instrumentCategory")
            header.setProperty("categoryKey", cat_key)
            header.setProperty("expanded", expanded)
            header.setProperty("active", False)
            header.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            header.setCursor(Qt.CursorShape.PointingHandCursor)
            header.clicked.connect(lambda _checked=False, k=cat_key: self._toggle(k))
            self._vbox.addWidget(header)
            self.category_buttons[cat_key] = header
            self._row_buttons.append(header)
            if not expanded:
                continue
            for _idx, key, label in entries:
                selected = key == self._selected_key
                btn = QPushButton(("✓  " if selected else "") + label)
                btn.setObjectName("instrumentItem")
                btn.setProperty("instrumentKey", key)
                btn.setProperty("selected", selected)
                btn.setProperty("active", False)
                btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.clicked.connect(lambda _checked=False, k=key: self._choose(k))
                self._vbox.addWidget(btn)
                self.item_buttons[key] = btn
                self._row_buttons.append(btn)
        self._vbox.addStretch(1)
        current_btn = self.item_buttons.get(self._selected_key)
        if current_btn is not None:
            self._active = self._row_buttons.index(current_btn)
            self._set_active_style(self._active, True)

    @staticmethod
    def _repolish(btn: QPushButton) -> None:
        style = btn.style()
        if style is not None:
            style.unpolish(btn)
            style.polish(btn)
        btn.update()

    def _set_active_style(self, index: int, on: bool) -> None:
        if 0 <= index < len(self._row_buttons):
            btn = self._row_buttons[index]
            if btn.property("active") != on:
                btn.setProperty("active", on)
                self._repolish(btn)

    def _move_active(self, delta: int) -> None:
        if not self._row_buttons:
            return
        self._set_active_style(self._active, False)
        if self._active < 0:
            self._active = 0 if delta > 0 else len(self._row_buttons) - 1
        else:
            self._active = (self._active + delta) % len(self._row_buttons)
        self._set_active_style(self._active, True)
        self.scroll.ensureWidgetVisible(self._row_buttons[self._active])

    def _toggle(self, cat_key: str) -> None:
        self._expanded = None if self._expanded == cat_key else cat_key
        self._rebuild()
        self.relayout()
        self.place_below()
        self.setFocus(Qt.FocusReason.PopupFocusReason)

    def _choose(self, key: str) -> None:
        combo = self._combo
        idx = combo.findData(key)
        combo.hidePopup()
        if idx >= 0:
            combo.setCurrentIndex(idx)

    def relayout(self) -> None:
        metrics = self.fontMetrics()
        text_w = 0
        for _cat_key, cat_label, entries in self._groups:
            text_w = max(text_w, metrics.horizontalAdvance(f"▾ {cat_label}  ·  {len(entries)}") + 24)
            for _idx, _key, label in entries:
                text_w = max(text_w, metrics.horizontalAdvance(label) + 48)
        width = max(self._combo.width(), text_w, 198)
        width = min(width, 360)
        self._vbox.activate()
        height = 8  # 上下边距各 4px
        for btn in self._row_buttons:
            height += btn.sizeHint().height()
        rows = len(self._row_buttons)
        cats = len(self.category_buttons)
        height += max(0, rows - 1) * self._vbox.spacing() + max(0, cats - 1) * 2
        height = min(max(height, 40), 460)
        self.setFixedSize(width + 2, height + 2)

    def place_below(self) -> None:
        combo = self._combo
        pos = combo.mapToGlobal(QPoint(0, combo.height() + 2))
        screen = combo.screen() or QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            if pos.x() + self.width() > avail.right() + 1:
                pos.setX(max(avail.left(), avail.right() - self.width() + 1))
            if pos.y() + self.height() > avail.bottom() + 1:
                above = combo.mapToGlobal(QPoint(0, 0)).y() - self.height() - 2
                pos.setY(max(avail.top(), above))
        self.move(pos)

    # ---------------- 事件 ----------------
    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self._combo.hidePopup()
        elif key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self._move_active(-1 if key == Qt.Key.Key_Up else 1)
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if 0 <= self._active < len(self._row_buttons):
                self._row_buttons[self._active].click()
        else:
            super().keyPressEvent(event)

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._combo._on_popup_hidden(self)


class InstrumentComboBox(ComboBox):
    """乐器选择下拉框：弹层按分类折叠展开，界面只显示当前分类与分类标题。

    仍然是普通 QComboBox：count / itemData / findData / currentData / setCurrentIndex 行为不变，
    已保存工程、扩展音色与测试代码无需改动。
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._popup: _InstrumentPopup | None = None
        self._expanded_category: str | None = None

    def grouped_items(self) -> list[tuple[str, str, list[tuple[int, str, str]]]]:
        """按分类分组的当前下拉项：[(分类键, 分类译文, [(下标, 乐器键, 显示名), ...]), ...]。"""
        groups: list[tuple[str, str, list[tuple[int, str, str]]]] = []
        for cat_key, cat_label, choices in instrument_categories():
            entries: list[tuple[int, str, str]] = []
            for key, _label in choices:
                idx = self.findData(key)
                if idx >= 0:
                    entries.append((idx, key, self.itemText(idx)))
            if entries:
                groups.append((cat_key, t(cat_label), entries))
        return groups

    def showPopup(self) -> None:
        if not self.isEnabled():
            return
        self.hidePopup()
        groups = self.grouped_items()
        if not groups:
            return
        current = self.currentData()
        current_key = str(current) if current is not None else ""
        current_cat = None
        for cat_key, _cat_label, entries in groups:
            if any(key == current_key for _idx, key, _label in entries):
                current_cat = cat_key
                break
        self._expanded_category = current_cat or groups[0][0]
        popup = _InstrumentPopup(self)
        self._popup = popup
        popup.populate(groups, self._expanded_category, current_key)
        popup.relayout()
        popup.place_below()
        popup.show()
        popup.raise_()
        popup.setFocus(Qt.FocusReason.PopupFocusReason)

    def hidePopup(self) -> None:
        popup = self._popup
        self._popup = None
        if popup is not None:
            popup.hide()
            popup.deleteLater()
        super().hidePopup()

    def _on_popup_hidden(self, popup: _InstrumentPopup) -> None:
        if popup is self._popup:
            self._popup = None
        popup.deleteLater()


class RotaryKnob(QWidget):
    """旋钮：上下拖动 / 滚轮 / 方向键调整数值，双击恢复默认值。"""

    valueChanged = Signal(float)

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        minimum: float = 0.0,
        maximum: float = 100.0,
        value: float = 0.0,
        step: float = 1.0,
        decimals: int = 0,
        suffix: str = "",
    ) -> None:
        super().__init__(parent)
        self._min = float(minimum)
        self._max = float(maximum) if float(maximum) > float(minimum) else float(minimum) + 1.0
        self._step = max(1e-9, abs(float(step)))
        self._decimals = max(0, int(decimals))
        self._suffix = str(suffix)
        self._value = self._quantize(float(value))
        self._default = self._value
        self._drag_y: float | None = None
        self._drag_value = self._value
        self._wheel_accum = 0
        self.setFixedSize(44, 44)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.SizeVerCursor)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:
        return QSize(44, 44)

    def value(self) -> float:
        return self._value

    def minimum(self) -> float:
        return self._min

    def maximum(self) -> float:
        return self._max

    def setRange(self, minimum: float, maximum: float) -> None:
        self._min = float(minimum)
        self._max = float(maximum) if float(maximum) > float(minimum) else float(minimum) + 1.0
        self._default = min(max(self._default, self._min), self._max)
        self._value = self._quantize(self._value)
        self.update()

    def singleStep(self) -> float:
        return self._step

    def setSingleStep(self, step: float) -> None:
        self._step = max(1e-9, abs(float(step)))

    def decimals(self) -> int:
        return self._decimals

    def setDecimals(self, decimals: int) -> None:
        self._decimals = max(0, int(decimals))

    def setSuffix(self, suffix: str) -> None:
        self._suffix = str(suffix)

    def defaultValue(self) -> float:
        return self._default

    def setDefaultValue(self, value: float) -> None:
        self._default = self._quantize(float(value))

    def _quantize(self, value: float) -> float:
        value = min(max(float(value), self._min), self._max)
        return round(value, max(self._decimals, 6))

    def _snap(self, value: float) -> float:
        value = min(max(float(value), self._min), self._max)
        steps = round((value - self._min) / self._step)
        snapped = self._min + steps * self._step
        return self._quantize(snapped)

    def setValue(self, value: float) -> None:
        self.setValueInternal(value, emit=True)

    def setValueInternal(self, value: float, *, emit: bool) -> None:
        quantized = self._quantize(float(value))
        if abs(quantized - self._value) <= 1e-9:
            return
        self._value = quantized
        self.update()
        if emit:
            self.valueChanged.emit(quantized)

    def _fraction(self) -> float:
        span = self._max - self._min
        if span <= 0:
            return 0.0
        return min(max((self._value - self._min) / span, 0.0), 1.0)

    def _format_value(self) -> str:
        text = f"{self._value:.{self._decimals}f}"
        return f"{text}{self._suffix}"

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        enabled = self.isEnabled()
        rect = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        side = min(rect.width(), rect.height())
        cx = rect.center().x()
        cy = rect.center().y()
        radius = side / 2.0 - 3.0
        arc_rect = QRectF(cx - radius, cy - radius, radius * 2.0, radius * 2.0)
        start_deg = 225.0
        span_deg = -270.0
        track_color = QColor(theme.TRACK_BORDER)
        accent = QColor(theme.ACCENT) if enabled else QColor(theme.TEXT_FAINT)
        if self.hasFocus():
            accent = QColor(theme.ACCENT_STRONG) if enabled else accent
        track_pen = QPen(track_color, 3.6)
        track_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(track_pen)
        painter.drawArc(arc_rect, int(round(start_deg * 16)), int(round(span_deg * 16)))
        frac = self._fraction()
        if frac > 0.001:
            value_pen = QPen(accent, 3.6)
            value_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(value_pen)
            painter.drawArc(arc_rect, int(round(start_deg * 16)), int(round(span_deg * frac * 16)))
        body_radius = max(4.0, radius - 6.0)
        body_rect = QRectF(cx - body_radius, cy - body_radius, body_radius * 2.0, body_radius * 2.0)
        painter.setPen(QPen(QColor(theme.ACCENT_BORDER if self.hasFocus() and enabled else theme.TRACK_BORDER), 1.0))
        painter.setBrush(QColor(theme.PANEL_BG))
        painter.drawEllipse(body_rect)
        angle = math.radians(start_deg + span_deg * frac)
        inner = body_radius * 0.18
        outer = body_radius * 0.88
        x1 = cx + math.cos(angle) * inner
        y1 = cy - math.sin(angle) * inner
        x2 = cx + math.cos(angle) * outer
        y2 = cy - math.sin(angle) * outer
        pointer_pen = QPen(accent, 2.4)
        pointer_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pointer_pen)
        painter.drawLine(QLineF(x1, y1, x2, y2))
        painter.end()

    def _apply_drag(self, y: float, modifiers) -> None:
        if self._drag_y is None:
            return
        span = self._max - self._min
        pixels = 620.0 if modifiers & Qt.KeyboardModifier.ShiftModifier else 150.0
        delta = (self._drag_y - y) / pixels * span
        self.setValue(self._snap(self._drag_value + delta))

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self._drag_y = float(event.position().y())
            self._drag_value = self._value
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_y is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self._apply_drag(float(event.position().y()), event.modifiers())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_y = None
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            self.setValue(self._default)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event) -> None:
        if not self.isEnabled():
            event.ignore()
            return
        delta = event.angleDelta().y()
        if not delta:
            event.ignore()
            return
        self._wheel_accum += delta
        steps = int(self._wheel_accum / 120)
        if steps:
            self._wheel_accum -= steps * 120
            mult = 10.0 if event.modifiers() & Qt.KeyboardModifier.ControlModifier else 1.0
            self.setValue(self._snap(self._value + steps * self._step * mult))
        event.accept()

    def keyPressEvent(self, event) -> None:
        if not self.isEnabled():
            super().keyPressEvent(event)
            return
        key = event.key()
        step = self._step * (10.0 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1.0)
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Right):
            self.setValue(self._snap(self._value + step))
        elif key in (Qt.Key.Key_Down, Qt.Key.Key_Left):
            self.setValue(self._snap(self._value - step))
        elif key == Qt.Key.Key_PageUp:
            self.setValue(self._snap(self._value + (self._max - self._min) * 0.1))
        elif key == Qt.Key.Key_PageDown:
            self.setValue(self._snap(self._value - (self._max - self._min) * 0.1))
        elif key == Qt.Key.Key_Home:
            self.setValue(self._min)
        elif key == Qt.Key.Key_End:
            self.setValue(self._max)
        else:
            super().keyPressEvent(event)
            return
        event.accept()
