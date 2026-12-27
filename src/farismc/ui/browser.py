"""素材库面板（v1.0 FR-X2）：分类浏览、搜索、试听、拖入轨道 / 编排视图、模板新建工程。"""
from __future__ import annotations

import json

from PySide6.QtCore import QMimeData, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .. import library
from . import icons, theme
from .widgets import ComboBox
from ..i18n import t


def mime_ids(mime: QMimeData) -> list[str]:
    if mime is None or not mime.hasFormat(library.LIBRARY_MIME):
        return []
    try:
        raw = bytes(mime.data(library.LIBRARY_MIME)).decode("utf-8", "ignore")
        data = json.loads(raw)
    except Exception:
        return []
    if not isinstance(data, list):
        return []
    return [str(x) for x in data if isinstance(x, (str, int))][:8]


def accept_library_drag(event) -> bool:
    if event.mimeData() is not None and event.mimeData().hasFormat(library.LIBRARY_MIME):
        event.acceptProposedAction()
        return True
    return False


def _item_icon_name(item: dict) -> str:
    kind = item.get("kind")
    if kind == "drum":
        return "drum"
    if kind == "audio":
        return "file-audio"
    if kind == "project":
        if item.get("category") == "templates":
            return "layout-grid"
        return "folder-open"
    if kind == "midi" and not item.get("builtin"):
        return "file-music"
    return "music"


class _AssetList(QListWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setAlternatingRowColors(True)
        self.setIconSize(QSize(16, 16))
        self.setMinimumHeight(120)

    def mimeTypes(self) -> list[str]:
        return [library.LIBRARY_MIME]

    def mimeData(self, items) -> QMimeData:
        md = QMimeData()
        ids = [str(it.data(Qt.ItemDataRole.UserRole) or "") for it in items if it is not None]
        ids = [i for i in ids if i]
        md.setData(library.LIBRARY_MIME, json.dumps(ids).encode("utf-8"))
        if ids:
            md.setText(ids[0])
        return md


class AssetBrowserPanel(QWidget):
    previewRequested = Signal(dict)
    stopPreviewRequested = Signal()
    insertRequested = Signal(dict)
    templateRequested = Signal(dict)
    importRequested = Signal()
    openFolderRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("assetBrowser")
        self._items_by_id: dict[str, dict] = {}
        self._preview_item_id: str | None = None
        self._loading = False

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        self.search_edit = QLineEdit()
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(lambda *_: self.refresh())
        root.addWidget(self.search_edit)

        self.category_combo = ComboBox()
        self.category_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.category_combo.currentIndexChanged.connect(lambda *_: self.refresh())
        root.addWidget(self.category_combo)

        self.item_list = _AssetList()
        self.item_list.currentItemChanged.connect(lambda *_: self._on_selection_changed())
        self.item_list.itemDoubleClicked.connect(lambda *_: self._activate_current())
        root.addWidget(self.item_list, 1)

        self.detail_label = QLabel("")
        self.detail_label.setWordWrap(True)
        self.detail_label.setMinimumHeight(30)
        root.addWidget(self.detail_label)

        self.preview_btn = QPushButton()
        self.insert_btn = QPushButton()
        self.template_btn = QPushButton()
        self.import_btn = QPushButton()
        self.folder_btn = QPushButton()

        row1 = QHBoxLayout()
        row1.setSpacing(6)
        self.preview_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.preview_btn.clicked.connect(self._on_preview_clicked)
        self.insert_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.insert_btn.clicked.connect(self._emit_insert)
        row1.addWidget(self.preview_btn, 1)
        row1.addWidget(self.insert_btn, 1)
        root.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        self.template_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.template_btn.clicked.connect(self._emit_template)
        row2.addWidget(self.template_btn)
        root.addLayout(row2)

        row3 = QHBoxLayout()
        row3.setSpacing(6)
        self.import_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.import_btn.clicked.connect(self.importRequested.emit)
        self.folder_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.folder_btn.clicked.connect(self.openFolderRequested.emit)
        row3.addWidget(self.import_btn, 1)
        row3.addWidget(self.folder_btn, 1)
        root.addLayout(row3)

        for btn in (self.preview_btn, self.insert_btn, self.template_btn, self.import_btn, self.folder_btn):
            btn.setMinimumHeight(30)
            btn.setIconSize(QSize(14, 14))

        self._fill_categories()
        self.retranslate()
        self.refresh_theme()
        self.refresh_icons()
        self.refresh()

    # ------------------------------------------------------------------ 数据
    def _fill_categories(self) -> None:
        current = self.category_combo.currentData() if self.category_combo.count() else ""
        self._loading = True
        try:
            self.category_combo.clear()
            self.category_combo.addItem(t("全部"), "")
            for key, label in library.category_labels():
                self.category_combo.addItem(label, key)
            idx = self.category_combo.findData(current) if current else 0
            self.category_combo.setCurrentIndex(max(0, idx))
        finally:
            self._loading = False

    def current_category(self) -> str:
        return str(self.category_combo.currentData() or "")

    def set_category(self, key: str) -> None:
        idx = self.category_combo.findData(key)
        if idx >= 0:
            self.category_combo.setCurrentIndex(idx)

    def refresh(self, select_id: str | None = None) -> None:
        if self._loading:
            return
        keep = select_id
        if keep is None:
            cur = self.item_list.currentItem()
            if cur is not None:
                keep = str(cur.data(Qt.ItemDataRole.UserRole) or "")
        category = self.current_category() or None
        query = self.search_edit.text().strip()
        try:
            items = library.list_items(category, query)
        except Exception:
            items = []
        self._loading = True
        try:
            self.item_list.clear()
            self._items_by_id = {}
            for item in items:
                self._items_by_id[item["id"]] = item
                row = QListWidgetItem(item.get("name", item["id"]))
                row.setData(Qt.ItemDataRole.UserRole, item["id"])
                row.setToolTip(f"{item.get('name', '')}\n{library.item_summary(item)}")
                row.setIcon(icons.icon(_item_icon_name(item), color=theme.TEXT_DIM, size=16))
                self.item_list.addItem(row)
                if keep and item["id"] == keep:
                    self.item_list.setCurrentItem(row)
            if self.item_list.currentItem() is None and self.item_list.count() > 0:
                self.item_list.setCurrentRow(0)
        finally:
            self._loading = False
        self._on_selection_changed()

    def current_item(self) -> dict | None:
        row = self.item_list.currentItem()
        if row is None:
            return None
        return self._items_by_id.get(str(row.data(Qt.ItemDataRole.UserRole) or ""))

    def select_item(self, item_id: str) -> bool:
        for i in range(self.item_list.count()):
            row = self.item_list.item(i)
            if str(row.data(Qt.ItemDataRole.UserRole) or "") == item_id:
                self.item_list.setCurrentRow(i)
                return True
        return False

    def _is_template(self, item: dict | None) -> bool:
        if item is None:
            return False
        return item.get("category") == "templates" or item.get("kind") == "project"

    def _on_selection_changed(self) -> None:
        item = self.current_item()
        has = item is not None
        is_tpl = self._is_template(item)
        self.insert_btn.setEnabled(has and not is_tpl)
        self.template_btn.setEnabled(is_tpl)
        self.preview_btn.setEnabled(has)
        self.detail_label.setText(library.item_summary(item) if has else "")
        self._update_preview_button()

    def _update_preview_button(self) -> None:
        item = self.current_item()
        playing_this = item is not None and self._preview_item_id == item.get("id")
        self.preview_btn.setText(t("停止") if playing_this else t("试听"))
        self.preview_btn.setIcon(icons.icon("square" if playing_this else "volume-2", size=14))

    def set_previewing(self, item_id: str | None) -> None:
        self._preview_item_id = item_id
        self._update_preview_button()

    def _on_preview_clicked(self) -> None:
        item = self.current_item()
        if item is None:
            return
        if self._preview_item_id == item.get("id"):
            self.set_previewing(None)
            self.stopPreviewRequested.emit()
        else:
            self.previewRequested.emit(item)

    def _emit_insert(self) -> None:
        item = self.current_item()
        if item is not None:
            self.insertRequested.emit(item)

    def _emit_template(self) -> None:
        item = self.current_item()
        if self._is_template(item):
            self.templateRequested.emit(item)

    def _activate_current(self) -> None:
        item = self.current_item()
        if item is None:
            return
        if self._is_template(item):
            self.templateRequested.emit(item)
        else:
            self.insertRequested.emit(item)

    # ------------------------------------------------------------------ 样式 / 语言
    def refresh_theme(self) -> None:
        self.detail_label.setStyleSheet(f"color:{theme.TEXT_DIM}; font-size:11px;")

    def refresh_icons(self) -> None:
        self.preview_btn.setIcon(icons.icon("square" if self._preview_item_id else "volume-2", size=14))
        self.insert_btn.setIcon(icons.icon("plus", size=14))
        self.template_btn.setIcon(icons.icon("file-plus", size=14))
        self.import_btn.setIcon(icons.icon("file-input", size=14))
        self.folder_btn.setIcon(icons.icon("folder-open", size=14))
        for i in range(self.item_list.count()):
            row = self.item_list.item(i)
            item = self._items_by_id.get(str(row.data(Qt.ItemDataRole.UserRole) or ""))
            if item is not None:
                row.setIcon(icons.icon(_item_icon_name(item), color=theme.TEXT_DIM, size=16))

    def retranslate(self) -> None:
        self.search_edit.setPlaceholderText(t("搜索素材…"))
        self.search_edit.setToolTip(t("按名称搜索内置与用户素材"))
        self.category_combo.setToolTip(t("按分类筛选素材"))
        self.preview_btn.setText(t("停止") if self._preview_item_id else t("试听"))
        self.preview_btn.setToolTip(t("试听所选素材（独立播放，不打断工程播放）"))
        self.insert_btn.setText(t("插入"))
        self.insert_btn.setToolTip(t("把所选素材插入当前轨道（拖到轨道 / 编排视图 / 钢琴卷帘 / 鼓机同样可插入）"))
        self.template_btn.setText(t("从模板新建"))
        self.template_btn.setToolTip(t("用所选模板新建工程"))
        self.import_btn.setText(t("导入"))
        self.import_btn.setToolTip(t("把音频 / MIDI / .fmc 文件导入用户素材目录"))
        self.folder_btn.setText(t("目录"))
        self.folder_btn.setToolTip(t("打开用户素材目录"))
        self._fill_categories()
        self.refresh()
