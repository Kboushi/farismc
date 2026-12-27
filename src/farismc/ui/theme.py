"""界面配色：浅色 / 深色两套工作台主题（默认跟随系统）。"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPen

LIGHT: dict[str, str] = {
    "WINDOW_BG": "#efeae1",
    "TOOLBAR_BG": "#f5f1e9",
    "HEADER_BG": "#f5f1e9",
    "STATUS_BG": "#f5f1e9",
    "PANEL_BG": "#fcfaf6",
    "SIDEBAR_BG": "#f7f3ec",
    "TRACK_BORDER": "#dcd4c6",
    "TRACK_SELECTED_BG": "#d8e0fa",
    "ACCENT": "#1b4fd8",
    "ACCENT_STRONG": "#3f6ce6",
    "ACCENT_BORDER": "#0f3aa0",
    "TEXT": "#121a2c",
    "TEXT_STRONG": "#1f2b45",
    "TEXT_DIM": "#5c6477",
    "TEXT_FAINT": "#8b8c92",
    "ROW_WHITE": "#fcfaf6",
    "ROW_BLACK": "#f3eee5",
    "GRID_FINE": "#e6ddcd",
    "GRID_BEAT": "#c4b69d",
    "GRID_BAR": "#988a70",
    "RULER_BG": "#f5f1e9",
    "RULER_TEXT": "#1a2236",
    "PLAYHEAD": "#d1493f",
    "NOTE_BG": "#2452cf",
    "NOTE_BORDER": "#0f3aa0",
    "NOTE_SELECTED_BG": "#3f6ce6",
    "NOTE_SELECTED_BORDER": "#0b1a33",
    "NOTE_TEXT": "#ffffff",
    "PIANO_LABEL_BG": "#f7f3ec",
    "PIANO_WHITE_KEY": "#fcfaf6",
    "PIANO_BLACK_KEY": "#1b2233",
    "PIANO_KEY_BORDER": "#d8cfbf",
    "PIANO_OCTAVE_TEXT": "#2a344c",
    "VELOCITY_LANE_BG": "#f5f1e9",
    "VELOCITY_BAR": "#a9b8ec",
    "VELOCITY_BAR_SELECTED": "#1b4fd8",
    "VELOCITY_LANE_TEXT": "#333c52",
    "MARQUEE_BORDER": "#0f3aa0",
    "MARQUEE_FILL": "#1b4fd8",
    "EMPTY_HINT": "#a9a396",
    "EMPTY_HINT_SUB": "#bdb6a8",
    "KEY_BLACK": "#1b2233",
    "KEY_WHITE": "#fcfaf6",
    "KEY_WHITE_BORDER": "#b8ae9c",
    "KEY_PRESSED": "#cad8fb",
    "KEY_PRESSED_DARK": "#3f6ce6",
    "KEY_BLACK_BORDER": "#0b0f1a",
    "KEY_LABEL_ACTIVE": "#0b2a78",
    "KEY_LABEL": "#5f646e",
    "KEY_OCTAVE_LABEL": "#8b8c92",
    "KEY_BLACK_LABEL": "#d8d3c8",
    "KEYBOARD_PANEL_BG": "#f5f1e9",
    "DRUM_LANE_ALT": "#f9f6f0",
    "DRUM_CELL_OFF": "#f4f0e8",
    "DRUM_CELL_OFF_BORDER": "#ded6c7",
    "DRUM_CELL_OFF_BAR": "#ede7db",
    "DRUM_CELL_OFF_BAR_BORDER": "#c6bba6",
    "DRUM_LABEL_TEXT": "#1f2b45",
    "DRUM_LABEL_INDEX": "#6d6658",
    "PAD_BG": "#fcfaf6",
    "PAD_BORDER": "#c6bba6",
    "PAD_TEXT": "#1f2b45",
    "PAD_SUB_TEXT": "#8b8c92",
    "PAD_ACTIVE_TEXT": "#fdf6e6",
    "HINT_TEXT": "#5c6477",
    "HINT_BG": "#f5f1e9",
    "METER_BG": "#141a29",
    "RECORD_ACTIVE_BG": "#b83a3a",
    "RECORD_DOT": "#c8442e",
    "TOOLBAR_HOVER_BG": "#e9e2d5",
    "TOOLBAR_PRESSED_BG": "#ded5c4",
    "TOOLBAR_CHECKED_BG": "#d6e0fb",
    "CHIP_BG": "#f0e3c5",
    "MUTE_ACTIVE_BG": "#c94a42",
    "MUTE_ACTIVE_BORDER": "#8f2e28",
    "MUTE_ACTIVE_TEXT": "#ffffff",
    "SOLO_ACTIVE_BG": "#e0aa2e",
    "SOLO_ACTIVE_BORDER": "#9c6e0c",
    "SOLO_ACTIVE_TEXT": "#241a03",
    "LYRICS_CARD_TOP": "#fffefb",
    "LYRICS_CARD_BOTTOM": "#ece2d0",
    "LYRICS_BACKING": "#825a10",
    "LYRICS_PROGRESS_TRACK": "#ddd3c0",
    "ROW_SCALE_DIM": "#8f846e",
    "CONTROLLER_LANE_BG": "#f5f1e9",
    "CONTROLLER_LANE_TEXT": "#333c52",
    "CONTROLLER_GRID": "#c4b69d",
    "CONTROLLER_BEND": "#d1493f",
    "CONTROLLER_MOD": "#2b7a4b",
    "CONTROLLER_POINT_FILL": "#fcfaf6",
    "CONTROLLER_POINT_BORDER": "#0f3aa0",
}

DARK: dict[str, str] = {
    "WINDOW_BG": "#070a12",
    "TOOLBAR_BG": "#0f1422",
    "HEADER_BG": "#0f1422",
    "STATUS_BG": "#0f1422",
    "PANEL_BG": "#0c101b",
    "SIDEBAR_BG": "#0a0e17",
    "TRACK_BORDER": "#1e2740",
    "TRACK_SELECTED_BG": "#1c2c58",
    "ACCENT": "#7b8cff",
    "ACCENT_STRONG": "#a6b4ff",
    "ACCENT_BORDER": "#4b5ad4",
    "TEXT": "#edf0f8",
    "TEXT_STRONG": "#f7f8fc",
    "TEXT_DIM": "#9aa5be",
    "TEXT_FAINT": "#69748f",
    "ROW_WHITE": "#0c101b",
    "ROW_BLACK": "#101623",
    "GRID_FINE": "#1a2338",
    "GRID_BEAT": "#30406a",
    "GRID_BAR": "#55689c",
    "RULER_BG": "#0f1422",
    "RULER_TEXT": "#f1f4fc",
    "PLAYHEAD": "#f2c879",
    "NOTE_BG": "#5e6ad2",
    "NOTE_BORDER": "#3b47ad",
    "NOTE_SELECTED_BG": "#a6b4ff",
    "NOTE_SELECTED_BORDER": "#0a1020",
    "NOTE_TEXT": "#ffffff",
    "PIANO_LABEL_BG": "#05070c",
    "PIANO_WHITE_KEY": "#d9d6cf",
    "PIANO_BLACK_KEY": "#05070c",
    "PIANO_KEY_BORDER": "#202a44",
    "PIANO_OCTAVE_TEXT": "#1c2436",
    "VELOCITY_LANE_BG": "#0f1422",
    "VELOCITY_BAR": "#4a55b8",
    "VELOCITY_BAR_SELECTED": "#a6b4ff",
    "VELOCITY_LANE_TEXT": "#d9dfef",
    "MARQUEE_BORDER": "#a6b4ff",
    "MARQUEE_FILL": "#5e6ad2",
    "EMPTY_HINT": "#46506a",
    "EMPTY_HINT_SUB": "#3a4359",
    "KEY_BLACK": "#080b12",
    "KEY_WHITE": "#dcd9d2",
    "KEY_WHITE_BORDER": "#202a44",
    "KEY_PRESSED": "#8d9bff",
    "KEY_PRESSED_DARK": "#4b5ad4",
    "KEY_BLACK_BORDER": "#020307",
    "KEY_LABEL_ACTIVE": "#12184a",
    "KEY_LABEL": "#434c62",
    "KEY_OCTAVE_LABEL": "#5b647c",
    "KEY_BLACK_LABEL": "#c3c8d4",
    "KEYBOARD_PANEL_BG": "#0f1422",
    "DRUM_LANE_ALT": "#0d121f",
    "DRUM_CELL_OFF": "#101625",
    "DRUM_CELL_OFF_BORDER": "#1e2740",
    "DRUM_CELL_OFF_BAR": "#151d31",
    "DRUM_CELL_OFF_BAR_BORDER": "#2c3a5e",
    "DRUM_LABEL_TEXT": "#dce2f0",
    "DRUM_LABEL_INDEX": "#a2aec9",
    "PAD_BG": "#101625",
    "PAD_BORDER": "#293658",
    "PAD_TEXT": "#dce2f0",
    "PAD_SUB_TEXT": "#8a96b4",
    "PAD_ACTIVE_TEXT": "#f6e7c8",
    "HINT_TEXT": "#9aa5be",
    "HINT_BG": "#0f1422",
    "METER_BG": "#03050a",
    "RECORD_ACTIVE_BG": "#b83a3a",
    "RECORD_DOT": "#ff6b6e",
    "TOOLBAR_HOVER_BG": "#18213a",
    "TOOLBAR_PRESSED_BG": "#202c4e",
    "TOOLBAR_CHECKED_BG": "#1c2b62",
    "CHIP_BG": "#222a5c",
    "MUTE_ACTIVE_BG": "#e05852",
    "MUTE_ACTIVE_BORDER": "#ff9d99",
    "MUTE_ACTIVE_TEXT": "#1b0605",
    "SOLO_ACTIVE_BG": "#f2c879",
    "SOLO_ACTIVE_BORDER": "#ffe6b3",
    "SOLO_ACTIVE_TEXT": "#2a1c04",
    "LYRICS_CARD_TOP": "#131a2e",
    "LYRICS_CARD_BOTTOM": "#241a2a",
    "LYRICS_BACKING": "#e8c98a",
    "LYRICS_PROGRESS_TRACK": "#2a3352",
    "ROW_SCALE_DIM": "#5c6a8f",
    "CONTROLLER_LANE_BG": "#0f1422",
    "CONTROLLER_LANE_TEXT": "#d9dfef",
    "CONTROLLER_GRID": "#30406a",
    "CONTROLLER_BEND": "#f2c879",
    "CONTROLLER_MOD": "#7bd88f",
    "CONTROLLER_POINT_FILL": "#f7f8fc",
    "CONTROLLER_POINT_BORDER": "#0a1020",
}

THEME_MODES = ("system", "light", "dark")
_PALETTES = {"light": LIGHT, "dark": DARK}

_current = "light"


def resolve(mode: str) -> str:
    """把 system/light/dark 解析为实际生效的 light/dark。"""
    if mode in ("light", "dark"):
        return mode
    try:
        hints = QGuiApplication.styleHints()
        if hints is not None and hints.colorScheme() == Qt.ColorScheme.Dark:
            return "dark"
    except Exception:
        pass
    return "light"


def set_theme(mode: str) -> str:
    """应用主题（system/light/dark），返回实际生效的主题名。"""
    global _current
    resolved = resolve(mode)
    _current = resolved
    globals().update(_PALETTES[resolved])
    return resolved


def current() -> str:
    return _current


def is_dark() -> bool:
    return _current == "dark"


_ARROW_CACHE: dict[tuple[str, str], str] = {}


def _arrow_url(color: str, direction: str) -> str:
    """按主题颜色渲染下拉 / 微调箭头 PNG 供 QSS 引用（缓存到临时目录）。"""
    key = (color, direction)
    cached = _ARROW_CACHE.get(key)
    if cached:
        return cached
    folder = Path(tempfile.gettempdir()) / "farismc_qss"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"arrow_{direction}_{color.lstrip('#').lower()}.png"
    if not path.is_file():
        w, h, scale = 10, 6, 2
        img = QImage(w * scale, h * scale, QImage.Format.Format_ARGB32)
        img.fill(Qt.GlobalColor.transparent)
        painter = QPainter(img)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.scale(scale, scale)
        pen = QPen(QColor(color), 1.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        if direction == "up":
            painter.drawPolyline([QPointF(1.8, 4.4), QPointF(5.0, 1.4), QPointF(8.2, 4.4)])
        else:
            painter.drawPolyline([QPointF(1.8, 1.6), QPointF(5.0, 4.6), QPointF(8.2, 1.6)])
        painter.end()
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        img.save(str(tmp), "PNG")
        os.replace(tmp, path)
    url = path.as_posix()
    _ARROW_CACHE[key] = url
    return url


def qss() -> str:
    """主窗口样式表（随主题变化）。"""
    arrow_down = _arrow_url(TEXT_DIM, "down")
    arrow_down_dim = _arrow_url(TEXT_FAINT, "down")
    arrow_up = _arrow_url(TEXT_DIM, "up")
    arrow_up_dim = _arrow_url(TEXT_FAINT, "up")
    return f"""
    QMainWindow {{ background: {WINDOW_BG}; }}
    QToolBar {{ background: {TOOLBAR_BG}; border-bottom: 1px solid {TRACK_BORDER}; spacing: 3px; padding: 3px 6px; }}
    QToolBar QLabel {{ color: {TEXT_STRONG}; }}
    QToolBar QToolButton {{
        background: transparent; border: 1px solid transparent; border-radius: 6px; padding: 4px 5px; margin: 0px 1px;
    }}
    QToolBar QToolButton:hover {{ background: {TOOLBAR_HOVER_BG}; border-color: {TRACK_BORDER}; }}
    QToolBar QToolButton:pressed {{ background: {TOOLBAR_PRESSED_BG}; }}
    QToolBar QToolButton:checked {{ background: {TOOLBAR_CHECKED_BG}; border-color: {ACCENT_BORDER}; }}
    QToolBar QToolButton:disabled {{ background: transparent; border-color: transparent; }}
    QToolBar::separator {{ background: {TRACK_BORDER}; width: 1px; margin: 4px 5px; }}
    #editorHeader {{ background: {HEADER_BG}; border-bottom: 1px solid {TRACK_BORDER}; }}
    #leftTabs::pane {{ border: 0; border-top: 1px solid {TRACK_BORDER}; background: {PANEL_BG}; }}
    #leftTabs QTabBar {{ background: {HEADER_BG}; }}
    #leftTabs QTabBar::tab {{
        background: {HEADER_BG}; color: {TEXT_DIM}; border: 0; border-bottom: 2px solid transparent;
        padding: 6px 8px; min-height: 16px;
    }}
    #leftTabs QTabBar::tab:hover:!selected {{ color: {TEXT_STRONG}; }}
    #leftTabs QTabBar::tab:selected {{
        background: {PANEL_BG}; color: {TEXT_STRONG}; font-weight: bold; border-bottom: 2px solid {ACCENT};
    }}
    #assetBrowser QPushButton, #addTrackBtn {{
        background: {TOOLBAR_BG}; color: {TEXT}; border: 1px solid {TRACK_BORDER}; border-radius: 6px;
        padding: 4px 6px; text-align: center;
    }}
    #assetBrowser QPushButton:hover, #addTrackBtn:hover {{
        background: {TOOLBAR_HOVER_BG}; border-color: {ACCENT_BORDER};
    }}
    #assetBrowser QPushButton:pressed, #addTrackBtn:pressed {{ background: {TOOLBAR_PRESSED_BG}; }}
    #assetBrowser QPushButton:disabled, #addTrackBtn:disabled {{ color: {TEXT_FAINT}; }}
    #editorTitle {{ color: {TEXT_STRONG}; font-weight: bold; }}
    #editorHeader QToolButton {{
        background: transparent; border: 1px solid transparent; border-radius: 6px; padding: 2px;
    }}
    #editorHeader QToolButton:hover {{ background: {TOOLBAR_HOVER_BG}; border-color: {TRACK_BORDER}; }}
    #editorHeader QToolButton:pressed {{ background: {TOOLBAR_PRESSED_BG}; }}
    #editorHeader QToolButton:checked {{ background: {TOOLBAR_CHECKED_BG}; border-color: {ACCENT_BORDER}; }}
    #editorHeader QToolButton#followBtn {{ padding: 2px 9px; }}
    #lyricsBar {{ background: transparent; }}
    #lyricsTag {{
        color: {ACCENT}; background: {CHIP_BG}; border-radius: 8px; padding: 1px 8px; font-size: 11px; font-weight: bold;
    }}
    #lyricsEdit {{
        color: {ACCENT}; background: transparent; border: 1px solid {ACCENT_BORDER}; border-radius: 6px;
        padding: 2px 8px; font-size: 11px; font-weight: bold;
    }}
    #lyricsEdit:hover {{ background: {CHIP_BG}; }}
    #lyricsEdit:disabled {{ color: {TEXT_FAINT}; border-color: {TRACK_BORDER}; }}
    #lyricsText {{ color: {ACCENT}; font-size: 16px; font-weight: bold; }}
    #lyricsText[hint="true"] {{ color: {HINT_TEXT}; font-size: 12px; font-weight: normal; }}
    #lyricsSide {{ color: {HINT_TEXT}; font-size: 11px; }}
    #lyricsBacking {{ color: {LYRICS_BACKING}; font-size: 12px; font-style: italic; font-weight: 600; }}
    #lyricsTranslation {{ color: {TEXT_DIM}; font-size: 12px; }}
    #lyricsCompound {{ color: {HINT_TEXT}; font-size: 11px; }}
    #lyricsHint {{ color: {HINT_TEXT}; font-size: 11px; }}
    #mixerPanel {{ background: {WINDOW_BG}; }}
    #mixerHint {{ color: {TEXT_DIM}; font-size: 11px; }}
    #mixerScroll {{ background: transparent; border: none; }}
    #channelStrip QToolButton, #masterStrip QToolButton, #busStrip QToolButton, #returnStrip QToolButton, #addBusBtn {{
        background: transparent; border: 1px solid {TRACK_BORDER}; border-radius: 5px;
        padding: 1px 3px; font-size: 10px; font-weight: bold; color: {TEXT_DIM};
    }}
    #channelStrip QToolButton:hover, #masterStrip QToolButton:hover, #busStrip QToolButton:hover,
    #returnStrip QToolButton:hover, #addBusBtn:hover {{ background: {TOOLBAR_HOVER_BG}; }}
    #channelStrip QToolButton:checked, #masterStrip QToolButton:checked, #busStrip QToolButton:checked {{
        background: {CHIP_BG}; border-color: {ACCENT_BORDER}; color: {ACCENT};
    }}
    #trackItem QToolButton#muteBtn, #trackItem QToolButton#soloBtn,
    #channelStrip QToolButton#muteBtn, #channelStrip QToolButton#soloBtn {{
        background-color: transparent; color: {TEXT_DIM}; border: 1px solid {TRACK_BORDER};
        border-radius: 5px; padding: 1px 3px; font-size: 11px; font-weight: bold;
    }}
    #trackItem QToolButton#muteBtn:hover, #trackItem QToolButton#soloBtn:hover,
    #channelStrip QToolButton#muteBtn:hover, #channelStrip QToolButton#soloBtn:hover {{
        background-color: {TOOLBAR_HOVER_BG}; border-color: {ACCENT_BORDER}; color: {TEXT_STRONG};
    }}
    #trackItem QToolButton#muteBtn:checked, #channelStrip QToolButton#muteBtn:checked {{
        background-color: {MUTE_ACTIVE_BG}; border-color: {MUTE_ACTIVE_BORDER}; color: {MUTE_ACTIVE_TEXT};
    }}
    #trackItem QToolButton#soloBtn:checked, #channelStrip QToolButton#soloBtn:checked {{
        background-color: {SOLO_ACTIVE_BG}; border-color: {SOLO_ACTIVE_BORDER}; color: {SOLO_ACTIVE_TEXT};
    }}
    #channelStrip QLabel, #masterStrip QLabel, #busStrip QLabel, #returnStrip QLabel {{ color: {TEXT_STRONG}; }}
    #channelStrip QLabel#stripMeta, #masterStrip QLabel#stripMeta, #busStrip QLabel#stripMeta,
    #returnStrip QLabel#stripMeta {{ color: {TEXT_FAINT}; font-size: 11px; }}
    #automationEditor {{ background: {WINDOW_BG}; }}
    #autoBar QLabel {{ color: {TEXT_STRONG}; }}
    #autoHint {{ color: {TEXT_DIM}; font-size: 11px; }}
    #autoTitle {{ color: {TEXT_STRONG}; font-weight: bold; }}
    QGroupBox {{
        color: {TEXT_STRONG}; font-weight: bold; border: 1px solid {TRACK_BORDER};
        border-radius: 6px; margin-top: 8px; padding-top: 4px;
    }}
    QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; }}
    #keyboardPanel {{ background: {HINT_BG}; border-top: 1px solid {TRACK_BORDER}; }}
    #keyboardHint {{ color: {HINT_TEXT}; font-size: 11px; }}
    QStatusBar {{ background: {STATUS_BG}; border-top: 1px solid {TRACK_BORDER}; }}
    QStatusBar QLabel {{ color: {TEXT_STRONG}; }}
    QToolTip {{ color: {TEXT}; background: {PANEL_BG}; border: 1px solid {TRACK_BORDER}; }}
    QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit {{
        background: {PANEL_BG}; color: {TEXT_STRONG};
        border: 1px solid {TRACK_BORDER}; border-radius: 5px;
        padding: 2px 6px;
        selection-background-color: {ACCENT}; selection-color: #ffffff;
    }}
    QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover, QLineEdit:hover {{ border-color: {ACCENT_BORDER}; }}
    QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QLineEdit:focus {{ border-color: {ACCENT}; }}
    QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QLineEdit:disabled {{
        color: {TEXT_FAINT}; background: {ROW_BLACK}; border-color: {TRACK_BORDER};
    }}
    QComboBox::drop-down {{ border: none; background: transparent; width: 20px; }}
    QComboBox::down-arrow {{ image: url({arrow_down}); width: 10px; height: 6px; }}
    QComboBox::down-arrow:disabled {{ image: url({arrow_down_dim}); }}
    QComboBox QAbstractItemView {{
        background: {PANEL_BG}; color: {TEXT_STRONG}; border: 1px solid {TRACK_BORDER};
        selection-background-color: {ACCENT}; selection-color: #ffffff; outline: 0;
    }}
    QSpinBox, QDoubleSpinBox {{ padding-right: 20px; }}
    QSpinBox::up-button, QDoubleSpinBox::up-button {{
        subcontrol-origin: border; subcontrol-position: top right; width: 18px;
        border-left: 1px solid {TRACK_BORDER}; border-top-right-radius: 4px; background: transparent;
    }}
    QSpinBox::down-button, QDoubleSpinBox::down-button {{
        subcontrol-origin: border; subcontrol-position: bottom right; width: 18px;
        border-left: 1px solid {TRACK_BORDER}; border-bottom-right-radius: 4px; background: transparent;
    }}
    QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
    QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{ background: {TOOLBAR_HOVER_BG}; }}
    QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url({arrow_up}); width: 10px; height: 6px; }}
    QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url({arrow_down}); width: 10px; height: 6px; }}
    QSpinBox::up-arrow:disabled, QSpinBox::up-arrow:off,
    QDoubleSpinBox::up-arrow:disabled, QDoubleSpinBox::up-arrow:off {{ image: url({arrow_up_dim}); }}
    QSpinBox::down-arrow:disabled, QSpinBox::down-arrow:off,
    QDoubleSpinBox::down-arrow:disabled, QDoubleSpinBox::down-arrow:off {{ image: url({arrow_down_dim}); }}
    """


set_theme("light")
