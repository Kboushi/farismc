"""快捷键速查对话框：按场景分组的双列快捷键表。"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..i18n import is_rtl, t
from . import icons, theme

_KEY = "key"
_TIP = "tip"
_MENU = "menu"

_COLUMNS: tuple[tuple[str, ...], tuple[str, ...]] = (
    ("播放与录音", "文件", "编辑", "钢琴卷帘", "步进鼓机"),
    ("编排视图", "混音台与自动化", "虚拟钢琴与鼓垫", "MIDI 与音频", "鼠标手势"),
)

# 分区：标题键 -> (图标, [(操作键, 值, 类型), ...], 可选说明键)
_SECTIONS: dict[str, tuple[str, list[tuple[str, object, str]], str | None]] = {
    "播放与录音": (
        "play",
        [
            ("播放 / 暂停", "空格", _KEY),
            ("回到起点", "回车", _KEY),
            ("循环开关", "L", _KEY),
            ("节拍器开关", "M", _KEY),
            ("开始 / 结束录音", "R", _KEY),
        ],
        "录音时自动播放并录入当前旋律轨（选中鼓组轨时新建「录音 N」旋律轨）；用虚拟钢琴弹奏，再按 R 或空格结束；工具栏「量化 1/16」可切换是否对齐网格。",
    ),
    "文件": (
        "file-text",
        [
            ("新建", "⌘N", _KEY),
            ("打开…", "⌘O", _KEY),
            ("保存", "⌘S", _KEY),
            ("另存为…", "⇧⌘S", _KEY),
            ("导出音频", "⌘E", _KEY),
            ("导入工程（合并轨道）…", "⇧⌘I", _KEY),
            ("退出", "⌘Q", _KEY),
        ],
        None,
    ),
    "编辑": (
        "pencil-line",
        [
            ("撤销", "⌘Z", _KEY),
            ("重做", "⇧⌘Z", _KEY),
            ("全选音符", "⌘A", _KEY),
            ("复制", "⌘C", _KEY),
            ("剪切", "⌘X", _KEY),
            ("粘贴到播放头", "⌘V", _KEY),
            ("创建副本", "⌘D", _KEY),
            ("放大时间轴", "⌘=", _KEY),
            ("缩小时间轴", "⌘-", _KEY),
        ],
        None,
    ),
    "钢琴卷帘": (
        "music",
        [
            ("删除选中音符", "Delete / Backspace", _KEY),
            ("取消拖动 / 清除选择", "Esc", _KEY),
        ],
        None,
    ),
    "步进鼓机": (
        "drum",
        [
            ("删除选中鼓点", "Delete / Backspace", _KEY),
            ("取消当前涂抹 / 清除选择", "Esc", _KEY),
        ],
        None,
    ),
    "编排视图": (
        "layout-grid",
        [
            ("复制所选小节", "⇧⌘C", _KEY),
            ("粘贴小节", "⇧⌘V", _KEY),
            ("删除片段", "Delete / Backspace", _KEY),
            ("取消选择", "Esc", _KEY),
        ],
        None,
    ),
    "混音台与自动化": (
        "sliders-vertical",
        [
            ("删除选中控制点", "Delete / Backspace", _KEY),
        ],
        None,
    ),
    "虚拟钢琴与鼓垫": (
        "keyboard-music",
        [
            ("弹奏音符（旋律轨）", "A W S E D F T G Y H U J K", _KEY),
            ("降低八度", "Z", _KEY),
            ("升高八度", "X", _KEY),
            ("触发鼓垫（鼓组轨）", "A–K / W–P / 1–8", _KEY),
        ],
        None,
    ),
    "MIDI 与音频": (
        "file-music",
        [
            ("导出 MIDI…", ("文件", "导出 MIDI…"), _MENU),
            ("导入 MIDI…", ("文件", "导入 MIDI…"), _MENU),
            ("导入音频…", ("文件", "导入音频…"), _MENU),
            ("录制音频…", ("轨道", "录制音频…"), _MENU),
            ("启用外接 MIDI 输入", ("MIDI 输入", "启用外接 MIDI 输入"), _MENU),
        ],
        None,
    ),
    "鼠标手势": (
        "move",
        [
            ("添加音符", "单击空白（拖动可加长）", _TIP),
            ("移动 / 改变长度", "拖动音符 / 拖动右边缘", _TIP),
            ("加选 / 框选", "Shift+单击音符 / Shift+拖动空白", _TIP),
            ("调整力度", "拖动底部力度条", _TIP),
            ("删除音符 / 力度预设", "右键单击音符", _TIP),
            ("添加 / 删除鼓点", "单击步进鼓机格子，拖动可连续涂抹", _TIP),
            ("加选 / 框选", "Shift+拖动空白框选鼓点 · Shift+单击加选", _TIP),
            ("复制小节到其他小节", "右键单击小节", _TIP),
            ("移动 / 复制 / 裁剪片段", "拖动片段（Option 复制）/ 拖边缘裁剪 / 双击编辑", _TIP),
            ("选择小节范围", "拖动顶部小节刻度", _TIP),
            ("打开均衡与压缩", "双击混音通道条", _TIP),
            ("添加 / 移动 / 删除控制点", "单击空白 / 拖动 / 右键或双击", _TIP),
            ("缩放时间轴", "Ctrl + 滚轮", _TIP),
        ],
        None,
    ),
}


def _qss() -> str:
    return f"""
    QDialog#shortcutsDialog {{ background: {theme.WINDOW_BG}; }}
    QLabel#shortcutsTitle {{ color: {theme.TEXT_STRONG}; font-size: 20px; font-weight: 700; }}
    QLabel#shortcutsLegend {{ color: {theme.TEXT_FAINT}; font-size: 11px; }}
    QScrollArea#shortcutScroll {{ background: transparent; border: none; }}
    QWidget#shortcutContent {{ background: transparent; }}
    QFrame#shortcutCard {{
        background: {theme.PANEL_BG};
        border: 1px solid {theme.TRACK_BORDER};
        border-radius: 10px;
    }}
    QFrame#shortcutRule {{ background: {theme.TRACK_BORDER}; border: none; }}
    QLabel#shortcutCardTitle {{ color: {theme.TEXT_STRONG}; font-size: 13px; font-weight: 700; }}
    QLabel#shortcutAction {{ color: {theme.TEXT_STRONG}; font-size: 12px; }}
    QLabel#shortcutKey {{
        color: {theme.TEXT_STRONG};
        background: {theme.ROW_BLACK};
        border: 1px solid {theme.TRACK_BORDER};
        border-bottom: 2px solid {theme.TRACK_BORDER};
        border-radius: 5px;
        padding: 2px 8px;
        font-size: 11px;
        font-weight: 600;
    }}
    QLabel#shortcutTip {{ color: {theme.TEXT_DIM}; font-size: 12px; }}
    QLabel#shortcutNote {{ color: {theme.TEXT_DIM}; font-size: 11px; }}
    """


def _row_text(value: object, kind: str) -> str:
    if kind == _MENU:
        menu_key, item_key = value  # type: ignore[misc]
        return f"{t(menu_key)} → {t(item_key)}"
    return t(str(value))


class _Card(QFrame):
    """卡片高度随宽度与换行文本同步，避免自动换行的说明文字被压扁重叠。"""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("shortcutCard")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self._syncing = False

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if not self._syncing:
            self._syncing = True
            QTimer.singleShot(0, self._sync_height)

    def _sync_height(self) -> None:
        self._syncing = False
        layout = self.layout()
        if layout is None or not layout.hasHeightForWidth():
            return
        height = layout.heightForWidth(self.width())
        if height > 0 and height != self.minimumHeight():
            self.setMinimumHeight(height)
            layout.activate()
            self.updateGeometry()


def _make_card(title_key: str, icon_name: str, rows: list[tuple[str, object, str]],
               note: str | None) -> QFrame:
    card = _Card()
    body = QVBoxLayout(card)
    body.setContentsMargins(16, 12, 16, 14)
    body.setSpacing(0)

    head = QHBoxLayout()
    head.setSpacing(8)
    icon_label = QLabel()
    icon_label.setFixedSize(18, 18)
    icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    icon_label.setPixmap(icons.icon(icon_name, theme.ACCENT, 16).pixmap(16, 16))
    title = QLabel(t(title_key))
    title.setObjectName("shortcutCardTitle")
    head.addWidget(icon_label)
    head.addWidget(title)
    head.addStretch(1)
    body.addLayout(head)

    rule = QFrame()
    rule.setObjectName("shortcutRule")
    rule.setFixedHeight(1)
    body.addSpacing(8)
    body.addWidget(rule)
    body.addSpacing(9)

    grid = QGridLayout()
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(12)
    grid.setVerticalSpacing(7)
    if any(kind != _KEY for _, _, kind in rows):
        grid.setColumnStretch(0, 3)
        grid.setColumnStretch(1, 5)
    else:
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 0)
    for row, (action_key, value, kind) in enumerate(rows):
        action = QLabel(t(action_key))
        action.setObjectName("shortcutAction")
        action.setWordWrap(True)
        action.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        shown = QLabel(_row_text(value, kind))
        if kind == _KEY:
            shown.setObjectName("shortcutKey")
            shown.setAlignment(Qt.AlignmentFlag.AlignCenter)
            grid.addWidget(
                shown,
                row,
                1,
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            )
        else:
            shown.setObjectName("shortcutTip")
            shown.setWordWrap(True)
            shown.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            grid.addWidget(shown, row, 1)
        grid.addWidget(action, row, 0)
    body.addLayout(grid)

    if note:
        note_label = QLabel(t(note))
        note_label.setObjectName("shortcutNote")
        note_label.setWordWrap(True)
        body.addSpacing(9)
        body.addWidget(note_label)
    return card


class ShortcutsDialog(QDialog):
    """快捷键速查：按场景分组的表格，支持六种语言与从右到左布局。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("shortcutsDialog")
        self.setWindowTitle(t("快捷键速查"))
        self.setModal(True)
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if is_rtl() else Qt.LayoutDirection.LeftToRight
        )
        self.setMinimumSize(780, 540)
        self.resize(940, 700)
        self.setStyleSheet(_qss())

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 20, 24, 18)
        outer.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(12)
        self.title_label = QLabel(t("快捷键速查"))
        self.title_label.setObjectName("shortcutsTitle")
        self.hint_label = QLabel("⌘ Command   ⇧ Shift   Option Alt")
        self.hint_label.setObjectName("shortcutsLegend")
        header.addWidget(self.title_label)
        header.addStretch(1)
        header.addWidget(self.hint_label)
        outer.addLayout(header)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("shortcutScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.viewport().setAutoFillBackground(False)
        content = QWidget()
        content.setObjectName("shortcutContent")
        cols = QHBoxLayout(content)
        cols.setContentsMargins(0, 0, 2, 2)
        cols.setSpacing(14)
        for names in _COLUMNS:
            col = QVBoxLayout()
            col.setSpacing(14)
            for name in names:
                icon_name, rows, note = _SECTIONS[name]
                col.addWidget(_make_card(name, icon_name, rows, note))
            col.addStretch(1)
            cols.addLayout(col, 1)
        self.scroll.setWidget(content)
        outer.addWidget(self.scroll, 1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self.close_button = QPushButton(t("关闭"))
        self.close_button.setObjectName("shortcutsClose")
        self.close_button.setDefault(True)
        self.close_button.clicked.connect(self.accept)
        footer.addWidget(self.close_button)
        outer.addLayout(footer)
