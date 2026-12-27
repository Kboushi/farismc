"""插件管理窗口（v1.0 FR-X1）：扫描系统 AU / VST3 插件，启用、停用或卸载（仅从 FarisMC 列表移除）。"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import plugins
from ..i18n import t


class PluginManagerDialog(QDialog):
    changed = Signal()

    def __init__(self, parent: QWidget | None = None, *, enabled: bool = True) -> None:
        super().__init__(parent)
        self.setWindowTitle(t("插件管理"))
        self.setModal(True)
        self.resize(720, 440)
        self._entries: list[dict] = []
        self._loading = False
        self._enabled = bool(enabled)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(8)

        self._summary = QLabel("")
        self._summary.setWordWrap(True)
        root.addWidget(self._summary)

        self.tree = QTreeWidget(self)
        self.tree.setColumnCount(5)
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.SingleSelection)
        self.tree.itemChanged.connect(self._on_item_changed)
        self.tree.currentItemChanged.connect(lambda *_: self._update_buttons())
        root.addWidget(self.tree, 1)

        mid = QHBoxLayout()
        self.refresh_btn = QPushButton(t("重新扫描"))
        self.refresh_btn.clicked.connect(lambda: self.refresh(rescan=True))
        self.show_removed = QCheckBox(t("显示已卸载的插件"))
        self.show_removed.toggled.connect(lambda *_: self._populate())
        mid.addWidget(self.refresh_btn)
        mid.addWidget(self.show_removed)
        mid.addStretch(1)
        root.addLayout(mid)

        bottom = QHBoxLayout()
        self.remove_btn = QPushButton(t("卸载"))
        self.remove_btn.setToolTip(t("仅从 FarisMC 的插件列表中移除，不会删除系统里的插件文件"))
        self.remove_btn.clicked.connect(self._remove_selected)
        self.restore_btn = QPushButton(t("恢复"))
        self.restore_btn.clicked.connect(self._restore_selected)
        self.close_btn = QPushButton(t("关闭"))
        self.close_btn.clicked.connect(self.accept)
        bottom.addWidget(self.remove_btn)
        bottom.addWidget(self.restore_btn)
        bottom.addStretch(1)
        bottom.addWidget(self.close_btn)
        root.addLayout(bottom)

        self._retranslate_headers()
        self.refresh(rescan=False)

    # ------------------------------------------------------------------ 数据
    def refresh(self, *, rescan: bool = True) -> None:
        failed = False
        if not self._enabled:
            self._entries = []
        else:
            try:
                self._entries = list(plugins.scan_plugins(refresh=rescan, probe_vst3=rescan))
            except Exception:
                self._entries = []
                failed = True
        self._populate()
        if failed:
            self._summary.setText(t("插件扫描失败"))
        self._update_buttons()

    def _populate(self) -> None:
        self._loading = True
        try:
            self.tree.clear()
            show_removed = bool(self.show_removed.isChecked())
            visible = [e for e in self._entries if show_removed or not e.get("removed")]
            for entry in visible:
                item = QTreeWidgetItem(self.tree)
                item.setData(0, Qt.ItemDataRole.UserRole, entry["id"])
                removed = bool(entry.get("removed"))
                disabled = bool(entry.get("disabled"))
                if removed:
                    status = t("已卸载")
                elif disabled:
                    status = t("已停用")
                else:
                    status = t("已启用")
                if entry.get("error"):
                    status = t("加载失败")
                name = str(entry.get("name") or entry["id"])
                item.setText(0, name)
                item.setText(1, t("乐器") if entry.get("kind") == "instrument" else t("效果"))
                item.setText(2, str(entry.get("format", "")).upper())
                detail = str(entry.get("manufacturer") or entry.get("path") or "")
                item.setText(3, detail)
                item.setText(4, status)
                tip = str(entry.get("error") or entry.get("path") or entry["id"])
                for col in range(5):
                    item.setToolTip(col, tip)
                if removed:
                    item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                else:
                    item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
                    item.setCheckState(0, Qt.CheckState.Unchecked if disabled else Qt.CheckState.Checked)
            total = len(visible)
            active = sum(1 for e in visible if e.get("enabled"))
            if self._enabled:
                self._summary.setText(t(
                    "共 {total} 个插件，已启用 {active} 个。勾选启用 / 取消勾选停用；插件在隔离的子进程中运行，崩溃不会影响工程。",
                    total=total, active=active,
                ))
            else:
                self._summary.setText(t("插件宿主在当前系统或运行环境下不可用（仅 macOS 支持 AU / VST3 插件宿主）。"))
        finally:
            self._loading = False

    def _entry_by_id(self, plugin_id: str) -> dict | None:
        for entry in self._entries:
            if entry["id"] == plugin_id:
                return entry
        return None

    def _selected_entry(self) -> dict | None:
        item = self.tree.currentItem()
        if item is None:
            return None
        return self._entry_by_id(str(item.data(0, Qt.ItemDataRole.UserRole) or ""))

    def _on_item_changed(self, item: QTreeWidgetItem, column: int) -> None:
        if self._loading or column != 0:
            return
        entry = self._entry_by_id(str(item.data(0, Qt.ItemDataRole.UserRole) or ""))
        if entry is None or entry.get("removed"):
            return
        enabled = item.checkState(0) == Qt.CheckState.Checked
        plugins.set_plugin_enabled(entry["id"], enabled)
        entry["disabled"] = not enabled
        entry["enabled"] = enabled
        self._loading = True
        try:
            item.setText(4, t("已启用") if enabled else t("已停用"))
        finally:
            self._loading = False
        total = sum(1 for e in self._entries if not e.get("removed"))
        active = sum(1 for e in self._entries if e.get("enabled"))
        self._summary.setText(t(
            "共 {total} 个插件，已启用 {active} 个。勾选启用 / 取消勾选停用；插件在隔离的子进程中运行，崩溃不会影响工程。",
            total=total, active=active,
        ))
        self.changed.emit()

    def _remove_selected(self) -> None:
        entry = self._selected_entry()
        if entry is None or entry.get("removed"):
            return
        plugins.remove_plugin(entry["id"])
        entry["removed"] = True
        entry["enabled"] = False
        self._populate()
        self._update_buttons()
        self.changed.emit()

    def _restore_selected(self) -> None:
        entry = self._selected_entry()
        if entry is None or not entry.get("removed"):
            return
        plugins.restore_plugin(entry["id"])
        entry["removed"] = False
        entry["enabled"] = not entry.get("disabled")
        self._populate()
        self._update_buttons()
        self.changed.emit()

    def _update_buttons(self) -> None:
        entry = self._selected_entry()
        self.remove_btn.setEnabled(entry is not None and not entry.get("removed"))
        self.restore_btn.setEnabled(entry is not None and bool(entry.get("removed")))

    # ------------------------------------------------------------------ 语言
    def _retranslate_headers(self) -> None:
        self.tree.setHeaderLabels([t("名称"), t("类型"), t("格式"), t("厂商 / 路径"), t("状态")])

    def retranslate(self) -> None:
        self.setWindowTitle(t("插件管理"))
        self._retranslate_headers()
        self.refresh_btn.setText(t("重新扫描"))
        self.show_removed.setText(t("显示已卸载的插件"))
        self.remove_btn.setText(t("卸载"))
        self.restore_btn.setText(t("恢复"))
        self.close_btn.setText(t("关闭"))
        self._populate()
