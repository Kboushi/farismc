"""主窗口：工具栏、轨道列表、编辑器切换、虚拟键盘、播放控制与文件操作。"""
from __future__ import annotations

import copy
import json
import logging
import math
import os
import tempfile
import threading
import time
import urllib.request
from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSettings, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QDesktopServices, QGuiApplication, QIcon, QKeySequence, QPainter, QPalette, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QRadioButton,
    QSlider,
    QSpinBox,
    QSplitter,
    QSplitterHandle,
    QStackedWidget,
    QStyle,
    QTabWidget,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, VERSION
from .. import audio_analysis
from .. import audio_io
from .. import dawproject
from .. import extensions as ext_registry
from .. import library
from .. import midi as midi_io
from .. import performance
from .. import plugins
from .. import renderer
from .. import synth
from ..i18n import (
    ABOUT_TEXT,
    LANGUAGES,
    LANGUAGE_ORDER,
    get_language,
    is_rtl,
    set_language,
    system_language,
    t,
)
from ..midi_input import MidiInput
from ..midi_clock import MidiClockOut
from ..link_sync import LinkSync
from ..audio import SAMPLE_RATE as AUDIO_SR
from ..audio import AudioEngine
from ..commands import UndoStack
from ..model import (
    AUDIO_GAIN_RANGE,
    AUDIO_KIND,
    AUDIO_MAX_LENGTH_BEATS,
    DRUM_INSTRUMENT,
    DRUM_LANES,
    LYRIC_MAX_LEN,
    MAX_BARS,
    MAX_BPM,
    MAX_BUSES,
    MAX_PLUGIN_EFFECTS,
    MAX_SIG_NODES,
    MAX_TEMPO_NODES,
    MAX_TRACKS,
    MIDI_MAX,
    MIDI_MIN,
    SAMPLER_INSTRUMENT,
    ArpeggiatorSettings,
    ScaleSettings,
    SamplerSettings,
    MIN_BARS,
    MIN_BPM,
    MIN_CLIP_BEATS,
    PROJECT_EXT,
    SECTION_KINDS,
    SIG_DENOMINATORS,
    SIG_MAX_NUMERATOR,
    SIG_MIN_NUMERATOR,
    TIME_SIGNATURES,
    VOCAL_INSTRUMENTS,
    is_valid_time_signature,
    time_signature_beat_unit,
    BarRange,
    CompSettings,
    EQSettings,
    MasterSettings,
    Note,
    PluginSlot,
    Project,
    Track,
    add_audio_clip,
    add_audio_take,
    add_clip,
    audio_clip_effective_stretch,
    normalize_audio_comp,
    delete_audio_clip,
    delete_clip,
    duplicate_audio_clip,
    duplicate_clip,
    find_audio_clip,
    find_clip,
    get_lane,
    instrument_choices,
    instrument_display_name,
    materialize_clips,
    move_audio_clip,
    move_clip,
    new_id,
    rename_clip,
    resolve_audio_path,
    section_kind_label,
    set_clip_color,
    set_clip_loop,
    set_lane,
    split_audio_clip,
    trim_audio_clip_left,
    trim_audio_clip_right,
    trim_clip_left,
    trim_clip_right,
    visible_clips,
)
from . import icons, theme
from .widgets import ComboBox, ShortcutSpinBox
from .audio_dialogs import (
    AudioClipDialog,
    AudioExportDialog,
    AudioRecordDialog,
    ExportProgressBridge,
    ExportProgressDialog,
    MasteringDialog,
    TakeCompDialog,
)
from .arrangement import (
    TRACK_CLIP_COLORS,
    ArrangementView,
    InsertBarsDialog,
    MarkersDialog,
    SectionDialog,
    TempoMapDialog,
)
from .drum_grid import DrumGrid
from .inspector import InspectorPanel
from .keyboard import LETTER_SEMITONES, PAD_LETTERS, KeyboardPanel, note_name
from .lyrics import LyricsDialog, LyricsPanel
from .automation import AutomationEditor
from .browser import AssetBrowserPanel
from .mixer import ChannelDialog, MixerPanel
from .performance_dialogs import ChordEditorDialog, RhythmToolsDialog
from .piano_roll import PianoRoll
from .plugin_editor import PluginEditorDialog
from .plugin_manager import PluginManagerDialog
from .shortcuts_dialog import ShortcutsDialog
from .track_list import TrackListPanel

SNAP_OPTIONS = [("1/16", 0.25), ("1/8", 0.5), ("1/4", 1.0)]
RECENT_MAX = 8
AUTOSAVE_INTERVAL_MS = 60000
AUTOSAVE_DEBOUNCE_MS = 1500
RECORD_QUANTIZE = 0.25  # 录音量化：1/16 音符
THEME_LABELS = (("system", "跟随系统"), ("light", "浅色"), ("dark", "深色"))
AUDIO_FILE_FILTER = "音频文件 (*.wav *.aif *.aiff *.flac *.mp3);;所有文件 (*)"


def _audio_rel_path(abs_path: str, base_dir: str) -> str:
    if not abs_path or not base_dir:
        return abs_path
    try:
        rel = os.path.relpath(abs_path, base_dir).replace(os.sep, "/")
    except ValueError:
        return abs_path
    return rel if len(rel) <= 240 else abs_path


def _copy_audio_clip(clip):
    cp = clip.copy()
    cp.id = new_id()
    return cp


def default_settings() -> QSettings:
    """应用设置（测试可用 FARISMC_SETTINGS_FILE 指定独立 ini 文件）。"""
    path = os.environ.get("FARISMC_SETTINGS_FILE")
    if path:
        return QSettings(path, QSettings.Format.IniFormat)
    return QSettings("FarisMC", "FarisMC")


def bundled_examples_dir() -> Path | None:
    """随应用附带的示例工程目录（DMG 资源里的 assets/examples）；源码运行时不存在则返回 None。"""
    directory = Path(__file__).resolve().parent.parent / "assets" / "examples"
    return directory if directory.is_dir() else None


def example_dirs() -> list[Path]:
    """示例工程目录（按优先级）：用户导入的示例在前，随应用附带的示例在后。"""
    dirs: list[Path] = []
    user = ext_registry.examples_dir()
    if user.is_dir():
        dirs.append(user)
    bundled = bundled_examples_dir()
    if bundled is not None and bundled != user:
        dirs.append(bundled)
    return dirs


NEURAL_RUNTIME_URL = (
    "https://github.com/Kboushi/farismc/releases/latest/download/FarisMC-voice-pack-neural-runtime.zip"
)
RELEASE_PAGE_URL = "https://github.com/Kboushi/farismc/releases/latest"
NEURAL_RUNTIME_SIZE_MB = 121


def neural_runtime_pack_url() -> str:
    return os.environ.get("FARISMC_NEURAL_PACK_URL") or NEURAL_RUNTIME_URL


def default_recovery_dir() -> str:
    """自动恢复文件目录（测试可用 FARISMC_RECOVERY_DIR 隔离）。"""
    env = os.environ.get("FARISMC_RECOVERY_DIR")
    if env:
        return env
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / "Library" / "Application Support")
    return os.path.join(base, "FarisMC", "recovery")


def _settings_bool(value, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off", ""):
        return False
    return default


def is_pristine_project(project: Project) -> bool:
    """空白默认工程（轨道 id 随机，比较时忽略）。"""
    def norm(d: dict) -> dict:
        for track in d.get("tracks", []):
            track["id"] = ""
        return d

    return norm(project.to_dict()) == norm(Project.new_default().to_dict())


class LevelMeter(QWidget):
    """状态栏输出电平条。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._level = 0.0
        self.setFixedSize(120, 10)
        self.setToolTip(t("输出电平"))

    def level(self) -> float:
        return self._level

    def set_level(self, value: float) -> None:
        v = max(0.0, min(1.0, float(value)))
        if abs(v - self._level) < 0.004 and not (v == 0.0 and self._level != 0.0):
            return
        self._level = v
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0, 1, 0, -1)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.METER_BG))
        p.drawRoundedRect(r, 3, 3)
        if self._level > 0.001:
            w = max(3.0, r.width() * self._level)
            color = "#3bb273" if self._level < 0.7 else ("#e6a422" if self._level < 0.9 else "#e05252")
            p.setBrush(QColor(color))
            p.drawRoundedRect(QRectF(r.left(), r.top(), w, r.height()), 3, 3)
        p.end()


class SongSettingsDialog(QDialog):
    """工程设置：名称、小节总数、循环起止小节。"""

    def __init__(self, project: Project, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(t("工程设置"))
        self.setModal(True)
        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        self.name_edit = QLineEdit(project.title)
        self.name_edit.setMaxLength(60)
        self.name_edit.setMinimumWidth(240)
        self.bars_spin = QSpinBox()
        self.bars_spin.setRange(MIN_BARS, MAX_BARS)
        self.bars_spin.setSuffix(t(" 小节"))
        self.bars_spin.setKeyboardTracking(False)
        self.bars_spin.setValue(int(project.bars))
        self.start_spin = QSpinBox()
        self.start_spin.setRange(1, int(project.bars))
        self.start_spin.setSuffix(t(" 小节"))
        self.start_spin.setKeyboardTracking(False)
        self.start_spin.setValue(int(project.loop.start_bar) + 1)
        self.end_spin = QSpinBox()
        self.end_spin.setRange(1, int(project.bars))
        self.end_spin.setSuffix(t(" 小节"))
        self.end_spin.setKeyboardTracking(False)
        self.end_spin.setValue(int(project.loop.end_bar))
        form.addRow(t("工程名称："), self.name_edit)
        form.addRow(t("小节总数："), self.bars_spin)
        form.addRow(t("循环起点（第）："), self.start_spin)
        form.addRow(t("循环终点（含）："), self.end_spin)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(t("确定"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t("取消"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.addLayout(form)
        layout.addSpacing(8)
        layout.addWidget(buttons)
        self.bars_spin.valueChanged.connect(self._on_bars_changed)
        self.start_spin.valueChanged.connect(self._on_start_changed)
        self.end_spin.valueChanged.connect(self._on_end_changed)

    def _on_bars_changed(self, bars: int) -> None:
        self.start_spin.setMaximum(bars)
        self.end_spin.setMaximum(bars)
        if self.end_spin.value() < self.start_spin.value():
            self.end_spin.setValue(self.start_spin.value())

    def _on_start_changed(self, start: int) -> None:
        if self.end_spin.value() < start:
            self.end_spin.setValue(start)

    def _on_end_changed(self, end: int) -> None:
        if end < self.start_spin.value():
            self.end_spin.setValue(self.start_spin.value())

    def accept(self) -> None:
        bars = int(self.bars_spin.value())
        start = max(1, min(bars, int(self.start_spin.value())))
        end = max(start, min(bars, int(self.end_spin.value())))
        self.bars_spin.setValue(bars)
        self.start_spin.setValue(start)
        self.end_spin.setValue(end)
        super().accept()

    def values(self) -> dict:
        return {
            "title": self.name_edit.text().strip() or t("未命名工程"),
            "bars": int(self.bars_spin.value()),
            "loop_start": int(self.start_spin.value()) - 1,  # 0 起始、含
            "loop_end": int(self.end_spin.value()),  # 0 起始、不含（= 1 起始含）
        }



class LanguageDialog(QDialog):
    """首次启动时手动选择界面语言（之后可在 视图 → 语言 中随时切换）。"""

    def __init__(self, current: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._selected = current if current in LANGUAGES else "en"
        self._buttons: dict[str, QRadioButton] = {}
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._title = QLabel()
        self._title.setStyleSheet("font-size: 18px; font-weight: 700;")
        self._hint = QLabel()
        self._hint.setWordWrap(True)
        self._continue = QPushButton()
        self._continue.setDefault(True)
        self._continue.clicked.connect(self.accept)
        grid = QGridLayout()
        grid.setHorizontalSpacing(22)
        grid.setVerticalSpacing(10)
        for i, code in enumerate(LANGUAGE_ORDER):
            rb = QRadioButton(LANGUAGES[code])
            rb.setChecked(code == self._selected)
            rb.toggled.connect(lambda checked, c=code: self._on_pick(checked, c))
            self._group.addButton(rb)
            self._buttons[code] = rb
            grid.addWidget(rb, i // 2, i % 2)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 20)
        layout.setSpacing(10)
        layout.addWidget(self._title)
        layout.addWidget(self._hint)
        layout.addSpacing(6)
        layout.addLayout(grid)
        layout.addSpacing(10)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self._continue)
        layout.addLayout(row)
        self.setFixedWidth(460)
        self._retranslate()

    def _retranslate(self) -> None:
        self.setWindowTitle(f"FarisMC — {t('选择界面语言')}")
        self._title.setText(t("选择界面语言"))
        self._hint.setText(t("请选择界面语言，之后可在「视图 → 语言」中随时切换"))
        self._continue.setText(t("继续"))
        direction = (
            Qt.LayoutDirection.RightToLeft if is_rtl(self._selected) else Qt.LayoutDirection.LeftToRight
        )
        self.setLayoutDirection(direction)

    def _on_pick(self, checked: bool, code: str) -> None:
        if not checked:
            return
        self._selected = set_language(code)
        self._retranslate()

    def selected_language(self) -> str:
        return self._selected


class ExportRangeDialog(QDialog):
    """循环开启时选择导出的范围。"""

    def __init__(self, project: Project, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(t("导出范围"))
        self.setModal(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)
        layout.addWidget(QLabel(t("循环已开启，请选择要导出的范围：")))
        self.radio_all = QRadioButton(t("整首乐曲"))
        self.radio_loop = QRadioButton(
            t("仅循环区域（第 {start} – {end} 小节）", start=project.loop.start_bar + 1, end=project.loop.end_bar)
        )
        self.radio_all.setChecked(True)
        self._group = QButtonGroup(self)
        self._group.addButton(self.radio_all)
        self._group.addButton(self.radio_loop)
        layout.addWidget(self.radio_all)
        layout.addWidget(self.radio_loop)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(t("导出"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t("取消"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def loop_only(self) -> bool:
        return self.radio_loop.isChecked()


_PLAYBACK_CACHE_MAX_BYTES = 256 * 1024 * 1024


class _RenderBridge(QObject):
    """后台渲染线程 → 主线程的结果通道。"""

    finished = Signal(int, str, object, object, object)
    failed = Signal(int, str)


class _PreviewBridge(QObject):
    """素材试听后台线程 → 主线程的结果通道。"""

    finished = Signal(int, str, str, object)
    failed = Signal(int, str, str, str)


class _PackDownloadThread(QThread):
    """后台下载扩展包（应用内一键下载神经人声运行库用）。"""

    progress = Signal(int, int)
    succeeded = Signal(str)
    failed = Signal(str)

    def __init__(self, url: str, dest: str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.url = url
        self.dest = dest
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        try:
            request = urllib.request.Request(self.url, headers={"User-Agent": f"{APP_NAME}/{VERSION}"})
            received = 0
            with urllib.request.urlopen(request, timeout=30) as resp, open(self.dest, "wb") as out:
                total = int(resp.headers.get("Content-Length") or 0)
                while True:
                    if self._cancelled:
                        return
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
                    received += len(chunk)
                    self.progress.emit(received, total)
            if self._cancelled:
                return
            if received <= 0:
                self.failed.emit("empty file")
            else:
                self.succeeded.emit(self.dest)
        except Exception as exc:  # noqa: BLE001
            if not self._cancelled:
                self.failed.emit(str(exc))


class _GripSplitterHandle(QSplitterHandle):
    """分栏拖动把手：悬停高亮，中间显示抓握竖条。"""

    def __init__(self, orientation: Qt.Orientation, parent: QSplitter) -> None:
        super().__init__(orientation, parent)
        self._hover = False
        self._pressed = False
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def enterEvent(self, event) -> None:
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        self._pressed = True
        self.update()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._pressed = False
        self.update()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect()
        if self._pressed:
            painter.fillRect(rect, QColor(theme.TOOLBAR_PRESSED_BG))
        elif self._hover or self.underMouse():
            painter.fillRect(rect, QColor(theme.TOOLBAR_HOVER_BG))
        else:
            painter.fillRect(rect, QColor(theme.PANEL_BG))
        if self.orientation() == Qt.Orientation.Horizontal:
            painter.fillRect(rect.right(), rect.top(), 1, rect.height(), QColor(theme.TRACK_BORDER))
        active = self._hover or self._pressed
        pen = QPen(QColor(theme.ACCENT if active else theme.TEXT_FAINT), 2.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        cx = rect.center().x() + 0.5
        cy = rect.center().y() + 0.5
        if self.orientation() == Qt.Orientation.Horizontal:
            painter.drawLine(QPointF(cx, cy - 12.0), QPointF(cx, cy + 12.0))
        else:
            painter.drawLine(QPointF(cx - 12.0, cy), QPointF(cx + 12.0, cy))
        painter.end()


class _ElidedLabel(QLabel):
    """长标题标签：空间不足时右侧省略，不撑大最小宽度。"""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)

    def minimumSizeHint(self) -> QSize:
        hint = super().minimumSizeHint()
        return QSize(min(hint.width(), 48), hint.height())

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, max(0, self.width()))
        painter.drawText(self.rect(), self.alignment(), text)
        painter.end()


class _GripSplitter(QSplitter):
    def __init__(self, orientation: Qt.Orientation, parent: QWidget | None = None) -> None:
        super().__init__(orientation, parent)
        self.setHandleWidth(8)

    def createHandle(self) -> QSplitterHandle:
        return _GripSplitterHandle(self.orientation(), self)


class MainWindow(QMainWindow):
    def __init__(self, audio_enabled: bool = True, settings: QSettings | None = None,
                 recovery_dir: str | None = None, midi_enabled: bool | None = None) -> None:
        super().__init__()
        self.log = logging.getLogger("farismc.ui")
        self.settings = settings if settings is not None else default_settings()
        self.recovery_dir = os.fspath(recovery_dir) if recovery_dir is not None else default_recovery_dir()
        env_lang = os.environ.get("FARISMC_LANGUAGE", "")
        saved_lang = str(self.settings.value("ui/language", "") or "")
        if env_lang:
            set_language(env_lang)
        elif saved_lang in LANGUAGES:
            set_language(saved_lang)
        else:
            set_language(system_language())
        self._apply_layout_direction()
        mode = str(self.settings.value("ui/theme", "system") or "system")
        self._theme_mode = mode if mode in theme.THEME_MODES else "system"
        self._velocity_lane_enabled = _settings_bool(self.settings.value("view/velocity_lane", True), True)
        self._bend_lane_enabled = _settings_bool(self.settings.value("view/bend_lane", False), False)
        self._mod_lane_enabled = _settings_bool(self.settings.value("view/mod_lane", False), False)
        self._following = _settings_bool(self.settings.value("view/follow_playhead", True), True)
        self._mixer_mode = False
        self._automation_mode = False
        self._arrangement_mode = False
        self._arrange_range: tuple[int, int] | None = None
        self._arrange_clipboard: BarRange | None = None
        self._midi_pref = _settings_bool(self.settings.value("midi/enabled", True), True)
        self._midi_clock_pref = _settings_bool(self.settings.value("midi/clock_out", False), False)
        self._midi_virtual_pref = _settings_bool(self.settings.value("midi/virtual_port", False), False)
        self._link_pref = _settings_bool(self.settings.value("link/enabled", False), False)
        if midi_enabled is False:
            self._midi_pref = False
            self._midi_clock_pref = False
            self._midi_virtual_pref = False
            self._link_pref = False
        theme.set_theme(self._theme_mode)
        self._recent_files = self._load_recent_files()
        self._quantize_enabled = True
        self._recording = False
        self._record_pending: dict[int, tuple[float, int]] = {}
        self._record_track: Track | None = None
        self._record_count = 0
        self._record_created_track = False
        self._audio_record_dialog = None
        self._audio_export_dialog = None
        self._rhythm_dialog = None
        self._chord_dialog = None
        self._record_bend: list[tuple[float, float]] = []
        self._record_mod: list[tuple[float, float]] = []
        self._record_aftertouch: list[tuple[float, float]] = []
        self._record_cc: dict[str, list[tuple[float, float]]] = {}
        self.project = Project.new_default()
        self._saved_snapshot = self.project.to_dict()
        self.current_path: str | None = None
        self.dirty = False
        self.current_track_index = 0
        self.playhead_beats = 0.0
        self._needs_render = False
        self._was_playing = False
        self._render_gen = 0
        self._render_busy = False
        self._render_pending: tuple[int, Project, str] | None = None
        self._render_cancel: threading.Event | None = None
        self._render_active_gen: int | None = None
        self._render_label = ""
        self._play_after_render = False
        self._track_cache = renderer.TrackRenderCache()
        self._playback_cache: OrderedDict[str, tuple] = OrderedDict()
        self._playback_cache_bytes = 0
        self._render_bridge = _RenderBridge(self)
        self._render_bridge.finished.connect(self._on_async_render_finished)
        self._render_bridge.failed.connect(self._on_async_render_failed)
        # 渲染状态指示标签在 _build_statusbar 中创建
        self._meter_level = 0.0
        self._meter_data: dict = {}
        self._last_tick: float | None = None
        self._midi_voices: dict[int, int] = {}
        self._letter_notes: dict[str, int] = {}
        self._held_pad_keys: set[str] = set()
        self._closing = False
        self._syncing = False
        self._plugin_catalog: list[dict] = []
        self._plugin_manager_dialog: PluginManagerDialog | None = None
        self._last_plugin_warnings: list = []
        self._preview_item_id: str | None = None
        self._preview_loading_id: str | None = None
        self._preview_gen = 0
        self._preview_bridge = _PreviewBridge(self)
        self._preview_bridge.finished.connect(self._on_preview_loaded)
        self._preview_bridge.failed.connect(self._on_preview_failed)
        self._default_dir = str(Path.home())
        self._pack_download_thread: _PackDownloadThread | None = None
        self._pack_download_dialog: QProgressDialog | None = None
        self._pack_download_temp: str | None = None
        self._pack_download_cancelled = False
        self.undo_stack = UndoStack(100, parent=self)
        self.engine = AudioEngine(enabled=audio_enabled)
        self.midi_input = MidiInput(self, enabled=midi_enabled is not False)
        self.midi_clock = MidiClockOut(self, enabled=midi_enabled is not False)
        self.midi_clock.set_beat_provider(self._midi_clock_beat)
        self.link_sync = LinkSync(self, enabled=midi_enabled is not False)
        self._link_pending_start: tuple[float, float] | None = None
        self._link_anchor: float | None = None
        self._midi_devices: list[str] = []
        self.setWindowTitle(APP_NAME)
        self.resize(1280, 800)
        self.setMinimumSize(980, 640)
        self._build_toolbar()
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        self._build_central()
        self._build_menus()
        self._build_statusbar()
        self._load_plugin_catalog(refresh=False)
        self._apply_theme()
        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.setInterval(80)
        self._render_timer.timeout.connect(self._render_now)
        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(33)
        self._tick_timer.timeout.connect(self._on_tick)
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setInterval(AUTOSAVE_INTERVAL_MS)
        self._autosave_timer.timeout.connect(self._on_autosave_tick)
        self._autosave_debounce = QTimer(self)
        self._autosave_debounce.setSingleShot(True)
        self._autosave_debounce.setInterval(AUTOSAVE_DEBOUNCE_MS)
        self._autosave_debounce.timeout.connect(self._write_recovery)
        try:
            QGuiApplication.styleHints().colorSchemeChanged.connect(self._on_system_color_scheme_changed)
        except Exception:
            pass
        self._wire_signals()
        if self.midi_input.supported and self._midi_pref:
            self.midi_input.start()
        if self.midi_clock.supported and self._midi_clock_pref:
            self.midi_clock.set_virtual_port(self._midi_virtual_pref)
            self.midi_clock.start()
        if self.link_sync.supported and self._link_pref:
            self._start_link_sync()
        self._update_midi_menu()
        if not self._check_recovery():
            self._after_project_loaded(initial=True)
        self._tick_timer.start()
        self._autosave_timer.start()

    # ================================================================== 构建界面
    def _build_toolbar(self) -> None:
        tb = QToolBar(t("主工具栏"))
        tb.setObjectName("mainToolBar")
        tb.setMovable(False)
        tb.setFloatable(False)
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        tb.setIconSize(QSize(18, 18))
        tb.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, tb)
        self.toolbar = tb

        self.act_undo = QAction(t("撤销"), self)
        self.act_undo.setShortcut(QKeySequence.StandardKey.Undo)
        self.act_undo.setToolTip(t("回退：撤销上一步（⌘Z）"))
        self.act_undo.triggered.connect(self.undo)
        tb.addAction(self.act_undo)

        self.act_redo = QAction(t("重做"), self)
        self.act_redo.setShortcut(QKeySequence.StandardKey.Redo)
        self.act_redo.setToolTip(t("前进：恢复已撤销的操作（⇧⌘Z）"))
        self.act_redo.triggered.connect(self.redo)
        tb.addAction(self.act_redo)
        tb.addSeparator()

        self.act_play = QAction(t("播放"), self)
        self.act_play.setShortcut(QKeySequence(Qt.Key.Key_Space))
        self.act_play.setToolTip(t("播放 / 暂停（空格）"))
        self.act_play.triggered.connect(self.toggle_play)
        tb.addAction(self.act_play)

        self.act_stop = QAction(t("停止"), self)
        self.act_stop.setToolTip(t("停止并回到起点"))
        self.act_stop.triggered.connect(self.stop_playback)
        tb.addAction(self.act_stop)

        self.act_record = QAction(t("录音"), self)
        self.act_record.setCheckable(True)
        self.act_record.setShortcut(QKeySequence("R"))
        self.act_record.setToolTip(t("录音：播放并用虚拟键盘录入当前旋律轨（R）"))
        self.act_record.toggled.connect(self._on_record_toggled)
        tb.addAction(self.act_record)

        self.act_record_audio = QAction(t("录制音频…"), self)
        self.act_record_audio.setToolTip(t("录制音频：打开麦克风录音面板，直接录到音频轨"))
        self.act_record_audio.triggered.connect(self.record_audio_interactive)
        tb.addAction(self.act_record_audio)

        self.act_loop = QAction(t("循环"), self)
        self.act_loop.setCheckable(True)
        self.act_loop.setShortcut(QKeySequence("L"))
        self.act_loop.setToolTip(t("循环播放当前循环区间（L）；区间在「设置」中修改"))
        self.act_loop.toggled.connect(self._on_loop_toggled)
        tb.addAction(self.act_loop)

        tb.addSeparator()
        bpm_label = QLabel("BPM")
        tb.addWidget(bpm_label)
        self.bpm_spin = ShortcutSpinBox()
        self.bpm_spin.setRange(MIN_BPM, MAX_BPM)
        self.bpm_spin.setFixedWidth(72)
        self.bpm_spin.setToolTip(t("速度：每分钟拍数（40–240）"))
        self.bpm_spin.setKeyboardTracking(False)
        self.bpm_spin.valueChanged.connect(self._on_bpm_changed)
        tb.addWidget(self.bpm_spin)

        self.ts_combo = ComboBox()
        self.ts_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.ts_combo.setToolTip(t("拍号"))
        for num, den in TIME_SIGNATURES:
            self.ts_combo.addItem(f"{num}/{den}", (num, den))
        self.ts_combo.addItem(t("自定义…"), None)
        self.ts_combo.currentIndexChanged.connect(self._on_ts_changed)
        tb.addWidget(self.ts_combo)

        self.ts_custom_num = ShortcutSpinBox()
        self.ts_custom_num.setRange(SIG_MIN_NUMERATOR, SIG_MAX_NUMERATOR)
        self.ts_custom_num.setValue(4)
        self.ts_custom_num.setFixedWidth(48)
        self.ts_custom_num.setToolTip(t("自定义拍号的分子（1–32）"))
        self.ts_custom_num.valueChanged.connect(self._on_ts_custom_changed)
        self.ts_custom_num_action = tb.addWidget(self.ts_custom_num)
        self.ts_custom_slash = QLabel("/")
        self.ts_custom_slash.setToolTip(t("自定义拍号：分子 1–32，分母 1 / 2 / 4 / 8 / 16，如 7/8"))
        self.ts_custom_slash_action = tb.addWidget(self.ts_custom_slash)
        self.ts_custom_den = ComboBox()
        self.ts_custom_den.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for den in SIG_DENOMINATORS:
            self.ts_custom_den.addItem(str(den), den)
        self.ts_custom_den.setCurrentIndex(self.ts_custom_den.findData(4))
        self.ts_custom_den.setFixedWidth(52)
        self.ts_custom_den.setToolTip(t("自定义拍号的分母（1 / 2 / 4 / 8 / 16）"))
        self.ts_custom_den.currentIndexChanged.connect(self._on_ts_custom_changed)
        self.ts_custom_den_action = tb.addWidget(self.ts_custom_den)
        self._set_ts_custom_visible(False)

        self.act_metronome = QAction(t("节拍器"), self)
        self.act_metronome.setCheckable(True)
        self.act_metronome.setShortcut(QKeySequence("M"))
        self.act_metronome.setToolTip(t("节拍器开关（M）：仅在播放时发声，不包含在导出文件中"))
        self.act_metronome.toggled.connect(self._on_metronome_toggled)
        tb.addAction(self.act_metronome)

        self.act_quantize = QAction(t("量化 1/16"), self)
        self.act_quantize.setCheckable(True)
        self.act_quantize.setChecked(True)
        self.act_quantize.setToolTip(t("录音量化：开启时把录入的音符对齐到 1/16 音符网格"))
        self.act_quantize.toggled.connect(self._on_quantize_toggled)
        tb.addAction(self.act_quantize)

        self.act_mixer = QAction(t("混音台"), self)
        self.act_mixer.setCheckable(True)
        self.act_mixer.setToolTip(t("混音台：均衡、压缩、声像与推子"))
        self.act_mixer.toggled.connect(self._on_mixer_toggled)
        tb.addAction(self.act_mixer)

        self.act_automation = QAction(t("自动化"), self)
        self.act_automation.setCheckable(True)
        self.act_automation.setToolTip(t("自动化曲线：让音量、声像、EQ 增益、压缩阈值、效果干湿与主音量随时间变化"))
        self.act_automation.toggled.connect(self._on_automation_toggled)
        tb.addAction(self.act_automation)

        self.act_arrange = QAction(t("编排"), self)
        self.act_arrange.setCheckable(True)
        self.act_arrange.setToolTip(t("编排视图：全曲时间线总览（轨道 × 小节），管理片段、段落标记、速度映射与结构操作"))
        self.act_arrange.toggled.connect(self._on_arrangement_toggled)
        tb.addAction(self.act_arrange)

        tb.addSeparator()
        self.position_label = QLabel(t("位置 1:1:1"))
        self.position_label.setMinimumWidth(112)
        self.position_label.setToolTip(t("小节 : 拍 : 细分"))
        tb.addWidget(self.position_label)

        tb.addSeparator()
        self.vol_label = QLabel(t("总音量"))
        tb.addWidget(self.vol_label)
        self.master_slider = QSlider(Qt.Orientation.Horizontal)
        self.master_slider.setRange(0, 100)
        self.master_slider.setFixedWidth(110)
        self.master_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.master_slider.setToolTip(t("总音量 0–100%"))
        self.master_slider.valueChanged.connect(self._on_master_changed)
        tb.addWidget(self.master_slider)

        tb.addSeparator()
        self.act_export = QAction(t("导出音频"), self)
        self.act_export.setShortcut(QKeySequence("Ctrl+E"))
        self.act_export.setToolTip(t("导出音频：WAV / FLAC / AIFF / MP3 / OGG / 分轨，导出前分析峰值与响度（⌘E）"))
        self.act_export.triggered.connect(self.export_wav_interactive)
        tb.addAction(self.act_export)

        self.act_settings = QAction(t("设置…"), self)
        self.act_settings.setToolTip(t("工程名称、小节总数、循环区间"))
        self.act_settings.triggered.connect(self.open_song_settings)
        tb.addAction(self.act_settings)

        for b in tb.findChildren(QAbstractButton):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._update_undo_actions()

    def _build_central(self) -> None:
        central = QWidget()
        v = QVBoxLayout(central)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        splitter = _GripSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        self.track_panel = TrackListPanel()
        self.browser = AssetBrowserPanel()
        self.left_tabs = QTabWidget()
        self.left_tabs.setObjectName("leftTabs")
        self.left_tabs.setDocumentMode(True)
        self.left_tabs.setMinimumWidth(244)
        self.left_tabs.setMaximumWidth(360)
        self.left_tabs.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.left_tabs.addTab(self.track_panel, t("轨道"))
        self.left_tabs.addTab(self.browser, t("素材库"))
        self.left_tabs.tabBar().setExpanding(True)
        self.left_tabs.tabBar().setDrawBase(False)
        splitter.addWidget(self.left_tabs)

        editor = QWidget()
        editor.setMinimumWidth(420)
        self.editor_panel = editor
        el = QVBoxLayout(editor)
        el.setContentsMargins(0, 0, 0, 0)
        el.setSpacing(0)

        header = QWidget()
        header.setObjectName("editorHeader")
        header.setFixedHeight(34)
        hl = QHBoxLayout(header)
        hl.setContentsMargins(10, 3, 8, 3)
        hl.setSpacing(6)
        self.editor_title = _ElidedLabel(t("钢琴"))
        self.editor_title.setObjectName("editorTitle")
        hl.addWidget(self.editor_title)
        self.velocity_label = QLabel(t("力度"))
        hl.addWidget(self.velocity_label)
        self.velocity_spin = QSpinBox()
        self.velocity_spin.setRange(1, 127)
        self.velocity_spin.setFixedWidth(56)
        self.velocity_spin.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.velocity_spin.setKeyboardTracking(False)
        self.velocity_spin.setToolTip(t("所选音符的力度（1–127）：越大越响"))
        self.velocity_spin.setEnabled(False)
        self.velocity_spin.valueChanged.connect(self._on_velocity_spin_changed)
        hl.addWidget(self.velocity_spin)
        hl.addStretch(1)
        self.snap_label = QLabel(t("吸附"))
        hl.addWidget(self.snap_label)
        self.snap_combo = ComboBox()
        self.snap_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.snap_combo.setToolTip(t("网格吸附：新建 / 移动 / 调整长度时的最小步长"))
        for label, value in SNAP_OPTIONS:
            self.snap_combo.addItem(label, value)
        self.snap_combo.currentIndexChanged.connect(self._on_snap_changed)
        hl.addWidget(self.snap_combo)
        self.zoom_out_btn = QToolButton()
        self.zoom_out_btn.setIconSize(QSize(16, 16))
        self.zoom_out_btn.setToolTip(t("缩小时间轴（⌘-）"))
        self.zoom_out_btn.setFixedSize(26, 24)
        self.zoom_out_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.zoom_out_btn.clicked.connect(lambda: self.zoom_editor(-1))
        hl.addWidget(self.zoom_out_btn)
        self.zoom_in_btn = QToolButton()
        self.zoom_in_btn.setIconSize(QSize(16, 16))
        self.zoom_in_btn.setToolTip(t("放大时间轴（⌘=）"))
        self.zoom_in_btn.setFixedSize(26, 24)
        self.zoom_in_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.zoom_in_btn.clicked.connect(lambda: self.zoom_editor(1))
        hl.addWidget(self.zoom_in_btn)
        self.follow_btn = QToolButton()
        self.follow_btn.setObjectName("followBtn")
        self.follow_btn.setText(t("跟随"))
        self.follow_btn.setCheckable(True)
        self.follow_btn.setChecked(self._following)
        self.follow_btn.setFixedHeight(24)
        self.follow_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.follow_btn.setToolTip(t("跟随播放进度：播放时视图自动跟随播放头滚动；关闭后可自由滚动 / 拖动到任意位置"))
        self.follow_btn.toggled.connect(self._on_follow_toggled)
        hl.addWidget(self.follow_btn)
        el.addWidget(header)

        self.editor_stack = QStackedWidget()
        self.piano_roll = PianoRoll()
        self.piano_roll.set_velocity_lane_visible(self._velocity_lane_enabled)
        self.piano_roll.set_controller_lane_visible("bend", self._bend_lane_enabled)
        self.piano_roll.set_controller_lane_visible("mod", self._mod_lane_enabled)
        self.drum_grid = DrumGrid()
        self.mixer_panel = MixerPanel()
        self.empty_label = QLabel(t("没有轨道。\n点击左侧「＋ 添加轨道」，新建旋律轨（钢琴卷帘）或鼓组轨（步进鼓机）。"))
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setWordWrap(True)
        self.editor_stack.addWidget(self.piano_roll)
        self.editor_stack.addWidget(self.drum_grid)
        self.editor_stack.addWidget(self.mixer_panel)
        self.editor_stack.addWidget(self.empty_label)
        self.automation_editor = AutomationEditor()
        self.editor_stack.addWidget(self.automation_editor)
        self.arrangement_view = ArrangementView()
        self.editor_stack.addWidget(self.arrangement_view)
        el.addWidget(self.editor_stack, 1)
        self.lyrics_bar = LyricsPanel()
        self.lyrics_bar.setVisible(False)
        self.lyrics_bar.editRequested.connect(self.edit_lyrics_for)

        splitter.addWidget(editor)
        self.inspector = InspectorPanel()
        self.inspector.setVisible(False)
        splitter.addWidget(self.inspector)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)
        splitter.setSizes([280, 760, 220])
        self.splitter = splitter

        self.keyboard_panel = KeyboardPanel()
        v.addWidget(splitter, 1)
        bottom_row = QHBoxLayout()
        bottom_row.setContentsMargins(0, 0, 0, 0)
        bottom_row.setSpacing(0)
        bottom_row.addWidget(self.lyrics_bar, 0)
        bottom_row.addWidget(self.keyboard_panel, 1)
        v.addLayout(bottom_row)
        self.setCentralWidget(central)

    def _build_menus(self) -> None:
        mb = self.menuBar()

        m_file = mb.addMenu(t("文件"))
        self.menu_file = m_file
        self.act_new = QAction(t("新建"), self)
        self.act_new.setShortcut(QKeySequence.StandardKey.New)
        self.act_new.triggered.connect(self.new_project)
        self.act_open = QAction(t("打开…"), self)
        self.act_open.setShortcut(QKeySequence.StandardKey.Open)
        self.act_open.triggered.connect(self.open_project_dialog)
        self.act_import = QAction(t("导入工程（合并轨道）…"), self)
        self.act_import.setShortcut(QKeySequence("Ctrl+Shift+I"))
        self.act_import.setToolTip(t("把另一个工程文件中的轨道导入到当前工程（当前工程为空时直接采用其全部内容）"))
        self.act_import.triggered.connect(self.import_project_dialog)
        self.act_save = QAction(t("保存"), self)
        self.act_save.setShortcut(QKeySequence.StandardKey.Save)
        self.act_save.triggered.connect(self.save_project)
        self.act_save_as = QAction(t("另存为…"), self)
        self.act_save_as.setShortcut(QKeySequence.StandardKey.SaveAs)
        self.act_save_as.triggered.connect(self.save_project_as)
        self.recent_menu = QMenu(t("最近打开"), self)
        self._rebuild_recent_menu()
        self.examples_menu = QMenu(t("示例工程"), self)
        self._populate_examples_menu()
        self.act_import_pack = QAction(t("导入扩展包…"), self)
        self.act_import_pack.setToolTip(
            t("导入人声 / 音色扩展包（.zip / .fmcpkg）：支持 pack.json v2 声明式包与旧版 Python 扩展包，安装后立即生效，无需重启")
        )
        self.act_import_pack.triggered.connect(self.import_extension_pack_dialog)
        self.act_build_pack = QAction(t("制作扩展包…"), self)
        self.act_build_pack.setToolTip(
            t("把采样音频或 ONNX 语音模型目录打包成 .zip 扩展包，分享给别人后用「导入扩展包…」安装")
        )
        self.act_build_pack.triggered.connect(self.build_extension_pack_dialog)
        self.act_download_neural = QAction(t("下载神经人声运行库…"), self)
        self.act_download_neural.setToolTip(
            t("一键下载并安装神经人声运行库（约 {size} MB），装好后神经人声 / 神经女声等音色自动可用",
              size=NEURAL_RUNTIME_SIZE_MB)
        )
        self.act_download_neural.triggered.connect(self.download_neural_runtime_dialog)
        self.act_quit = QAction(t("退出"), self)
        self.act_quit.setShortcut(QKeySequence.StandardKey.Quit)
        self.act_quit.triggered.connect(self.close)
        self.act_export_midi = QAction(t("导出 MIDI…"), self)
        self.act_export_midi.setToolTip(t("导出为 MIDI 文件（每轨一个通道，可在其他音乐软件打开）"))
        self.act_export_midi.triggered.connect(self.export_midi_interactive)
        self.act_export_midi_batch = QAction(t("批量导出多轨 MIDI…"), self)
        self.act_export_midi_batch.setToolTip(t("导出完整工程 MIDI，并为每条轨道各导出单独的 MIDI 文件"))
        self.act_export_midi_batch.triggered.connect(self.export_midi_batch_interactive)
        self.act_import_midi = QAction(t("导入 MIDI…"), self)
        self.act_import_midi.setToolTip(t("导入 MIDI 文件（.mid）为轨道"))
        self.act_import_midi.triggered.connect(self.import_midi_dialog)
        self.act_import_midi_batch = QAction(t("批量导入 MIDI 文件…"), self)
        self.act_import_midi_batch.setToolTip(t("一次选择多个 MIDI 文件，合并导入为轨道"))
        self.act_import_midi_batch.triggered.connect(self.import_midi_batch_dialog)
        self.act_export_dawproject = QAction(t("导出 DAWproject…"), self)
        self.act_export_dawproject.setToolTip(t("导出为 DAWproject 1.0 工程包（project.xml + metadata.xml，可在支持 DAWproject 的软件中打开）"))
        self.act_export_dawproject.triggered.connect(self.export_dawproject_interactive)
        self.act_import_audio = QAction(t("导入音频…"), self)
        self.act_import_audio.setToolTip(t("导入 WAV / AIFF / FLAC / MP3 到音频轨（当前轨道不是音频轨时自动新建）"))
        self.act_import_audio.triggered.connect(self.import_audio_dialog)
        self.act_audio_analysis = QAction(t("音频分析…"), self)
        self.act_audio_analysis.setToolTip(t("从音频片段或文件分离人声 / 伴奏 / 鼓 / 贝斯，或自动扒谱为 MIDI 音符、识别人声歌词"))
        self.act_audio_analysis.triggered.connect(self.open_audio_analysis_dialog)
        self.act_mastering = QAction(t("母带处理…"), self)
        self.act_mastering.setToolTip(t("母带链：主均衡、总线压缩、砖墙限幅器与响度目标（LUFS 自动增益）"))
        self.act_mastering.triggered.connect(self.mastering_dialog)
        self.act_collect_files = QAction(t("收集文件并另存为…"), self)
        self.act_collect_files.setToolTip(t("把工程引用的音频文件收集到目标文件夹的 audio 目录，并另存工程"))
        self.act_collect_files.triggered.connect(self.collect_files_and_save)
        m_file.addAction(self.act_new)
        m_file.addAction(self.act_open)
        m_file.addAction(self.act_import)
        m_file.addAction(self.act_save)
        m_file.addAction(self.act_save_as)
        m_file.addMenu(self.recent_menu)
        m_file.addMenu(self.examples_menu)
        m_file.addAction(self.act_import_pack)
        m_file.addAction(self.act_build_pack)
        m_file.addAction(self.act_download_neural)
        m_file.addSeparator()
        m_file.addAction(self.act_export)
        m_file.addAction(self.act_export_midi)
        m_file.addAction(self.act_export_midi_batch)
        m_file.addAction(self.act_import_midi)
        m_file.addAction(self.act_import_midi_batch)
        m_file.addAction(self.act_export_dawproject)
        m_file.addAction(self.act_import_audio)
        m_file.addAction(self.act_audio_analysis)
        m_file.addSeparator()
        m_file.addAction(self.act_mastering)
        m_file.addAction(self.act_collect_files)
        m_file.addAction(self.act_settings)
        m_file.addSeparator()
        m_file.addAction(self.act_quit)

        m_edit = mb.addMenu(t("编辑"))
        self.menu_edit = m_edit
        self.act_delete_note = QAction(t("删除选中音符"), self)
        self.act_delete_note.setToolTip(t("在钢琴卷帘中删除当前选中的音符（Delete / Backspace）"))
        self.act_delete_note.triggered.connect(self._delete_selected_note)
        self.act_select_all = QAction(t("全选音符"), self)
        self.act_select_all.setShortcut(QKeySequence.StandardKey.SelectAll)
        self.act_select_all.triggered.connect(self._edit_select_all)
        self.act_copy = QAction(t("复制"), self)
        self.act_copy.setShortcut(QKeySequence.StandardKey.Copy)
        self.act_copy.triggered.connect(self._edit_copy)
        self.act_cut = QAction(t("剪切"), self)
        self.act_cut.setShortcut(QKeySequence.StandardKey.Cut)
        self.act_cut.triggered.connect(self._edit_cut)
        self.act_paste = QAction(t("粘贴到播放头"), self)
        self.act_paste.setShortcut(QKeySequence.StandardKey.Paste)
        self.act_paste.triggered.connect(self._edit_paste)
        self.act_duplicate = QAction(t("创建副本"), self)
        self.act_duplicate.setShortcut(QKeySequence("Ctrl+D"))
        self.act_duplicate.setToolTip(t("把选中的音符紧接在后面复制一份（⌘D）"))
        self.act_duplicate.triggered.connect(self._edit_duplicate)
        m_edit.addAction(self.act_undo)
        m_edit.addAction(self.act_redo)
        m_edit.addSeparator()
        m_edit.addAction(self.act_select_all)
        m_edit.addAction(self.act_copy)
        m_edit.addAction(self.act_cut)
        m_edit.addAction(self.act_paste)
        m_edit.addAction(self.act_duplicate)
        m_edit.addSeparator()
        m_edit.addAction(self.act_delete_note)

        m_play = mb.addMenu(t("播放"))
        self.menu_play = m_play
        self.act_go_start = QAction(t("回到起点"), self)
        self.act_go_start.setShortcut(QKeySequence(Qt.Key.Key_Return))
        self.act_go_start.triggered.connect(self.go_to_start)
        m_play.addAction(self.act_play)
        m_play.addAction(self.act_stop)
        m_play.addAction(self.act_record)
        m_play.addAction(self.act_record_audio)
        m_play.addAction(self.act_go_start)
        m_play.addSeparator()
        m_play.addAction(self.act_loop)
        m_play.addAction(self.act_metronome)
        m_play.addAction(self.act_quantize)

        m_track = mb.addMenu(t("轨道"))
        self.menu_track = m_track
        self.act_add_melody = QAction(t("添加旋律轨"), self)
        self.act_add_melody.triggered.connect(lambda: self.add_track("melody"))
        self.act_add_drum = QAction(t("添加鼓组轨"), self)
        self.act_add_drum.triggered.connect(lambda: self.add_track("drum"))
        self.act_add_audio = QAction(t("添加音频轨"), self)
        self.act_add_audio.triggered.connect(lambda: self.add_track("audio"))
        self.act_add_bus = QAction(t("添加总线轨（Bus）"), self)
        self.act_add_bus.setToolTip(
            t("新建一条总线（Bus）轨，最多 8 条；把轨道路由到总线上统一控制音量、声像、EQ、压缩与效果")
        )
        self.act_add_bus.triggered.connect(self.add_bus)
        self.act_rename = QAction(t("重命名当前轨道…"), self)
        self.act_rename.triggered.connect(lambda: self.rename_track(self.current_track_index))
        self.act_edit_lyrics = QAction(t("编辑歌词…"), self)
        self.act_edit_lyrics.setToolTip(t("按音符顺序填写人声音节歌词（人声 Vocal / 男声 Vocal 音色会按音节演唱）"))
        self.act_edit_lyrics.triggered.connect(self.edit_lyrics)
        self.act_rhythm_tools = QAction(t("节奏与量化工具…").replace("&", "&&"), self)
        self.act_rhythm_tools.setToolTip(t("Swing、Groove 模板、量化强度与人性化（作用于选中小节或整轨，可撤销）"))
        self.act_rhythm_tools.triggered.connect(self.open_rhythm_tools_dialog)
        self.act_chord_editor = QAction(t("和弦编辑器…"), self)
        self.act_chord_editor.setToolTip(t("标记当前小节和弦、使用常用和弦预设或一键铺和弦"))
        self.act_chord_editor.triggered.connect(self.open_chord_editor_dialog)
        self.act_load_sample = QAction(t("载入采样…"), self)
        self.act_load_sample.setToolTip(t("为当前旋律轨载入 WAV / AIFF 采样并切换为采样器乐器"))
        self.act_load_sample.triggered.connect(self.load_sampler_sample_dialog)
        self.act_channel = QAction(t("混音通道（均衡 / 压缩）…"), self)
        self.act_channel.setToolTip(t("编辑当前轨道的均衡与压缩器参数"))
        self.act_channel.triggered.connect(lambda: self.open_channel_dialog(self.current_track_index))
        self.act_reset_mix = QAction(t("复位当前轨道混音参数"), self)
        self.act_reset_mix.setToolTip(
            t("把当前轨道的音量、声像、效果、发送、均衡、压缩与自动化恢复为默认值")
        )
        self.act_reset_mix.triggered.connect(lambda: self.reset_track_mix(self.current_track_index))
        self.act_duplicate_track = QAction(t("复制当前轨道"), self)
        self.act_duplicate_track.triggered.connect(lambda: self.duplicate_track(self.current_track_index))
        self.act_move_up = QAction(t("上移当前轨道"), self)
        self.act_move_up.triggered.connect(lambda: self.move_track(self.current_track_index, -1))
        self.act_move_down = QAction(t("下移当前轨道"), self)
        self.act_move_down.triggered.connect(lambda: self.move_track(self.current_track_index, 1))
        self.act_delete_track = QAction(t("删除当前轨道"), self)
        self.act_delete_track.triggered.connect(lambda: self.delete_track(self.current_track_index))
        m_track.addAction(self.act_add_melody)
        m_track.addAction(self.act_add_drum)
        m_track.addAction(self.act_add_audio)
        m_track.addAction(self.act_record_audio)
        m_track.addAction(self.act_add_bus)
        m_track.addSeparator()
        m_track.addAction(self.act_rename)
        m_track.addAction(self.act_edit_lyrics)
        m_track.addAction(self.act_rhythm_tools)
        m_track.addAction(self.act_chord_editor)
        m_track.addAction(self.act_load_sample)
        m_track.addAction(self.act_channel)
        m_track.addAction(self.act_reset_mix)
        m_track.addAction(self.act_duplicate_track)
        m_track.addAction(self.act_move_up)
        m_track.addAction(self.act_move_down)
        m_track.addAction(self.act_delete_track)

        m_arr = mb.addMenu(t("编排"))
        self.menu_arrange = m_arr
        self.act_section_add = QAction(t("添加段落标记…"), self)
        self.act_section_add.setToolTip(t("在指定小节添加段落标记：主歌 / 副歌 / 桥段 / 间奏 / 尾奏 / 自定义"))
        self.act_section_add.triggered.connect(lambda: self.add_section_at_bar(None))
        self.act_markers = QAction(t("标记窗口…"), self)
        self.act_markers.setToolTip(t("段落 / 标记列表：跳转、重命名、排序、删除，导出带标记的 MIDI"))
        self.act_markers.triggered.connect(self.open_markers_dialog)
        self.act_tempo_map = QAction(t("速度与拍号映射…").replace("&", "&&"), self)
        self.act_tempo_map.setToolTip(t("多点速度变化（40–240 BPM，最多 8 个节点）与拍号变化"))
        self.act_tempo_map.triggered.connect(self.open_tempo_map_dialog)
        self.act_bars_copy = QAction(t("复制所选小节"), self)
        self.act_bars_copy.setShortcut(QKeySequence("Ctrl+Shift+C"))
        self.act_bars_copy.setToolTip(t("复制编排视图中选中的小节范围（所有轨道联动）"))
        self.act_bars_copy.triggered.connect(self.copy_bar_range)
        self.act_bars_paste = QAction(t("粘贴小节"), self)
        self.act_bars_paste.setShortcut(QKeySequence("Ctrl+Shift+V"))
        self.act_bars_paste.setToolTip(t("把复制的小节粘贴到所选范围之后或播放头位置（所有轨道联动，可撤销）"))
        self.act_bars_paste.triggered.connect(self.paste_bar_range)
        self.act_bars_insert = QAction(t("添加空白小节"), self)
        self.act_bars_insert.setToolTip(t("弹窗选择在任意小节前/后添加空白小节及数量（所有轨道联动，可撤销）"))
        self.act_bars_insert.triggered.connect(self.quick_add_bar)
        self.act_bars_delete = QAction(t("删除所选小节"), self)
        self.act_bars_delete.setToolTip(t("删除选中的小节范围（所有轨道联动，可撤销）"))
        self.act_bars_delete.triggered.connect(self.delete_bar_range)
        self.act_bars_move = QAction(t("移动所选小节到播放头"), self)
        self.act_bars_move.setToolTip(t("把选中的小节整体移动到播放头所在小节（所有轨道联动，可撤销）"))
        self.act_bars_move.triggered.connect(self.move_bar_range_to_playhead)
        self.act_double_structure = QAction(t("加倍结构"), self)
        self.act_double_structure.setToolTip(t("把整曲结构复制一遍接在后面（小节数 ×2，可撤销）"))
        self.act_double_structure.triggered.connect(self.double_structure)
        self.act_halve_structure = QAction(t("缩短一半"), self)
        self.act_halve_structure.setToolTip(t("把整曲结构缩短为前半部分（小节数 ÷2，可撤销）"))
        self.act_halve_structure.triggered.connect(self.halve_structure)
        m_arr.addAction(self.act_arrange)
        m_arr.addSeparator()
        m_arr.addAction(self.act_section_add)
        m_arr.addAction(self.act_markers)
        m_arr.addAction(self.act_tempo_map)
        m_arr.addSeparator()
        m_arr.addAction(self.act_bars_copy)
        m_arr.addAction(self.act_bars_paste)
        m_arr.addAction(self.act_bars_insert)
        m_arr.addAction(self.act_bars_delete)
        m_arr.addAction(self.act_bars_move)
        m_arr.addSeparator()
        m_arr.addAction(self.act_double_structure)
        m_arr.addAction(self.act_halve_structure)

        m_view = mb.addMenu(t("视图"))
        self.menu_view = m_view
        self.act_zoom_in = QAction(t("放大时间轴"), self)
        self.act_zoom_in.setShortcuts([QKeySequence("Ctrl+="), QKeySequence("Ctrl+Shift+=")])
        self.act_zoom_in.triggered.connect(lambda: self.zoom_editor(1))
        self.act_zoom_out = QAction(t("缩小时间轴"), self)
        self.act_zoom_out.setShortcut(QKeySequence("Ctrl+-"))
        self.act_zoom_out.triggered.connect(lambda: self.zoom_editor(-1))
        m_view.addAction(self.act_zoom_in)
        m_view.addAction(self.act_zoom_out)
        m_view.addSeparator()
        self.act_velocity_lane = QAction(t("显示力度条"), self)
        self.act_velocity_lane.setCheckable(True)
        self.act_velocity_lane.setChecked(self._velocity_lane_enabled)
        self.act_velocity_lane.setToolTip(t("在钢琴卷帘底部显示力度条"))
        self.act_velocity_lane.toggled.connect(self._on_velocity_lane_toggled)
        m_view.addAction(self.act_velocity_lane)
        self.act_bend_lane = QAction(t("显示弯音控制车道"), self)
        self.act_bend_lane.setCheckable(True)
        self.act_bend_lane.setChecked(self._bend_lane_enabled)
        self.act_bend_lane.setToolTip(t("在钢琴卷帘底部显示弯音控制器车道，可绘制 ±2 半音曲线"))
        self.act_bend_lane.toggled.connect(self._on_bend_lane_toggled)
        m_view.addAction(self.act_bend_lane)
        self.act_mod_lane = QAction(t("显示调制控制车道"), self)
        self.act_mod_lane.setCheckable(True)
        self.act_mod_lane.setChecked(self._mod_lane_enabled)
        self.act_mod_lane.setToolTip(t("在钢琴卷帘底部显示调制（CC1）控制器车道"))
        self.act_mod_lane.toggled.connect(self._on_mod_lane_toggled)
        m_view.addAction(self.act_mod_lane)
        m_view.addAction(self.act_mixer)
        m_view.addAction(self.act_automation)
        m_view.addAction(self.act_arrange)
        self.act_follow = QAction(t("跟随播放进度"), self)
        self.act_follow.setCheckable(True)
        self.act_follow.setChecked(self._following)
        self.act_follow.setToolTip(t("跟随播放进度：播放时视图自动跟随播放头滚动；关闭后可自由滚动 / 拖动到任意位置"))
        self.act_follow.toggled.connect(self._on_follow_toggled)
        m_view.addAction(self.act_follow)
        m_view.addSeparator()
        self.theme_menu = m_view.addMenu(t("主题"))
        self._theme_group = QActionGroup(self)
        self._theme_group.setExclusive(True)
        self._theme_actions: dict[str, QAction] = {}
        for key, label in THEME_LABELS:
            act = QAction(t(label), self)
            act.setCheckable(True)
            act.setChecked(key == self._theme_mode)
            act.triggered.connect(lambda checked=False, k=key: self.set_theme_mode(k))
            self._theme_group.addAction(act)
            self.theme_menu.addAction(act)
            self._theme_actions[key] = act
        self.language_menu = m_view.addMenu(t("语言"))
        self._language_group = QActionGroup(self)
        self._language_group.setExclusive(True)
        self._language_actions: dict[str, QAction] = {}
        for code in LANGUAGE_ORDER:
            act = QAction(LANGUAGES[code], self)
            act.setCheckable(True)
            act.setChecked(code == get_language())
            act.triggered.connect(lambda checked=False, c=code: self._set_language(c))
            self._language_group.addAction(act)
            self.language_menu.addAction(act)
            self._language_actions[code] = act

        m_plugins = mb.addMenu(t("插件"))
        self.menu_plugins = m_plugins
        self.act_plugin_manager = QAction(t("插件管理…"), self)
        self.act_plugin_manager.setToolTip(t("扫描并管理 AU / VST3 插件：启用、停用或从 FarisMC 卸载"))
        self.act_plugin_manager.triggered.connect(self.open_plugin_manager)
        self.act_add_effect_plugin = QAction(t("添加效果插件…"), self)
        self.act_add_effect_plugin.setToolTip(t("为当前轨道添加 AU / VST3 插入效果插件"))
        self.act_add_effect_plugin.triggered.connect(self._add_effect_plugin_dialog)
        self.act_edit_effect_plugin = QAction(t("编辑效果插件…"), self)
        self.act_edit_effect_plugin.setToolTip(t("编辑当前轨道某个插入效果插件的参数"))
        self.act_edit_effect_plugin.triggered.connect(self._edit_effect_plugin_dialog)
        m_plugins.addAction(self.act_plugin_manager)
        m_plugins.addSeparator()
        m_plugins.addAction(self.act_add_effect_plugin)
        m_plugins.addAction(self.act_edit_effect_plugin)

        m_midi = mb.addMenu(t("MIDI"))
        self.menu_midi = m_midi
        self.act_midi_enable = QAction(t("启用外接 MIDI 输入"), self)
        self.act_midi_enable.setCheckable(True)
        self.act_midi_enable.setChecked(bool(self._midi_pref))
        self.act_midi_enable.setEnabled(self.midi_input.supported)
        self.act_midi_enable.toggled.connect(self._on_midi_enabled_toggled)
        self.act_midi_refresh = QAction(t("刷新 MIDI 设备"), self)
        self.act_midi_refresh.triggered.connect(self._refresh_midi_devices)
        self.midi_device_info = QAction(t("未检测到 MIDI 输入设备"), self)
        self.midi_device_info.setEnabled(False)
        m_midi.addAction(self.act_midi_enable)
        m_midi.addAction(self.act_midi_refresh)
        m_midi.addAction(self.midi_device_info)
        m_midi.addSeparator()
        self.act_midi_clock_out = QAction(t("MIDI 时钟输出（24 PPQ）"), self)
        self.act_midi_clock_out.setCheckable(True)
        self.act_midi_clock_out.setChecked(bool(self._midi_clock_pref))
        self.act_midi_clock_out.setEnabled(self.midi_clock.supported)
        self.act_midi_clock_out.setToolTip(t("作为 MIDI Clock Master 向所有 MIDI 输出目标发送 Start / Continue / Stop / Song Position 与 24 PPQ 时钟，用于同步硬件合成器或其他软件"))
        self.act_midi_clock_out.toggled.connect(self._on_midi_clock_out_toggled)
        self.act_midi_virtual_port = QAction(t("虚拟 MIDI 输出端口（{name}）", name=self.midi_clock.virtual_name), self)
        self.act_midi_virtual_port.setCheckable(True)
        self.act_midi_virtual_port.setChecked(bool(self._midi_virtual_pref))
        self.act_midi_virtual_port.setEnabled(self.midi_clock.supported)
        self.act_midi_virtual_port.setToolTip(t("创建系统可见的虚拟 MIDI 输出源，其他软件（DAW / 音序器）可连接它接收同步信号"))
        self.act_midi_virtual_port.toggled.connect(self._on_midi_virtual_port_toggled)
        self.midi_clock_info = QAction(t("MIDI 时钟输出：关"), self)
        self.midi_clock_info.setEnabled(False)
        m_midi.addAction(self.act_midi_clock_out)
        m_midi.addAction(self.act_midi_virtual_port)
        m_midi.addAction(self.midi_clock_info)
        m_midi.addSeparator()
        self.act_link_enable = QAction(t("启用 Ableton Link（节拍同步）"), self)
        self.act_link_enable.setCheckable(True)
        self.act_link_enable.setChecked(bool(self._link_pref))
        self.act_link_enable.setEnabled(self.link_sync.supported)
        self.act_link_enable.setToolTip(t("与其他 Ableton Link 参与者同步速度与节拍相位（仅同步节拍，不传音频）"))
        self.act_link_enable.toggled.connect(self._on_link_toggled)
        self.link_info = QAction(t("Ableton Link：关"), self)
        self.link_info.setEnabled(False)
        m_midi.addAction(self.act_link_enable)
        m_midi.addAction(self.link_info)

        m_help = mb.addMenu(t("帮助"))
        self.menu_help = m_help
        self.act_shortcuts = QAction(t("快捷键速查"), self)
        self.act_shortcuts.triggered.connect(self.show_shortcuts_help)
        self.act_about = QAction(t("关于 {app}", app=APP_NAME), self)
        self.act_about.triggered.connect(self.show_about)
        m_help.addAction(self.act_shortcuts)
        m_help.addAction(self.act_about)

    def _build_statusbar(self) -> None:
        sb = self.statusBar()
        self.status_label = QLabel("")
        sb.addWidget(self.status_label, 1)
        self.render_status_label = QLabel("")
        self.render_status_label.setVisible(False)
        sb.addPermanentWidget(self.render_status_label)
        self.meter = LevelMeter()
        sb.addPermanentWidget(self.meter)
        if self.engine.available:
            self._default_status = t("就绪 · 空格播放/暂停 · 点击钢琴卷帘添加音符 · 电脑键盘弹奏虚拟钢琴")
        else:
            self._default_status = t("音频输出不可用（静音模式）——仍可编辑、保存与导出 WAV")
        self._set_status(self._default_status)

    def _wire_signals(self) -> None:
        tp = self.track_panel
        tp.trackSelected.connect(self._on_track_clicked)
        tp.trackChanged.connect(self._on_track_changed)
        tp.addRequested.connect(self.add_track)
        tp.renameRequested.connect(self.rename_track)
        tp.deleteRequested.connect(self.delete_track)
        tp.duplicateRequested.connect(self.duplicate_track)
        tp.moveUpRequested.connect(lambda i: self.move_track(i, -1))
        tp.moveDownRequested.connect(lambda i: self.move_track(i, 1))

        for editor in (self.piano_roll, self.drum_grid):
            editor.notesChanged.connect(self._on_notes_changed)
            editor.playheadRequested.connect(self._on_playhead_requested)
            editor.previewRequested.connect(self._on_preview_requested)
        self.piano_roll.selectionChanged.connect(self._on_selection_changed)
        self.piano_roll.lyricsRequested.connect(self.edit_lyrics)
        self.automation_editor.changed.connect(self._on_automation_changed)

        cv = self.arrangement_view.canvas
        cv.clipSelected.connect(self._on_clip_selected)
        cv.clipActivated.connect(self._on_clip_activated)
        cv.clipMoveRequested.connect(self._on_clip_move_requested)
        cv.clipResizeRequested.connect(self._on_clip_resize_requested)
        cv.clipLeftResizeRequested.connect(self._on_clip_left_resize_requested)
        cv.clipRenameRequested.connect(self.rename_clip_interactive)
        cv.clipColorRequested.connect(self.cycle_clip_color)
        cv.clipLoopRequested.connect(self.edit_clip_loop)
        cv.clipLoopClearRequested.connect(self.clear_clip_loop)
        cv.clipDuplicateRequested.connect(self.duplicate_clip_at)
        cv.clipDeleteRequested.connect(self.delete_clip_by_id)
        cv.clipJumpRequested.connect(self.jump_to_clip)
        cv.audioClipEditRequested.connect(self.edit_audio_clip_dialog)
        cv.audioClipSplitRequested.connect(self.split_audio_clip_at)
        cv.audioClipFadeRequested.connect(self.set_audio_clip_fades)
        cv.audioClipToggleRequested.connect(self.toggle_audio_clip_flag)
        cv.audioClipNormalizeRequested.connect(self.normalize_audio_clip)
        cv.audioClipRecordTakeRequested.connect(self.record_audio_take_for_clip)
        cv.audioClipTakeCompRequested.connect(self.edit_take_comp_dialog)
        cv.materializeRequested.connect(self._on_materialize_requested)
        cv.seekRequested.connect(self._on_playhead_requested)
        cv.trackSelected.connect(self._on_arrange_track_selected)
        cv.barRangeSelected.connect(self._on_bar_range_selected)
        cv.sectionAddRequested.connect(self.add_section_at_bar)
        cv.sectionActivated.connect(self.edit_section_dialog)
        cv.sectionDeleteRequested.connect(self.delete_section)
        cv.barRangeDeleteRequested.connect(self.delete_bar_range)
        cv.barRangeCleared.connect(self._on_bar_range_cleared)
        cv.markersRequested.connect(self.open_markers_dialog)
        cv.tempoRequested.connect(self.open_tempo_map_dialog)
        self.arrangement_view.addBarRequested.connect(self.quick_add_bar)
        self.arrangement_view.addSectionRequested.connect(lambda: self.add_section_at_bar(None))
        self.arrangement_view.markersRequested.connect(self.open_markers_dialog)
        self.arrangement_view.tempoRequested.connect(self.open_tempo_map_dialog)

        self.keyboard_panel.notePressed.connect(self._on_keyboard_note_on)
        self.keyboard_panel.noteReleased.connect(self._on_keyboard_note_off)
        self.keyboard_panel.padTriggered.connect(self._on_pad_triggered)
        mp = self.mixer_panel
        mp.trackSelected.connect(self._on_track_clicked)
        mp.trackChanged.connect(self._on_mixer_track_changed)
        mp.editRequested.connect(self.open_channel_dialog)
        mp.masterChanged.connect(self._on_mixer_master_changed)
        mp.limiterToggled.connect(self._on_limiter_toggled)
        mp.busChanged.connect(self._on_mixer_bus_changed)
        mp.busEditRequested.connect(self.open_bus_dialog)
        mp.busDeleteRequested.connect(self.delete_bus)
        mp.returnChanged.connect(self._on_mixer_return_changed)
        mp.addBusRequested.connect(self.add_bus)
        mp.resetRequested.connect(self.reset_track_mix)
        self.undo_stack.changed.connect(self._update_undo_actions)
        self.inspector.synthParamsChanged.connect(self._on_inspector_synth_params)
        self.inspector.arpChanged.connect(self._on_inspector_arp)
        self.inspector.scaleChanged.connect(self._on_inspector_scale)
        self.inspector.samplerChanged.connect(self._on_inspector_sampler)
        self.inspector.sampleLoadRequested.connect(self.load_sampler_sample_dialog)
        self.inspector.pluginInstrumentChanged.connect(self._on_inspector_plugin_instrument)
        self.inspector.pluginEffectAddRequested.connect(self._on_plugin_effect_add)
        self.inspector.pluginEffectEditRequested.connect(self._on_plugin_effect_edit)
        self.inspector.pluginEffectRemoveRequested.connect(self._on_plugin_effect_remove)
        self.inspector.pluginEffectToggled.connect(self._on_plugin_effect_toggled)
        self.midi_input.noteOn.connect(self._on_midi_input_note_on)
        self.midi_input.noteOff.connect(self._on_midi_input_note_off)
        self.midi_input.pitchBend.connect(self._on_midi_input_pitch_bend)
        self.midi_input.controlChange.connect(self._on_midi_input_control_change)
        self.midi_input.aftertouch.connect(self._on_midi_input_aftertouch)
        self.midi_input.devicesChanged.connect(self._on_midi_devices_changed)
        self.midi_input.started.connect(self._on_midi_input_started)
        self.midi_clock.destinationsChanged.connect(self._on_midi_clock_destinations_changed)
        self.link_sync.statusChanged.connect(self._on_link_status_changed)
        self.link_sync.tempoChanged.connect(self._on_link_tempo_changed)
        self.browser.previewRequested.connect(self._preview_library_item)
        self.browser.stopPreviewRequested.connect(self._stop_library_preview)
        self.browser.insertRequested.connect(self._insert_library_item)
        self.browser.templateRequested.connect(self._new_from_template_item)
        self.browser.importRequested.connect(self.import_library_file_dialog)
        self.browser.openFolderRequested.connect(self.open_library_folder)
        self.piano_roll.libraryDropRequested.connect(self._on_editor_library_drop)
        self.drum_grid.libraryDropRequested.connect(self._on_editor_library_drop)
        self.arrangement_view.canvas.libraryDropRequested.connect(self._on_arrangement_library_drop)
        self.track_panel.libraryDropRequested.connect(self._on_track_list_library_drop)

    # ================================================================== 主题 / 设置
    @property
    def theme_mode(self) -> str:
        return self._theme_mode

    @property
    def effective_theme(self) -> str:
        return theme.current()

    def _apply_app_palette(self) -> None:
        app = QApplication.instance()
        if app is None:
            return
        pal = QPalette()
        pal.setColor(QPalette.ColorRole.Window, QColor(theme.WINDOW_BG))
        pal.setColor(QPalette.ColorRole.WindowText, QColor(theme.TEXT))
        pal.setColor(QPalette.ColorRole.Base, QColor(theme.PANEL_BG))
        pal.setColor(QPalette.ColorRole.AlternateBase, QColor(theme.ROW_BLACK))
        pal.setColor(QPalette.ColorRole.Text, QColor(theme.TEXT))
        pal.setColor(QPalette.ColorRole.Button, QColor(theme.TOOLBAR_BG))
        pal.setColor(QPalette.ColorRole.ButtonText, QColor(theme.TEXT))
        pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(theme.PANEL_BG))
        pal.setColor(QPalette.ColorRole.ToolTipText, QColor(theme.TEXT))
        pal.setColor(QPalette.ColorRole.Highlight, QColor(theme.ACCENT))
        pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
        pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(theme.TEXT_DIM))
        app.setPalette(pal)

    def _apply_theme(self) -> None:
        theme.set_theme(self._theme_mode)
        self._apply_app_palette()
        self.setStyleSheet(theme.qss())
        for i in range(self.splitter.count()):
            handle = self.splitter.handle(i)
            if handle is not None:
                handle.update()
        small = f"color:{theme.TEXT}; font-size:12px; font-weight:600;"
        self.snap_label.setStyleSheet(small)
        self.velocity_label.setStyleSheet(small)
        self.empty_label.setStyleSheet(f"color:{theme.TEXT_DIM};")
        self.track_panel.refresh_theme()
        self.mixer_panel.refresh_theme()
        self.automation_editor.refresh_theme()
        self.arrangement_view.refresh_theme()
        self.browser.refresh_theme()
        self._refresh_icons()
        self._update_record_action()
        for w in (self.piano_roll, self.drum_grid, self.keyboard_panel.piano,
                  self.keyboard_panel.pads, self.meter):
            w.update()

    def set_theme_mode(self, mode: str) -> None:
        if mode not in theme.THEME_MODES:
            mode = "system"
        self._theme_mode = mode
        self.settings.setValue("ui/theme", mode)
        self.settings.sync()
        self._apply_theme()
        act = self._theme_actions.get(mode)
        if act is not None and not act.isChecked():
            act.setChecked(True)
        label = dict(THEME_LABELS)[mode]
        current = t("深色") if theme.is_dark() else t("浅色")
        self._set_status(t("主题：{label}（当前{current}）", label=t(label), current=current))

    def _apply_layout_direction(self) -> None:
        direction = (
            Qt.LayoutDirection.RightToLeft
            if is_rtl()
            else Qt.LayoutDirection.LeftToRight
        )
        app = QApplication.instance()
        if app is not None:
            app.setLayoutDirection(direction)
        self.setLayoutDirection(direction)

    def _set_language(self, code: str) -> None:
        chosen = set_language(code)
        self.settings.setValue("ui/language", chosen)
        self.settings.sync()
        self._apply_layout_direction()
        for c, act in self._language_actions.items():
            act.setChecked(c == chosen)
        self._retranslate()
        self._set_status(t("界面语言已切换为：{language}", language=LANGUAGES.get(chosen, chosen)))

    def _retranslate(self) -> None:
        self.toolbar.setWindowTitle(t("主工具栏"))
        self._update_play_action()
        self.act_stop.setText(t("停止"))
        self.act_stop.setToolTip(t("停止并回到起点"))
        self._update_record_action()
        self.act_loop.setText(t("循环"))
        self.act_loop.setToolTip(t("循环播放当前循环区间（L）；区间在「设置」中修改"))
        self.bpm_spin.setToolTip(t("速度：每分钟拍数（40–240）"))
        self.ts_combo.setToolTip(t("拍号"))
        self.ts_custom_num.setToolTip(t("自定义拍号的分子（1–32）"))
        self.ts_custom_slash.setToolTip(t("自定义拍号：分子 1–32，分母 1 / 2 / 4 / 8 / 16，如 7/8"))
        self.ts_custom_den.setToolTip(t("自定义拍号的分母（1 / 2 / 4 / 8 / 16）"))
        self.act_metronome.setText(t("节拍器"))
        self.act_metronome.setToolTip(t("节拍器开关（M）：仅在播放时发声，不包含在导出文件中"))
        self.act_quantize.setText(t("量化 1/16"))
        self.act_quantize.setToolTip(t("录音量化：开启时把录入的音符对齐到 1/16 音符网格"))
        self.act_mixer.setText(t("混音台"))
        self.act_mixer.setToolTip(t("混音台：均衡、压缩、声像与推子"))
        self.act_automation.setText(t("自动化"))
        self.act_automation.setToolTip(t("自动化曲线：让音量、声像、EQ 增益、压缩阈值、效果干湿与主音量随时间变化"))
        self.act_arrange.setText(t("编排"))
        self.act_arrange.setToolTip(t("编排视图：全曲时间线总览（轨道 × 小节），管理片段、段落标记、速度映射与结构操作"))
        self.position_label.setToolTip(t("小节 : 拍 : 细分"))
        self.vol_label.setText(t("总音量"))
        self.master_slider.setToolTip(t("总音量 0–100%"))
        self.act_export.setText(t("导出音频"))
        self.act_export.setToolTip(t("导出音频：WAV / FLAC / AIFF / MP3 / OGG / 分轨，导出前分析峰值与响度（⌘E）"))
        self.act_settings.setText(t("设置…"))
        self.act_settings.setToolTip(t("工程名称、小节总数、循环区间"))

        self.velocity_label.setText(t("力度"))
        self.velocity_spin.setToolTip(t("所选音符的力度（1–127）：越大越响"))
        self.snap_label.setText(t("吸附"))
        self.snap_combo.setToolTip(t("网格吸附：新建 / 移动 / 调整长度时的最小步长"))
        self.zoom_out_btn.setToolTip(t("缩小时间轴（⌘-）"))
        self.zoom_in_btn.setToolTip(t("放大时间轴（⌘=）"))
        self.follow_btn.setText(t("跟随"))
        self.follow_btn.setToolTip(t("跟随播放进度：播放时视图自动跟随播放头滚动；关闭后可自由滚动 / 拖动到任意位置"))
        self.act_follow.setText(t("跟随播放进度"))
        self.act_follow.setToolTip(t("跟随播放进度：播放时视图自动跟随播放头滚动；关闭后可自由滚动 / 拖动到任意位置"))
        self.empty_label.setText(t("没有轨道。\n点击左侧「＋ 添加轨道」，新建旋律轨（钢琴卷帘）、鼓组轨（步进鼓机）或音频轨（录音 / 导入音频）。"))

        self.menu_file.setTitle(t("文件"))
        self.act_new.setText(t("新建"))
        self.act_open.setText(t("打开…"))
        self.act_import.setText(t("导入工程（合并轨道）…"))
        self.act_import.setToolTip(t("把另一个工程文件中的轨道导入到当前工程（当前工程为空时直接采用其全部内容）"))
        self.act_save.setText(t("保存"))
        self.act_save_as.setText(t("另存为…"))
        self.recent_menu.setTitle(t("最近打开"))
        self._rebuild_recent_menu()
        self.examples_menu.setTitle(t("示例工程"))
        self.act_import_pack.setText(t("导入扩展包…"))
        self.act_import_pack.setToolTip(
            t("导入人声 / 音色扩展包（.zip / .fmcpkg）：支持 pack.json v2 声明式包与旧版 Python 扩展包，安装后立即生效，无需重启")
        )
        self.act_build_pack.setText(t("制作扩展包…"))
        self.act_build_pack.setToolTip(
            t("把采样音频或 ONNX 语音模型目录打包成 .zip 扩展包，分享给别人后用「导入扩展包…」安装")
        )
        self.act_download_neural.setText(t("下载神经人声运行库…"))
        self.act_download_neural.setToolTip(
            t("一键下载并安装神经人声运行库（约 {size} MB），装好后神经人声 / 神经女声等音色自动可用",
              size=NEURAL_RUNTIME_SIZE_MB)
        )
        self.act_quit.setText(t("退出"))
        self.act_export_midi.setText(t("导出 MIDI…"))
        self.act_export_midi.setToolTip(t("导出为 MIDI 文件（每轨一个通道，可在其他音乐软件打开）"))
        self.act_export_midi_batch.setText(t("批量导出多轨 MIDI…"))
        self.act_export_midi_batch.setToolTip(t("导出完整工程 MIDI，并为每条轨道各导出单独的 MIDI 文件"))
        self.act_import_midi.setText(t("导入 MIDI…"))
        self.act_import_midi.setToolTip(t("导入 MIDI 文件（.mid）为轨道"))
        self.act_import_midi_batch.setText(t("批量导入 MIDI 文件…"))
        self.act_import_midi_batch.setToolTip(t("一次选择多个 MIDI 文件，合并导入为轨道"))
        self.act_export_dawproject.setText(t("导出 DAWproject…"))
        self.act_export_dawproject.setToolTip(t("导出为 DAWproject 1.0 工程包（project.xml + metadata.xml，可在支持 DAWproject 的软件中打开）"))
        self.act_import_audio.setText(t("导入音频…"))
        self.act_import_audio.setToolTip(t("导入 WAV / AIFF / FLAC / MP3 到音频轨（当前轨道不是音频轨时自动新建）"))
        self.act_audio_analysis.setText(t("音频分析…"))
        self.act_audio_analysis.setToolTip(t("从音频片段或文件分离人声 / 伴奏 / 鼓 / 贝斯，或自动扒谱为 MIDI 音符、识别人声歌词"))
        self.act_mastering.setText(t("母带处理…"))
        self.act_mastering.setToolTip(t("母带链：主均衡、总线压缩、砖墙限幅器与响度目标（LUFS 自动增益）"))
        self.act_collect_files.setText(t("收集文件并另存为…"))
        self.act_collect_files.setToolTip(t("把工程引用的音频文件收集到目标文件夹的 audio 目录，并另存工程"))

        self.menu_edit.setTitle(t("编辑"))
        self.act_undo.setText(t("撤销"))
        self.act_undo.setToolTip(t("回退：撤销上一步（⌘Z）"))
        self.act_redo.setText(t("重做"))
        self.act_redo.setToolTip(t("前进：恢复已撤销的操作（⇧⌘Z）"))
        self.act_delete_note.setText(t("删除选中音符"))
        self.act_delete_note.setToolTip(t("在钢琴卷帘中删除当前选中的音符（Delete / Backspace）"))
        self.act_select_all.setText(t("全选音符"))
        self.act_copy.setText(t("复制"))
        self.act_cut.setText(t("剪切"))
        self.act_paste.setText(t("粘贴到播放头"))
        self.act_duplicate.setText(t("创建副本"))
        self.act_duplicate.setToolTip(t("把选中的音符紧接在后面复制一份（⌘D）"))

        self.menu_play.setTitle(t("播放"))
        self.act_go_start.setText(t("回到起点"))

        self.menu_track.setTitle(t("轨道"))
        self.act_add_melody.setText(t("添加旋律轨"))
        self.act_add_drum.setText(t("添加鼓组轨"))
        self.act_add_audio.setText(t("添加音频轨"))
        self.act_record_audio.setText(t("录制音频…"))
        self.act_record_audio.setToolTip(t("录制音频：打开麦克风录音面板，直接录到音频轨"))
        self.act_add_bus.setText(t("添加总线轨（Bus）"))
        self.act_add_bus.setToolTip(
            t("新建一条总线（Bus）轨，最多 8 条；把轨道路由到总线上统一控制音量、声像、EQ、压缩与效果")
        )
        self.act_rename.setText(t("重命名当前轨道…"))
        self.act_edit_lyrics.setText(t("编辑歌词…"))
        self.act_edit_lyrics.setToolTip(t("按音符顺序填写人声音节歌词（人声 Vocal / 男声 Vocal 音色会按音节演唱）"))
        self.act_rhythm_tools.setText(t("节奏与量化工具…").replace("&", "&&"))
        self.act_rhythm_tools.setToolTip(t("Swing、Groove 模板、量化强度与人性化（作用于选中小节或整轨，可撤销）"))
        self.act_chord_editor.setText(t("和弦编辑器…"))
        self.act_chord_editor.setToolTip(t("标记当前小节和弦、使用常用和弦预设或一键铺和弦"))
        self.act_load_sample.setText(t("载入采样…"))
        self.act_load_sample.setToolTip(t("为当前旋律轨载入 WAV / AIFF 采样并切换为采样器乐器"))
        self.act_channel.setText(t("混音通道（均衡 / 压缩）…"))
        self.act_channel.setToolTip(t("编辑当前轨道的均衡与压缩器参数"))
        self.act_reset_mix.setText(t("复位当前轨道混音参数"))
        self.act_reset_mix.setToolTip(t("把当前轨道的音量、声像、效果、发送、均衡、压缩与自动化恢复为默认值"))
        self.act_duplicate_track.setText(t("复制当前轨道"))
        self.act_move_up.setText(t("上移当前轨道"))
        self.act_move_down.setText(t("下移当前轨道"))
        self.act_delete_track.setText(t("删除当前轨道"))

        self.menu_arrange.setTitle(t("编排"))
        self.act_section_add.setText(t("添加段落标记…"))
        self.act_section_add.setToolTip(t("在指定小节添加段落标记：主歌 / 副歌 / 桥段 / 间奏 / 尾奏 / 自定义"))
        self.act_markers.setText(t("标记窗口…"))
        self.act_markers.setToolTip(t("段落 / 标记列表：跳转、重命名、排序、删除，导出带标记的 MIDI"))
        self.act_tempo_map.setText(t("速度与拍号映射…").replace("&", "&&"))
        self.act_tempo_map.setToolTip(t("多点速度变化（40–240 BPM，最多 8 个节点）与拍号变化"))
        self.act_bars_copy.setText(t("复制所选小节"))
        self.act_bars_copy.setToolTip(t("复制编排视图中选中的小节范围（所有轨道联动）"))
        self.act_bars_paste.setText(t("粘贴小节"))
        self.act_bars_paste.setToolTip(t("把复制的小节粘贴到所选范围之后或播放头位置（所有轨道联动，可撤销）"))
        self.act_bars_insert.setText(t("添加空白小节"))
        self.act_bars_insert.setToolTip(t("弹窗选择在任意小节前/后添加空白小节及数量（所有轨道联动，可撤销）"))
        self.act_bars_delete.setText(t("删除所选小节"))
        self.act_bars_delete.setToolTip(t("删除选中的小节范围（所有轨道联动，可撤销）"))
        self.act_bars_move.setText(t("移动所选小节到播放头"))
        self.act_bars_move.setToolTip(t("把选中的小节整体移动到播放头所在小节（所有轨道联动，可撤销）"))
        self.act_double_structure.setText(t("加倍结构"))
        self.act_double_structure.setToolTip(t("把整曲结构复制一遍接在后面（小节数 ×2，可撤销）"))
        self.act_halve_structure.setText(t("缩短一半"))
        self.act_halve_structure.setToolTip(t("把整曲结构缩短为前半部分（小节数 ÷2，可撤销）"))

        self.menu_view.setTitle(t("视图"))
        self.act_zoom_in.setText(t("放大时间轴"))
        self.act_zoom_out.setText(t("缩小时间轴"))
        self.act_velocity_lane.setText(t("显示力度条"))
        self.act_velocity_lane.setToolTip(t("在钢琴卷帘底部显示力度条"))
        self.act_bend_lane.setText(t("显示弯音控制车道"))
        self.act_bend_lane.setToolTip(t("在钢琴卷帘底部显示弯音控制器车道，可绘制 ±2 半音曲线"))
        self.act_mod_lane.setText(t("显示调制控制车道"))
        self.act_mod_lane.setToolTip(t("在钢琴卷帘底部显示调制（CC1）控制器车道"))
        self.theme_menu.setTitle(t("主题"))
        for key, label in THEME_LABELS:
            self._theme_actions[key].setText(t(label))
        self.language_menu.setTitle(t("语言"))
        for code, act in self._language_actions.items():
            act.setText(LANGUAGES[code])

        self.menu_plugins.setTitle(t("插件"))
        self.act_plugin_manager.setText(t("插件管理…"))
        self.act_plugin_manager.setToolTip(t("扫描并管理 AU / VST3 插件：启用、停用或从 FarisMC 卸载"))
        self.act_add_effect_plugin.setText(t("添加效果插件…"))
        self.act_add_effect_plugin.setToolTip(t("为当前轨道添加 AU / VST3 插入效果插件"))
        self.act_edit_effect_plugin.setText(t("编辑效果插件…"))
        self.act_edit_effect_plugin.setToolTip(t("编辑当前轨道某个插入效果插件的参数"))

        self.menu_midi.menuAction().setText(t("MIDI"))
        self.act_midi_enable.setText(t("启用外接 MIDI 输入"))
        self.act_midi_refresh.setText(t("刷新 MIDI 设备"))
        self.act_midi_clock_out.setText(t("MIDI 时钟输出（24 PPQ）"))
        self.act_midi_virtual_port.setText(t("虚拟 MIDI 输出端口（{name}）", name=self.midi_clock.virtual_name))
        self.act_link_enable.setText(t("启用 Ableton Link（节拍同步）"))
        self._update_midi_menu()

        self.menu_help.setTitle(t("帮助"))
        self.act_shortcuts.setText(t("快捷键速查"))
        self.act_about.setText(t("关于 {app}", app=APP_NAME))
        self.meter.setToolTip(t("输出电平"))

        old_default = self._default_status
        if self.engine.available:
            self._default_status = t("就绪 · 空格播放/暂停 · 点击钢琴卷帘添加音符 · 电脑键盘弹奏虚拟钢琴")
        else:
            self._default_status = t("音频输出不可用（静音模式）——仍可编辑、保存与导出 WAV")
        if self.status_label.text() == old_default:
            self._set_status(self._default_status)
        self.track_panel.retranslate()
        self.left_tabs.setTabText(0, t("轨道"))
        self.left_tabs.setTabText(1, t("素材库"))
        self.browser.retranslate()
        self.mixer_panel.retranslate()
        self.automation_editor.retranslate()
        self.arrangement_view.retranslate()
        self.piano_roll.retranslate()
        self.drum_grid.retranslate()
        self.lyrics_bar.retranslate()
        self.keyboard_panel.retranslate()
        self.inspector.retranslate()
        self._update_editor_for_track()
        self._update_position_label()
        self._update_window_title()

    def _on_system_color_scheme_changed(self, *_args) -> None:
        if self._theme_mode == "system":
            self._apply_theme()

    def _on_velocity_lane_toggled(self, checked: bool) -> None:
        self._velocity_lane_enabled = bool(checked)
        self.piano_roll.set_velocity_lane_visible(self._velocity_lane_enabled)
        self.settings.setValue("view/velocity_lane", bool(self._velocity_lane_enabled))
        self.settings.sync()
        self._set_status(t("力度条：显示") if self._velocity_lane_enabled else t("力度条：隐藏"))

    def _on_bend_lane_toggled(self, checked: bool) -> None:
        self._bend_lane_enabled = bool(checked)
        self.piano_roll.set_controller_lane_visible("bend", self._bend_lane_enabled)
        self.settings.setValue("view/bend_lane", self._bend_lane_enabled)
        self.settings.sync()
        self._set_status(t("弯音车道：显示") if self._bend_lane_enabled else t("弯音车道：隐藏"))

    def _on_mod_lane_toggled(self, checked: bool) -> None:
        self._mod_lane_enabled = bool(checked)
        self.piano_roll.set_controller_lane_visible("mod", self._mod_lane_enabled)
        self.settings.setValue("view/mod_lane", self._mod_lane_enabled)
        self.settings.sync()
        self._set_status(t("调制车道：显示") if self._mod_lane_enabled else t("调制车道：隐藏"))

    def _on_follow_toggled(self, checked: bool) -> None:
        self._following = bool(checked)
        for widget in (self.follow_btn, self.act_follow):
            if widget.isChecked() != self._following:
                widget.blockSignals(True)
                widget.setChecked(self._following)
                widget.blockSignals(False)
        self.settings.setValue("view/follow_playhead", self._following)
        self.settings.sync()
        if self._following and self.engine.is_playing:
            self._update_playhead_views(ensure_visible=True)
        self._set_status(t("跟随播放：开启") if self._following else t("跟随播放：关闭"))

    # ================================================================== 最近打开
    def _load_recent_files(self) -> list[str]:
        raw = self.settings.value("recent_files", "")
        items: list = []
        if isinstance(raw, (list, tuple)):
            items = list(raw)
        else:
            try:
                data = json.loads(str(raw or "[]"))
            except (TypeError, ValueError):
                data = []
            if isinstance(data, list):
                items = data
        result: list[str] = []
        for item in items:
            if not isinstance(item, str):
                continue
            text = item.strip()
            if text and text not in result:
                result.append(text)
        return result[:RECENT_MAX]

    def _save_recent_files(self) -> None:
        self.settings.setValue("recent_files", json.dumps(self._recent_files, ensure_ascii=False))
        self.settings.sync()

    def _add_recent(self, path: str) -> None:
        path = os.path.abspath(path)
        self._recent_files = [path] + [p for p in self._recent_files if p != path]
        self._recent_files = self._recent_files[:RECENT_MAX]
        self._save_recent_files()
        self._rebuild_recent_menu()

    def _rebuild_recent_menu(self) -> None:
        self.recent_menu.clear()
        if not self._recent_files:
            empty = self.recent_menu.addAction(t("（暂无记录）"))
            empty.setEnabled(False)
        else:
            for path in self._recent_files:
                act = self.recent_menu.addAction(os.path.basename(path) or path)
                act.setToolTip(path)
                act.triggered.connect(lambda checked=False, p=path: self._open_recent(p))
        self.recent_menu.addSeparator()
        act_clear = self.recent_menu.addAction(t("清除最近打开记录"))
        act_clear.setEnabled(bool(self._recent_files))
        act_clear.triggered.connect(self._clear_recent)
        self.act_clear_recent = act_clear

    def _clear_recent(self) -> None:
        self._recent_files = []
        self._save_recent_files()
        self._rebuild_recent_menu()
        self._set_status(t("已清除最近打开记录"))

    def _open_recent(self, path: str) -> bool:
        if not os.path.isfile(path):
            self._msg_error(t("打开失败"), t("找不到文件：{path}", path=path))
            self._recent_files = [p for p in self._recent_files if os.path.abspath(p) != os.path.abspath(path)]
            self._save_recent_files()
            self._rebuild_recent_menu()
            return False
        if not self._confirm_discard():
            return False
        return self.open_project(path)

    # ================================================================== 自动保存 / 崩溃恢复
    def _recovery_paths(self) -> tuple[str, str]:
        return os.path.join(self.recovery_dir, "recovery.fmc"), os.path.join(self.recovery_dir, "recovery.json")

    def _write_recovery(self) -> None:
        if self._closing or not self.dirty:
            return
        fmc_path, meta_path = self._recovery_paths()
        try:
            os.makedirs(self.recovery_dir, exist_ok=True)
            self.project.save(fmc_path, relocate=False)
            meta = {"path": self.current_path, "title": self.project.title, "saved_at": time.time()}
            tmp = meta_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(meta, fh, ensure_ascii=False)
            os.replace(tmp, meta_path)
        except OSError:
            self.log.warning("写入自动恢复文件失败", exc_info=True)

    def _clear_recovery(self) -> None:
        for path in self._recovery_paths():
            try:
                os.unlink(path)
            except OSError:
                pass

    def _on_autosave_tick(self) -> None:
        if self.dirty:
            self._write_recovery()

    def _prompt_recovery(self, title: str, when: str) -> bool:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(t("恢复未保存的工程"))
        when_text = t("（{time} 自动保存）", time=when) if when else ""
        box.setText(t("检测到上次未保存的工程「{title}」{when}。\n是否恢复？", title=title, when=when_text))
        btn_yes = box.addButton(t("恢复"), QMessageBox.ButtonRole.AcceptRole)
        btn_no = box.addButton(t("丢弃"), QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(btn_yes)
        box.setEscapeButton(btn_no)
        box.exec()
        return box.clickedButton() == btn_yes

    def _check_recovery(self) -> bool:
        fmc_path, meta_path = self._recovery_paths()
        has_fmc, has_meta = os.path.isfile(fmc_path), os.path.isfile(meta_path)
        if not (has_fmc and has_meta):
            if has_fmc or has_meta:
                self._clear_recovery()
            return False
        try:
            with open(meta_path, "r", encoding="utf-8") as fh:
                meta = json.load(fh)
            if not isinstance(meta, dict):
                raise ValueError("recovery meta invalid")
            project = Project.load(fmc_path)
        except Exception:
            self.log.warning("自动恢复文件无效，已忽略", exc_info=True)
            self._clear_recovery()
            return False
        title = str(meta.get("title") or project.title or t("未命名工程"))
        when = ""
        try:
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(float(meta.get("saved_at"))))
        except (TypeError, ValueError, OSError):
            when = ""
        if not self._prompt_recovery(title, when):
            self._clear_recovery()
            return False
        saved = meta.get("path")
        self.project = project
        self.current_path = saved if isinstance(saved, str) and saved else None
        self._after_project_loaded()
        snap = None
        if self.current_path and os.path.isfile(self.current_path):
            try:
                snap = Project.load(self.current_path).to_dict()
            except Exception:
                snap = None
        if snap is None:
            snap = Project.new_default().to_dict()
        self._saved_snapshot = snap
        self._update_dirty_state()
        self._set_status(t("已恢复上次未保存的工程「{title}」", title=title))
        self._write_recovery()
        self._prompt_missing_audio()
        return True

    # ================================================================== 状态辅助
    def _set_status(self, text: str) -> None:
        self.status_label.setText(text)

    def _reset_status(self) -> None:
        self._set_status(self._default_status)

    def current_track(self) -> Track | None:
        tracks = self.project.tracks
        if not tracks:
            return None
        self.current_track_index = max(0, min(self.current_track_index, len(tracks) - 1))
        return tracks[self.current_track_index]

    def _current_editor(self) -> PianoRoll | DrumGrid | None:
        w = self.editor_stack.currentWidget()
        if w is self.piano_roll:
            return self.piano_roll
        if w is self.drum_grid:
            return self.drum_grid
        return None

    def _commit(self, coalesce_key: str | None = None) -> None:
        if self._syncing:
            return
        self.undo_stack.commit(self.project.to_dict(), coalesce_key)
        self._update_dirty_state()

    def _update_dirty_state(self) -> None:
        self.dirty = self.project.to_dict() != self._saved_snapshot
        self._update_window_title()
        debounce = getattr(self, "_autosave_debounce", None)
        if self.dirty:
            if debounce is not None and not self._closing:
                debounce.start()
        else:
            if debounce is not None:
                debounce.stop()
            self._clear_recovery()

    def _update_window_title(self) -> None:
        name = self.project.title or t("未命名工程")
        mark = " *" if self.dirty else ""
        self.setWindowTitle(f"{name}{mark} — {APP_NAME}")

    def _update_undo_actions(self) -> None:
        self.act_undo.setEnabled(self.undo_stack.can_undo)
        self.act_redo.setEnabled(self.undo_stack.can_redo)

    def _sync_engine_master(self) -> None:
        if get_lane(self.project, renderer.MASTER_LANE) is not None:
            self.engine.set_master(1.0)
        else:
            self.engine.set_master(self.project.master_volume)

    # ================================================================== 加载 / 同步
    def _after_project_loaded(self, initial: bool = False) -> None:
        self.project.trim_notes()
        self.project.clamp_loop()
        self.current_track_index = 0
        self.playhead_beats = 0.0
        self._release_all_voices()
        self._was_playing = False
        self._recording = False
        self._record_pending.clear()
        self._record_bend.clear()
        self._record_mod.clear()
        self._record_aftertouch.clear()
        self._record_cc.clear()
        self._record_track = None
        self._record_count = 0
        self._record_created_track = False
        self._arrange_range = None
        self._arrange_clipboard = None
        self.arrangement_view.set_selection_range(None, None)
        self.undo_stack.reset(self.project.to_dict())
        self._saved_snapshot = self.project.to_dict()
        self._syncing = True
        try:
            self._sync_controls_from_project()
        finally:
            self._syncing = False
        self._rebuild_track_panel()
        self._update_editor_for_track()
        self._sync_engine_master()
        self._render_now()
        self._set_playhead(0.0, ensure_visible=False)
        self._update_play_action()
        self._update_record_action()
        self._update_dirty_state()
        self._update_undo_actions()
        if initial:
            self._reset_status()
            self.piano_roll.setFocus()

    def _sync_controls_from_project(self) -> None:
        p = self.project
        widgets = (
            self.bpm_spin, self.ts_combo, self.ts_custom_num, self.ts_custom_den,
            self.master_slider, self.act_loop, self.act_metronome,
        )
        for w in widgets:
            w.blockSignals(True)
        try:
            self.bpm_spin.setValue(int(round(p.bpm_at_beat(0))))
            base = [int(p.time_signature[0]), int(p.time_signature[1])]
            idx = -1
            for i in range(self.ts_combo.count()):
                data = self.ts_combo.itemData(i)
                if data is not None and list(data) == base:
                    idx = i
                    break
            if idx < 0:
                idx = self.ts_combo.count() - 1
            self._sync_ts_custom_widgets(base)
            self.ts_combo.setCurrentIndex(idx)
            self._set_ts_custom_visible(idx == self.ts_combo.count() - 1)
            self.master_slider.setValue(int(round(p.master_volume * 100)))
            self.mixer_panel.set_master_value(int(round(p.master_volume * 100)))
            self.mixer_panel.set_limiter(bool(p.master_limiter))
            self.act_loop.setChecked(bool(p.loop.enabled))
            self.act_metronome.setChecked(bool(p.metronome))
        finally:
            for w in widgets:
                w.blockSignals(False)

    def _rebuild_track_panel(self) -> None:
        self.track_panel.set_tracks(self.project.tracks, self.current_track_index)
        self.mixer_panel.set_project(self.project.tracks, self.current_track_index,
                                     buses=self.project.buses, returns=self.project.returns)

    def _update_editor_for_track(self) -> None:
        self._letter_notes.clear()
        self._held_pad_keys.clear()
        self.keyboard_panel.piano.release_all()
        track = self.current_track()
        snap = self._current_snap()
        self.inspector.setVisible(False)
        self.piano_roll.set_snap(snap)
        self.drum_grid.set_playhead(self.playhead_beats)
        if track is None:
            self.editor_title.setText(t("没有轨道"))
            self.piano_roll.set_project(None, None)
            self.drum_grid.set_project(None, None)
            self.automation_editor.set_project(None, None)
            self.arrangement_view.set_project(self.project, 0, self.playhead_beats)
            self.keyboard_panel.setVisible(True)
            self.keyboard_panel.set_mode("melody", "")
            self.editor_stack.setCurrentWidget(self.arrangement_view if self._arrangement_mode else self.empty_label)
            self.lyrics_bar.set_state(self.project, None, self.playhead_beats)
            self._update_velocity_control()
            self._update_edit_actions()
            return
        plain = not self._mixer_mode and not self._automation_mode and not self._arrangement_mode and track.kind != AUDIO_KIND
        zoomable = not self._mixer_mode and not self._automation_mode
        self.snap_combo.setEnabled(plain)
        self.zoom_in_btn.setEnabled(zoomable)
        self.zoom_out_btn.setEnabled(zoomable)
        self.keyboard_panel.setVisible(True)
        if self._arrangement_mode:
            self.editor_title.setText(t("编排视图 · {count} 条轨道 · {bars} 小节", count=len(self.project.tracks), bars=self.project.bars))
            self.piano_roll.set_project(None, None)
            self.drum_grid.set_project(None, None)
            self.arrangement_view.set_project(self.project, self.current_track_index, self.playhead_beats)
            self.arrangement_view.set_selection_range(*(self._arrange_range or (None, None)))
            self.editor_stack.setCurrentWidget(self.arrangement_view)
            self.lyrics_bar.set_state(self.project, track, self.playhead_beats)
            self._update_velocity_control()
            self._update_edit_actions()
            return
        if self._automation_mode:
            self.editor_title.setText(t("自动化 · {name}", name=track.name))
            self.piano_roll.set_project(None, None)
            self.drum_grid.set_project(None, None)
            self.automation_editor.set_project(self.project, track)
            self.automation_editor.set_playhead(self.playhead_beats)
            self.editor_stack.setCurrentWidget(self.automation_editor)
            self.lyrics_bar.set_state(self.project, track, self.playhead_beats)
            self._update_velocity_control()
            self._update_edit_actions()
            return
        if self._mixer_mode:
            self.editor_title.setText(t("混音台 · {count} 条轨道", count=len(self.project.tracks)))
            self.piano_roll.set_project(None, None)
            self.drum_grid.set_project(None, None)
            self.editor_stack.setCurrentWidget(self.mixer_panel)
            self.mixer_panel.select(self.current_track_index)
            self.lyrics_bar.set_state(self.project, track, self.playhead_beats)
            self._update_velocity_control()
            self._update_edit_actions()
            return
        if track.kind == AUDIO_KIND:
            self.editor_title.setText(t(
                "音频轨 · {name}   双击片段编辑属性，拖动移动，拖动边缘裁剪，右键分割 / 删除",
                name=track.name,
            ))
            self.piano_roll.set_project(None, None)
            self.drum_grid.set_project(None, None)
            self.automation_editor.set_project(None, None)
            self.arrangement_view.set_project(self.project, self.current_track_index, self.playhead_beats)
            self.arrangement_view.set_selection_range(*(self._arrange_range or (None, None)))
            self.editor_stack.setCurrentWidget(self.arrangement_view)
            self.keyboard_panel.setVisible(False)
            self.lyrics_bar.set_state(self.project, track, self.playhead_beats)
            self._update_velocity_control()
            self._update_edit_actions()
            return
        if track.kind == "drum":
            self.editor_title.setText(t(
                "鼓组轨 · {name}   单击/拖动添加或删除鼓点，Shift+拖动框选，Delete 删除，右键小节可复制，Esc 取消",
                name=track.name,
            ))
            self.drum_grid.set_project(self.project, track)
            self.drum_grid.set_playhead(self.playhead_beats)
            self.piano_roll.set_project(None, None)
            self.editor_stack.setCurrentWidget(self.drum_grid)
            self.keyboard_panel.set_mode("drum")
        else:
            self.editor_title.setText(t(
                "旋律轨 · {name}   单击空白新建音符，拖动移动，Shift+拖动框选，Delete 删除",
                name=track.name,
            ))
            self.piano_roll.set_project(self.project, track)
            self.piano_roll.set_playhead(self.playhead_beats)
            self.drum_grid.set_project(None, None)
            self.editor_stack.setCurrentWidget(self.piano_roll)
            self.keyboard_panel.set_mode("melody", t(instrument_display_name(track.instrument)))
            self.inspector.setVisible(True)
            self.inspector.set_track(self.project, track)
        self.lyrics_bar.set_state(self.project, track, self.playhead_beats)
        self._update_velocity_control()
        self._update_edit_actions()

    def _current_snap(self) -> float:
        data = self.snap_combo.currentData()
        try:
            return float(data)
        except (TypeError, ValueError):
            return 0.25

    def select_track(self, index: int) -> None:
        if not (0 <= index < len(self.project.tracks)):
            return
        changed = index != self.current_track_index
        self.current_track_index = index
        self.track_panel.select(index)
        self.mixer_panel.select(index)
        self.arrangement_view.set_selected_track(index)
        if changed or self._current_editor() is None:
            self._update_editor_for_track()

    def _on_track_clicked(self, index: int) -> None:
        self.select_track(index)
        self._locate_track(index)

    def _locate_track(self, index: int) -> None:
        """点击轨道时把播放头与编辑视图定位到该轨内容起点。"""
        if not (0 <= index < len(self.project.tracks)):
            return
        if self._mixer_mode or self._automation_mode or self._arrangement_mode:
            return
        track = self.project.tracks[index]
        if track.kind == AUDIO_KIND:
            starts = [float(c.start) for c in track.audio_clips]
        else:
            starts = [float(n.start) for n in track.notes]
        if not starts:
            return
        target = max(0.0, min(min(starts), self.project.total_beats))
        playing = self.engine.is_playing
        if not playing and not self._recording:
            self._set_playhead(target, ensure_visible=False)
            self.engine.set_position(int(round(renderer.frames_for_beat(self.project, target))))
        ed = self._current_editor()
        if ed is not None:
            ed.focus_content()
        if playing and self._following:
            self._update_playhead_views(ensure_visible=True)

    def _on_track_changed(self, index: int, param: str) -> None:
        if self._syncing:
            return
        if not (0 <= index < len(self.project.tracks)):
            return
        track = self.project.tracks[index]
        self._commit(f"track:{track.id}:{param}")
        self.mixer_panel.refresh_values()
        if param == "instrument" and index == self.current_track_index:
            self._update_editor_for_track()
        self.schedule_render()

    # ---------------- 混音台 ----------------
    def _on_mixer_toggled(self, checked: bool) -> None:
        self._mixer_mode = bool(checked)
        if self._mixer_mode:
            self._uncheck_other_modes("_automation_mode", self.act_automation, "_arrangement_mode", self.act_arrange)
        self._update_editor_for_track()

    def _on_automation_toggled(self, checked: bool) -> None:
        self._automation_mode = bool(checked)
        if self._automation_mode:
            self._uncheck_other_modes("_mixer_mode", self.act_mixer, "_arrangement_mode", self.act_arrange)
        self._update_editor_for_track()

    def _on_arrangement_toggled(self, checked: bool) -> None:
        self._arrangement_mode = bool(checked)
        if self._arrangement_mode:
            self._uncheck_other_modes("_mixer_mode", self.act_mixer, "_automation_mode", self.act_automation)
            self.arrangement_view.set_project(self.project, self.current_track_index, self.playhead_beats)
        self._update_editor_for_track()

    def _uncheck_other_modes(self, attr1: str, act1: QAction, attr2: str, act2: QAction) -> None:
        for attr, act in ((attr1, act1), (attr2, act2)):
            if getattr(self, attr):
                setattr(self, attr, False)
                act.blockSignals(True)
                act.setChecked(False)
                act.blockSignals(False)

    def _on_automation_changed(self) -> None:
        if self._syncing:
            return
        ed = self.automation_editor
        param = ed.param()
        if param == "master_volume":
            holder = self.project
        else:
            holder = self.current_track()
            if holder is None:
                return
        set_lane(holder, param, ed.points(), ed.mode(), ed.beziers())
        self._commit(f"auto:{getattr(holder, 'id', 'project')}:{param}")
        self._sync_engine_master()
        self.schedule_render()

    def _on_mixer_track_changed(self, index: int, param: str) -> None:
        if self._syncing:
            return
        if not (0 <= index < len(self.project.tracks)):
            return
        track = self.project.tracks[index]
        self._commit(f"track:{track.id}:{param}")
        if index < len(self.track_panel.items):
            self.track_panel.items[index].refresh_values()
        if param == "instrument" and index == self.current_track_index:
            if self._mixer_mode:
                self.keyboard_panel.set_mode("melody", t(instrument_display_name(track.instrument)))
            else:
                self._update_editor_for_track()
        self.schedule_render()

    def _on_mixer_master_changed(self, value: int) -> None:
        if self._syncing:
            return
        self._on_master_changed(int(value))

    def _sync_master_widgets(self, value: int) -> None:
        value = max(0, min(100, int(value)))
        self.master_slider.blockSignals(True)
        self.master_slider.setValue(value)
        self.master_slider.blockSignals(False)
        self.mixer_panel.set_master_value(value)

    def _on_mixer_bus_changed(self, index: int, param: str) -> None:
        if self._syncing:
            return
        if not (0 <= index < len(self.project.buses)):
            return
        bus = self.project.buses[index]
        self._commit(f"bus:{bus.id}:{param}")
        self.mixer_panel.refresh_values()
        self.schedule_render()

    def _on_mixer_return_changed(self, index: int, param: str) -> None:
        if self._syncing:
            return
        if not (0 <= index < len(self.project.returns)):
            return
        ret = self.project.returns[index]
        self._commit(f"return:{ret.id}:{param}")
        self.schedule_render()

    def _on_limiter_toggled(self, checked: bool) -> None:
        if self._syncing:
            return
        enabled = bool(checked)
        if enabled == self.project.master_limiter:
            return
        self.project.master_limiter = enabled
        self._commit("master_limiter")
        self.schedule_render()
        self._set_status(t("主输出限幅器：开") if enabled else t("主输出限幅器：关"))

    def open_channel_dialog(self, index: int) -> bool:
        if not (0 <= index < len(self.project.tracks)):
            return False
        track = self.project.tracks[index]
        before = (track.eq.to_dict(), track.comp.to_dict())
        dlg = ChannelDialog(track, self, other_tracks=[tr for tr in self.project.tracks if tr is not track])
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False
        eq, comp = dlg.values()
        track.eq = eq
        track.comp = comp
        if (eq.to_dict(), comp.to_dict()) == before:
            return False
        self._commit(f"track:{track.id}:channel")
        self.mixer_panel.refresh_values()
        self.schedule_render()
        self._set_status(t("已更新「{name}」的均衡 / 压缩设置", name=track.name))
        return True

    def add_bus(self, *_args) -> bool:
        if len(self.project.buses) >= MAX_BUSES:
            self._set_status(t("最多只能有 {count} 条总线", count=MAX_BUSES))
            return False
        bus = self.project.add_bus()
        if bus is None:
            self._set_status(t("最多只能有 {count} 条总线", count=MAX_BUSES))
            return False
        self._commit()
        self._rebuild_track_panel()
        if self._automation_mode:
            self._update_editor_for_track()
        self.schedule_render()
        self._set_status(t("已添加总线「{name}」", name=bus.name))
        return True

    def delete_bus(self, index: int) -> bool:
        if not (0 <= index < len(self.project.buses)):
            return False
        bus = self.project.buses[index]
        name = bus.name
        affected = self.project.remove_bus(bus.id)
        self._commit()
        self._rebuild_track_panel()
        self._update_editor_for_track()
        self.schedule_render()
        self._set_status(
            t("已删除总线「{name}」，其下 {count} 条轨道已回到主输出（可撤销）", name=name, count=len(affected))
        )
        return True

    def open_bus_dialog(self, index: int) -> bool:
        if not (0 <= index < len(self.project.buses)):
            return False
        bus = self.project.buses[index]
        before = (bus.eq.to_dict(), bus.comp.to_dict())
        dlg = ChannelDialog(bus, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False
        eq, comp = dlg.values()
        if (eq.to_dict(), comp.to_dict()) == before:
            return False
        bus.eq = eq
        bus.comp = comp
        self._commit(f"bus:{bus.id}:channel")
        self.mixer_panel.refresh_values()
        self.schedule_render()
        self._set_status(t("已更新总线「{name}」的均衡 / 压缩设置", name=bus.name))
        return True

    def reset_track_mix(self, index: int) -> bool:
        if not (0 <= index < len(self.project.tracks)):
            return False
        track = self.project.tracks[index]
        track.volume = 0.9 if track.kind == "drum" else 0.8
        track.pan = 0.0
        track.mute = False
        track.solo = False
        track.effect = "none"
        track.effect_mix = 1.0
        track.sends = []
        track.eq = EQSettings()
        track.comp = CompSettings()
        track.automation = []
        self._commit(f"track:{track.id}:reset")
        self._rebuild_track_panel()
        self._update_editor_for_track()
        self.schedule_render()
        self._set_status(t("已复位「{name}」的混音参数（可撤销）", name=track.name))
        return True

    def add_track(self, kind: str) -> None:
        if len(self.project.tracks) >= MAX_TRACKS:
            self._set_status(t("最多只能有 {count} 条轨道", count=MAX_TRACKS))
            return
        kind = kind if kind in ("melody", "drum", AUDIO_KIND) else "melody"
        name = self.project.next_track_name(kind)
        if kind == AUDIO_KIND:
            instrument = AUDIO_KIND
        elif kind == "drum":
            instrument = DRUM_INSTRUMENT
        else:
            instrument = "epiano"
        track = Track(
            id=new_id(),
            name=name,
            kind=kind,
            instrument=instrument,
            volume=0.9 if kind == "drum" else 0.8,
        )
        self.project.tracks.append(track)
        self.current_track_index = len(self.project.tracks) - 1
        self._commit()
        self._rebuild_track_panel()
        self._update_editor_for_track()
        self.schedule_render()
        self._set_status(t("已添加轨道「{name}」", name=name))
        ed = self._current_editor()
        if ed is not None:
            ed.setFocus()

    def rename_track(self, index: int) -> None:
        if not (0 <= index < len(self.project.tracks)):
            return
        track = self.project.tracks[index]
        dlg = QInputDialog(self)
        dlg.setWindowTitle(t("重命名轨道"))
        dlg.setLabelText(t("轨道名称："))
        dlg.setTextValue(track.name)
        dlg.setOkButtonText(t("确定"))
        dlg.setCancelButtonText(t("取消"))
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        name = dlg.textValue().strip()
        if not name or name == track.name:
            return
        track.name = name[:40]
        self._commit()
        self._rebuild_track_panel()
        if index == self.current_track_index:
            self._update_editor_for_track()

    def delete_track(self, index: int) -> None:
        if len(self.project.tracks) <= 1:
            self._set_status(t("至少保留一条轨道，无法删除"))
            return
        if not (0 <= index < len(self.project.tracks)):
            return
        removed = self.project.tracks[index]
        name = removed.name
        del self.project.tracks[index]
        for other in self.project.tracks:
            if other.comp.sidechain == removed.id:
                other.comp.sidechain = ""
        self.current_track_index = max(0, min(self.current_track_index, len(self.project.tracks) - 1))
        self._commit()
        self._rebuild_track_panel()
        self._update_editor_for_track()
        self.schedule_render()
        self._set_status(t("已删除轨道「{name}」（可撤销）", name=name))

    def duplicate_track(self, index: int) -> bool:
        tracks = self.project.tracks
        if not (0 <= index < len(tracks)):
            return False
        if len(tracks) >= MAX_TRACKS:
            self._set_status(t("最多只能有 {count} 条轨道", count=MAX_TRACKS))
            return False
        src = tracks[index]
        existing = {t.name for t in tracks}
        name = f"{src.name}{t(' (副本)')}"
        n = 2
        while name in existing:
            name = f"{src.name}{t(' (副本 {n})', n=n)}"
            n += 1
        copy = Track(
            id=new_id(),
            name=name[:60],
            kind=src.kind,
            instrument=src.instrument,
            volume=src.volume,
            pan=src.pan,
            mute=False,
            solo=False,
            effect=getattr(src, "effect", "none"),
            notes=[nt.copy() for nt in src.notes],
            translation=dict(src.translation),
            eq=src.eq.copy(),
            comp=src.comp.copy(),
            effect_mix=getattr(src, "effect_mix", 1.0),
            bus=getattr(src, "bus", ""),
            sends=[s.copy() for s in getattr(src, "sends", [])],
            automation=[lane.copy() for lane in getattr(src, "automation", [])],
            audio_clips=[_copy_audio_clip(c) for c in getattr(src, "audio_clips", [])],
            synth_params=dict(getattr(src, "synth_params", {})),
            arp=getattr(src, "arp", ArpeggiatorSettings()).copy(),
            scale=getattr(src, "scale", ScaleSettings()).copy(),
            sampler=getattr(src, "sampler", SamplerSettings()).copy(),
            bend_curve=[p[:] for p in getattr(src, "bend_curve", [])],
            mod_curve=[p[:] for p in getattr(src, "mod_curve", [])],
            aftertouch_curve=[p[:] for p in getattr(src, "aftertouch_curve", [])],
            cc_curves={k: [p[:] for p in pts] for k, pts in getattr(src, "cc_curves", {}).items()},
            plugin_instrument=(src.plugin_instrument.copy() if getattr(src, "plugin_instrument", None) is not None else None),
            plugin_effects=[fx.copy() for fx in getattr(src, "plugin_effects", []) or []],
        )
        tracks.insert(index + 1, copy)
        self.current_track_index = index + 1
        self._commit()
        self._rebuild_track_panel()
        self._update_editor_for_track()
        self.schedule_render()
        self._set_status(t("已复制轨道「{src}」→「{copy}」", src=src.name, copy=copy.name))
        return True

    def move_track(self, index: int, delta: int) -> bool:
        tracks = self.project.tracks
        if delta not in (-1, 1) or not (0 <= index < len(tracks)):
            return False
        new = index + delta
        if not (0 <= new < len(tracks)):
            return False
        tracks[index], tracks[new] = tracks[new], tracks[index]
        if self.current_track_index == index:
            self.current_track_index = new
        elif self.current_track_index == new:
            self.current_track_index = index
        self._commit()
        self._rebuild_track_panel()
        self.schedule_render()
        moved = tracks[new]
        self._set_status(
            t("轨道「{name}」已上移", name=moved.name) if delta < 0 else t("轨道「{name}」已下移", name=moved.name)
        )
        return True

    def undo(self) -> None:
        snapshot = self.undo_stack.undo()
        if snapshot is None:
            self._set_status(t("没有可撤销的操作"))
            return
        self._restore_snapshot(snapshot)
        self._set_status(t("已撤销"))

    def redo(self) -> None:
        snapshot = self.undo_stack.redo()
        if snapshot is None:
            self._set_status(t("没有可重做的操作"))
            return
        self._restore_snapshot(snapshot)
        self._set_status(t("已重做"))

    def _restore_snapshot(self, snapshot: dict) -> None:
        try:
            project = Project.from_dict(snapshot)
        except ValueError:
            self.log.error("撤销快照无效")
            return
        project.base_dir = self.project.base_dir
        self.project = project
        self.current_track_index = max(0, min(self.current_track_index, len(project.tracks) - 1))
        self.playhead_beats = max(0.0, min(self.playhead_beats, project.total_beats))
        self._clamp_arrange_range()
        self._syncing = True
        try:
            self._sync_controls_from_project()
        finally:
            self._syncing = False
        self._rebuild_track_panel()
        self._update_editor_for_track()
        self._sync_engine_master()
        self._render_now()
        self._set_playhead(self.playhead_beats, ensure_visible=False)
        self._update_dirty_state()
        self._update_play_action()
        self._update_velocity_control()
        self._update_edit_actions()

    # ================================================================== 参数变化
    def _on_notes_changed(self) -> None:
        if self._syncing:
            return
        self.project.trim_notes()
        kind = getattr(self.piano_roll, "last_change_kind", None)
        self.piano_roll.last_change_kind = None
        track = self.current_track()
        if kind in ("velocity", "controller") and track is not None:
            key = f"{kind}:{track.id}"
        else:
            key = None
        self._commit(key)
        self.schedule_render()
        self.lyrics_bar.refresh()
        self._update_velocity_control()
        self._update_edit_actions()

    def _on_selection_changed(self) -> None:
        self._update_velocity_control()
        self._update_edit_actions()

    def _update_velocity_control(self) -> None:
        melody = self.editor_stack.currentWidget() is self.piano_roll and self.piano_roll.track is not None
        notes = self.piano_roll.selected_notes if melody else []
        spin = self.velocity_spin
        spin.blockSignals(True)
        if notes:
            spin.setEnabled(True)
            spin.setValue(int(notes[0].velocity))
        else:
            spin.setEnabled(False)
            spin.setValue(100)
        spin.blockSignals(False)
        self.velocity_label.setEnabled(bool(notes))
        self.velocity_label.setVisible(melody)
        self.velocity_spin.setVisible(melody)

    def _on_velocity_spin_changed(self, value: int) -> None:
        if self._syncing:
            return
        if self.editor_stack.currentWidget() is not self.piano_roll:
            return
        self.piano_roll.set_selected_velocity(int(value))

    def _update_edit_actions(self) -> None:
        pr = self.piano_roll
        melody = self.editor_stack.currentWidget() is pr and pr.track is not None
        has_sel = melody and bool(pr.selected_notes)
        self.act_select_all.setEnabled(melody and bool(pr.track.notes))
        self.act_copy.setEnabled(has_sel)
        self.act_cut.setEnabled(has_sel)
        self.act_duplicate.setEnabled(has_sel)
        self.act_delete_note.setEnabled(has_sel)
        self.act_paste.setEnabled(melody and pr.has_clipboard)
        self.act_edit_lyrics.setEnabled(melody and bool(pr.track.notes))

    def edit_lyrics(self) -> None:
        track = self.current_track()
        if track is None or track.kind != "melody":
            self._set_status(t("请先选中一条旋律轨，再编辑歌词"))
            return
        self.edit_lyrics_for(track)

    def edit_lyrics_for(self, track: Track) -> None:
        if track is None or track.kind != "melody" or track not in self.project.tracks:
            self._set_status(t("请先选中一条旋律轨，再编辑歌词"))
            return
        if not track.notes:
            self._set_status(t("当前轨道还没有音符：先在钢琴卷帘里写好旋律，再来填歌词"))
            return
        dlg = LyricsDialog(
            track, self.project.beats_per_bar, self,
            project=self.project,
            on_seek=self._on_playhead_requested,
            on_audition=lambda bar: self._audition_lyric_bar(track, bar),
            start_dir=self._default_dir,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self.apply_lyrics_text(track, dlg.lyrics_text(), dlg.translations())

    def _audition_lyric_bar(self, track: Track, bar: int) -> None:
        start = float(self.project.bar_start_beat(bar))
        if self.engine.is_playing and abs(self.playhead_beats - start) < 0.5:
            self._pause()
            return
        self._on_playhead_requested(start)
        if not self.engine.is_playing:
            self._play()

    def apply_lyrics_text(self, track: Track, text: str, translation: dict[str, str] | None = None) -> None:
        tokens = text.split()
        notes = sorted(track.notes, key=lambda n: (n.start, n.pitch))
        for i, note in enumerate(notes):
            note.lyric = tokens[i][:LYRIC_MAX_LEN] if i < len(tokens) else ""
        if translation is not None:
            track.translation = {str(k): str(v)[:120] for k, v in translation.items() if str(v).strip()}
        self._commit()
        self.piano_roll.update()
        self.lyrics_bar.refresh()
        self.schedule_render()
        filled = sum(1 for n in notes if n.lyric)
        self._set_status(t("歌词已更新：{filled} / {total} 个音符有歌词", filled=filled, total=len(notes)))

    def _edit_select_all(self) -> None:
        if self.editor_stack.currentWidget() is not self.piano_roll:
            return
        if self.piano_roll.select_all():
            self._set_status(t("已全选 {count} 个音符", count=len(self.piano_roll.selected_notes)))

    def _edit_copy(self) -> None:
        if self.editor_stack.currentWidget() is not self.piano_roll:
            return
        if self.piano_roll.copy_selected():
            self._set_status(t("已复制 {count} 个音符", count=len(self.piano_roll.selected_notes)))
            self._update_edit_actions()

    def _edit_cut(self) -> None:
        if self.editor_stack.currentWidget() is not self.piano_roll:
            return
        count = len(self.piano_roll.selected_notes)
        if self.piano_roll.cut_selected():
            self._set_status(t("已剪切 {count} 个音符", count=count))

    def _edit_paste(self) -> None:
        if self.editor_stack.currentWidget() is not self.piano_roll:
            return
        if not self.piano_roll.has_clipboard:
            self._set_status(t("剪贴板为空：先选中音符并复制（⌘C）"))
            return
        created = self.piano_roll.paste_at(self.playhead_beats)
        if created:
            self._set_status(t("已粘贴 {count} 个音符（位置 {pos}）", count=len(created), pos=self._format_position(self.playhead_beats)))
        else:
            self._set_status(t("粘贴位置超出乐曲长度，无法粘贴"))

    def _edit_duplicate(self) -> None:
        if self.editor_stack.currentWidget() is not self.piano_roll:
            return
        if self.piano_roll.duplicate_selected():
            self._set_status(t("已创建副本（{count} 个音符）", count=len(self.piano_roll.selected_notes)))
        else:
            self._set_status(t("所选音符之后没有足够空间创建副本"))

    def _on_snap_changed(self, _index: int) -> None:
        snap = self._current_snap()
        self.piano_roll.set_snap(snap)
        data = self.snap_combo.currentData()
        self._set_status(t("吸附网格：{value}", value=self.snap_combo.currentText() if data is not None else "1/16"))

    def _on_bpm_changed(self, value: int) -> None:
        if self._syncing:
            return
        value = int(value)
        if not self.project.set_base_bpm(value):
            return
        self._commit("bpm")
        if self._arrangement_mode:
            self.arrangement_view.set_project(self.project, self.current_track_index, self.playhead_beats)
        self.schedule_render()
        if self.link_sync.running and self.link_sync.enabled:
            self.link_sync.set_tempo(float(value))

    def _set_ts_custom_visible(self, visible: bool) -> None:
        visible = bool(visible)
        pairs = (
            (self.ts_custom_num_action, self.ts_custom_num),
            (self.ts_custom_slash_action, self.ts_custom_slash),
            (self.ts_custom_den_action, self.ts_custom_den),
        )
        for action, widget in pairs:
            action.setVisible(visible)
            widget.setVisible(visible)

    def _sync_ts_custom_widgets(self, ts: list[int]) -> None:
        blocked = (self.ts_custom_num, self.ts_custom_den)
        states = [w.blockSignals(True) for w in blocked]
        try:
            self.ts_custom_num.setValue(max(SIG_MIN_NUMERATOR, min(SIG_MAX_NUMERATOR, int(ts[0]))))
            den_idx = self.ts_custom_den.findData(int(ts[1]))
            self.ts_custom_den.setCurrentIndex(den_idx if den_idx >= 0 else self.ts_custom_den.findData(4))
        finally:
            for w, state in zip(blocked, states):
                w.blockSignals(state)

    def _apply_base_signature(self, ts: list[int]) -> None:
        if not is_valid_time_signature(ts[0], ts[1]):
            return
        ts = [int(ts[0]), int(ts[1])]
        if ts == list(self.project.time_signature):
            return
        nodes = [(0, ts[0], ts[1])] + [
            (n.bar, n.numerator, n.denominator) for n in self.project.time_sig_nodes() if n.bar > 0
        ]
        if not self.project.set_time_signature_map(nodes):
            return
        self._refresh_after_song_change()
        self._commit()

    def _on_ts_changed(self, _index: int) -> None:
        if self._syncing:
            return
        data = self.ts_combo.currentData()
        if data is None:
            self._sync_ts_custom_widgets([int(self.project.time_signature[0]), int(self.project.time_signature[1])])
            self._set_ts_custom_visible(True)
            self._apply_base_signature([int(self.ts_custom_num.value()), int(self.ts_custom_den.currentData() or 4)])
            return
        ts = [int(data[0]), int(data[1])]
        self._sync_ts_custom_widgets(ts)
        self._set_ts_custom_visible(False)
        self._apply_base_signature(ts)

    def _on_ts_custom_changed(self, *_args) -> None:
        if self._syncing or self.ts_combo.currentData() is not None:
            return
        self._apply_base_signature([int(self.ts_custom_num.value()), int(self.ts_custom_den.currentData() or 4)])

    def _refresh_after_song_change(self) -> None:
        self.project.trim_notes()
        self.project.clamp_loop()
        self._clamp_arrange_range()
        self.playhead_beats = max(0.0, min(self.playhead_beats, self.project.total_beats))
        for editor in (self.piano_roll, self.drum_grid):
            editor.refresh_geometry()
            editor.set_playhead(self.playhead_beats)
        self.arrangement_view.set_project(self.project, self.current_track_index, self.playhead_beats)
        self.arrangement_view.set_selection_range(*(self._arrange_range or (None, None)))
        self.arrangement_view.refresh_geometry()
        if self._automation_mode:
            self.automation_editor.set_project(self.project, self.current_track())
            self.automation_editor.set_playhead(self.playhead_beats)
        self._update_playhead_views(ensure_visible=False)
        self._update_position_label()
        self.schedule_render()
        self._apply_loop_to_engine()
        if self._arrangement_mode:
            self._update_editor_for_track()

    def _on_loop_toggled(self, checked: bool) -> None:
        if self._syncing:
            return
        enabled = bool(checked)
        if enabled == self.project.loop.enabled:
            return
        self.project.loop.enabled = enabled
        self._commit()
        self._apply_loop_to_engine()
        if enabled:
            l = self.project.loop
            self._set_status(t("循环播放：第 {start}–{end} 小节（在「设置」中修改区间）", start=l.start_bar + 1, end=l.end_bar))
        else:
            self._set_status(t("循环播放：关"))

    def _on_metronome_toggled(self, checked: bool) -> None:
        if self._syncing:
            return
        enabled = bool(checked)
        if enabled == self.project.metronome:
            return
        self.project.metronome = enabled
        self._commit()
        self.schedule_render()
        self._set_status(t("节拍器：开（仅播放时发声，不会录入导出文件）") if enabled else t("节拍器：关"))

    def _on_master_changed(self, value: int) -> None:
        if self._syncing:
            return
        vol = max(0.0, min(1.0, value / 100.0))
        if abs(vol - self.project.master_volume) < 1e-9:
            self._sync_master_widgets(int(value))
            return
        self.project.master_volume = vol
        self._sync_engine_master()
        self._commit("master")
        self._sync_master_widgets(int(value))

    def open_song_settings(self) -> None:
        before = self.project.to_dict()
        dlg = SongSettingsDialog(self.project, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        vals = dlg.values()
        p = self.project
        p.title = vals["title"]
        p.bars = vals["bars"]
        p.loop.start_bar = vals["loop_start"]
        p.loop.end_bar = vals["loop_end"]
        p.trim_notes()
        p.clamp_loop()
        if p.to_dict() == before:
            return
        self._syncing = True
        try:
            self._sync_controls_from_project()
        finally:
            self._syncing = False
        self._refresh_after_song_change()
        self._commit()
        self._update_dirty_state()
        self._set_status(t("工程设置已更新：{bars} 小节，循环 第 {start}–{end} 小节", bars=p.bars, start=p.loop.start_bar + 1, end=p.loop.end_bar))

    def _apply_loop_to_engine(self) -> None:
        p = self.project
        if p.loop.enabled and p.loop.end_bar > p.loop.start_bar:
            start_beat, end_beat = p.bar_range_beats(p.loop.start_bar, p.loop.end_bar)
            start = int(round(renderer.frames_for_beat(p, start_beat)))
            end = int(round(renderer.frames_for_beat(p, end_beat)))
            self.engine.set_loop(start, end, True)
        else:
            self.engine.set_loop(0, 0, False)

    # ================================================================== 播放控制
    def toggle_play(self) -> None:
        if self.engine.is_playing:
            self._pause()
        else:
            self._play()

    def _play(self) -> None:
        if self._play_after_render and not self.engine.is_playing:
            self._play_after_render = False
            self._set_status(t("已取消自动播放"))
            return
        if self._render_busy and not self._needs_render:
            self._play_after_render = True
            if self._render_label:
                self._set_status(t("正在渲染人声，完成后自动播放…"))
            else:
                self._set_status(t("正在渲染音频，完成后自动播放…"))
            return
        if self._needs_render or self.engine.buffer_length == 0:
            if not self._render_now():
                self._play_after_render = True
                return
        if self._link_pending_start is not None:
            self._link_pending_start = None
            self._set_status(t("已取消等待 Ableton Link 同步"))
            return
        if self._preview_item_id is not None or self._preview_loading_id is not None or self.engine.preview_playing:
            self._stop_library_preview()
        if self._link_active():
            # 对齐到下一个 Link 量子（默认 4 拍）边界再开始播放
            link = self.link_sync
            link_beat = link.beat
            quantum = link.quantum
            start_at = math.ceil((link_beat + 0.05) / quantum) * quantum
            wait_s = (start_at - link_beat) * 60.0 / max(1.0, link.tempo)
            if wait_s > 0.05:
                project_beat = self.project.seconds_to_beat(self.engine.position / AUDIO_SR)
                self._link_pending_start = (float(start_at), float(project_beat))
                self._set_status(t("正在等待 Ableton Link 小节对齐…"))
                return
        self._link_anchor = None
        self.engine.play()
        self._start_midi_clock_output()
        self._was_playing = self.engine.is_playing
        self._update_play_action()

    def _pause(self) -> None:
        was_recording = self._recording
        if was_recording:
            self._finish_recording(render=False)
        self._link_pending_start = None
        self._link_anchor = None
        self.engine.pause()
        self.midi_clock.transport_stop()
        self._was_playing = False
        self._update_play_action()
        if was_recording:
            self._render_now()

    def stop_playback(self) -> None:
        was_recording = self._recording
        if was_recording:
            self._finish_recording(render=False)
        self._play_after_render = False
        self._link_pending_start = None
        self._link_anchor = None
        if self._preview_item_id is not None or self._preview_loading_id is not None or self.engine.preview_playing:
            self._stop_library_preview()
        self.engine.pause()
        self.midi_clock.transport_stop()
        self.engine.set_position(0)
        self._was_playing = False
        self._set_playhead(0.0, ensure_visible=self._following)
        self._update_play_action()
        if was_recording:
            self._render_now()

    def go_to_start(self) -> None:
        self._on_playhead_requested(0.0)

    def _update_play_action(self) -> None:
        playing = self.engine.is_playing
        self.act_play.setIcon(icons.icon("pause" if playing else "play", color=theme.ACCENT))
        self.act_play.setText(t("暂停") if playing else t("播放"))
        self.act_play.setToolTip(t("暂停（空格）") if playing else t("播放（空格）"))

    def _refresh_icons(self) -> None:
        """按当前主题颜色重新渲染全部线条图标（工具栏、菜单、缩放按钮、歌词卡片、轨道面板）。"""
        self._update_play_action()
        self.act_stop.setIcon(icons.icon("square"))
        self.act_record.setIcon(icons.icon("circle", color=theme.RECORD_DOT, fill=True))
        self.act_loop.setIcon(icons.icon("repeat"))
        self.act_metronome.setIcon(icons.icon("timer"))
        self.act_quantize.setIcon(icons.icon("magnet"))
        self.act_export.setIcon(icons.icon("download"))
        self.act_settings.setIcon(icons.icon("settings"))
        self.zoom_out_btn.setIcon(icons.icon("zoom-out", size=16))
        self.zoom_in_btn.setIcon(icons.icon("zoom-in", size=16))
        small = 16
        menu_icons = (
            (self.act_new, "file-plus"),
            (self.act_open, "folder-open"),
            (self.act_import, "file-input"),
            (self.act_save, "save"),
            (self.act_save_as, "save"),
            (self.act_quit, "log-out"),
            (self.act_export_midi, "file-music"),
            (self.act_export_midi_batch, "list-music"),
            (self.act_import_midi, "file-audio"),
            (self.act_import_midi_batch, "folder-open"),
            (self.act_export_dawproject, "file-text"),
            (self.act_import_audio, "file-audio"),
            (self.act_audio_analysis, "sparkles"),
            (self.act_mastering, "sliders-vertical"),
            (self.act_collect_files, "folder-open"),
            (self.act_undo, "undo-2"),
            (self.act_redo, "redo-2"),
            (self.act_copy, "copy"),
            (self.act_cut, "scissors"),
            (self.act_paste, "clipboard-paste"),
            (self.act_duplicate, "copy"),
            (self.act_delete_note, "trash-2"),
            (self.act_add_melody, "music"),
            (self.act_add_drum, "drum"),
            (self.act_add_audio, "file-audio"),
            (self.act_record_audio, "mic-vocal"),
            (self.act_add_bus, "plus"),
            (self.act_edit_lyrics, "mic-vocal"),
            (self.act_channel, "sliders-vertical"),
            (self.act_reset_mix, "rotate-ccw"),
            (self.act_duplicate_track, "copy"),
            (self.act_move_up, "chevron-up"),
            (self.act_move_down, "chevron-down"),
            (self.act_delete_track, "trash-2"),
            (self.act_zoom_in, "zoom-in"),
            (self.act_zoom_out, "zoom-out"),
            (self.act_mixer, "sliders-vertical"),
            (self.act_automation, "activity"),
            (self.act_arrange, "layout-grid"),
            (self.act_section_add, "flag"),
            (self.act_markers, "flag"),
            (self.act_tempo_map, "gauge"),
            (self.act_bars_copy, "copy"),
            (self.act_bars_paste, "clipboard-paste"),
            (self.act_bars_insert, "plus"),
            (self.act_bars_delete, "trash-2"),
            (self.act_bars_move, "move"),
            (self.act_double_structure, "copy"),
            (self.act_halve_structure, "minus"),
            (self.act_plugin_manager, "sliders-vertical"),
            (self.act_add_effect_plugin, "plus"),
            (self.act_edit_effect_plugin, "settings"),
            (self.act_midi_enable, "keyboard-music"),
            (self.act_midi_refresh, "repeat"),
            (self.act_midi_clock_out, "timer"),
            (self.act_midi_virtual_port, "log-out"),
            (self.act_link_enable, "activity"),
            (self.act_shortcuts, "list-music"),
            (self.act_about, "sparkles"),
        )
        for action, name in menu_icons:
            action.setIcon(icons.icon(name, size=small))
        self.lyrics_bar.refresh_icons()
        self.track_panel.refresh_icons()
        self.browser.refresh_icons()
        self.mixer_panel.refresh_icons()
        self.automation_editor.refresh_icons()
        self.arrangement_view.refresh_icons()

    def _on_tick(self) -> None:
        now = time.monotonic()
        if self._last_tick is None:
            dt = 0.033
        else:
            dt = max(0.0, min(0.25, now - self._last_tick))
        self._last_tick = now
        eng = self.engine
        if not eng.available and (eng.is_playing or eng.preview_playing):
            eng.advance(int(dt * AUDIO_SR))
        if self._link_pending_start is not None:
            self._poll_link_pending_start()
        elif self._link_active() and eng.is_playing and self._link_anchor is not None:
            self._sync_to_link()
        if self._preview_item_id is not None and not eng.preview_playing:
            self._preview_item_id = None
            self.browser.set_previewing(None)
        peak = float(eng.last_peak)
        eng.last_peak = 0.0
        level = max(peak, self._meter_level * 0.82)
        if level < 0.002:
            level = 0.0
        self._meter_level = level
        self.meter.set_level(level)
        total = self.project.total_beats
        if eng.is_playing:
            if not self._was_playing:
                self._start_midi_clock_output()
                self._update_play_action()
            beats = self.project.seconds_to_beat(eng.position / AUDIO_SR)
            if not eng.loop_enabled and beats >= total - 1e-9:
                self._on_playback_finished()
            else:
                self._set_playhead(max(0.0, min(beats, total)), ensure_visible=self._following)
        elif self._was_playing:
            beats = self.project.seconds_to_beat(eng.position / AUDIO_SR)
            if not eng.loop_enabled and beats >= total - 1e-6:
                self._on_playback_finished()
            else:
                self._was_playing = False
                self._update_play_action()
        self._update_channel_meters(now)
        self._was_playing = eng.is_playing

    def _update_channel_meters(self, now: float) -> None:
        data = self._meter_data
        playing = self.engine.is_playing
        win = 0
        if playing:
            win = int(self.engine.position / max(1, int(round(renderer.METER_WINDOW_SECONDS * AUDIO_SR))))

        def sample(key: str) -> tuple[float, float]:
            entry = data.get(key)
            if entry is None:
                return 0.0, 0.0
            peaks, rms = entry
            if len(peaks) == 0:
                return 0.0, 0.0
            idx = max(0, min(len(peaks) - 1, win))
            return float(peaks[idx]), float(rms[idx])

        mp = self.mixer_panel
        for strip in mp.strips:
            peak, rms = sample(f"track:{strip.track.id}")
            strip.meter.feed(peak, rms, now)
        for bstrip in mp.bus_strips:
            peak, rms = sample(f"bus:{bstrip.bus.id}")
            bstrip.meter.feed(peak, rms, now)
        for rstrip in mp.return_strips:
            peak, rms = sample(f"return:{rstrip.return_track.id}")
            rstrip.meter.feed(peak, rms, now)
        peak, rms = sample("master")
        mp.master.meter.feed(peak, rms, now)

    def _on_playback_finished(self) -> None:
        was_recording = self._recording
        recorded = self._finish_recording(render=False) if was_recording else 0
        self._link_pending_start = None
        self._link_anchor = None
        self.engine.pause()
        self.midi_clock.transport_stop()
        self._was_playing = False
        target = self.project.bar_start_beat(self.project.loop.start_bar) if self.project.loop.enabled else 0.0
        self.engine.set_position(int(round(renderer.frames_for_beat(self.project, target))))
        self._set_playhead(float(target), ensure_visible=self._following)
        self._update_play_action()
        if was_recording:
            self._render_now()
            if recorded:
                self._set_status(t("录音结束：录入 {count} 个音符，已回到循环起点", count=recorded))
        else:
            self._set_status(t("播放结束"))

    def _set_playhead(self, beats: float, ensure_visible: bool = False) -> None:
        beats = max(0.0, min(float(beats), self.project.total_beats))
        self.playhead_beats = beats
        self._update_playhead_views(ensure_visible)
        self._update_position_label()

    def _update_playhead_views(self, ensure_visible: bool = False) -> None:
        self.piano_roll.set_playhead(self.playhead_beats)
        self.drum_grid.set_playhead(self.playhead_beats)
        self.lyrics_bar.set_playhead(self.playhead_beats)
        self.automation_editor.set_playhead(self.playhead_beats)
        self.arrangement_view.set_playhead(self.playhead_beats)
        if ensure_visible:
            if self.editor_stack.currentWidget() is self.arrangement_view:
                self.arrangement_view.ensure_beat_visible(self.playhead_beats)
            ed = self._current_editor()
            if ed is not None:
                ed.ensure_beat_visible(self.playhead_beats)

    def _format_position(self, beats: float) -> str:
        p = self.project
        beats = max(0.0, float(beats))
        if p.bars <= 0:
            return "1:1:1"
        if beats >= p.total_beats - 1e-9:
            bar = p.bars - 1
            sig = p.signature_at_bar(bar)
            unit = time_signature_beat_unit(sig[0], sig[1])
            beat_in_bar = max(0.0, p.bar_beats(bar) - unit / 4.0)
        else:
            bar = max(0, min(p.bar_at_beat(beats), p.bars - 1))
            sig = p.signature_at_bar(bar)
            unit = time_signature_beat_unit(sig[0], sig[1])
            beat_in_bar = max(0.0, beats - p.bar_start_beat(bar))
        num = max(1, int(sig[0]))
        beat_pos = beat_in_bar / max(0.25, unit)
        beat_index = int(math.floor(beat_pos + 1e-9))
        sub = int(round((beat_pos - beat_index) * 4.0))
        if sub >= 4:
            beat_index += 1
            sub = 0
        beat_index = max(0, min(beat_index, num - 1))
        return f"{bar + 1}:{beat_index + 1}:{sub + 1}"

    def _update_position_label(self) -> None:
        self.position_label.setText(t("位置 {pos}", pos=self._format_position(self.playhead_beats)))

    def _on_playhead_requested(self, beats: float) -> None:
        beats = max(0.0, min(float(beats), self.project.total_beats))
        if self._link_pending_start is not None:
            self._link_pending_start = (self._link_pending_start[0], float(beats))
        self._set_playhead(beats, ensure_visible=False)
        self.engine.set_position(int(round(renderer.frames_for_beat(self.project, beats))))
        if self._link_active() and self.engine.is_playing and self._link_anchor is not None:
            # 重新锚定 Link 相位，避免 _sync_to_link 把播放位置拉回跳转前
            self._link_anchor = self.link_sync.beat - float(beats)

    # ================================================================== 录音
    @property
    def is_recording(self) -> bool:
        return self._recording

    def _record_beat_now(self) -> float:
        beat = self.project.seconds_to_beat(self.engine.position / AUDIO_SR)
        return max(0.0, min(float(beat), self.project.total_beats))

    def _next_record_name(self) -> str:
        existing = {t.name for t in self.project.tracks}
        n = 1
        while t("录音 {n}", n=n) in existing:
            n += 1
        return t("录音 {n}", n=n)

    def toggle_record(self) -> None:
        if self._recording:
            self._finish_recording()
        else:
            self._start_recording()

    def _on_record_toggled(self, checked: bool) -> None:
        if self._syncing:
            return
        if checked and not self._recording:
            self._start_recording()
        elif not checked and self._recording:
            self._finish_recording()

    def _on_quantize_toggled(self, checked: bool) -> None:
        self._quantize_enabled = bool(checked)
        self._set_status(
            t("录音量化：开（对齐到 1/16 音符网格）") if self._quantize_enabled else t("录音量化：关（保留原始时值）")
        )

    def _update_record_action(self) -> None:
        act = self.act_record
        act.blockSignals(True)
        act.setChecked(self._recording)
        act.blockSignals(False)
        act.setText(t("停止录音") if self._recording else t("录音"))
        act.setToolTip(t("结束录音（R）") if self._recording else t("录音：播放并用虚拟键盘录入当前旋律轨（R）"))
        btn = self.toolbar.widgetForAction(act)
        if btn is not None:
            if self._recording:
                btn.setStyleSheet(
                    f"QToolButton {{ background: {theme.RECORD_ACTIVE_BG}; color: #ffffff;"
                    " border: 1px solid transparent; border-radius: 6px; padding: 4px 5px; margin: 0px 1px; }"
                )
            else:
                btn.setStyleSheet("")

    def _start_recording(self) -> None:
        if self._recording:
            return
        if not self.project.tracks:
            self._set_status(t("没有轨道，无法录音"))
            self._update_record_action()
            return
        track = self.current_track()
        if track is None:
            self._update_record_action()
            return
        if track.kind != "melody":
            if len(self.project.tracks) >= MAX_TRACKS:
                self._set_status(t("最多只能有 {count} 条轨道，无法新建录音轨", count=MAX_TRACKS))
                self._update_record_action()
                return
            track = Track(id=new_id(), name=self._next_record_name(), kind="melody", instrument="epiano", volume=0.8)
            self.project.tracks.append(track)
            self.current_track_index = len(self.project.tracks) - 1
            self._record_created_track = True
            self._rebuild_track_panel()
            self._update_editor_for_track()
            self._commit()
        else:
            self._record_created_track = False
        self._record_track = track
        self._record_pending = {}
        self._record_bend = []
        self._record_mod = []
        self._record_aftertouch = []
        self._record_cc = {}
        self._record_count = 0
        if not self.engine.is_playing:
            self._play()
        self._recording = True
        self._update_record_action()
        name = track.name
        self._set_status(t("录音中（{name}）… 用虚拟钢琴弹奏，再按 R 或空格结束", name=name))
        ed = self._current_editor()
        if ed is not None:
            ed.setFocus()

    def _add_recorded_note(self, midi: int, start: float, end: float, velocity: int) -> None:
        track = self._record_track
        if track is None or track not in self.project.tracks:
            return
        total = self.project.total_beats
        if self._quantize_enabled:
            q = RECORD_QUANTIZE
            start = round(start / q) * q
            end = round(end / q) * q
            if end <= start + 1e-9:
                end = start + q
            length = end - start
        else:
            start = max(0.0, float(start))
            length = max(0.05, float(end) - start)
        if start >= total - 1e-9:
            return
        length = min(length, total - start)
        if length < 0.05:
            return
        track.notes.append(Note(
            pitch=int(midi),
            start=round(start, 6),
            length=round(length, 6),
            velocity=max(1, min(127, int(velocity))),
        ))
        self._record_count += 1

    def _merge_recorded_controllers(self, track: Track | None) -> bool:
        """把录音期间捕获的弯音 / 调制 / 触后 / CC 合并进轨道控制器曲线。"""
        if track is None or track.kind != "melody":
            return False
        changed = False

        def merge(existing: list[list[float]], new_points: list[tuple[float, float]], y_lo: float, y_hi: float) -> list[list[float]]:
            pts = [[float(p[0]), float(p[1])] for p in existing]
            pts.extend([[float(b), float(v)] for b, v in new_points])
            return performance.normalize_curve(pts, y_lo, y_hi)

        if self._record_bend:
            before = [p[:] for p in track.bend_curve]
            track.bend_curve = merge(track.bend_curve, self._record_bend, -performance.BEND_MAX_SEMITONES, performance.BEND_MAX_SEMITONES)
            changed = changed or track.bend_curve != before
        if self._record_mod:
            before = [p[:] for p in track.mod_curve]
            track.mod_curve = merge(track.mod_curve, self._record_mod, 0.0, performance.MOD_MAX)
            changed = changed or track.mod_curve != before
        if self._record_aftertouch:
            before = [p[:] for p in track.aftertouch_curve]
            track.aftertouch_curve = merge(track.aftertouch_curve, self._record_aftertouch, 0.0, performance.AFTERTOUCH_MAX)
            changed = changed or track.aftertouch_curve != before
        for key in sorted(self._record_cc, key=lambda k: int(k))[:16]:
            new_points = self._record_cc.get(key) or []
            if not new_points:
                continue
            before = [p[:] for p in track.cc_curves.get(key, [])]
            merged = merge(track.cc_curves.get(key, []), new_points, 0.0, performance.MOD_MAX)
            changed = changed or merged != before
            track.cc_curves[key] = merged
        return changed

    def _finish_recording(self, render: bool = True) -> int:
        if not self._recording:
            return 0
        self._recording = False
        end_beat = self._record_beat_now()
        for midi, (start, vel) in list(self._record_pending.items()):
            self._add_recorded_note(midi, start, end_beat, vel)
        self._record_pending.clear()
        controllers_changed = self._merge_recorded_controllers(self._record_track)
        self._record_bend = []
        self._record_mod = []
        self._record_aftertouch = []
        self._record_cc = {}
        count = self._record_count
        created_track = self._record_created_track
        self._record_created_track = False
        self._record_track = None
        changed = count > 0 or controllers_changed
        if changed:
            self._commit()
        self._update_record_action()
        self._update_edit_actions()
        if changed:
            if render and not self.engine.is_playing:
                self._render_now()
            else:
                self.schedule_render()
        if count:
            extra = t("（已量化到 1/16）") if self._quantize_enabled else ""
            self._set_status(t("录音结束：录入 {count} 个音符{extra}", count=count, extra=extra))
        elif created_track:
            self._set_status(t("录音结束：未录入音符（新建的录音轨已保留）"))
        else:
            self._set_status(t("录音结束"))
        return count

    # ================================================================== 渲染
    def schedule_render(self) -> None:
        self._needs_render = True
        self._render_timer.start()

    def _needs_async_render(self, project: Project) -> bool:
        """渲染较重时（外接扩展音色，或整首渲染预计超过 ~0.3 秒）改到后台线程，避免同步渲染卡住界面。"""
        for track in renderer.audible_tracks(project):
            if track.kind == "melody" and ext_registry.extension_instrument(track.instrument) is not None:
                return True
        try:
            return renderer.estimate_render_seconds(project) >= 0.3
        except Exception:
            return False

    def _extension_voice_label(self) -> str:
        labels: list[str] = []
        for track in renderer.audible_tracks(self.project):
            if track.kind != "melody":
                continue
            inst = ext_registry.extension_instrument(track.instrument)
            if inst is not None:
                label = t(inst.label)
                if label not in labels:
                    labels.append(label)
        return " / ".join(labels)

    def _playback_key(self) -> str:
        try:
            return renderer.playback_fingerprint(self.project)
        except Exception:
            return ""

    def _playback_cache_get(self, key: str):
        entry = self._playback_cache.get(key)
        if entry is None:
            return None
        self._playback_cache.move_to_end(key)
        return entry

    def _playback_cache_put(self, key: str, buf, meters: dict, warnings: list) -> None:
        if not key or buf is None:
            return
        old = self._playback_cache.pop(key, None)
        if old is not None:
            self._playback_cache_bytes -= old[3]
        size = int(getattr(buf, "nbytes", 0))
        if size > _PLAYBACK_CACHE_MAX_BYTES:
            return
        while self._playback_cache and self._playback_cache_bytes + size > _PLAYBACK_CACHE_MAX_BYTES:
            _k, evicted = self._playback_cache.popitem(last=False)
            self._playback_cache_bytes -= evicted[3]
        self._playback_cache[key] = (buf, meters, list(warnings or []), size)
        self._playback_cache_bytes += size

    def _render_now(self) -> bool:
        """更新播放缓冲；返回 True 表示已同步就绪，False 表示已转交后台线程渲染。"""
        self._render_timer.stop()
        if self._render_busy and self._render_cancel is not None:
            self._render_cancel.set()
        self._render_gen += 1
        gen = self._render_gen
        key = self._playback_key()
        hit = self._playback_cache_get(key) if key else None
        if hit is not None:
            buf, meters, cached_warnings = hit[0], hit[1], hit[2]
            self._render_pending = None
            self._needs_render = False
            self._render_busy = False
            self._render_active_gen = None
            self._render_label = ""
            self._update_render_indicator()
            play_now = self._play_after_render
            self._play_after_render = False
            self._last_plugin_warnings = list(cached_warnings)
            self._meter_data = meters
            self._apply_rendered_buffer(buf)
            if cached_warnings:
                self._set_status(self._plugin_warning_text(cached_warnings))
            if play_now and not self.engine.is_playing:
                self._play()
            return True
        if self._needs_async_render(self.project):
            self._needs_render = False
            snapshot = copy.deepcopy(self.project)
            if self._render_busy:
                self._render_pending = (gen, snapshot, key)
            else:
                self._start_async_render(gen, snapshot, key)
            return False
        self._render_pending = None
        self._needs_render = False
        self._render_busy = False
        self._render_active_gen = None
        play_now = self._play_after_render
        self._play_after_render = False
        try:
            collect: dict = {}
            warnings: list = []
            buf = renderer.render_playback(self.project, collect=collect, warnings=warnings, cache=self._track_cache)
            self._meter_data = renderer.compute_meter_levels(collect)
        except Exception:
            self.log.exception("渲染播放缓冲失败")
            self._meter_data = {}
            return True
        self._last_plugin_warnings = warnings
        self._playback_cache_put(key, buf, self._meter_data, warnings)
        self._apply_rendered_buffer(buf)
        if warnings:
            self._set_status(self._plugin_warning_text(warnings))
        if play_now and not self.engine.is_playing:
            self._play()
        return True

    def _apply_rendered_buffer(self, buf) -> None:
        self.engine.set_buffer(buf)
        if not self.engine.is_playing:
            self.engine.set_position(int(round(renderer.frames_for_beat(self.project, self.playhead_beats))))
        self._apply_loop_to_engine()

    def _update_render_indicator(self) -> None:
        busy = self._render_busy and not self._closing
        self.render_status_label.setVisible(busy)
        if not busy:
            text = ""
        elif self._render_label:
            text = t("后台渲染人声：{name}…", name=self._render_label)
        else:
            text = t("后台渲染音频…")
        self.render_status_label.setText(text)

    def _start_async_render(self, gen: int, snapshot: Project, key: str = "") -> None:
        self._render_busy = True
        self._render_active_gen = gen
        self._meter_data = {}
        self._render_label = self._extension_voice_label()
        cancel = threading.Event()
        self._render_cancel = cancel
        self._update_render_indicator()
        if self._render_label:
            self._set_status(t("正在后台渲染人声：{name}… 可继续编辑，完成后自动更新播放缓冲", name=self._render_label))
        else:
            self._set_status(t("正在后台渲染音频… 可继续编辑，完成后自动更新播放缓冲"))
        threading.Thread(
            target=self._async_render_worker,
            args=(gen, snapshot, cancel, key),
            name="farismc-render",
            daemon=True,
        ).start()

    def _async_render_worker(self, gen: int, snapshot: Project, cancel: threading.Event, key: str = "") -> None:
        try:
            warnings: list = []
            collect: dict = {}
            buf = renderer.render_playback(
                snapshot, collect=collect, warnings=warnings, cache=self._track_cache, cancel=cancel,
            )
            meters = renderer.compute_meter_levels(collect)
        except renderer.RenderCancelled:
            try:
                self._render_bridge.failed.emit(gen, "__cancelled__")
            except RuntimeError:
                pass
            return
        except Exception as exc:  # noqa: BLE001
            self.log.exception("后台渲染播放缓冲失败")
            try:
                self._render_bridge.failed.emit(gen, str(exc))
            except RuntimeError:
                pass
            return
        try:
            self._render_bridge.finished.emit(gen, key, buf, warnings, meters)
        except RuntimeError:
            pass

    def _on_async_render_finished(self, gen: int, key: str, buf, warnings=None, meters=None) -> None:
        if self._closing:
            return
        if key and meters is not None:
            self._playback_cache_put(key, buf, meters, list(warnings or []))
        if gen != self._render_active_gen:
            return
        self._render_busy = False
        self._render_active_gen = None
        if gen == self._render_gen:
            self._last_plugin_warnings = list(warnings or [])
            if meters is not None:
                self._meter_data = meters
            self._apply_rendered_buffer(buf)
            if warnings:
                self._set_status(self._plugin_warning_text(warnings))
            elif self._render_label:
                self._set_status(t("人声渲染完成：{name}", name=self._render_label))
            else:
                self._set_status(t("音频渲染完成"))
            if self._play_after_render and not self.engine.is_playing:
                self._play_after_render = False
                self._play()
            self._play_after_render = False
        self._start_pending_render()
        self._update_render_indicator()

    def _on_async_render_failed(self, gen: int, error: str) -> None:
        if self._closing:
            return
        if gen != self._render_active_gen:
            return
        self._render_busy = False
        self._render_active_gen = None
        if gen == self._render_gen:
            self._play_after_render = False
            if error == "__cancelled__":
                self._needs_render = True
                self._set_status(t("渲染已取消"))
            else:
                self._needs_render = True
                self._set_status(t("后台渲染失败：{error}", error=error[:80]))
        self._start_pending_render()
        self._update_render_indicator()

    def _start_pending_render(self) -> None:
        pending = self._render_pending
        self._render_pending = None
        if pending is not None and not self._closing and pending[0] == self._render_gen:
            self._start_async_render(pending[0], pending[1], pending[2])

    # ================================================================== 插件（AU / VST3）
    def _load_plugin_catalog(self, *, refresh: bool = False) -> None:
        try:
            if not plugins.get_host().enabled:
                self._plugin_catalog = []
            else:
                self._plugin_catalog = plugins.scan_plugins(refresh=refresh)
        except Exception:
            self.log.exception("扫描插件失败")
            self._plugin_catalog = []
        try:
            self.inspector.set_plugin_choices([
                p for p in self._plugin_catalog if p.get("kind") == "instrument" and p.get("enabled")
            ])
        except Exception:
            pass

    def _plugin_entry(self, plugin_id: str) -> dict | None:
        for entry in self._plugin_catalog:
            if entry.get("id") == plugin_id:
                return entry
        return None

    def open_plugin_manager(self) -> None:
        dlg = PluginManagerDialog(self, enabled=plugins.get_host().enabled)
        self._plugin_manager_dialog = dlg
        dlg.changed.connect(lambda: self._on_plugin_catalog_changed(rescan=False))
        try:
            dlg.exec()
        finally:
            self._plugin_manager_dialog = None
        self._on_plugin_catalog_changed(rescan=False)
        dlg.deleteLater()

    def _on_plugin_catalog_changed(self, rescan: bool = False) -> None:
        self._load_plugin_catalog(refresh=rescan)
        self.inspector.refresh()
        self.schedule_render()

    def _plugin_warning_text(self, warnings) -> str:
        items = [w for w in (warnings or []) if isinstance(w, dict)]
        if not items:
            return ""
        first = items[0]
        text = t(
            "插件「{plugin}」不可用（轨道「{track}」已旁通）：{error}",
            plugin=str(first.get("plugin") or ""),
            track=str(first.get("track") or ""),
            error=str(first.get("error") or "")[:120],
        )
        if len(items) > 1:
            text += t("（另有 {count} 个插件问题）", count=len(items) - 1)
        return text

    def _on_inspector_plugin_instrument(self, plugin_id: str) -> None:
        if self._syncing:
            return
        track = self.current_track()
        if track is None or track.kind != "melody":
            return
        plugin_id = str(plugin_id or "")
        if not plugin_id:
            if track.plugin_instrument is not None:
                track.plugin_instrument = None
                self._commit()
                self.inspector.refresh()
                self.schedule_render()
                self._set_status(t("已切换为内置合成器"))
            return
        entry = self._plugin_entry(plugin_id)
        if entry is None:
            self._set_status(t("找不到插件：{name}", name=plugin_id))
            self.inspector.refresh()
            return
        current = track.plugin_instrument
        if current is not None and current.plugin_id == plugin_id:
            return
        track.plugin_instrument = PluginSlot(
            plugin_id=entry["id"],
            name=str(entry.get("name") or ""),
            format=str(entry.get("format") or "au"),
            kind="instrument",
            path=str(entry.get("path") or ""),
        )
        self._commit()
        self.inspector.refresh()
        self.schedule_render()
        self._set_status(t("乐器插件：{name}", name=entry.get("name") or plugin_id))

    def _on_plugin_effect_add(self) -> None:
        self._add_effect_plugin_dialog()

    def _add_effect_plugin_dialog(self) -> bool:
        track = self.current_track()
        if track is None:
            self._set_status(t("请先选择一条轨道"))
            return False
        if len(track.plugin_effects) >= MAX_PLUGIN_EFFECTS:
            self._set_status(t("每条轨道最多添加 {count} 个插入效果插件", count=MAX_PLUGIN_EFFECTS))
            return False
        effects = [p for p in self._plugin_catalog if p.get("kind") == "effect" and p.get("enabled")]
        if not effects:
            QMessageBox.information(
                self, t("插入效果"),
                t("没有可用的效果插件。请先在「插件管理」中启用 AU / VST3 效果插件。"),
            )
            return False
        names = [f"{p.get('name') or p.get('id')} ({str(p.get('format', 'au')).upper()})" for p in effects]
        choice, ok = QInputDialog.getItem(self, t("添加效果插件"), t("选择效果插件："), names, 0, False)
        if not ok:
            return False
        idx = names.index(choice) if choice in names else 0
        entry = effects[idx]
        slot = PluginSlot(
            plugin_id=entry["id"],
            name=str(entry.get("name") or ""),
            format=str(entry.get("format") or "au"),
            kind="effect",
            path=str(entry.get("path") or ""),
        )
        track.plugin_effects.append(slot)
        self._commit()
        self.inspector.refresh()
        self.schedule_render()
        self._set_status(t("已添加效果插件：{name}", name=slot.name or slot.plugin_id))
        self.open_plugin_editor(track, slot)
        return True

    def _edit_effect_plugin_dialog(self) -> bool:
        track = self.current_track()
        if track is None:
            self._set_status(t("请先选择一条轨道"))
            return False
        slots = list(track.plugin_effects)
        if not slots:
            self._set_status(t("当前轨道没有插入效果插件"))
            return False
        names = [f"{s.name or s.plugin_id} ({str(s.format).upper()})" for s in slots]
        choice, ok = QInputDialog.getItem(self, t("编辑效果插件"), t("选择要编辑的效果插件："), names, 0, False)
        if not ok:
            return False
        idx = names.index(choice) if choice in names else 0
        return self.open_plugin_editor(track, slots[idx])

    def _on_plugin_effect_edit(self, index: int) -> None:
        track = self.current_track()
        if track is None:
            return
        slots = track.plugin_effects
        if not (0 <= index < len(slots)):
            return
        self.open_plugin_editor(track, slots[index])

    def _on_plugin_effect_remove(self, index: int) -> None:
        track = self.current_track()
        if track is None:
            return
        slots = track.plugin_effects
        if not (0 <= index < len(slots)):
            return
        slot = slots.pop(index)
        self._commit()
        self.inspector.refresh()
        self.schedule_render()
        self._set_status(t("已移除效果插件：{name}", name=slot.name or slot.plugin_id))

    def _on_plugin_effect_toggled(self, index: int, enabled: bool) -> None:
        track = self.current_track()
        if track is None:
            return
        slots = track.plugin_effects
        if not (0 <= index < len(slots)):
            return
        slot = slots[index]
        enabled = bool(enabled)
        if slot.enabled == enabled:
            return
        slot.enabled = enabled
        self._commit()
        self.schedule_render()
        self._set_status(t(
            "效果插件：{name} {state}",
            name=slot.name or slot.plugin_id,
            state=t("已启用") if enabled else t("已停用"),
        ))

    def open_plugin_editor(self, track: Track, slot: PluginSlot) -> bool:
        name = slot.name or slot.plugin_id
        if not plugins.is_plugin_active(slot.plugin_id):
            self._set_status(t("插件「{name}」已在插件管理中停用或卸载", name=name))
            QMessageBox.information(
                self, t("插件参数"),
                t("插件「{name}」已在插件管理中停用或卸载，请先在「插件管理」中启用。", name=name),
            )
            return False
        spec = {"id": slot.plugin_id, "format": slot.format, "kind": slot.kind, "path": slot.path}
        try:
            params = plugins.get_host().load_instance(spec, sample_rate=renderer.SAMPLE_RATE, params=slot.params)
        except Exception as exc:  # noqa: BLE001
            self._set_status(t(
                "插件「{plugin}」不可用（轨道「{track}」已旁通）：{error}",
                plugin=name, track=track.name, error=str(exc)[:120],
            ))
            QMessageBox.warning(self, t("插件参数"), t("无法加载插件「{name}」：{error}", name=name, error=str(exc)[:200]))
            return False
        dlg = PluginEditorDialog(slot, params, self)

        def on_params(new_params, s=slot):
            s.params = {str(k): float(v) for k, v in (new_params or {}).items()}
            self.schedule_render()

        dlg.paramsChanged.connect(on_params)
        dlg.exec()
        dlg.deleteLater()
        self._commit()
        self.inspector.refresh()
        self.schedule_render()
        return True

    # ================================================================== 素材库（v1.0 FR-X2）
    def _preview_library_item(self, item) -> None:
        if not isinstance(item, dict):
            item = library.find_item(str(item)) or {}
        item_id = str(item.get("id") or "")
        if not item_id:
            return
        name = str(item.get("name") or item_id)
        if (self._preview_item_id == item_id and self.engine.preview_playing) or self._preview_loading_id == item_id:
            self._stop_library_preview()
            return
        self._preview_gen += 1
        gen = self._preview_gen
        self.engine.stop_preview()
        self._preview_item_id = None
        self._preview_loading_id = item_id
        self.browser.set_previewing(item_id)
        self._set_status(t("试听素材：{name}", name=name))
        threading.Thread(
            target=self._preview_worker,
            args=(gen, item_id, name, item),
            name="farismc-preview",
            daemon=True,
        ).start()

    def _preview_worker(self, gen: int, item_id: str, name: str, item: dict) -> None:
        try:
            buf = library.preview_buffer(item)
        except Exception as exc:  # noqa: BLE001
            self.log.exception("素材试听失败：%s", name)
            try:
                self._preview_bridge.failed.emit(gen, item_id, name, str(exc))
            except RuntimeError:
                pass
            return
        try:
            self._preview_bridge.finished.emit(gen, item_id, name, buf)
        except RuntimeError:
            pass

    def _on_preview_loaded(self, gen: int, item_id: str, name: str, buf) -> None:
        if self._closing or gen != self._preview_gen or self._preview_loading_id != item_id:
            return
        self._preview_loading_id = None
        if self.engine.play_preview(buf):
            self._preview_item_id = item_id
            self.browser.set_previewing(item_id)
            self._set_status(t("试听素材：{name}", name=name))
        else:
            self._stop_library_preview()
            self._set_status(t("无法试听「{name}」：{error}", name=name, error=t("素材为空")))

    def _on_preview_failed(self, gen: int, item_id: str, name: str, error: str) -> None:
        if self._closing or gen != self._preview_gen or self._preview_loading_id != item_id:
            return
        self._stop_library_preview()
        self._set_status(t("无法试听「{name}」：{error}", name=name, error=error[:120]))

    def _stop_library_preview(self) -> None:
        self._preview_gen += 1
        self._preview_loading_id = None
        self.engine.stop_preview()
        self._preview_item_id = None
        self.browser.set_previewing(None)

    def import_library_file_dialog(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            t("导入素材"),
            self._default_dir,
            t("素材文件 (*.wav *.aif *.aiff *.flac *.mp3 *.ogg *.m4a *.mid *.midi *.fmc);;所有文件 (*)"),
        )
        if paths:
            self.import_library_files(paths)

    def import_library_files(self, paths: list[str]) -> int:
        added = 0
        selected_id: str | None = None
        errors: list[str] = []
        for path in paths:
            try:
                item = library.add_user_file(path)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{os.path.basename(path)}: {exc}")
                continue
            added += 1
            selected_id = str(item.get("id") or "") or None
        if added:
            self.browser.set_category("user")
            self.browser.refresh(select_id=selected_id if added == 1 else None)
            self._default_dir = os.path.dirname(os.path.abspath(paths[-1]))
            if errors:
                self._set_status(t("已导入 {added} 个素材，{failed} 个失败：{error}", added=added, failed=len(errors), error=errors[0][:100]))
            else:
                self._set_status(t("已导入 {count} 个素材到「我的素材」", count=added))
        elif errors:
            self._msg_error(t("导入失败"), errors[0])
        return added

    def open_library_folder(self) -> None:
        try:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(library.library_dir())))
        except Exception:  # noqa: BLE001
            self.log.exception("打开素材目录失败")

    def _on_editor_library_drop(self, item_id: str, beat: float) -> None:
        self._insert_library_item(item_id, None, beat)

    def _on_arrangement_library_drop(self, item_id: str, track_index: int, beat: float) -> None:
        self._insert_library_item(item_id, track_index if int(track_index) >= 0 else None, beat)

    def _on_track_list_library_drop(self, item_id: str, track_index: int) -> None:
        self._insert_library_item(item_id, track_index if int(track_index) >= 0 else None, 0.0)

    def _insert_library_item(self, item_or_id, track_index: int | None = None, start_beat: float = 0.0) -> bool:
        item = item_or_id if isinstance(item_or_id, dict) else library.find_item(str(item_or_id))
        if item is None:
            self._set_status(t("找不到素材：{name}", name=str(item_or_id)))
            return False
        if self._is_template_item(item):
            return self._new_from_template_item(item)
        name = item.get("name", "")
        kind = item.get("kind")
        need = AUDIO_KIND if kind == "audio" else ("drum" if kind == "drum" else "melody")
        tracks = self.project.tracks
        idx = self.current_track_index if track_index is None else int(track_index)
        target: Track | None = tracks[idx] if 0 <= idx < len(tracks) else None
        created = False
        if target is None or target.kind != need:
            if len(tracks) >= MAX_TRACKS:
                self._set_status(t("最多只能有 {count} 条轨道", count=MAX_TRACKS))
                return False
            target = library.track_for_item(self.project, item)
            tracks.append(target)
            idx = len(tracks) - 1
            created = True
        beat = round(max(0.0, float(start_beat)) * 4.0) / 4.0
        try:
            info = library.insert_into_track(self.project, target, item, beat)
        except Exception as exc:  # noqa: BLE001
            if created:
                tracks.pop()
                idx = max(0, min(self.current_track_index, len(tracks) - 1))
            self._set_status(t("无法插入素材「{name}」：{error}", name=name, error=str(exc)[:120]))
            return False
        self.current_track_index = idx
        self._commit()
        self._rebuild_track_panel()
        self._update_editor_for_track()
        self.schedule_render()
        if info.get("extended_bars"):
            self._set_status(t("已插入素材「{name}」（工程已扩展到 {bars} 小节）", name=name, bars=self.project.bars))
        else:
            self._set_status(t("已插入素材「{name}」", name=name))
        return True

    def _is_template_item(self, item: dict | None) -> bool:
        return bool(item) and (item.get("category") == "templates" or item.get("kind") == "project")

    def _new_from_template_item(self, item) -> bool:
        if not isinstance(item, dict):
            item = library.find_item(str(item)) or {}
        if not item:
            self._set_status(t("找不到素材：{name}", name=str(item)))
            return False
        if not self._confirm_discard():
            return False
        name = item.get("name", "")
        try:
            project = library.new_from_template(item)
        except Exception as exc:  # noqa: BLE001
            self.log.exception("从模板新建失败：%s", name)
            self._msg_error(t("打开失败"), t("无法打开文件：{error}", error=exc))
            return False
        self._stop_library_preview()
        self.stop_playback()
        self.project = project
        self.current_path = None
        self._after_project_loaded()
        self._set_status(t("已从模板新建工程「{name}」", name=name))
        return True

    # ================================================================== 试听 / 虚拟键盘
    def _on_preview_requested(self, pitch: int, velocity: int) -> None:
        track = self.current_track()
        if track is None:
            return
        inst = DRUM_INSTRUMENT if track.kind == "drum" else track.instrument
        args: tuple = (inst, int(pitch), int(velocity), 0.35)
        if inst in VOCAL_INSTRUMENTS:
            sel = self.piano_roll.selected_note
            if sel is not None and int(sel.pitch) == int(pitch) and sel.lyric:
                args = (inst, int(pitch), int(velocity), 0.5, sel.lyric)
        if ext_registry.extension_instrument(inst) is not None:
            # 扩展人声渲染较慢（say / WORLD / 神经网络），试听也放到后台线程，避免点音符卡界面
            threading.Thread(target=self.engine.play_once, args=args, name="farismc-preview", daemon=True).start()
            return
        self.engine.play_once(*args)

    def _on_pad_triggered(self, pitch: int) -> None:
        self.engine.play_once(DRUM_INSTRUMENT, int(pitch), 110, 0.35)

    def _on_keyboard_note_on(self, midi: int, velocity: int) -> None:
        midi = int(midi)
        track = self.current_track()
        if track is None or track.kind != "melody":
            return
        if midi in self._midi_voices:
            return
        vid = self.engine.note_on(track.instrument, midi, int(velocity))
        self._midi_voices[midi] = vid
        if self._recording:
            self._record_pending[midi] = (self._record_beat_now(), int(velocity))

    def _on_keyboard_note_off(self, midi: int) -> None:
        midi = int(midi)
        vid = self._midi_voices.pop(midi, 0)
        if vid:
            self.engine.note_off(vid)
        if self._recording:
            pending = self._record_pending.pop(midi, None)
            if pending is not None:
                start, vel = pending
                self._add_recorded_note(midi, start, self._record_beat_now(), vel)

    def _release_all_voices(self) -> None:
        self._letter_notes.clear()
        self._held_pad_keys.clear()
        self.keyboard_panel.piano.release_all()
        for vid in list(self._midi_voices.values()):
            if vid:
                self.engine.note_off(vid)
        self._midi_voices.clear()

    def keyPressEvent(self, event) -> None:
        if event.isAutoRepeat():
            super().keyPressEvent(event)
            return
        mods = event.modifiers()
        if mods & (
            Qt.KeyboardModifier.ControlModifier
            | Qt.KeyboardModifier.MetaModifier
            | Qt.KeyboardModifier.AltModifier
        ):
            super().keyPressEvent(event)
            return
        key = event.key()
        letter = chr(key) if 0x41 <= key <= 0x5A else ""
        token = letter or event.text().upper()
        track = self.current_track()
        if track is not None:
            if letter and track.kind == "melody":
                if letter in ("Z", "X"):
                    delta = -1 if letter == "Z" else 1
                    if self.keyboard_panel.shift_octave(delta):
                        self._release_all_voices()
                        self._set_status(
                            t("八度已切换：从 {note} 起", note=note_name(self.keyboard_panel.piano.base))
                        )
                    event.accept()
                    return
                semi = LETTER_SEMITONES.get(letter)
                if semi is not None:
                    if letter not in self._letter_notes:
                        midi = self.keyboard_panel.piano.base + semi
                        self._letter_notes[letter] = midi
                        self.keyboard_panel.piano.press_midi(midi, 100)
                    event.accept()
                    return
            elif track.kind == "drum" and token in PAD_LETTERS:
                if token not in self._held_pad_keys:
                    self._held_pad_keys.add(token)
                    self.keyboard_panel.pads.trigger(PAD_LETTERS.index(token))
                event.accept()
                return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:
        if event.isAutoRepeat():
            super().keyReleaseEvent(event)
            return
        key = event.key()
        letter = chr(key) if 0x41 <= key <= 0x5A else ""
        token = letter or event.text().upper()
        if letter in self._letter_notes:
            midi = self._letter_notes.pop(letter)
            self.keyboard_panel.piano.release_midi(midi)
            event.accept()
            return
        if token in self._held_pad_keys:
            self._held_pad_keys.discard(token)
            event.accept()
            return
        super().keyReleaseEvent(event)

    # ================================================================== 文件操作
    def _confirm_discard(self) -> bool:
        if not self.dirty:
            return True
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(t("未保存的更改"))
        box.setText(t("「{title}」有未保存的更改，是否保存？", title=self.project.title))
        btn_save = box.addButton(t("保存"), QMessageBox.ButtonRole.AcceptRole)
        btn_discard = box.addButton(t("不保存"), QMessageBox.ButtonRole.DestructiveRole)
        btn_cancel = box.addButton(t("取消"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_save)
        box.setEscapeButton(btn_cancel)
        box.exec()
        clicked = box.clickedButton()
        if clicked == btn_save:
            return self.save_project()
        if clicked == btn_discard:
            return True
        return False

    def new_project(self) -> None:
        if not self._confirm_discard():
            return
        self.stop_playback()
        self.project = Project.new_default()
        self.current_path = None
        self._after_project_loaded()
        self._set_status(t("已新建工程"))

    def open_project_dialog(self) -> None:
        if not self._confirm_discard():
            return
        path, _ = QFileDialog.getOpenFileName(
            self, t("打开工程"), self._default_dir, t("FarisMC 工程 (*.fmc);;所有文件 (*)")
        )
        if not path:
            return
        self.open_project(path)

    def open_project(self, path: str) -> bool:
        if path.lower().endswith((".mid", ".midi")):
            return self.import_midi(path)
        try:
            project = Project.load(path)
        except ValueError as exc:
            self._msg_error(t("打开失败"), str(exc))
            return False
        except Exception as exc:
            self.log.exception(t("打开工程失败"))
            self._msg_error(t("打开失败"), t("无法打开文件：{error}", error=exc))
            return False
        self.stop_playback()
        self.project = project
        self.current_path = os.path.abspath(path)
        self._default_dir = os.path.dirname(self.current_path)
        self._after_project_loaded()
        self._add_recent(self.current_path)
        self._set_status(t("已打开 {name}", name=os.path.basename(path)))
        self._prompt_missing_audio()
        return True

    def _populate_examples_menu(self) -> None:
        self.examples_menu.clear()
        known = {key for key, _ in instrument_choices()}
        seen: set[str] = set()
        for directory in example_dirs():
            for path in sorted(directory.glob("*.fmc")):
                if path.name in seen:
                    continue
                seen.add(path.name)
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                instruments = [
                    tr.get("instrument") for tr in data.get("tracks", []) if isinstance(tr, dict) and tr.get("kind") == "melody"
                ]
                if any(isinstance(key, str) and key not in known for key in instruments):
                    continue
                act = self.examples_menu.addAction(path.stem)
                act.triggered.connect(lambda checked=False, p=path: self.open_bundled_example(p))
        self.examples_menu.setEnabled(not self.examples_menu.isEmpty())

    def open_bundled_example(self, path: Path) -> bool:
        """打开随应用附带的示例工程（只读来源，另存时才写入磁盘）。"""
        if not self._confirm_discard():
            return False
        try:
            project = Project.load(str(path))
        except Exception as exc:
            self.log.exception(t("打开工程失败"))
            self._msg_error(t("打开失败"), t("无法打开文件：{error}", error=exc))
            return False
        self.stop_playback()
        self.project = project
        self.current_path = None
        self._after_project_loaded()
        self._set_status(t("已打开 {name}", name=path.stem))
        return True

    def import_extension_pack_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, t("导入扩展包"), self._default_dir, t("FarisMC 扩展包 (*.zip *.fmcpkg);;所有文件 (*)")
        )
        if path:
            self.import_extension_pack(path)

    def build_extension_pack_dialog(self) -> None:
        from .pack_wizard import VoicePackWizardDialog

        dlg = VoicePackWizardDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.result_path:
            return
        self._default_dir = os.path.dirname(dlg.result_path)
        if dlg.auto_import_check.isChecked():
            if self.import_extension_pack(dlg.result_path):
                self._set_status(t("扩展包已生成：{path}", path=os.path.basename(dlg.result_path)))
        else:
            self._set_status(t("扩展包已生成：{path}", path=os.path.basename(dlg.result_path)))
            self._msg_info(t("制作扩展包…"), t("扩展包已生成：{path}", path=dlg.result_path))

    def import_extension_pack(self, path: str) -> bool:
        """导入扩展包（zip）：安装到用户扩展 / 示例目录，热重载扩展并刷新界面。"""
        try:
            result = ext_registry.install_extension_pack(path)
        except Exception as exc:  # noqa: BLE001
            self.log.exception("导入扩展包失败：%s", path)
            self._msg_error(t("导入失败"), t("无法导入扩展包：{error}", error=exc))
            return False
        self._default_dir = os.path.dirname(os.path.abspath(path))
        self._after_extensions_changed()
        name = result.pack.name or result.pack.id or os.path.basename(path)
        lines: list[str] = []
        if result.loaded_extensions:
            labels = "；".join(
                f"{ext.name}（{' / '.join(inst.label for inst in ext.instruments)}）" for ext in result.loaded_extensions
            )
            lines.append(t("已导入扩展包「{name}」：{extensions}", name=name, extensions=labels))
        else:
            lines.append(t("已导入扩展包「{name}」", name=name))
        if result.runtimes:
            lines.append(t("同时安装运行库：{runtimes}", runtimes="、".join(result.runtimes)))
        if result.unavailable:
            lines.append(
                t("以下扩展在当前环境不可用（缺少依赖或加载失败）：{extensions}", extensions="、".join(result.unavailable))
            )
            if result.pack.requires:
                lines.append(t("需要运行环境：{requires}", requires="、".join(result.pack.requires)))
        if result.examples:
            lines.append(t("同时导入示例工程：{examples}", examples="、".join(Path(e).name for e in result.examples)))
        if result.warnings:
            lines.append(t("已跳过不安全的压缩包条目：{items}", items="、".join(result.warnings[:5])))
        if result.has_scripts:
            lines.append(t("此扩展包包含可执行脚本（extensions/*.py），请确认来源可信"))
        self._set_status(t("已导入扩展包「{name}」", name=name))
        self._msg_info(t("导入扩展包"), "\n".join(lines))
        return True

    def _after_extensions_changed(self) -> None:
        synth.clear_cache()
        self.track_panel.refresh_instruments()
        self.mixer_panel.refresh_values()
        self._populate_examples_menu()

    def _confirm_download(self, title: str, text: str) -> bool:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(title)
        box.setText(text)
        btn_yes = box.addButton(t("下载"), QMessageBox.ButtonRole.AcceptRole)
        btn_no = box.addButton(t("取消"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_yes)
        box.setEscapeButton(btn_no)
        box.exec()
        return box.clickedButton() is btn_yes

    def download_neural_runtime_dialog(self) -> None:
        """应用内一键下载神经人声运行库（ONNX 轻量运行时），下载完自动导入并立即生效。"""
        runtime = ext_registry.runtimes_dir() / "neural"
        if (runtime / "kokoro_helper.py").is_file() and (runtime / "model.onnx").is_file():
            self._msg_info(t("神经人声运行库"), t("神经人声运行库已经安装，无需重复下载。"))
            return
        if not self._confirm_download(
            t("下载神经人声运行库"),
            t("将从 GitHub 下载神经人声运行库并自动安装（约 {size} MB），需要联网。是否继续？",
              size=NEURAL_RUNTIME_SIZE_MB),
        ):
            return
        self.start_neural_runtime_download()

    def start_neural_runtime_download(self) -> bool:
        """开始后台下载神经人声运行库并显示进度框。"""
        if self._pack_download_thread is not None:
            return False
        try:
            fd, temp_path = tempfile.mkstemp(prefix="farismc-neural-runtime-", suffix=".zip")
            os.close(fd)
        except OSError as exc:
            self._msg_error(t("下载失败"), t("无法下载神经人声运行库：{error}", error=exc))
            return False
        self._pack_download_temp = temp_path
        self._pack_download_cancelled = False
        dialog = QProgressDialog(t("正在下载神经人声运行库…"), t("取消"), 0, 0, self)
        dialog.setWindowTitle(t("下载神经人声运行库"))
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.setMinimumDuration(0)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        dialog.canceled.connect(self._cancel_neural_runtime_download)
        dialog.show()
        self._pack_download_dialog = dialog
        thread = _PackDownloadThread(neural_runtime_pack_url(), temp_path, self)
        thread.progress.connect(self._on_pack_download_progress)
        thread.succeeded.connect(self._on_pack_download_succeeded)
        thread.failed.connect(self._on_pack_download_failed)
        thread.finished.connect(self._on_pack_download_thread_finished)
        self._pack_download_thread = thread
        self._set_status(t("正在下载神经人声运行库…"))
        thread.start()
        return True

    def _close_pack_download_dialog(self) -> None:
        dialog = self._pack_download_dialog
        self._pack_download_dialog = None
        if dialog is not None:
            try:
                dialog.canceled.disconnect(self._cancel_neural_runtime_download)
            except (RuntimeError, TypeError):
                pass
            dialog.close()
            dialog.deleteLater()

    def _on_pack_download_progress(self, received: int, total: int) -> None:
        dialog = self._pack_download_dialog
        if dialog is None:
            return
        mb_received = f"{received / 1048576:.1f}"
        if total > 0:
            dialog.setMaximum(total)
            dialog.setValue(min(received, total))
            dialog.setLabelText(
                t("正在下载神经人声运行库… {received} / {total} MB",
                  received=mb_received, total=f"{total / 1048576:.1f}")
            )
        else:
            dialog.setLabelText(t("正在下载神经人声运行库… {received} MB", received=mb_received))

    def _on_pack_download_succeeded(self, path: str) -> None:
        self._pack_download_temp = None
        self._close_pack_download_dialog()
        if self._pack_download_cancelled:
            Path(path).unlink(missing_ok=True)
            return
        self._set_status(t("下载完成，正在安装神经人声运行库…"))
        try:
            self.import_extension_pack(path)
        finally:
            Path(path).unlink(missing_ok=True)

    def _on_pack_download_failed(self, message: str) -> None:
        self._close_pack_download_dialog()
        if self._pack_download_cancelled:
            return
        self._set_status(t("下载神经人声运行库失败"))
        self._msg_error(
            t("下载失败"),
            t("无法下载神经人声运行库：{error}\n请检查网络连接，或从发布页手动下载后，用「文件 → 导入人声扩展包…」导入：\n{url}",
              error=message, url=RELEASE_PAGE_URL),
        )

    def _cancel_neural_runtime_download(self) -> None:
        thread = self._pack_download_thread
        self._pack_download_cancelled = True
        self._close_pack_download_dialog()
        if thread is not None:
            thread.cancel()
        self._set_status(t("已取消下载神经人声运行库"))

    def _on_pack_download_thread_finished(self) -> None:
        self._close_pack_download_dialog()
        thread = self._pack_download_thread
        self._pack_download_thread = None
        if thread is not None:
            thread.deleteLater()
        temp_path = self._pack_download_temp
        self._pack_download_temp = None
        if temp_path:
            Path(temp_path).unlink(missing_ok=True)

    def import_project_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, t("导入工程"), self._default_dir, t("FarisMC 工程 (*.fmc);;所有文件 (*)")
        )
        if not path:
            return
        self.import_project(path)

    def import_project(self, path: str) -> bool:
        """把另一个工程导入当前工程：当前工程为空则整体采用，否则追加其轨道。"""
        try:
            incoming = Project.load(path)
        except ValueError as exc:
            self._msg_error(t("导入失败"), str(exc))
            return False
        except Exception as exc:
            self.log.exception(t("导入工程失败"))
            self._msg_error(t("导入失败"), t("无法导入文件：{error}", error=exc))
            return False
        name = incoming.title or os.path.basename(path)
        self._default_dir = os.path.dirname(os.path.abspath(path))
        if is_pristine_project(self.project):
            self.stop_playback()
            self._adopt_project(incoming)
            self._set_status(t("已将「{name}」导入当前工程", name=name))
            return True
        return self._append_incoming_tracks(incoming, name, "", t("导入失败"))

    def _append_incoming_tracks(self, incoming: Project, name: str, ignored_note: str, error_title: str) -> bool:
        tracks = incoming.tracks
        room = MAX_TRACKS - len(self.project.tracks)
        if room <= 0:
            self._msg_error(error_title, t("当前工程已有 {count} 条轨道（上限），无法继续导入。", count=MAX_TRACKS))
            return False
        imported = tracks[:room]
        skipped = len(tracks) - len(imported)
        existing_ids = {tr.id for tr in self.project.tracks}
        existing_clip_ids = {c.id for _tr, c in self.project.audio_clips()}
        incoming_base = incoming.base_dir
        current_base = self.project.base_dir
        for track in imported:
            if track.id in existing_ids:
                track.id = new_id()
            existing_ids.add(track.id)
            if track.kind == AUDIO_KIND:
                for aclip in track.audio_clips:
                    if aclip.id in existing_clip_ids:
                        aclip.id = new_id()
                    existing_clip_ids.add(aclip.id)
                    if aclip.path:
                        abs_src = resolve_audio_path(incoming_base, aclip.path)
                        aclip.path = _audio_rel_path(abs_src, current_base)
            self.project.tracks.append(track)
        max_end = max(
            max((n.start + n.length for tr in imported for n in tr.notes), default=0.0),
            max((c.start + c.length for tr in imported for c in tr.audio_clips), default=0.0),
        )
        needed_bars = self.project.bars_for_beat(max_end) if max_end > 0 else self.project.bars
        new_bars = max(self.project.bars, min(MAX_BARS, max(MIN_BARS, needed_bars)))
        if new_bars != self.project.bars:
            self.project.bars = new_bars
            self.project.clamp_loop()
        self.project.trim_notes()
        self.current_track_index = len(self.project.tracks) - len(imported)
        self._commit()
        self._rebuild_track_panel()
        self._update_editor_for_track()
        self._refresh_after_song_change()
        note = ""
        if (incoming.bpm != self.project.bpm or list(incoming.time_signature) != list(self.project.time_signature)):
            note = t("（速度/拍号沿用当前工程）")
        note += ignored_note
        if skipped > 0:
            self._set_status(t("已导入 {count} 条轨道（上限 {limit} 条，其余 {skipped} 条未导入）{note}",
                               count=len(imported), limit=MAX_TRACKS, skipped=skipped, note=note))
        else:
            self._set_status(t("已将「{name}」的 {count} 条轨道导入当前工程{note}",
                               name=name, count=len(imported), note=note))
        return True

    def _adopt_project(self, project: Project) -> None:
        """当前工程未改动时，导入即整体采用：沿用当前文件路径与撤销栈重置。"""
        project.trim_notes()
        project.clamp_loop()
        self.project = project
        self.current_track_index = 0
        self.playhead_beats = 0.0
        self._clamp_arrange_range()
        self._letter_notes.clear()
        self._held_pad_keys.clear()
        self._was_playing = False
        self._recording = False
        self._record_pending.clear()
        self._record_bend.clear()
        self._record_mod.clear()
        self._record_aftertouch.clear()
        self._record_cc.clear()
        self._record_track = None
        self._record_count = 0
        self._record_created_track = False
        self._syncing = True
        try:
            self._sync_controls_from_project()
        finally:
            self._syncing = False
        self._rebuild_track_panel()
        self._update_editor_for_track()
        self._sync_engine_master()
        self.undo_stack.reset(self.project.to_dict())
        self._render_now()
        self._set_playhead(0.0, ensure_visible=False)
        self._update_dirty_state()
        self._update_undo_actions()
        self._update_play_action()
        self._update_record_action()
        self._prompt_missing_audio()

    def save_project(self) -> bool:
        if not self.current_path:
            return self.save_project_as()
        return self._save_to(self.current_path)

    def save_project_as(self) -> bool:
        title = self.project.title or t("未命名工程")
        suggested = os.path.join(self._default_dir, f"{title}{PROJECT_EXT}")
        path, _ = QFileDialog.getSaveFileName(self, t("另存为"), suggested, t("FarisMC 工程 (*.fmc)"))
        if not path:
            return False
        if not path.lower().endswith(PROJECT_EXT):
            path += PROJECT_EXT
        return self._save_to(path)

    def _save_to(self, path: str) -> bool:
        old_title = self.project.title
        stem = Path(path).stem.strip()
        if stem:
            self.project.title = stem
        try:
            self.project.save(path)
        except OSError as exc:
            self.project.title = old_title
            self._msg_error(t("保存失败"), t("无法保存工程：{error}", error=exc))
            return False
        self.current_path = os.path.abspath(path)
        self._default_dir = os.path.dirname(self.current_path)
        self._saved_snapshot = self.project.to_dict()
        self._update_dirty_state()
        self._add_recent(self.current_path)
        self._set_status(t("已保存到 {name}", name=os.path.basename(path)))
        return True

    # ================================================================== 导出
    def _bit_depth_label(self, bit_depth: int) -> str:
        if int(bit_depth) == 32:
            return t("32-bit 浮点")
        return f"{int(bit_depth)}-bit PCM"

    _EXPORT_EXTENSIONS = {"wav": ".wav", "flac": ".flac", "aiff": ".aiff", "mp3": ".mp3", "ogg": ".ogg"}

    def _export_filter(self, fmt: str) -> str:
        return {
            "wav": t("WAV 音频 (*.wav)"),
            "flac": t("FLAC 音频 (*.flac)"),
            "aiff": t("AIFF 音频 (*.aiff)"),
            "mp3": t("MP3 音频 (*.mp3)"),
            "ogg": t("OGG 音频 (*.ogg)"),
        }.get(fmt, t("WAV 音频 (*.wav)"))

    def _on_export_progress(self, fraction: float, message: str) -> None:
        dialog = getattr(self, "_export_progress_dialog", None)
        if dialog is not None:
            dialog.set_progress(fraction, message)

    def _on_export_finished(self, result: object) -> None:
        state = getattr(self, "_export_progress_state", None)
        if state is not None:
            state["status"] = "ok"
            state["payload"] = result
        dialog = getattr(self, "_export_progress_dialog", None)
        if dialog is not None:
            dialog.finish_ok()

    def _on_export_failed(self, message: str) -> None:
        state = getattr(self, "_export_progress_state", None)
        if state is not None:
            state["status"] = "error"
            state["payload"] = message
        dialog = getattr(self, "_export_progress_dialog", None)
        if dialog is not None:
            dialog.finish_ok()

    def _on_export_cancelled(self) -> None:
        state = getattr(self, "_export_progress_state", None)
        if state is not None:
            state["status"] = "cancelled"
            state["payload"] = None
        dialog = getattr(self, "_export_progress_dialog", None)
        if dialog is not None:
            dialog.finish_aborted()

    def _run_export_task(self, title: str, fn) -> tuple[str, object]:
        """在后台线程执行导出并显示带进度与取消的模态进度框。返回 ("ok", 结果) / ("error", 错误消息) / ("cancelled", None)。"""
        dialog = ExportProgressDialog(self, title=title)
        bridge = ExportProgressBridge(self)
        cancel = threading.Event()
        state: dict = {"status": "cancelled", "payload": None}
        self._export_progress_dialog = dialog
        self._export_progress_state = state
        dialog.cancel_requested.connect(cancel.set)
        bridge.progress.connect(self._on_export_progress)
        bridge.finished.connect(self._on_export_finished)
        bridge.failed.connect(self._on_export_failed)
        bridge.cancelled.connect(self._on_export_cancelled)

        def worker() -> None:
            def report(fraction: float, message: str = "") -> None:
                try:
                    bridge.progress.emit(float(fraction), str(message))
                except RuntimeError:
                    pass
            try:
                result = fn(report, cancel)
            except renderer.RenderCancelled:
                try:
                    bridge.cancelled.emit()
                except RuntimeError:
                    pass
                return
            except Exception as exc:
                self.log.warning("导出失败: %s", exc)
                try:
                    bridge.failed.emit(str(exc))
                except RuntimeError:
                    pass
                return
            try:
                bridge.finished.emit(result)
            except RuntimeError:
                pass

        thread = threading.Thread(target=worker, name="farismc-export", daemon=True)
        thread.start()
        try:
            dialog.exec()
        finally:
            thread.join(timeout=2.0)
            self._export_progress_dialog = None
            self._export_progress_state = None
            try:
                bridge.deleteLater()
            except RuntimeError:
                pass
            dialog.deleteLater()
        return state["status"], state["payload"]

    def export_wav_interactive(self) -> bool:
        dlg = AudioExportDialog(self.project, self, selection_range=self._arrange_range)
        self._audio_export_dialog = dlg
        try:
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return False
            fmt = dlg.format_name()
            bit_depth = dlg.bit_depth()
            sample_rate = dlg.sample_rate()
            params = dlg.range_params()
            stems = dlg.include_stems()
            dither = dlg.dither_enabled()
            oversample = dlg.oversample()
            bitrate = dlg.bitrate_kbps()
        finally:
            self._audio_export_dialog = None
        title = self.project.title or t("未命名工程")
        if stems:
            folder = QFileDialog.getExistingDirectory(self, t("导出分轨：选择目标文件夹"), self._default_dir)
            if not folder:
                return False
            status, payload = self._run_export_task(
                t("导出分轨"),
                lambda report, cancel: self.export_stems_to(
                    folder, bit_depth=bit_depth, sample_rate=sample_rate, params=params, dither=dither,
                    oversample=oversample, progress=report, cancel=cancel,
                ),
            )
            if status == "cancelled":
                self._set_status(t("已取消导出"))
                return False
            if status == "error":
                self._msg_error(t("导出失败"), str(payload))
                return False
            ok, result = payload
            if ok:
                count, out_dir = result
                self._default_dir = folder
                extra = t("（{n}× 过采样）", n=oversample) if int(oversample) > 1 else ""
                self._msg_info(
                    t("分轨导出完成"),
                    t("已导出 {count} 个 WAV 文件到：\n{path}\n\n（每条轨道一个分轨 + 总混音；{depth} · {sr} Hz · 立体声）",
                      count=count, path=out_dir, depth=self._bit_depth_label(bit_depth), sr=sample_rate) + extra,
                )
            else:
                self._msg_error(t("导出失败"), str(result))
            return ok
        ext = self._EXPORT_EXTENSIONS.get(fmt, ".wav")
        fmt_label = fmt.upper()
        suggested = os.path.join(self._default_dir, f"{title}{ext}")
        path, _ = QFileDialog.getSaveFileName(self, t("导出 {fmt}", fmt=fmt_label), suggested, self._export_filter(fmt))
        if not path:
            return False
        if not path.lower().endswith(ext):
            path += ext
        status, payload = self._run_export_task(
            t("导出 {fmt}", fmt=fmt_label),
            lambda report, cancel: self.export_audio_to(
                path, fmt=fmt, bit_depth=bit_depth, sample_rate=sample_rate, dither=dither,
                oversample=oversample, bitrate_kbps=bitrate, progress=report, cancel=cancel, **params,
            ),
        )
        if status == "cancelled":
            self._set_status(t("已取消导出"))
            return False
        if status == "error":
            self._msg_error(t("导出失败"), str(payload))
            return False
        ok, result = payload
        if ok:
            self._default_dir = os.path.dirname(os.path.abspath(path))
            if fmt in renderer.EXPORT_LOSSY_FORMATS:
                detail = t("已导出到：\n{path}\n\n时长 {duration:.2f} 秒（44.1 kHz · {kbps} kbps {fmt}）",
                           path=path, duration=result, kbps=bitrate, fmt=fmt_label)
            else:
                extra = t("（{n}× 过采样）", n=oversample) if int(oversample) > 1 else ""
                detail = t("已导出到：\n{path}\n\n时长 {duration:.2f} 秒（{sr} Hz · {depth} · 立体声 {fmt}）",
                           path=path, duration=result, sr=sample_rate, depth=self._bit_depth_label(bit_depth),
                           fmt=fmt_label) + extra
            self._msg_info(t("导出完成"), detail)
        else:
            self._msg_error(t("导出失败"), str(result))
        return ok

    def export_audio_to(self, path: str, *, fmt: str = "wav", loop_only: bool = False,
                        start_beat: float | None = None, end_beat: float | None = None,
                        bit_depth: int = 16, sample_rate: int = AUDIO_SR, dither: bool = True,
                        oversample: int = 1, bitrate_kbps: int = 320,
                        progress=None, cancel=None) -> tuple[bool, float | str]:
        fmt = str(fmt or "wav").lower()
        try:
            duration = renderer.export_audio(
                self.project, path, fmt=fmt, loop_only=loop_only, start_beat=start_beat, end_beat=end_beat,
                bit_depth=int(bit_depth), sample_rate=int(sample_rate), dither=bool(dither),
                oversample=int(oversample), bitrate_kbps=int(bitrate_kbps),
                progress=progress, cancel=cancel,
            )
        except renderer.RenderCancelled:
            raise
        except (OSError, RuntimeError, ValueError) as exc:
            self.log.warning("导出 %s 失败: %s", fmt.upper(), exc)
            return False, t("无法导出音频：{error}", error=exc)
        except Exception as exc:
            self.log.exception("导出 %s 失败", fmt.upper())
            return False, t("无法导出音频：{error}", error=exc)
        self._set_status(t("已导出 {name}（{duration:.2f} 秒）", name=os.path.basename(path), duration=duration))
        return True, duration

    def export_wav_to(self, path: str, loop_only: bool = False, *, start_beat: float | None = None,
                      end_beat: float | None = None, bit_depth: int = 16,
                      sample_rate: int = AUDIO_SR, dither: bool = True,
                      oversample: int = 1) -> tuple[bool, float | str]:
        try:
            duration = renderer.export_wav(
                self.project, path, loop_only=loop_only, start_beat=start_beat, end_beat=end_beat,
                bit_depth=int(bit_depth), sample_rate=int(sample_rate), dither=bool(dither),
                oversample=int(oversample),
            )
        except OSError as exc:
            self.log.warning("导出 WAV 失败: %s", exc)
            return False, t("无法导出 WAV：{error}", error=exc)
        except Exception as exc:
            self.log.exception("导出 WAV 失败")
            return False, t("无法导出 WAV：{error}", error=exc)
        self._set_status(t("已导出 {name}（{duration:.2f} 秒）", name=os.path.basename(path), duration=duration))
        return True, duration

    def export_mp3_to(self, path: str, *, loop_only: bool = False, start_beat: float | None = None,
                      end_beat: float | None = None, bitrate_kbps: int = 320,
                      sample_rate: int = 44100) -> tuple[bool, float | str]:
        try:
            duration = renderer.export_mp3(
                self.project, path, loop_only=loop_only, start_beat=start_beat, end_beat=end_beat,
                bitrate_kbps=int(bitrate_kbps), sample_rate=int(sample_rate),
            )
        except (OSError, RuntimeError, ValueError) as exc:
            self.log.warning("导出 MP3 失败: %s", exc)
            return False, t("无法导出 MP3：{error}", error=exc)
        except Exception as exc:
            self.log.exception("导出 MP3 失败")
            return False, t("无法导出 MP3：{error}", error=exc)
        self._set_status(t("已导出 {name}（{duration:.2f} 秒）", name=os.path.basename(path), duration=duration))
        return True, duration

    def export_stems_to(self, folder: str, *, bit_depth: int = 16, sample_rate: int = AUDIO_SR,
                        params: dict | None = None, dither: bool = True,
                        oversample: int = 1, progress=None, cancel=None) -> tuple[bool, object]:
        params = dict(params or {})
        kwargs: dict = {
            "bit_depth": int(bit_depth), "sample_rate": int(sample_rate),
            "dither": bool(dither), "oversample": int(oversample),
            "progress": progress, "cancel": cancel,
        }
        loop = self.project.loop
        if params.get("loop_only") and loop.enabled and loop.end_bar > loop.start_bar:
            s_beat, e_beat = self.project.bar_range_beats(loop.start_bar, loop.end_bar)
            kwargs["start_beat"] = s_beat
            kwargs["end_beat"] = e_beat
        elif params.get("start_beat") is not None and params.get("end_beat") is not None:
            kwargs["start_beat"] = float(params["start_beat"])
            kwargs["end_beat"] = float(params["end_beat"])
        try:
            files = renderer.export_stems(self.project, folder, **kwargs)
        except renderer.RenderCancelled:
            raise
        except Exception as exc:
            self.log.warning("导出分轨失败: %s", exc)
            return False, t("无法导出分轨：{error}", error=exc)
        out_dir = os.path.dirname(files[0]) if files else os.path.abspath(folder)
        self._set_status(t("已导出 {count} 个分轨文件到 {name}", count=len(files), name=os.path.basename(out_dir)))
        return True, (len(files), out_dir)

    # ================================================================== 音频分析（分离 / 扒谱 / 歌词识别）
    def open_audio_analysis_dialog(self, tab: int = 0) -> None:
        from .audio_analysis_dialog import AudioAnalysisDialog
        self._pause_if_playing()
        dlg = AudioAnalysisDialog(
            self.project,
            self,
            current_track=self.current_track(),
            playhead_beat=self.playhead_beats,
            apply_stems=self.apply_separated_stems,
            apply_notes=self.apply_transcribed_notes,
            apply_lyrics=self.apply_recognized_lyrics,
            default_dir=self._default_dir,
        )
        dlg.set_tab(int(tab))
        self._audio_analysis_dialog = dlg
        try:
            dlg.exec()
        finally:
            self._audio_analysis_dialog = None

    def _audio_artifact_dir(self) -> str:
        if self.current_path:
            return os.path.join(os.path.dirname(self.current_path), "audio")
        return os.path.join(os.path.dirname(os.path.abspath(self.recovery_dir)), "recordings")

    def apply_separated_stems(self, stems: dict, sr: int, start_beat: float, source_name: str,
                              export_dir: str = "") -> str:
        if not stems:
            raise ValueError(t("没有可用的分离结果"))
        order = ("vocals", "accompaniment", "drums", "bass", "other")
        items = [(k, stems[k]) for k in order if k in stems]
        items += [(k, v) for k, v in stems.items() if k not in order]
        if len(self.project.tracks) + len(items) > MAX_TRACKS:
            raise ValueError(t("最多只能有 {count} 条轨道", count=MAX_TRACKS))
        self._pause_if_playing()
        base = renderer._safe_filename(source_name or t("音频"), "audio")
        stamp = time.strftime("%Y%m%d-%H%M%S")
        audio_dir = self._audio_artifact_dir()
        try:
            os.makedirs(audio_dir, exist_ok=True)
            if export_dir:
                os.makedirs(export_dir, exist_ok=True)
        except Exception as exc:
            raise ValueError(t("无法保存音频文件：{error}", error=exc)) from None
        start = max(0.0, float(start_beat))
        bpm = max(1.0, float(self.project.bpm_at_beat(start)))
        created: list[Track] = []
        first_clip = None
        try:
            for index, (key, stem) in enumerate(items):
                label = t(audio_analysis.STEM_LABELS.get(key, key))
                path = os.path.join(audio_dir, f"{base}-{key}-{stamp}.wav")
                n = 2
                while os.path.exists(path):
                    path = os.path.join(audio_dir, f"{base}-{key}-{stamp}-{n}.wav")
                    n += 1
                duration = float(audio_analysis.write_stem_wav(path, stem, int(sr)))
                if export_dir:
                    out_path = os.path.join(export_dir, f"{base}-{key}.wav")
                    m = 2
                    while os.path.exists(out_path):
                        out_path = os.path.join(export_dir, f"{base}-{key}-{m}.wav")
                        m += 1
                    audio_analysis.write_stem_wav(out_path, stem, int(sr))
                self._ensure_bars_for_end(start + duration * bpm / 60.0)
                track = Track(
                    id=new_id(),
                    name=f"{source_name or t('音频')} · {label}"[:60],
                    kind=AUDIO_KIND,
                    instrument=AUDIO_KIND,
                    volume=0.8,
                )
                self.project.tracks.append(track)
                created.append(track)
                try:
                    clip = add_audio_clip(self.project, track, path, start, name=label, duration=duration)
                except Exception:
                    self.project.tracks.remove(track)
                    created.pop()
                    raise
                if first_clip is None:
                    first_clip = (self.project.tracks.index(track), clip.id)
        except Exception as exc:
            for track in created:
                if track in self.project.tracks:
                    self.project.tracks.remove(track)
            self.current_track_index = max(0, min(self.current_track_index, len(self.project.tracks) - 1))
            self._rebuild_track_panel()
            self._update_editor_for_track()
            raise ValueError(t("无法保存音频文件：{error}", error=exc)) from None
        first_index = self.project.tracks.index(created[0])
        self.current_track_index = first_index
        if first_clip is not None:
            self.arrangement_view.canvas.selected_clip = first_clip
        labels = " / ".join(t(audio_analysis.STEM_LABELS.get(k, k)) for k, _v in items)
        if export_dir:
            msg = t("已分离 {count} 条音轨并导出到 {dir}（可撤销）", count=len(created),
                    dir=os.path.basename(export_dir.rstrip(os.sep)) or export_dir)
        else:
            msg = t("已分离为 {count} 条音频轨：{stems}（可撤销）", count=len(created), stems=labels)
        self._after_arrange_change(msg)
        return msg

    def apply_transcribed_notes(self, notes, *, kind: str = "melody", name: str = "", instrument: str = "piano") -> Track:
        if len(self.project.tracks) >= MAX_TRACKS:
            raise ValueError(t("最多只能有 {count} 条轨道", count=MAX_TRACKS))
        if not notes:
            raise ValueError(t("没有识别到音符"))
        self._pause_if_playing()
        drum = kind == "drum"
        if not name:
            name = t("鼓点") if drum else t("扒谱")
        max_beat = max(float(n.start) + max(0.05, float(n.length)) for n in notes)
        self._ensure_bars_for_end(max_beat)
        limit = float(self.project.total_beats)
        kept: list[Note] = []
        for src in notes:
            start = max(0.0, float(src.start))
            if start >= limit - 1e-6:
                continue
            length = max(0.05, float(src.length))
            length = min(length, limit - start)
            if length < 0.05:
                continue
            pitch = int(src.pitch)
            if not drum:
                pitch = max(MIDI_MIN, min(MIDI_MAX, pitch))
            velocity = max(1, min(127, int(src.velocity)))
            kept.append(Note(
                pitch=pitch, start=round(start, 4), length=round(length, 4), velocity=velocity,
                lyric=str(getattr(src, "lyric", "") or "")[:LYRIC_MAX_LEN],
            ))
        if not kept:
            raise ValueError(t("没有识别到音符"))
        if drum:
            track = Track(id=new_id(), name=name[:60], kind="drum", instrument=DRUM_INSTRUMENT, volume=0.9,
                          notes=kept)
        else:
            track = Track(id=new_id(), name=name[:60], kind="melody", instrument=instrument or "piano",
                          volume=0.8, notes=kept)
        self.project.tracks.append(track)
        self.current_track_index = len(self.project.tracks) - 1
        self._after_arrange_change(
            t("已生成轨道「{name}」：{count} 个音符（可撤销）", name=track.name, count=len(kept))
        )
        return track

    def apply_recognized_lyrics(self, syllables, *, mode: str = "new_track", target: Track | None = None,
                                name: str = "") -> Track | None:
        if not syllables:
            raise ValueError(t("没有识别到歌词音节"))
        tokens = [str(getattr(s, "token", "a") or "a") for s in syllables]
        if mode == "track":
            if target is None or target not in self.project.tracks or target.kind != "melody":
                raise ValueError(t("请先选中一条旋律轨，再编辑歌词"))
            notes = sorted(target.notes, key=lambda n: (n.start, n.pitch))
            if not notes:
                raise ValueError(t("当前轨道还没有音符：先在钢琴卷帘里写好旋律，再来填歌词"))
            for i, note in enumerate(notes):
                note.lyric = tokens[i][:LYRIC_MAX_LEN] if i < len(tokens) else ""
            self._after_arrange_change(
                t("歌词已更新：{filled} / {total} 个音符有歌词", filled=min(len(notes), len(tokens)), total=len(notes))
            )
            return target
        seq = sorted(syllables, key=lambda s: (float(s.start_beat), int(s.pitch)))
        notes = [
            Note(
                pitch=int(s.pitch),
                start=float(s.start_beat),
                length=max(0.05, float(s.length_beats)),
                velocity=int(s.velocity),
                lyric=str(s.token)[:LYRIC_MAX_LEN],
            )
            for s in seq
        ]
        track = self.apply_transcribed_notes(notes, kind="melody", name=(name or t("人声歌词")), instrument="vocal")
        msg = t("已生成人声轨「{name}」：{count} 个音节（可撤销）", name=track.name, count=len(notes))
        self._set_status(msg)
        return track

    # ================================================================== 音频轨 / 录音 / 母带 / 收集文件
    def _pause_if_playing(self) -> None:
        if self.engine.is_playing:
            self._pause()

    def _ensure_audio_track(self) -> Track | None:
        track = self.current_track()
        if track is not None and track.kind == AUDIO_KIND:
            return track
        if len(self.project.tracks) >= MAX_TRACKS:
            self._set_status(t("最多只能有 {count} 条轨道，无法新建音频轨", count=MAX_TRACKS))
            return None
        name = self.project.next_track_name("audio")
        track = Track(id=new_id(), name=name, kind=AUDIO_KIND, instrument=AUDIO_KIND, volume=0.8)
        self.project.tracks.append(track)
        self.current_track_index = len(self.project.tracks) - 1
        self._rebuild_track_panel()
        self._update_editor_for_track()
        return track

    def _ensure_bars_for_end(self, end_beat: float) -> None:
        needed = self.project.bars_for_beat(max(0.0, float(end_beat)))
        new_bars = max(self.project.bars, min(MAX_BARS, max(MIN_BARS, int(needed))))
        if new_bars != self.project.bars:
            self.project.bars = new_bars
            self.project.clamp_loop()

    def _rollback_new_audio_track(self, track: Track) -> None:
        if track in self.project.tracks:
            self.project.tracks.remove(track)
        self.current_track_index = max(0, min(self.current_track_index, len(self.project.tracks) - 1))
        self._rebuild_track_panel()
        self._update_editor_for_track()

    def import_audio_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, t("导入音频"), self._default_dir, t(AUDIO_FILE_FILTER))
        if not path:
            return
        self.import_audio(path)

    def import_audio(self, path: str, start_beat: float | None = None) -> bool:
        ext = os.path.splitext(path)[1].lower()
        if not os.path.isfile(path):
            self._msg_error(t("导入音频失败"), t("找不到音频文件：{path}", path=path))
            return False
        if ext not in audio_io.SUPPORTED_EXTENSIONS:
            self._msg_error(
                t("导入音频失败"),
                t("不支持的音频格式：{ext}（支持 WAV / AIFF / FLAC / MP3）", ext=ext or "?"),
            )
            return False
        try:
            duration = float(audio_io.audio_duration(path))
        except Exception as exc:
            self._msg_error(t("导入音频失败"), t("无法读取音频文件：{error}", error=exc))
            return False
        track = self.current_track()
        created = False
        if track is None or track.kind != AUDIO_KIND:
            track = self._ensure_audio_track()
            if track is None:
                return False
            created = True
        start = self.playhead_beats if start_beat is None else float(start_beat)
        start = max(0.0, min(start, max(0.0, self.project.total_beats - MIN_CLIP_BEATS)))
        bpm = max(1.0, float(self.project.bpm_at_beat(start)))
        self._ensure_bars_for_end(start + duration * bpm / 60.0)
        try:
            clip = add_audio_clip(self.project, track, path, start, duration=duration)
        except Exception as exc:
            if created:
                self._rollback_new_audio_track(track)
            self._msg_error(t("导入音频失败"), t("无法读取音频文件：{error}", error=exc))
            return False
        self.arrangement_view.canvas.selected_clip = (self.project.tracks.index(track), clip.id)
        self._after_arrange_change(t("已导入音频「{name}」（{beats:g} 拍，可撤销）", name=clip.name, beats=clip.length))
        return True

    def record_audio_interactive(self) -> bool:
        was_playing = self.engine.is_playing
        if was_playing:
            self._pause()
        if (self._needs_render or self.engine.buffer_length == 0) and not self._render_busy:
            try:
                self._render_now()
            except Exception:
                self.log.exception("录音前预渲染失败")
        has_project_audio = bool(self.project.tracks)
        dlg = AudioRecordDialog(
            self.engine, self,
            playback_callbacks=(self._play, self._pause_if_playing),
            has_project_audio=has_project_audio,
        )
        if hasattr(dlg, "set_context"):
            try:
                total_beats = max(0.0, float(self.project.total_beats))
                start_beats = max(0.0, min(float(self.playhead_beats), total_beats))
                sig = self.project.signature_at_beat(start_beats)
                track = self.current_track()
                track_name = track.name if track is not None and track.kind == AUDIO_KIND else t("音频轨")
                dlg.set_context(
                    track_name=track_name,
                    start_s=float(self.project.beat_to_seconds(start_beats)),
                    end_s=float(self.project.beat_to_seconds(total_beats)),
                    bpm=float(self.project.bpm_at_beat(start_beats)),
                    beats_per_bar=float(self.project.bar_beats(self.project.bar_at_beat(start_beats))),
                    numerator=int(sig[0]) if sig else 4,
                    denominator=int(sig[1]) if sig and len(sig) > 1 else 4,
                )
            except Exception:
                self.log.exception("初始化录音对话框上下文失败")
        self._audio_record_dialog = dlg
        try:
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return False
        finally:
            self._audio_record_dialog = None
        audio = dlg.recorded_audio
        sr = int(dlg.recorded_sr or AUDIO_SR)
        if audio is None or len(audio) == 0:
            return False
        stamp = time.strftime("%Y%m%d-%H%M%S")
        if self.current_path:
            audio_dir = os.path.join(os.path.dirname(self.current_path), "audio")
        else:
            audio_dir = os.path.join(os.path.dirname(os.path.abspath(self.recovery_dir)), "recordings")
        try:
            os.makedirs(audio_dir, exist_ok=True)
            target = os.path.join(audio_dir, f"recording-{stamp}.wav")
            n = 2
            while os.path.exists(target):
                target = os.path.join(audio_dir, f"recording-{stamp}-{n}.wav")
                n += 1
            audio_io.write_wav(target, audio, sample_rate=sr, bit_depth=24)
        except Exception as exc:
            self.log.exception("保存录音失败")
            self._msg_error(t("录音保存失败"), t("无法保存录音文件：{error}", error=exc))
            return False
        track = self.current_track()
        created = False
        if track is None or track.kind != AUDIO_KIND:
            track = self._ensure_audio_track()
            if track is None:
                return False
            created = True
        existing_names = {c.name for tr in self.project.tracks for c in tr.audio_clips}
        n = 1
        clip_name = t("录音 {n}", n=n)
        while clip_name in existing_names:
            n += 1
            clip_name = t("录音 {n}", n=n)
        duration = len(audio) / float(max(1, sr))
        start = max(0.0, min(self.playhead_beats, max(0.0, self.project.total_beats - MIN_CLIP_BEATS)))
        bpm = max(1.0, float(self.project.bpm_at_beat(start)))
        self._ensure_bars_for_end(start + duration * bpm / 60.0)
        try:
            clip = add_audio_clip(self.project, track, target, start, name=clip_name, duration=duration)
        except Exception as exc:
            if created:
                self._rollback_new_audio_track(track)
            self._msg_error(t("录音保存失败"), t("无法保存录音文件：{error}", error=exc))
            return False
        self.arrangement_view.canvas.selected_clip = (self.project.tracks.index(track), clip.id)
        self._after_arrange_change(
            t("已添加录音「{name}」到音频轨（{dur:.2f} 秒，可撤销）", name=clip.name, dur=duration)
        )
        return True

    def _ensure_recordings_dir(self) -> str:
        if self.current_path:
            audio_dir = os.path.join(os.path.dirname(self.current_path), "audio")
        else:
            audio_dir = os.path.join(os.path.dirname(os.path.abspath(self.recovery_dir)), "recordings")
        os.makedirs(audio_dir, exist_ok=True)
        return audio_dir

    def _save_recording_wav(self, audio, sr: int, prefix: str) -> str:
        audio_dir = self._ensure_recordings_dir()
        stamp = time.strftime("%Y%m%d-%H%M%S")
        target = os.path.join(audio_dir, f"{prefix}-{stamp}.wav")
        n = 2
        while os.path.exists(target):
            target = os.path.join(audio_dir, f"{prefix}-{stamp}-{n}.wav")
            n += 1
        audio_io.write_wav(target, audio, sample_rate=sr, bit_depth=24)
        return target

    def _record_take_audio(self, track, clip) -> dict | None:
        """打开录音对话框，从片段起点录制一条 take；返回音频路径（相对工程）、名称与时长。"""
        if not os.path.isfile(self.project.audio_clip_abs_path(clip)):
            self._msg_error(t("无法录制 Take"), t("找不到音频文件：{path}", path=clip.path))
            return None
        if self.engine.is_playing:
            self._pause()
        if (self._needs_render or self.engine.buffer_length == 0) and not self._render_busy:
            try:
                self._render_now()
            except Exception:
                self.log.exception("录音前预渲染失败")
        self._set_playhead(float(clip.start))
        total_beats = max(0.0, float(self.project.total_beats))
        end_beat = min(total_beats, float(clip.start) + float(clip.length))
        dlg = AudioRecordDialog(
            self.engine, self,
            playback_callbacks=(self._play, self._pause_if_playing),
            has_project_audio=bool(self.project.tracks),
        )
        if hasattr(dlg, "set_context"):
            try:
                sig = self.project.signature_at_beat(float(clip.start))
                dlg.set_context(
                    track_name=track.name if track is not None else t("音频轨"),
                    start_s=float(self.project.beat_to_seconds(float(clip.start))),
                    end_s=float(self.project.beat_to_seconds(end_beat)),
                    bpm=float(self.project.bpm_at_beat(float(clip.start))),
                    beats_per_bar=float(self.project.bar_beats(self.project.bar_at_beat(float(clip.start)))),
                    numerator=int(sig[0]) if sig else 4,
                    denominator=int(sig[1]) if sig and len(sig) > 1 else 4,
                )
            except Exception:
                self.log.exception("初始化录音对话框上下文失败")
        self._audio_record_dialog = dlg
        try:
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return None
        finally:
            self._audio_record_dialog = None
        audio = dlg.recorded_audio
        sr = int(dlg.recorded_sr or AUDIO_SR)
        if audio is None or len(audio) == 0:
            return None
        try:
            target = self._save_recording_wav(audio, sr, "take")
        except Exception as exc:
            self.log.exception("保存 Take 失败")
            self._msg_error(t("录音保存失败"), t("无法保存录音文件：{error}", error=exc))
            return None
        duration = len(audio) / float(max(1, sr))
        stored = _audio_rel_path(os.path.abspath(target), self.project.base_dir)
        existing = {str(getattr(tk, "name", "")) for tk in getattr(clip, "takes", []) or []}
        n = len(getattr(clip, "takes", []) or []) + 1
        name = t("Take {n}", n=n)
        while name in existing:
            n += 1
            name = t("Take {n}", n=n)
        return {"path": stored, "name": name, "duration": duration, "abs_path": target}

    def record_audio_take_for_clip(self, track_index: int, clip_id: str) -> bool:
        track, clip = self._arrange_clip(track_index, clip_id)
        if clip is None or track.kind != AUDIO_KIND:
            return False
        info = self._record_take_audio(track, clip)
        if not info:
            return False
        try:
            take = add_audio_take(self.project, clip, info["abs_path"], name=info["name"], duration=info["duration"])
        except Exception as exc:
            self.log.exception("添加 Take 失败")
            self._msg_error(t("录音保存失败"), t("无法保存录音文件：{error}", error=exc))
            return False
        self.arrangement_view.canvas.selected_clip = (track_index, clip.id)
        self._after_arrange_change(
            t("已为片段「{name}」添加 {take}（{dur:.2f} 秒，可撤销）", name=clip.name, take=take.name, dur=info["duration"])
        )
        self.edit_take_comp_dialog(track_index, clip.id)
        return True

    def edit_take_comp_dialog(self, track_index: int, clip_id: str) -> bool:
        track, clip = self._arrange_clip(track_index, clip_id)
        if clip is None or track.kind != AUDIO_KIND:
            return False
        before = clip.to_dict()

        def _record_cb():
            return self._record_take_audio(track, clip)

        dlg = TakeCompDialog(self.project, clip, self, record_callback=_record_cb)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False
        vals = dlg.values()
        clip.takes = [take.copy() for take in vals.get("takes", [])]
        clip.comp = [list(seg) for seg in vals.get("comp", [])]
        normalize_audio_comp(clip)
        if clip.to_dict() == before:
            return False
        self._after_arrange_change(t("Take 拼接已更新（可撤销）"))
        return True

    def edit_audio_clip_dialog(self, track_index: int, clip_id: str) -> bool:
        track, clip = self._arrange_clip(track_index, clip_id)
        if clip is None or track.kind != AUDIO_KIND:
            return False
        before = clip.to_dict()
        dlg = AudioClipDialog(self.project, track, clip, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False
        vals = dlg.values()
        total = float(self.project.total_beats)
        start = round(max(0.0, min(float(vals["start"]), max(0.0, total - MIN_CLIP_BEATS))), 4)
        offset = round(max(0.0, float(vals["offset"])), 4)
        probe = clip.copy()
        probe.stretch = float(vals["stretch"])
        probe.follow_bpm = bool(vals["follow_bpm"])
        probe.source_bpm = float(vals["source_bpm"])
        bpm = max(1.0, float(self.project.bpm_at_beat(start)))
        eff = audio_clip_effective_stretch(probe, bpm)
        max_len = AUDIO_MAX_LENGTH_BEATS
        if float(clip.duration) > 0:
            max_len = min(max_len, max(MIN_CLIP_BEATS, (float(clip.duration) - offset) * eff * bpm / 60.0))
        max_len = min(max_len, max(MIN_CLIP_BEATS, total - start))
        length = round(max(MIN_CLIP_BEATS, min(float(vals["length"]), max_len)), 4)
        clip.name = vals["name"]
        clip.start = start
        clip.length = length
        clip.offset = offset
        clip.gain_db = float(vals["gain_db"])
        clip.fade_in = round(max(0.0, min(float(vals["fade_in"]), length)), 4)
        clip.fade_out = round(max(0.0, min(float(vals["fade_out"]), length)), 4)
        clip.muted = bool(vals["muted"])
        clip.pitch = float(vals["pitch"])
        clip.stretch = float(vals["stretch"])
        clip.follow_bpm = bool(vals["follow_bpm"])
        clip.source_bpm = float(vals["source_bpm"])
        clip.reverse = bool(vals.get("reverse", clip.reverse))
        clip.invert = bool(vals.get("invert", clip.invert))
        track.audio_clips.sort(key=lambda c: c.start)
        if clip.to_dict() == before:
            return False
        self._after_arrange_change(t("音频片段属性已更新（可撤销）"))
        return True

    def split_audio_clip_at(self, track_index: int, clip_id: str, at_beat: float) -> bool:
        track, clip = self._arrange_clip(track_index, clip_id)
        if clip is None or track.kind != AUDIO_KIND:
            return False
        right = split_audio_clip(self.project, track, clip, at_beat)
        if right is None:
            self._set_status(t("无法在此处分割片段：距离片段边缘至少要留 1/4 拍"))
            return False
        self.arrangement_view.canvas.selected_clip = (track_index, right.id)
        self._after_arrange_change(t("已在此处分割音频片段（可撤销）"))
        return True

    def set_audio_clip_fades(self, track_index: int, clip_id: str, fade_in: float, fade_out: float) -> bool:
        track, clip = self._arrange_clip(track_index, clip_id)
        if clip is None or track.kind != AUDIO_KIND:
            return False
        new_in = round(max(0.0, min(float(fade_in), float(clip.length))), 4)
        new_out = round(max(0.0, min(float(fade_out), float(clip.length))), 4)
        if abs(new_in - clip.fade_in) < 1e-9 and abs(new_out - clip.fade_out) < 1e-9:
            return False
        clip.fade_in = new_in
        clip.fade_out = new_out
        self._after_arrange_change(t("片段淡入淡出已更新（可撤销）"))
        return True

    def toggle_audio_clip_flag(self, track_index: int, clip_id: str, flag: str) -> bool:
        track, clip = self._arrange_clip(track_index, clip_id)
        if clip is None or track.kind != AUDIO_KIND or flag not in ("reverse", "invert"):
            return False
        new_value = not bool(getattr(clip, flag, False))
        setattr(clip, flag, new_value)
        if flag == "reverse":
            status = t("片段已倒放（可撤销）") if new_value else t("已取消片段倒放（可撤销）")
        else:
            status = t("片段已反相（可撤销）") if new_value else t("已取消片段反相（可撤销）")
        self._after_arrange_change(status)
        return True

    def normalize_audio_clip(self, track_index: int, clip_id: str) -> bool:
        track, clip = self._arrange_clip(track_index, clip_id)
        if clip is None or track.kind != AUDIO_KIND:
            return False
        peak = renderer.audio_clip_peak(self.project, clip)
        if peak <= 1e-6:
            self._set_status(t("归一化失败：片段为静音或无法读取"))
            return False
        gain_db = max(AUDIO_GAIN_RANGE[0], min(AUDIO_GAIN_RANGE[1], -1.0 - 20.0 * math.log10(peak)))
        new_gain = round(gain_db, 2)
        changed = abs(new_gain - float(clip.gain_db)) > 1e-9
        clip.gain_db = new_gain
        if changed:
            self._after_arrange_change(t("音频片段已归一化（峰值 -1 dB，可撤销）"))
        else:
            self._set_status(t("音频片段已归一化（峰值 -1 dB，可撤销）"))
        return changed

    def mastering_dialog(self) -> bool:
        before_master = self.project.master.to_dict()
        before_limiter = bool(self.project.master_limiter)
        dlg = MasteringDialog(self.project, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False
        vals = dlg.values()
        master = MasterSettings(
            eq=vals["eq"],
            comp=vals["comp"],
            ceiling_db=vals["ceiling_db"],
            release_ms=vals["release_ms"],
            loudness_target=vals["loudness_target"],
        )
        limiter = bool(vals["master_limiter"])
        if master.to_dict() == before_master and limiter == before_limiter:
            return False
        self.project.master = master
        self.project.master_limiter = limiter
        self._commit("mastering")
        self._syncing = True
        try:
            self.mixer_panel.set_limiter(limiter)
        finally:
            self._syncing = False
        self.schedule_render()
        self._set_status(t("母带处理设置已更新（可撤销）"))
        return True

    def collect_files_and_save(self) -> bool:
        folder = QFileDialog.getExistingDirectory(self, t("收集文件并另存为：选择目标文件夹"), self._default_dir)
        if not folder:
            return False
        return self.collect_files_to(folder)

    def collect_files_to(self, folder: str) -> bool:
        missing = self.project.missing_audio_clips()
        if missing:
            self._msg_error(t("收集文件失败"), t("找不到音频文件：{path}", path=missing[0][1].path))
            return False
        if hasattr(self.project, "missing_audio_takes"):
            missing_takes = self.project.missing_audio_takes()
            if missing_takes:
                self._msg_error(t("收集文件失败"), t("找不到音频文件：{path}", path=missing_takes[0][2].path))
                return False
        snapshot = self.project.to_dict()
        old_base = self.project.base_dir
        old_title = self.project.title
        folder = os.path.abspath(folder)
        title = self.project.title or t("未命名工程")
        target = os.path.join(folder, f"{title}{PROJECT_EXT}")
        try:
            copied = self.project.collect_files(folder)
            self.project.save(target)
        except Exception as exc:
            self.log.warning("收集文件失败: %s", exc)
            self.project = Project.from_dict(snapshot)
            self.project.base_dir = old_base
            self.project.title = old_title
            self._rebuild_track_panel()
            self._update_editor_for_track()
            self.schedule_render()
            self._msg_error(t("收集文件失败"), t("无法收集文件：{error}", error=exc))
            return False
        self.current_path = target
        self._default_dir = folder
        self._saved_snapshot = self.project.to_dict()
        self._update_dirty_state()
        self._add_recent(target)
        self._set_status(t("已收集 {count} 个音频文件并另存为 {name}", count=len(copied), name=os.path.basename(target)))
        return True

    def _prompt_missing_audio(self) -> int:
        missing = self.project.missing_audio_clips()
        if not missing:
            return 0
        groups: dict[str, list] = {}
        for _track, clip in missing:
            groups.setdefault(clip.path, []).append(clip)
        fixed = 0
        for key, clips in groups.items():
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle(t("找不到音频文件"))
            box.setText(t("找不到音频文件：\n{path}\n\n是否现在定位该文件？", path=key))
            btn_locate = box.addButton(t("定位…"), QMessageBox.ButtonRole.AcceptRole)
            btn_skip = box.addButton(t("跳过"), QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(btn_locate)
            box.setEscapeButton(btn_skip)
            box.exec()
            if box.clickedButton() != btn_locate:
                continue
            base = self.project.base_dir or self._default_dir
            candidate = os.path.join(base, os.path.basename(key))
            start = candidate if os.path.isfile(candidate) else (base if os.path.isdir(base) else self._default_dir)
            path, _ = QFileDialog.getOpenFileName(self, t("定位音频文件"), start, t(AUDIO_FILE_FILTER))
            if not path:
                continue
            count = 0
            for clip in clips:
                if self.project.relocate_audio(clip, path):
                    count += 1
            fixed += count
        if hasattr(self.project, "missing_audio_takes"):
            groups_t: dict[str, list] = {}
            for _track, clip, take in self.project.missing_audio_takes():
                groups_t.setdefault(take.path, []).append((clip, take))
            for key, items in groups_t.items():
                box = QMessageBox(self)
                box.setIcon(QMessageBox.Icon.Warning)
                box.setWindowTitle(t("找不到音频文件"))
                box.setText(t("找不到音频文件：\n{path}\n\n是否现在定位该文件？", path=key))
                btn_locate = box.addButton(t("定位…"), QMessageBox.ButtonRole.AcceptRole)
                btn_skip = box.addButton(t("跳过"), QMessageBox.ButtonRole.RejectRole)
                box.setDefaultButton(btn_locate)
                box.setEscapeButton(btn_skip)
                box.exec()
                if box.clickedButton() != btn_locate:
                    continue
                base = self.project.base_dir or self._default_dir
                candidate = os.path.join(base, os.path.basename(key))
                start = candidate if os.path.isfile(candidate) else (base if os.path.isdir(base) else self._default_dir)
                path, _ = QFileDialog.getOpenFileName(self, t("定位音频文件"), start, t(AUDIO_FILE_FILTER))
                if not path:
                    continue
                count = 0
                for clip, take in items:
                    if self.project.relocate_audio_take(clip, take, path):
                        count += 1
                fixed += count
        if fixed:
            self._commit()
            self._rebuild_track_panel()
            self._update_editor_for_track()
            self._update_dirty_state()
            self.schedule_render()
            self._set_status(t("已重新定位 {count} 个音频片段", count=fixed))
        return fixed

    def export_midi_interactive(self) -> None:
        title = self.project.title or t("未命名工程")
        suggested = os.path.join(self._default_dir, f"{title}.mid")
        path, _ = QFileDialog.getSaveFileName(self, t("导出 MIDI"), suggested, t("MIDI 文件 (*.mid *.midi)"))
        if not path:
            return
        if not path.lower().endswith((".mid", ".midi")):
            path += ".mid"
        ok, result = self.export_midi_to(path)
        if ok:
            self._default_dir = os.path.dirname(os.path.abspath(path))
            self._msg_info(
                t("MIDI 导出完成"),
                t("已导出到：\n{path}\n\n格式：{fmt} · {tracks} 条轨道 · 每轨一个通道 · 分辨率 {ppq} PPQ",
                  path=path, fmt="SMF Type 1", tracks=result, ppq=midi_io.TICKS_PER_BEAT),
            )
        else:
            self._msg_error(t("导出 MIDI 失败"), str(result))

    def export_midi_to(self, path: str) -> tuple[bool, int | str]:
        try:
            count = midi_io.write_midi(self.project, path)
        except (OSError, ValueError) as exc:
            self.log.warning("导出 MIDI 失败: %s", exc)
            return False, t("无法导出 MIDI：{error}", error=exc)
        except Exception as exc:
            self.log.exception("导出 MIDI 失败")
            return False, t("无法导出 MIDI：{error}", error=exc)
        self._set_status(t("已导出 MIDI：{name}（{tracks} 条轨道）", name=os.path.basename(path), tracks=count))
        return True, count

    def import_midi_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, t("导入 MIDI"), self._default_dir, t("MIDI 文件 (*.mid *.midi)"))
        if not path:
            return
        self.import_midi(path)

    def import_midi(self, path: str) -> bool:
        try:
            incoming, ignored = midi_io.load_midi_project(path)
        except ValueError as exc:
            self._msg_error(t("导入 MIDI 失败"), t("无法读取 MIDI：{error}", error=exc))
            return False
        except Exception as exc:
            self.log.exception("导入 MIDI 失败")
            self._msg_error(t("导入 MIDI 失败"), t("无法读取 MIDI：{error}", error=exc))
            return False
        name = incoming.title or os.path.basename(path)
        self._default_dir = os.path.dirname(os.path.abspath(path))
        ignored_note = t("（超出音域或未识别的音符已忽略：{count} 个）", count=ignored) if ignored else ""
        if is_pristine_project(self.project):
            self.stop_playback()
            self._adopt_project(incoming)
            self._set_status(t("已导入 MIDI：{name}（{count} 条轨道）", name=name, count=len(incoming.tracks)) + ignored_note)
            return True
        return self._append_incoming_tracks(incoming, name, ignored_note, t("导入 MIDI 失败"))

    def export_midi_batch_interactive(self) -> None:
        if not self.project.tracks:
            self._msg_error(t("导出 MIDI 失败"), t("工程中没有轨道，无法导出 MIDI"))
            return
        directory = QFileDialog.getExistingDirectory(self, t("批量导出多轨 MIDI"), self._default_dir)
        if not directory:
            return
        ok, result = self.export_midi_batch_to(directory)
        if ok:
            self._default_dir = directory
            self._msg_info(
                t("批量 MIDI 导出完成"),
                t("已导出 {count} 个 MIDI 文件到：\n{path}\n\n包含完整工程 MIDI 与每条轨道的单独 MIDI 文件",
                  count=result, path=directory),
            )
        else:
            self._msg_error(t("导出 MIDI 失败"), str(result))

    def export_midi_batch_to(self, directory: str) -> tuple[bool, int | str]:
        try:
            files = midi_io.write_midi_batch(self.project, directory)
        except (OSError, ValueError) as exc:
            self.log.warning("批量导出 MIDI 失败: %s", exc)
            return False, t("无法导出 MIDI：{error}", error=exc)
        except Exception as exc:
            self.log.exception("批量导出 MIDI 失败")
            return False, t("无法导出 MIDI：{error}", error=exc)
        self._set_status(t("已批量导出 MIDI：{count} 个文件", count=len(files)))
        return True, len(files)

    def import_midi_batch_dialog(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, t("批量导入 MIDI 文件"), self._default_dir, t("MIDI 文件 (*.mid *.midi)"))
        if not paths:
            return
        self.import_midi_files(paths)

    def import_midi_files(self, paths: list[str]) -> bool:
        if not paths:
            return False
        if len(paths) == 1:
            return self.import_midi(paths[0])
        try:
            incoming, ignored = midi_io.load_midi_files(paths)
        except ValueError as exc:
            self._msg_error(t("导入 MIDI 失败"), t("无法读取 MIDI：{error}", error=exc))
            return False
        except Exception as exc:
            self.log.exception("批量导入 MIDI 失败")
            self._msg_error(t("导入 MIDI 失败"), t("无法读取 MIDI：{error}", error=exc))
            return False
        name = t("批量 MIDI（{count} 个文件）", count=len(paths))
        self._default_dir = os.path.dirname(os.path.abspath(paths[0]))
        ignored_note = t("（超出音域或未识别的音符已忽略：{count} 个）", count=ignored) if ignored else ""
        if is_pristine_project(self.project):
            self.stop_playback()
            self._adopt_project(incoming)
            self._set_status(t("已导入 MIDI：{name}（{count} 条轨道）", name=name, count=len(incoming.tracks)) + ignored_note)
            return True
        return self._append_incoming_tracks(incoming, name, ignored_note, t("导入 MIDI 失败"))

    def export_dawproject_interactive(self) -> None:
        if not self.project.tracks:
            self._msg_error(t("导出 DAWproject 失败"), t("工程中没有轨道，无法导出 DAWproject"))
            return
        title = self.project.title or t("未命名工程")
        suggested = os.path.join(self._default_dir, f"{title}.dawproject")
        path, _ = QFileDialog.getSaveFileName(self, t("导出 DAWproject"), suggested, t("DAWproject (*.dawproject)"))
        if not path:
            return
        if not path.lower().endswith(".dawproject"):
            path += ".dawproject"
        ok, result = self.export_dawproject_to(path)
        if ok:
            self._default_dir = os.path.dirname(os.path.abspath(path))
            tracks, audio = result
            self._msg_info(
                t("DAWproject 导出完成"),
                t("已导出到：\n{path}\n\n格式：DAWproject 1.0 · {tracks} 条轨道 · 内嵌音频 {audio} 个",
                  path=path, tracks=tracks, audio=audio),
            )
        else:
            self._msg_error(t("导出 DAWproject 失败"), str(result))

    def export_dawproject_to(self, path: str) -> tuple[bool, tuple[int, int] | str]:
        try:
            tracks, audio = dawproject.write_dawproject(self.project, path)
        except (OSError, ValueError) as exc:
            self.log.warning("导出 DAWproject 失败: %s", exc)
            return False, t("无法导出 DAWproject：{error}", error=exc)
        except Exception as exc:
            self.log.exception("导出 DAWproject 失败")
            return False, t("无法导出 DAWproject：{error}", error=exc)
        self._set_status(t("已导出 DAWproject：{name}（{tracks} 条轨道，内嵌音频 {audio} 个）",
                           name=os.path.basename(path), tracks=tracks, audio=audio))
        return True, (tracks, audio)

    # ================================================================== MIDI 输入
    def _on_midi_enabled_toggled(self, checked: bool) -> None:
        if self._syncing:
            return
        self._midi_pref = bool(checked)
        self.settings.setValue("midi/enabled", self._midi_pref)
        self.settings.sync()
        if self._midi_pref:
            started = self.midi_input.start()
            self._update_midi_menu()
            self._set_status(t("MIDI 输入：开（外接 MIDI 键盘可弹奏与录音）") if started else t("MIDI 输入不可用"))
        else:
            self.midi_input.stop()
            self._midi_devices = []
            self._update_midi_menu()
            self._set_status(t("MIDI 输入：关"))

    def _refresh_midi_devices(self) -> None:
        if not self.midi_input.running:
            self._set_status(t("MIDI 输入不可用"))
            return
        self.midi_input.refresh_devices()
        self.midi_clock.refresh_destinations()
        names = self.midi_input.devices()
        if names:
            self._set_status(t("已刷新 MIDI 设备：{names}", names=", ".join(names)))
        else:
            self._set_status(t("未检测到 MIDI 输入设备"))

    def _on_midi_input_started(self, ok: bool) -> None:
        self._update_midi_menu()
        if not ok:
            self._set_status(t("MIDI 输入不可用"))

    def _on_midi_devices_changed(self, names) -> None:
        self._midi_devices = [str(n) for n in names]
        self._update_midi_menu()
        if self._midi_devices:
            self._set_status(t("已连接 MIDI 输入：{names}", names=", ".join(self._midi_devices)))

    def _update_midi_menu(self) -> None:
        act = self.act_midi_enable
        act.blockSignals(True)
        act.setChecked(bool(self._midi_pref))
        act.blockSignals(False)
        act.setEnabled(self.midi_input.supported)
        self.act_midi_refresh.setEnabled(self.midi_input.running)
        if self._midi_devices:
            self.midi_device_info.setText(t("外接 MIDI 设备：{names}", names=", ".join(self._midi_devices)))
        else:
            self.midi_device_info.setText(t("未检测到 MIDI 输入设备"))
        for action, checked in (
            (self.act_midi_clock_out, self._midi_clock_pref),
            (self.act_midi_virtual_port, self._midi_virtual_pref),
        ):
            action.blockSignals(True)
            action.setChecked(bool(checked))
            action.blockSignals(False)
        self.act_midi_clock_out.setEnabled(self.midi_clock.supported)
        self.act_midi_virtual_port.setEnabled(self.midi_clock.supported and bool(self._midi_clock_pref))
        self.midi_clock_info.setText(self._midi_clock_info_text())
        self.act_link_enable.blockSignals(True)
        self.act_link_enable.setChecked(bool(self._link_pref))
        self.act_link_enable.blockSignals(False)
        self.act_link_enable.setEnabled(self.link_sync.supported)
        self.link_info.setText(self._link_info_text())

    # ================================================================== MIDI 时钟输出（v1.0 FR-X3）
    def _midi_clock_beat(self) -> float:
        return self.project.seconds_to_beat(self.engine.position / AUDIO_SR)

    def _start_midi_clock_output(self) -> None:
        clk = self.midi_clock
        if not (clk.running and self._midi_clock_pref):
            return
        try:
            beat = self.project.seconds_to_beat(self.engine.position / AUDIO_SR)
        except Exception:
            beat = 0.0
        clk.transport_start(from_start=beat <= 0.01)

    def _midi_clock_info_text(self) -> str:
        clk = self.midi_clock
        if not (clk.running and self._midi_clock_pref):
            return t("MIDI 时钟输出：关")
        names = clk.destination_names()
        if not names:
            return t("MIDI 时钟输出：开（无输出目标）")
        shown = names[:4]
        text = ", ".join(shown)
        if len(names) > 4:
            text += f" +{len(names) - 4}"
        return t("MIDI 时钟输出：开（{names}）", names=text)

    def _on_midi_clock_out_toggled(self, checked: bool) -> None:
        if self._syncing:
            return
        self._midi_clock_pref = bool(checked)
        self.settings.setValue("midi/clock_out", self._midi_clock_pref)
        self.settings.sync()
        if self._midi_clock_pref:
            self.midi_clock.set_virtual_port(self._midi_virtual_pref)
            if self.midi_clock.start():
                self._set_status(self._midi_clock_info_text())
            else:
                self._midi_clock_pref = False
                self.settings.setValue("midi/clock_out", False)
                self._set_status(t("MIDI 时钟输出不可用"))
        else:
            self.midi_clock.shutdown()
            self._set_status(t("MIDI 时钟输出：关"))
        self._update_midi_menu()

    def _on_midi_virtual_port_toggled(self, checked: bool) -> None:
        if self._syncing:
            return
        self._midi_virtual_pref = bool(checked)
        self.settings.setValue("midi/virtual_port", self._midi_virtual_pref)
        self.settings.sync()
        if self.midi_clock.running:
            ok = self.midi_clock.set_virtual_port(self._midi_virtual_pref)
            if self._midi_virtual_pref and not ok:
                self._set_status(t("无法开启虚拟 MIDI 输出端口"))
            elif self._midi_virtual_pref:
                self._set_status(t("已开启虚拟 MIDI 输出端口「{name}」", name=self.midi_clock.virtual_name))
            else:
                self._set_status(t("已关闭虚拟 MIDI 输出端口"))
        self._update_midi_menu()

    def _on_midi_clock_destinations_changed(self, names) -> None:
        self._update_midi_menu()

    # ================================================================== Ableton Link（v1.0 FR-X4）
    def _link_active(self) -> bool:
        link = self.link_sync
        return bool(link.running and link.enabled and self._link_pref)

    def _link_info_text(self) -> str:
        link = self.link_sync
        if not link.supported:
            return t("Ableton Link 不可用（缺少 aalink）")
        if not (link.running and link.enabled):
            return t("Ableton Link：关")
        bpm = f"{link.tempo:.1f}"
        peers = int(link.num_peers)
        if peers > 0:
            return t("Ableton Link：已连接（{count} 位其他参与者，{bpm} BPM）", count=peers, bpm=bpm)
        return t("Ableton Link：等待其他参与者（{bpm} BPM）", bpm=bpm)

    def _start_link_sync(self) -> bool:
        link = self.link_sync
        if not link.supported:
            return False
        if not link.running and not link.start(float(self.project.bpm)):
            return False
        link.set_tempo(float(self.project.bpm))
        if not link.set_enabled(True):
            return False
        self._link_pending_start = None
        self._link_anchor = None
        return True

    def _on_link_toggled(self, checked: bool) -> None:
        if self._syncing:
            return
        self._link_pref = bool(checked)
        self.settings.setValue("link/enabled", self._link_pref)
        self.settings.sync()
        if self._link_pref:
            if self._start_link_sync():
                self._set_status(self._link_info_text())
            else:
                self._link_pref = False
                self.settings.setValue("link/enabled", False)
                self._set_status(t("Ableton Link 不可用"))
        else:
            self._link_pending_start = None
            self._link_anchor = None
            self.link_sync.shutdown()
            self._set_status(t("Ableton Link：关"))
        self._update_midi_menu()

    def _on_link_status_changed(self) -> None:
        self._update_midi_menu()
        if self._link_active():
            self._set_status(self._link_info_text())

    def _on_link_tempo_changed(self, bpm: float) -> None:
        if not self._link_active():
            return
        try:
            value = round(max(float(MIN_BPM), min(float(MAX_BPM), float(bpm))), 2)
        except (TypeError, ValueError):
            return
        if not self.project.set_base_bpm(value):
            return
        self._syncing = True
        try:
            self.bpm_spin.setValue(int(round(value)))
        finally:
            self._syncing = False
        self._commit("bpm")
        if self._arrangement_mode:
            self.arrangement_view.set_project(self.project, self.current_track_index, self.playhead_beats)
        self.schedule_render()
        self._set_status(t("已同步 Ableton Link 速度：{bpm} BPM", bpm=f"{value:.2f}".rstrip("0").rstrip(".")))
        self._update_midi_menu()

    def _poll_link_pending_start(self) -> None:
        pending = self._link_pending_start
        if pending is None:
            return
        if not self._link_active():
            self._link_pending_start = None
            return
        start_at, start_beat = pending
        link = self.link_sync
        if link.beat + 0.02 < start_at:
            return
        self._link_pending_start = None
        self._link_anchor = start_at - start_beat
        self.engine.set_position(int(round(renderer.frames_for_beat(self.project, start_beat))))
        self._set_playhead(start_beat, ensure_visible=self._following)
        self.engine.play()
        self._start_midi_clock_output()
        self._was_playing = self.engine.is_playing
        self._update_play_action()

    def _sync_to_link(self) -> None:
        anchor = self._link_anchor
        if anchor is None:
            return
        project = self.project
        beat = self.link_sync.beat - anchor
        loop = project.loop
        if loop.enabled and loop.end_bar > loop.start_bar:
            ls = project.bar_start_beat(loop.start_bar)
            le = project.bar_end_beat(loop.end_bar)
            span = max(1e-6, le - ls)
            beat = ls + ((beat - ls) % span)
        else:
            total = project.total_beats
            if beat < 0.0 or beat > total:
                return
        actual = project.seconds_to_beat(self.engine.position / AUDIO_SR)
        if abs(beat - actual) > 0.12:
            self.engine.set_position(int(round(renderer.frames_for_beat(project, beat))))
            self._set_playhead(beat, ensure_visible=self._following)

    def _on_midi_input_note_on(self, midi: int, velocity: int) -> None:
        track = self.current_track()
        if track is None:
            return
        if track.kind == "drum":
            pitches = [pitch for pitch, _name in DRUM_LANES]
            midi = int(midi)
            if midi in pitches:
                self.keyboard_panel.pads.trigger(pitches.index(midi))
            return
        self.keyboard_panel.piano.press_midi(int(midi), max(1, min(127, int(velocity))))

    def _on_midi_input_note_off(self, midi: int) -> None:
        track = self.current_track()
        if track is not None and track.kind == "melody":
            self.keyboard_panel.piano.release_midi(int(midi))

    def _on_midi_input_pitch_bend(self, value: int) -> None:
        if not self._recording or self._record_track is None:
            return
        semis = max(-1.0, min(1.0, float(value) / 8192.0)) * performance.BEND_MAX_SEMITONES
        self._record_bend.append((self._record_beat_now(), round(semis, 4)))

    def _on_midi_input_control_change(self, controller: int, value: int) -> None:
        if not self._recording or self._record_track is None:
            return
        controller = int(controller)
        value = max(0, min(127, int(value)))
        beat = self._record_beat_now()
        if controller == 1:
            self._record_mod.append((beat, value))
            return
        if 0 <= controller <= 127:
            self._record_cc.setdefault(str(controller), []).append((beat, value))

    def _on_midi_input_aftertouch(self, pressure: int) -> None:
        if not self._recording or self._record_track is None:
            return
        self._record_aftertouch.append((self._record_beat_now(), max(0, min(127, int(pressure)))))

    # ================================================================== 表现力工具
    def create_rhythm_tools_dialog(self) -> RhythmToolsDialog | None:
        track = self.current_track()
        if track is None or track.kind != "melody":
            self._set_status(t("请先选择一条旋律轨"))
            return None
        return RhythmToolsDialog(self.project, track, selection_range=self._arrange_range, parent=self)

    def open_rhythm_tools_dialog(self) -> int:
        dlg = self.create_rhythm_tools_dialog()
        if dlg is None:
            return 0
        self._rhythm_dialog = dlg
        try:
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return 0
            params = dlg.result_params()
        finally:
            self._rhythm_dialog = None
        return self.apply_rhythm_tools(
            quantize=params.get("quantize"),
            swing=params.get("swing"),
            humanize=params.get("humanize"),
            groove=params.get("groove"),
            bar_range=params.get("scope"),
        )

    def apply_rhythm_tools(
        self,
        *,
        quantize: dict | None = None,
        swing: dict | None = None,
        humanize: dict | None = None,
        groove: dict | None = None,
        bar_range: tuple[int, int] | None = None,
        seed: int | None = None,
    ) -> int:
        """对当前旋律轨（或指定小节范围）应用量化 / Swing / Groove / 人性化，可撤销。"""
        track = self.current_track()
        if track is None or track.kind != "melody":
            self._set_status(t("请先选择一条旋律轨"))
            return 0
        start_beat = end_beat = None
        if bar_range is not None:
            start_beat, end_beat = self.project.bar_range_beats(int(bar_range[0]), int(bar_range[1]))
        notes = track.notes
        changed = 0
        if quantize:
            changed += performance.quantize_notes(
                notes,
                grid=float(quantize.get("grid", 0.25)),
                strength=float(quantize.get("strength", 1.0)),
                start_beat=start_beat,
                end_beat=end_beat,
            )
        if swing:
            changed += performance.swing_notes(
                notes,
                grid=float(swing.get("grid", 0.5)),
                percent=float(swing.get("percent", 60.0)),
                strength=float(swing.get("strength", 1.0)),
                start_beat=start_beat,
                end_beat=end_beat,
            )
        if groove:
            template = groove.get("template") if isinstance(groove.get("template"), dict) else groove
            changed += performance.apply_groove(
                notes,
                template,
                strength=float(groove.get("strength", 1.0)),
                start_beat=start_beat,
                end_beat=end_beat,
            )
        if humanize:
            changed += performance.humanize_notes(
                notes,
                time_beats=float(humanize.get("time", 0.02)),
                velocity=int(humanize.get("velocity", 10)),
                length_pct=float(humanize.get("length", 8.0)),
                seed=seed,
                start_beat=start_beat,
                end_beat=end_beat,
            )
        if not changed:
            self._set_status(t("节奏工具：没有可调整的音符"))
            return 0
        self.project.trim_notes()
        self._commit()
        self.piano_roll.set_project(self.project, track)
        self.inspector.refresh()
        self.schedule_render()
        self._set_status(t("节奏工具：已调整 {count} 个音符（可撤销）", count=changed))
        return changed

    # ---------------- 和弦编辑器 ----------------
    def create_chord_editor_dialog(self, bar: int | None = None) -> ChordEditorDialog:
        if bar is None:
            bar = self.project.bar_at_beat(self.playhead_beats)
        dlg = ChordEditorDialog(self.project, self.current_track(), int(bar), self)
        dlg.markRequested.connect(self.set_chord_marker)
        dlg.applyRequested.connect(self._on_chord_apply_requested)
        dlg.clearRequested.connect(self.clear_chord_marker)
        return dlg

    def open_chord_editor_dialog(self) -> None:
        dlg = self.create_chord_editor_dialog()
        self._chord_dialog = dlg
        try:
            dlg.exec()
        finally:
            self._chord_dialog = None

    def set_chord_marker(self, bar: int, symbol: str) -> bool:
        if not (0 <= int(bar) < self.project.bars):
            return False
        if not self.project.set_chord(int(bar), symbol):
            return False
        self._commit(f"chord:{int(bar)}")
        text = self.project.chord_at_bar(int(bar))
        self._set_status(t("和弦标记：第 {bar} 小节 {symbol}", bar=int(bar) + 1, symbol=text))
        return True

    def clear_chord_marker(self, bar: int) -> bool:
        bar = int(bar)
        if not (0 <= bar < self.project.bars) or not self.project.chord_at_bar(bar):
            self._set_status(t("该小节尚未标记和弦"))
            return False
        self.project.set_chord(bar, "")
        self._commit(f"chord:{bar}")
        self._set_status(t("已清除第 {bar} 小节和弦标记", bar=bar + 1))
        return True

    def _on_chord_apply_requested(self, bar: int, symbol: str, replace: bool) -> None:
        self.apply_chord_to_bar(bar, symbol, replace=replace)

    def apply_chord_to_bar(
        self,
        bar: int,
        symbol: str,
        track_index: int | None = None,
        length_beats: float | None = None,
        replace: bool = False,
        octave: int = 4,
        velocity: int = 90,
    ) -> list[Note]:
        """把和弦（如 Cmaj7）铺入指定小节的旋律轨，返回新音符；可撤销。"""
        p = self.project
        bar = int(bar)
        if not (0 <= bar < p.bars):
            return []
        if track_index is None:
            track = self.current_track()
        else:
            track = p.tracks[track_index] if 0 <= int(track_index) < len(p.tracks) else None
        if track is None or track.kind != "melody":
            self._set_status(t("请先选择一条旋律轨"))
            return []
        parsed = performance.chord_from_symbol(symbol)
        if parsed is None:
            self._set_status(t("无法识别的和弦标记：{symbol}", symbol=symbol))
            return []
        root, quality = parsed
        pitches = [pitch for pitch in performance.chord_pitches(root, quality, octave=octave) if 0 <= pitch <= 127]
        if not pitches:
            return []
        start, end = p.bar_range_beats(bar, bar + 1)
        span = max(0.05, end - start)
        length = span if length_beats is None else max(0.05, min(float(length_beats), span))
        length = min(length, max(0.05, p.total_beats - start))
        if replace:
            track.notes = [
                note for note in track.notes
                if not (start - 1e-9 <= float(note.start) < end - 1e-9)
            ]
        created = [
            Note(
                pitch=int(pitch),
                start=round(start, 6),
                length=round(length, 6),
                velocity=max(1, min(127, int(velocity))),
            )
            for pitch in pitches
            if start < p.total_beats - 1e-9
        ]
        track.notes.extend(created)
        track.notes.sort(key=lambda n: (n.start, n.pitch))
        self._commit()
        self._update_editor_for_track()
        self.schedule_render()
        self._set_status(t(
            "已铺和弦 {symbol} 到第 {bar} 小节（{count} 个音符，可撤销）",
            symbol=performance.chord_symbol(root, quality), bar=bar + 1, count=len(created),
        ))
        return created

    # ---------------- 采样器 ----------------
    def load_sampler_sample_dialog(self) -> bool:
        track = self.current_track()
        if track is None or track.kind != "melody":
            self._set_status(t("请先选择一条旋律轨"))
            return False
        path, _ = QFileDialog.getOpenFileName(
            self, t("载入采样"), self._default_dir, t("采样文件 (*.wav *.aif *.aiff);;所有文件 (*)")
        )
        if not path:
            return False
        return self.set_track_sampler_sample(path)

    def set_track_sampler_sample(self, path: str) -> bool:
        """为当前旋律轨载入 WAV / AIFF 采样并切换为采样器乐器。"""
        track = self.current_track()
        if track is None or track.kind != "melody":
            self._set_status(t("请先选择一条旋律轨"))
            return False
        if not path or not os.path.isfile(path):
            self._msg_error(t("载入采样失败"), t("找不到采样文件：{path}", path=path))
            return False
        ext = os.path.splitext(path)[1].lower()
        if ext not in (".wav", ".aif", ".aiff"):
            self._msg_error(
                t("载入采样失败"),
                t("不支持的采样格式：{ext}（支持 WAV / AIFF）", ext=ext or "?"),
            )
            return False
        try:
            samples, _sr = audio_io.load_audio(path)
            if samples is None or len(samples) == 0:
                raise ValueError(t("采样为空"))
        except Exception as exc:
            self._msg_error(t("载入采样失败"), t("无法读取采样文件：{error}", error=exc))
            return False
        abs_path = os.path.abspath(path)
        base_dir = self.project.base_dir or (os.path.dirname(self.current_path) if self.current_path else "")
        track.sampler.path = _audio_rel_path(abs_path, base_dir)
        track.instrument = SAMPLER_INSTRUMENT
        self._default_dir = os.path.dirname(abs_path)
        synth.clear_sampler_cache()
        self._commit(f"track:{track.id}:sampler")
        self._rebuild_track_panel()
        self._update_editor_for_track()
        self.schedule_render()
        self._set_status(t("已载入采样「{name}」并切换为采样器乐器", name=os.path.basename(abs_path)))
        return True

    # ---------------- 检查器回调 ----------------
    def _on_inspector_synth_params(self, params: dict) -> None:
        track = self.current_track()
        if track is None or track.kind != "melody":
            return
        clean = synth.sanitize_synth_params(params)
        if clean == dict(track.synth_params):
            return
        track.synth_params = clean
        self._commit(f"synth:{track.id}")
        self.schedule_render()

    def _on_inspector_arp(self, data: dict) -> None:
        track = self.current_track()
        if track is None or track.kind != "melody":
            return
        new = ArpeggiatorSettings.from_dict(data)
        if new.to_dict() == track.arp.to_dict():
            return
        track.arp = new
        self._commit(f"arp:{track.id}")
        self.schedule_render()
        self._set_status(t("琶音器：开") if new.enabled else t("琶音器：关"))

    def _on_inspector_scale(self, data: dict) -> None:
        track = self.current_track()
        if track is None or track.kind != "melody":
            return
        new = ScaleSettings.from_dict(data)
        if new.to_dict() == track.scale.to_dict():
            return
        track.scale = new
        self._commit(f"scale:{track.id}")
        self.piano_roll.update()
        self._set_status(t("音阶锁定已更新"))

    def _on_inspector_sampler(self, data: dict) -> None:
        track = self.current_track()
        if track is None or track.kind != "melody":
            return
        merged = track.sampler.to_dict()
        merged.update(data or {})
        new = SamplerSettings.from_dict(merged)
        if new.to_dict() == track.sampler.to_dict():
            return
        track.sampler = new
        self._commit(f"sampler:{track.id}")
        self.schedule_render()

    # ================================================================== 帮助 / 消息
    def _msg_info(self, title: str, text: str) -> None:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle(title)
        box.setText(text)
        btn = box.addButton(t("好的"), QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(btn)
        box.setEscapeButton(btn)
        box.exec()

    def _msg_error(self, title: str, text: str) -> None:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Critical)
        box.setWindowTitle(title)
        box.setText(text)
        btn = box.addButton(t("好的"), QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(btn)
        box.setEscapeButton(btn)
        box.exec()

    def show_shortcuts_help(self) -> None:
        ShortcutsDialog(self).exec()

    def show_about(self) -> None:
        self._msg_info(t("关于 {app}", app=APP_NAME), t(ABOUT_TEXT, app=APP_NAME, version=VERSION))

    def _delete_selected_note(self) -> None:
        if self.editor_stack.currentWidget() is self.piano_roll:
            self.piano_roll.delete_selected()

    def zoom_editor(self, direction: int) -> None:
        if self._arrangement_mode or self.editor_stack.currentWidget() is self.arrangement_view:
            if direction > 0:
                self.arrangement_view.zoom_in()
            else:
                self.arrangement_view.zoom_out()
            return
        ed = self._current_editor()
        if ed is self.piano_roll:
            if direction > 0:
                self.piano_roll.zoom_in()
            else:
                self.piano_roll.zoom_out()
        elif ed is self.drum_grid:
            self._set_status(t("步进鼓机不支持缩放时间轴"))

    # ================================================================== 编排 / 片段 / 段落 / 结构
    def _clamp_arrange_range(self) -> None:
        bars = max(1, self.project.bars)
        if self._arrange_range is not None:
            s, e = self._arrange_range
            s = max(0, min(int(s), bars - 1))
            e = max(s + 1, min(int(e), bars))
            self._arrange_range = (s, e)

    def _arrange_clip(self, track_index: int, clip_id: str):
        if not (0 <= track_index < len(self.project.tracks)):
            return None, None
        track = self.project.tracks[track_index]
        if track.kind == AUDIO_KIND:
            return track, find_audio_clip(track, clip_id)
        clip = find_clip(track, clip_id)
        return track, clip

    def _after_arrange_change(self, status: str = "", *, commit: bool = True, render: bool = True,
                              coalesce: str | None = None) -> None:
        self.project.trim_notes()
        self.project.clamp_loop()
        self._clamp_arrange_range()
        if commit:
            self._commit(coalesce)
        self._rebuild_track_panel()
        self._update_editor_for_track()
        self._update_dirty_state()
        if render:
            self.schedule_render()
        if status:
            self._set_status(status)

    def _on_clip_selected(self, track_index: int, clip_id: str, start_beat: float) -> None:
        track, clip = self._arrange_clip(track_index, clip_id)
        if clip is None:
            return
        if track_index != self.current_track_index:
            self.select_track(track_index)
        if track.kind == AUDIO_KIND:
            self._set_status(t(
                "音频片段「{name}」：第 {bar} 小节起 · 长度 {beats:g} 拍",
                name=clip.name or t("音频"), bar=self.project.bar_at_beat(clip.start) + 1, beats=clip.length,
            ))
            return
        name = clip.name or t("片段")
        extra = ""
        if clip.loop and clip.loop_len > 0:
            reps = int(math.ceil((clip.length - 1e-9) / clip.loop_len))
            extra = t(" · 循环重复 ×{n}（每 {beats:g} 拍）", n=reps, beats=clip.loop_len)
        self._set_status(t(
            "片段「{name}」：第 {bar} 小节起 · 长度 {beats:g} 拍{extra}",
            name=name, bar=self.project.bar_at_beat(clip.start) + 1, beats=clip.length, extra=extra,
        ))

    def _on_materialize_requested(self, track_index: int) -> None:
        if not (0 <= track_index < len(self.project.tracks)):
            return
        track = self.project.tracks[track_index]
        if track.clips or not track.notes:
            return
        created = materialize_clips(self.project, track)
        if not created:
            return
        self._commit()
        self._update_dirty_state()
        self.arrangement_view.set_project(self.project, self.current_track_index, self.playhead_beats)
        self._set_status(t("已把「{name}」的音符整理为 {count} 个片段", name=track.name, count=len(created)))

    def _on_clip_move_requested(self, track_index: int, clip_id: str, new_start_beat: float, duplicate: bool) -> None:
        track, clip = self._arrange_clip(track_index, clip_id)
        if clip is None:
            return
        if track.kind == AUDIO_KIND:
            if duplicate:
                created = duplicate_audio_clip(self.project, track, clip, new_start_beat)
                if created is None:
                    return
                self.arrangement_view.canvas.selected_clip = (track_index, created.id)
                self._after_arrange_change(t("已复制音频片段到第 {bar} 小节（可撤销）", bar=self.project.bar_at_beat(created.start) + 1))
                return
            if not move_audio_clip(self.project, clip, new_start_beat):
                return
            self._after_arrange_change(t("音频片段已移动到第 {bar} 小节（可撤销）", bar=self.project.bar_at_beat(clip.start) + 1))
            return
        if duplicate:
            created = duplicate_clip(self.project, track, clip, new_start_beat)
            if created is None:
                return
            self.arrangement_view.canvas.selected_clip = (track_index, created.id)
            self._after_arrange_change(t("已复制片段到第 {bar} 小节（可撤销）", bar=self.project.bar_at_beat(created.start) + 1))
            return
        if not move_clip(self.project, track, clip, new_start_beat):
            return
        self._after_arrange_change(t("片段已移动到第 {bar} 小节（可撤销）", bar=self.project.bar_at_beat(clip.start) + 1))

    def _on_clip_resize_requested(self, track_index: int, clip_id: str, new_end_beat: float) -> None:
        track, clip = self._arrange_clip(track_index, clip_id)
        if clip is None:
            return
        if track.kind == AUDIO_KIND:
            if not trim_audio_clip_right(self.project, clip, new_end_beat):
                return
            end_bar = self.project.bar_at_beat(max(clip.start, clip.start + clip.length - 1e-6)) + 1
            self._after_arrange_change(t("音频片段已裁剪到第 {bar} 小节末（可撤销）", bar=end_bar))
            return
        if not trim_clip_right(self.project, track, clip, new_end_beat):
            return
        end_bar = self.project.bar_at_beat(max(clip.start, clip.start + clip.length - 1e-6)) + 1
        self._after_arrange_change(t("片段已裁剪到第 {bar} 小节末（可撤销）", bar=end_bar))

    def _on_clip_left_resize_requested(self, track_index: int, clip_id: str, new_start_beat: float) -> None:
        track, clip = self._arrange_clip(track_index, clip_id)
        if clip is None:
            return
        if track.kind == AUDIO_KIND:
            if not trim_audio_clip_left(self.project, clip, new_start_beat):
                return
            self._after_arrange_change(t("音频片段起点已裁剪到第 {bar} 小节（可撤销）", bar=self.project.bar_at_beat(clip.start) + 1))
            return
        if not trim_clip_left(self.project, track, clip, new_start_beat):
            return
        self._after_arrange_change(t("片段起点已裁剪到第 {bar} 小节（可撤销）", bar=self.project.bar_at_beat(clip.start) + 1))

    def rename_clip_interactive(self, track_index: int, clip_id: str) -> bool:
        track, clip = self._arrange_clip(track_index, clip_id)
        if clip is None or track.kind == AUDIO_KIND:
            return False
        text, ok = QInputDialog.getText(self, t("重命名片段"), t("片段名称（留空恢复默认）"), text=clip.name)
        if not ok:
            return False
        if not rename_clip(clip, text):
            return False
        self._after_arrange_change(t("片段已重命名"), render=False)
        return True

    def cycle_clip_color(self, track_index: int, clip_id: str) -> bool:
        track, clip = self._arrange_clip(track_index, clip_id)
        if clip is None or track.kind == AUDIO_KIND:
            return False
        order = [""] + list(TRACK_CLIP_COLORS)
        idx = order.index(clip.color) if clip.color in order else 0
        new_color = order[(idx + 1) % len(order)]
        if not set_clip_color(clip, new_color):
            return False
        self._after_arrange_change(t("片段颜色已更新"), render=False)
        return True

    def edit_clip_loop(self, track_index: int, clip_id: str) -> bool:
        track, clip = self._arrange_clip(track_index, clip_id)
        if clip is None or track.kind == AUDIO_KIND:
            return False
        default = clip.loop_len if clip.loop else float(self.project.bar_beats(self.project.bar_at_beat(clip.start)))
        default = max(0.25, min(default, clip.length))
        value, ok = QInputDialog.getDouble(
            self, t("循环重复"), t("循环长度（拍）：片段内容按此长度重复铺满整个片段"),
            default, 0.25, max(0.25, clip.length), 2,
        )
        if not ok:
            return False
        if not set_clip_loop(clip, value):
            return False
        self._after_arrange_change(t("片段循环重复：每 {beats:g} 拍重复一次（可撤销）", beats=clip.loop_len))
        return True

    def clear_clip_loop(self, track_index: int, clip_id: str) -> bool:
        track, clip = self._arrange_clip(track_index, clip_id)
        if clip is None or track.kind == AUDIO_KIND or not clip.loop:
            return False
        if not set_clip_loop(clip, None):
            return False
        self._after_arrange_change(t("已取消片段循环（可撤销）"))
        return True

    def duplicate_clip_at(self, track_index: int, clip_id: str) -> None:
        track, clip = self._arrange_clip(track_index, clip_id)
        if clip is None:
            return
        if track.kind == AUDIO_KIND:
            created_audio = duplicate_audio_clip(self.project, track, clip, None)
            if created_audio is None:
                self._set_status(t("片段之后没有空间可放置副本"))
                return
            self.arrangement_view.canvas.selected_clip = (track_index, created_audio.id)
            self._after_arrange_change(t("已复制音频片段到第 {bar} 小节（可撤销）", bar=self.project.bar_at_beat(created_audio.start) + 1))
            return
        created = duplicate_clip(self.project, track, clip, None)
        if created is None:
            self._set_status(t("片段之后没有空间可放置副本"))
            return
        self.arrangement_view.canvas.selected_clip = (track_index, created.id)
        self._after_arrange_change(t("已复制片段到第 {bar} 小节（可撤销）", bar=self.project.bar_at_beat(created.start) + 1))

    def delete_clip_by_id(self, track_index: int, clip_id: str) -> None:
        track, clip = self._arrange_clip(track_index, clip_id)
        if clip is None:
            return
        if track.kind == AUDIO_KIND:
            if not delete_audio_clip(track, clip):
                return
            if self.arrangement_view.canvas.selected_clip == (track_index, clip_id):
                self.arrangement_view.canvas.selected_clip = None
            self._after_arrange_change(t("已删除音频片段（可撤销）"))
            return
        removed = delete_clip(track, clip)
        if self.arrangement_view.canvas.selected_clip == (track_index, clip_id):
            self.arrangement_view.canvas.selected_clip = None
        self._after_arrange_change(t("已删除片段及 {count} 个音符（可撤销）", count=removed))

    def jump_to_clip(self, track_index: int, clip_id: str, start_beat: float) -> None:
        self._on_clip_activated(track_index, start_beat)

    def _on_clip_activated(self, track_index: int, start_beat: float) -> None:
        if self._arrangement_mode:
            self._arrangement_mode = False
            self.act_arrange.blockSignals(True)
            self.act_arrange.setChecked(False)
            self.act_arrange.blockSignals(False)
        if 0 <= track_index < len(self.project.tracks):
            self.current_track_index = track_index
            self.track_panel.select(track_index)
            self.mixer_panel.select(track_index)
        self._update_editor_for_track()
        self._on_playhead_requested(float(start_beat))
        ed = self._current_editor()
        if ed is not None:
            ed.ensure_beat_visible(self.playhead_beats)
            ed.focus_content()
        track = self.current_track()
        self._set_status(t(
            "已跳转到第 {bar} 小节编辑「{name}」",
            bar=self.project.bar_at_beat(float(start_beat)) + 1, name=track.name if track is not None else "",
        ))

    def _on_arrange_track_selected(self, index: int) -> None:
        if index != self.current_track_index:
            self.select_track(index)

    def _on_bar_range_selected(self, start_bar: int, end_bar: int) -> None:
        self._arrange_range = (int(start_bar), int(end_bar))
        self.arrangement_view.set_selection_range(start_bar, end_bar)
        self._set_status(t(
            "已选择第 {start}–{end} 小节（共 {count} 小节）",
            start=start_bar + 1, end=end_bar, count=end_bar - start_bar,
        ))

    def _on_bar_range_cleared(self) -> None:
        self._arrange_range = None
        self.arrangement_view.set_selection_range(None, None)

    def _require_arrange_range(self) -> tuple[int, int] | None:
        if self._arrange_range is None:
            self._set_status(t("请先在编排视图顶部的小节刻度上拖动选择小节范围"))
            return None
        return self._arrange_range

    # ---------------- 段落标记 ----------------
    def add_section_at_bar(self, bar: int | None = None) -> None:
        p = self.project
        if bar is None:
            bar = int(round(p.bar_at_beat(self.playhead_beats)))
        bar = max(0, min(int(bar), p.bars - 1))
        dlg = SectionDialog(p, bar, None, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        vals = dlg.values()
        sec = p.add_section(vals["bar"], vals["kind"], vals["name"])
        self._after_arrange_change(t("已添加段落「{name}」（第 {bar} 小节）", name=sec.display_name(), bar=sec.bar + 1), render=False)

    def edit_section_dialog(self, section_id: str) -> None:
        p = self.project
        sec = p.section_by_id(section_id)
        if sec is None:
            return
        dlg = SectionDialog(p, sec.bar, sec, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        if dlg.deleted:
            self.delete_section(section_id)
            return
        vals = dlg.values()
        if p.update_section(section_id, name=vals["name"], kind=vals["kind"], bar=vals["bar"]):
            self._after_arrange_change(t("段落已更新（可撤销）"), render=False)

    def rename_section(self, section_id: str, name: str) -> bool:
        if self.project.section_by_id(section_id) is None:
            return False
        if not self.project.update_section(section_id, name=" ".join(str(name).split())[:40]):
            return False
        self._after_arrange_change(t("段落已重命名（可撤销）"), render=False)
        return True

    def move_section(self, section_id: str, delta: int) -> bool:
        sec = self.project.section_by_id(section_id)
        if sec is None:
            return False
        target = max(0, min(sec.bar + int(delta), self.project.bars - 1))
        if target == sec.bar:
            return False
        if not self.project.move_section(section_id, target):
            return False
        self._after_arrange_change(t("段落已移动到第 {bar} 小节（可撤销）", bar=target + 1), render=False)
        return True

    def delete_section(self, section_id: str) -> bool:
        if not self.project.remove_section(section_id):
            return False
        self._after_arrange_change(t("段落已删除（可撤销）"), render=False)
        return True

    def jump_to_section(self, section_id: str) -> None:
        sec = self.project.section_by_id(section_id)
        if sec is None:
            return
        self._on_playhead_requested(self.project.bar_start_beat(sec.bar))
        self.arrangement_view.ensure_beat_visible(self.playhead_beats)
        self._set_status(t("已跳转到段落「{name}」（第 {bar} 小节）", name=sec.display_name(), bar=sec.bar + 1))

    def set_loop_to_section(self, section_id: str) -> bool:
        sec = self.project.section_by_id(section_id)
        if sec is None:
            return False
        if not self.project.set_loop_to_section(section_id):
            return False
        self._sync_controls_from_project()
        self._apply_loop_to_engine()
        self._commit()
        self._update_editor_for_track()
        self._update_dirty_state()
        l = self.project.loop
        self._set_status(t(
            "循环区已设为段落「{name}」：第 {start}–{end} 小节",
            name=sec.display_name(), start=l.start_bar + 1, end=l.end_bar,
        ))
        return True

    def create_markers_dialog(self) -> MarkersDialog:
        return MarkersDialog(
            self.project,
            on_jump=self.jump_to_section,
            on_rename=self.rename_section,
            on_move=self.move_section,
            on_delete=self.delete_section,
            on_loop=self.set_loop_to_section,
            on_add=lambda: self.add_section_at_bar(None),
            on_export=self.export_midi_interactive,
            parent=self,
        )

    def open_markers_dialog(self) -> None:
        dlg = self.create_markers_dialog()
        self._markers_dialog = dlg
        try:
            dlg.exec()
        finally:
            self._markers_dialog = None

    # ---------------- 速度与拍号映射 ----------------
    def create_tempo_map_dialog(self) -> TempoMapDialog:
        return TempoMapDialog(self.project, self)

    def apply_tempo_map(self, tempo_values: list[tuple], sig_values: list[tuple[int, int, int]]) -> bool:
        p = self.project
        tempo_nodes = []
        for item in tempo_values:
            beat, bpm = max(0.0, float(item[0])), float(item[1])
            ramp = str(item[2]) if len(item) >= 3 and item[2] in ("hold", "linear", "ease") else "hold"
            tempo_nodes.append((beat, bpm, ramp))
        changed_tempo = p.set_tempo_map(tempo_nodes)
        changed_sig = p.set_time_signature_map(
            [(int(sig_bar0), int(num), int(den)) for sig_bar0, num, den in sig_values]
        )
        if not (changed_tempo or changed_sig):
            return False
        self._syncing = True
        try:
            self._sync_controls_from_project()
        finally:
            self._syncing = False
        self._refresh_after_song_change()
        self._commit()
        self._update_dirty_state()
        nodes = p.tempo_nodes()
        if len(nodes) > 1:
            bpm_text = " → ".join(f"{n.bpm:g}" for n in nodes)
        else:
            bpm_text = f"{nodes[0].bpm:g}"
        self._set_status(t("速度与拍号映射已更新：{bpms} BPM（可撤销）", bpms=bpm_text))
        return True

    def open_tempo_map_dialog(self) -> None:
        dlg = self.create_tempo_map_dialog()
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self.apply_tempo_map(dlg.tempo_values_with_ramps(), dlg.sig_values())

    # ---------------- 结构操作（小节区间） ----------------
    def _after_song_structure_change(self, status: str) -> None:
        self.project.trim_notes()
        self.project.clamp_loop()
        self._arrange_range = None
        self._syncing = True
        try:
            self._sync_controls_from_project()
        finally:
            self._syncing = False
        self._commit()
        self._rebuild_track_panel()
        self._refresh_after_song_change()
        self._update_editor_for_track()
        self._update_dirty_state()
        self._set_status(status)

    def copy_bar_range(self) -> bool:
        rng = self._require_arrange_range()
        if rng is None:
            return False
        snap = self.project.copy_bars(rng[0], rng[1])
        if snap is None:
            return False
        self._arrange_clipboard = snap
        self._set_status(t("已复制第 {start}–{end} 小节（{count} 小节，所有轨道）", start=rng[0] + 1, end=rng[1], count=snap.bars))
        return True

    def paste_bar_range(self) -> bool:
        clipboard = self._arrange_clipboard
        if clipboard is None:
            self._set_status(t("结构剪贴板为空：先在编排视图选中要复制的小节并复制"))
            return False
        if self._arrange_range is not None:
            at_bar = self._arrange_range[1]
        else:
            at_bar = self.project.bar_at_beat(self.playhead_beats)
        if not self.project.paste_bars(clipboard, at_bar):
            self._set_status(t("无法粘贴：超出最大小节数或速度 / 拍号节点数量上限"))
            return False
        self._after_song_structure_change(t(
            "已粘贴 {count} 小节到第 {bar} 小节（所有轨道联动，可撤销）", count=clipboard.bars, bar=at_bar + 1,
        ))
        return True

    def quick_add_bar(self) -> bool:
        if self.project.bars >= MAX_BARS:
            self._set_status(t("无法插入：已超过最大小节数（{max} 小节）", max=MAX_BARS))
            return False
        dlg = InsertBarsDialog(self.project, self.project.bars, "after", self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False
        direction = dlg._direction()
        ref_bar = int(dlg.bar_spin.value())
        at_bar, count = dlg.values()
        return self._insert_blank_bars(at_bar, count, before_bar=ref_bar if direction == "before" else 0)

    def _insert_blank_bars(self, at_bar: int, count: int, before_bar: int = 0) -> bool:
        at_bar = max(0, min(int(at_bar), self.project.bars))
        count = max(1, int(count))
        old_bars = self.project.bars
        if old_bars + count > MAX_BARS or not self.project.insert_bars(at_bar, count):
            self._set_status(t("无法插入：已超过最大小节数（{max} 小节）", max=MAX_BARS))
            return False
        if before_bar:
            status = t(
                "已在第 {bar} 小节前添加 {count} 个空白小节（所有轨道联动，可撤销）",
                bar=before_bar, count=count,
            )
        elif at_bar >= old_bars:
            status = t("已在工程末尾添加 {count} 个空白小节（可撤销）", count=count)
        else:
            status = t(
                "已在第 {bar} 小节后添加 {count} 个空白小节（所有轨道联动，可撤销）",
                bar=at_bar, count=count,
            )
        self._after_song_structure_change(status)
        return True

    def delete_bar_range(self) -> bool:
        rng = self._require_arrange_range()
        if rng is None:
            return False
        start, end = rng
        if not self.project.delete_bars(start, end):
            self._set_status(t("无法删除：至少保留 {min} 个小节", min=MIN_BARS))
            return False
        self._after_song_structure_change(t("已删除第 {start}–{end} 小节（所有轨道联动，可撤销）", start=start + 1, end=end))
        return True

    def move_bar_range_to_playhead(self) -> bool:
        rng = self._require_arrange_range()
        if rng is None:
            return False
        to_bar = self.project.bar_at_beat(self.playhead_beats)
        if rng[0] <= to_bar < rng[1]:
            self._set_status(t("目标位置在当前选区内：请先把播放头移到目标小节"))
            return False
        return self.move_bar_range(rng[0], rng[1], to_bar)

    def move_bar_range(self, start_bar: int, end_bar: int, to_bar: int) -> bool:
        if not self.project.move_bars(start_bar, end_bar, to_bar):
            self._set_status(t("无法移动所选小节"))
            return False
        self._after_song_structure_change(t(
            "已把第 {start}–{end} 小节移动到第 {to} 小节（所有轨道联动，可撤销）",
            start=start_bar + 1, end=end_bar, to=to_bar + 1,
        ))
        return True

    def double_structure(self) -> bool:
        old_bars = self.project.bars
        if not self.project.double_structure():
            self._set_status(t("无法加倍结构：已超过最大小节数（{max} 小节）", max=MAX_BARS))
            return False
        self._after_song_structure_change(t("结构已加倍：{old} → {new} 小节（可撤销）", old=old_bars, new=self.project.bars))
        return True

    def halve_structure(self) -> bool:
        old_bars = self.project.bars
        if not self.project.halve_structure():
            self._set_status(t("当前小节数已经是最小值，无法缩短"))
            return False
        self._after_song_structure_change(t("结构已缩短：{old} → {new} 小节（可撤销）", old=old_bars, new=self.project.bars))
        return True

    # ================================================================== 关闭
    def eventFilter(self, watched, event) -> bool:
        if (
            event.type() == QEvent.Type.MouseButtonPress
            and isinstance(watched, QWidget)
            and watched.window() is self
            and self.bpm_spin.hasFocus()
        ):
            pos = self.bpm_spin.mapFromGlobal(event.globalPosition().toPoint())
            if not self.bpm_spin.rect().contains(pos):
                self.bpm_spin.clearFocus()
                line = self.bpm_spin.lineEdit()
                if line is not None:
                    line.deselect()
        return super().eventFilter(watched, event)

    def closeEvent(self, event) -> None:
        if self._closing:
            event.accept()
            return
        if not self._confirm_discard():
            event.ignore()
            return
        self.shutdown()
        event.accept()

    def shutdown(self) -> None:
        if self._closing:
            return
        self._recording = False
        dlg = getattr(self, "_audio_record_dialog", None)
        if dlg is not None:
            try:
                dlg.stop_recording()
            except Exception:
                pass
        try:
            if self.engine.is_recording:
                self.engine.stop_recording()
        except Exception:
            pass
        self._closing = True
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        thread = self._pack_download_thread
        if thread is not None:
            self._pack_download_cancelled = True
            thread.cancel()
            thread.wait(3000)
        self._close_pack_download_dialog()
        self._render_gen += 1
        self._preview_gen += 1
        self._preview_loading_id = None
        if self._render_cancel is not None:
            self._render_cancel.set()
        self._render_pending = None
        self._play_after_render = False
        self._render_busy = False
        self._render_active_gen = None
        self._playback_cache.clear()
        self._playback_cache_bytes = 0
        self._render_timer.stop()
        self._tick_timer.stop()
        self._autosave_timer.stop()
        self._autosave_debounce.stop()
        self._clear_recovery()
        try:
            self.link_sync.shutdown()
            self.midi_clock.shutdown()
            self.midi_input.stop()
            self._release_all_voices()
        finally:
            try:
                plugins.reset_host()
            except Exception:
                pass
            self.engine.close()
