"""音频分析对话框：音频分离 / 自动扒谱 / 歌词识别（三个标签页，计算在后台线程执行）。"""
from __future__ import annotations

import os
import re
import threading

import numpy as np
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .. import audio_analysis, audio_io
from ..i18n import t
from ..model import AUDIO_KIND, MIDI_MAX, MIDI_MIN, find_audio_clip, instrument_choices
from .widgets import ComboBox


class _SourcePicker(QWidget):
    """源音频选择：工程内已有音频片段 + 通过「浏览…」选择的本地文件。"""

    changed = Signal()

    def __init__(self, project, parent: QWidget | None = None, *, default_dir: str = "") -> None:
        super().__init__(parent)
        self.project = project
        self._default_dir = default_dir or os.path.expanduser("~")
        self._last_file = ""
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.combo = ComboBox()
        self.combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.browse_btn = QPushButton(t("浏览…"))
        self.browse_btn.setAutoDefault(False)
        layout.addWidget(self.combo, 1)
        layout.addWidget(self.browse_btn, 0)
        self.combo.currentIndexChanged.connect(self._on_changed)
        self.browse_btn.clicked.connect(self.browse)
        self.refresh()

    def refresh(self) -> None:
        prev = self.selection()
        self.combo.blockSignals(True)
        self.combo.clear()
        count = 0
        for track in getattr(self.project, "tracks", []):
            if getattr(track, "kind", "") != AUDIO_KIND:
                continue
            for clip in getattr(track, "audio_clips", []):
                label = f"{track.name} · {clip.name or t('音频')}"
                self.combo.addItem(label, ("clip", track.id, clip.id))
                count += 1
        if count == 0:
            self.combo.addItem(t("（工程中没有音频片段）"), None)
        if self._last_file:
            self.combo.addItem(t("文件：{name}", name=os.path.basename(self._last_file)), ("file", self._last_file))
        target = 0
        if prev is not None:
            for idx in range(self.combo.count()):
                if self.combo.itemData(idx) == prev:
                    target = idx
                    break
            else:
                if prev[0] == "file" and self._last_file:
                    target = self.combo.count() - 1
        self.combo.setCurrentIndex(target)
        self.combo.blockSignals(False)

    def _on_changed(self, _index: int) -> None:
        self.changed.emit()

    def browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            t("选择音频文件"),
            self._default_dir,
            t("音频文件 (*.wav *.aif *.aiff *.flac *.mp3);;所有文件 (*)"),
        )
        if path:
            self.select_file(path)

    def select_file(self, path: str, *, emit: bool = True) -> None:
        path = os.path.abspath(str(path))
        self._default_dir = os.path.dirname(path)
        self._last_file = path
        data = ("file", path)
        index = -1
        for idx in range(self.combo.count()):
            if self.combo.itemData(idx) == data:
                index = idx
                break
        if index < 0:
            for idx in range(self.combo.count() - 1, -1, -1):
                d = self.combo.itemData(idx)
                if d is None or (isinstance(d, tuple) and d and d[0] == "file"):
                    self.combo.removeItem(idx)
            self.combo.addItem(t("文件：{name}", name=os.path.basename(path)), data)
            index = self.combo.count() - 1
        self.combo.blockSignals(True)
        self.combo.setCurrentIndex(index)
        self.combo.blockSignals(False)
        if emit:
            self.changed.emit()

    def selection(self) -> tuple | None:
        data = self.combo.currentData()
        if isinstance(data, tuple) and data and data[0] in ("clip", "file"):
            return data
        return None


class _Bridge(QObject):
    finished = Signal(str, int, object)
    failed = Signal(str, int, str)


class AudioAnalysisDialog(QDialog):
    """「音频分析」对话框：分离 / 扒谱 / 歌词识别。sync=True 时同步执行（供测试使用）。"""

    def __init__(
        self,
        project,
        parent: QWidget | None = None,
        *,
        current_track=None,
        playhead_beat: float = 0.0,
        apply_stems=None,
        apply_notes=None,
        apply_lyrics=None,
        default_dir: str = "",
        sync: bool = False,
    ) -> None:
        super().__init__(parent)
        self.project = project
        self._apply_stems_cb = apply_stems
        self._apply_notes_cb = apply_notes
        self._apply_lyrics_cb = apply_lyrics
        self._current_track = current_track
        self._playhead_beat = max(0.0, float(playhead_beat or 0.0))
        self._default_dir = default_dir or os.path.expanduser("~")
        self._sync = bool(sync)
        self._tokens: dict[str, int] = {}
        self._pending: dict[tuple[str, int], tuple] = {}
        self._sep_result: dict | None = None
        self._tr_result: dict | None = None
        self._ly_result: dict | None = None
        self._sep_source_name = ""
        self._tr_source_name = ""
        self._ly_source_name = ""
        self._bridge = _Bridge(self)
        self._bridge.finished.connect(self._on_task_finished)
        self._bridge.failed.connect(self._on_task_failed)

        self.setWindowTitle(t("音频分析"))
        self.resize(640, 560)
        root = QVBoxLayout(self)
        self.tabs = QTabWidget(self)
        self.tabs.addTab(self._build_separation_tab(), t("音频分离"))
        self.tabs.addTab(self._build_transcription_tab(), t("自动扒谱"))
        self.tabs.addTab(self._build_lyrics_tab(), t("歌词识别"))
        root.addWidget(self.tabs, 1)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        self.close_btn = QPushButton(t("关闭"))
        self.close_btn.setAutoDefault(False)
        self.close_btn.clicked.connect(self.reject)
        bottom.addWidget(self.close_btn)
        root.addLayout(bottom)

    # ------------------------------------------------------------------ 布局辅助
    @staticmethod
    def _labeled_row(label_text: str, *widgets: QWidget) -> QHBoxLayout:
        row = QHBoxLayout()
        label = QLabel(label_text)
        label.setMinimumWidth(92)
        row.addWidget(label)
        for idx, widget in enumerate(widgets):
            row.addWidget(widget, 1 if idx == 0 else 0)
        return row

    @staticmethod
    def _make_quantize_combo() -> ComboBox:
        combo = ComboBox()
        for label, value in (
            (t("1/16 音符（推荐）"), 0.25),
            (t("1/8 音符"), 0.5),
            (t("1/4 音符"), 1.0),
            (t("不量化"), 0.0),
        ):
            combo.addItem(label, value)
        return combo

    def _make_sensitivity_row(self, on_change) -> tuple[QHBoxLayout, QSlider]:
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(0, 100)
        slider.setValue(50)
        value_label = QLabel("50%")
        value_label.setMinimumWidth(42)

        def _changed(value: int) -> None:
            value_label.setText(f"{int(value)}%")
            on_change()

        slider.valueChanged.connect(_changed)
        return self._labeled_row(t("灵敏度"), slider, value_label), slider

    # ------------------------------------------------------------------ 音频分离
    def _build_separation_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.sep_source = _SourcePicker(self.project, page, default_dir=self._default_dir)
        self.sep_source.changed.connect(lambda _=None: self._invalidate("sep"))
        layout.addLayout(self._labeled_row(t("源音频"), self.sep_source))

        self.sep_mode = ComboBox()
        self.sep_mode.addItem(t("人声 + 伴奏（2 轨）"), "2")
        self.sep_mode.addItem(t("人声 / 鼓 / 贝斯 / 其他（4 轨）"), "4")
        self.sep_mode.currentIndexChanged.connect(lambda _i=0: self._invalidate("sep"))
        layout.addLayout(self._labeled_row(t("分离模式"), self.sep_mode))

        self.sep_add_project = QCheckBox(t("添加到工程为新音频轨"))
        self.sep_add_project.setChecked(True)
        layout.addWidget(self.sep_add_project)

        export_row = QHBoxLayout()
        self.sep_export = QCheckBox(t("同时导出 WAV 到文件夹"))
        self.sep_export.toggled.connect(self._on_sep_export_toggled)
        export_row.addWidget(self.sep_export)
        self.sep_export_dir = QLineEdit()
        self.sep_export_dir.setPlaceholderText(t("选择导出文件夹"))
        self.sep_export_dir.setEnabled(False)
        export_row.addWidget(self.sep_export_dir, 1)
        self.sep_export_btn = QPushButton(t("浏览…"))
        self.sep_export_btn.setAutoDefault(False)
        self.sep_export_btn.setEnabled(False)
        self.sep_export_btn.clicked.connect(self._browse_sep_export_dir)
        export_row.addWidget(self.sep_export_btn)
        layout.addLayout(export_row)

        buttons = QHBoxLayout()
        self.sep_run_btn = QPushButton(t("开始分离"))
        self.sep_run_btn.clicked.connect(self.run_separation)
        self.sep_apply_btn = QPushButton(t("应用分离结果"))
        self.sep_apply_btn.setAutoDefault(False)
        self.sep_apply_btn.setEnabled(False)
        self.sep_apply_btn.clicked.connect(self.apply_separation)
        buttons.addWidget(self.sep_run_btn)
        buttons.addWidget(self.sep_apply_btn)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        self.sep_status = QLabel(t("选择音频片段或文件，然后点击「开始分离」"))
        self.sep_status.setWordWrap(True)
        layout.addWidget(self.sep_status)
        layout.addStretch(1)
        return page

    def _on_sep_export_toggled(self, checked: bool) -> None:
        self.sep_export_dir.setEnabled(bool(checked))
        self.sep_export_btn.setEnabled(bool(checked))

    def _browse_sep_export_dir(self) -> None:
        start = self.sep_export_dir.text().strip() or self._default_dir
        folder = QFileDialog.getExistingDirectory(self, t("选择导出文件夹"), start)
        if folder:
            self.sep_export_dir.setText(folder)

    def _invalidate(self, key: str) -> None:
        self._tokens[key] = self._tokens.get(key, 0) + 1
        had_result = False
        if key == "sep":
            had_result = self._sep_result is not None
            self._sep_result = None
            self.sep_apply_btn.setEnabled(False)
            status = self.sep_status
        elif key == "tr":
            had_result = self._tr_result is not None
            self._tr_result = None
            self.tr_apply_btn.setEnabled(False)
            status = self.tr_status
        elif key == "ly":
            had_result = self._ly_result is not None
            self._ly_result = None
            self.ly_apply_btn.setEnabled(False)
            self.ly_lrc_btn.setEnabled(False)
            status = self.ly_status
        else:
            return
        if had_result:
            self._set_status(status, t("参数已更改，请重新分析"))

    def _load_selection(self, sel: tuple):
        if sel[0] == "file":
            path = str(sel[1])
            try:
                audio, sr = audio_io.load_audio(path)
            except Exception as exc:
                raise ValueError(t("无法读取音频文件：{error}", error=exc)) from None
            name = os.path.splitext(os.path.basename(path))[0] or t("音频")
            return np.asarray(audio, dtype=np.float32), int(sr), 0.0, name
        if len(sel) >= 3:
            track_id, clip_id = sel[1], sel[2]
            track = next(
                (tr for tr in getattr(self.project, "tracks", [])
                 if getattr(tr, "id", "") == track_id and getattr(tr, "kind", "") == AUDIO_KIND),
                None,
            )
            clip = find_audio_clip(track, clip_id) if track is not None else None
            if clip is None:
                raise ValueError(t("没有可用的音频片段"))
            audio, sr, start_beat = audio_analysis.clip_audio(self.project, clip)
            return audio, sr, start_beat, clip.name or t("音频")
        raise ValueError(t("请先选择音频片段或文件"))

    def run_separation(self) -> None:
        sel = self.sep_source.selection()
        if sel is None:
            self._set_status(self.sep_status, t("请先选择音频片段或文件"))
            return
        mode = str(self.sep_mode.currentData() or "2")
        self.sep_run_btn.setEnabled(False)
        self.sep_apply_btn.setEnabled(False)
        self._set_status(self.sep_status, t("分析中…请稍候"))

        def work():
            audio, sr, start_beat, name = self._load_selection(sel)
            stems = audio_analysis.separate_stems(audio, sr, mode)
            if not stems:
                raise ValueError(t("没有可用的分离结果"))
            return {"stems": stems, "sr": sr, "start_beat": start_beat, "name": name, "mode": mode}

        self._run_async("sep", work, self._on_separation_done, on_error=self._on_separation_error)

    def _on_separation_done(self, payload: dict) -> None:
        self._sep_result = payload
        self._sep_source_name = payload["name"]
        self.sep_run_btn.setEnabled(True)
        sr = int(payload["sr"])
        details = []
        for key, stem in payload["stems"].items():
            peak = float(np.max(np.abs(stem))) if len(stem) else 0.0
            db = 20.0 * np.log10(max(peak, 1e-6))
            details.append(f"{t(audio_analysis.STEM_LABELS.get(key, key))} {db:.1f} dB")
        first = next(iter(payload["stems"].values()), None)
        duration = audio_analysis.duration_seconds(first, sr) if first is not None else 0.0
        self._set_status(
            self.sep_status,
            t("分离完成：{details} · 时长 {seconds:.1f} 秒", details=" · ".join(details), seconds=duration),
        )
        self.sep_apply_btn.setEnabled(True)

    def _on_separation_error(self, message: str) -> None:
        self.sep_run_btn.setEnabled(True)
        self.sep_apply_btn.setEnabled(False)
        self._set_status(self.sep_status, t("失败：{error}", error=message))

    def apply_separation(self) -> None:
        payload = self._sep_result
        if payload is None:
            self._set_status(self.sep_status, t("没有可用的分离结果"))
            return
        add_project = bool(self.sep_add_project.isChecked())
        export = bool(self.sep_export.isChecked())
        export_dir = self.sep_export_dir.text().strip()
        if not add_project and not export:
            self._set_status(self.sep_status, t("请勾选添加到工程或导出 WAV"))
            return
        if export and not export_dir:
            self._set_status(self.sep_status, t("请选择导出文件夹"))
            return
        try:
            if add_project and self._apply_stems_cb is not None:
                msg = self._apply_stems_cb(
                    payload["stems"], payload["sr"], payload["start_beat"], self._sep_source_name,
                    export_dir if export else "",
                )
                if not msg:
                    msg = t("已添加到工程（可撤销）")
            else:
                os.makedirs(export_dir, exist_ok=True)
                safe = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", self._sep_source_name or "audio").strip()[:50] or "audio"
                for key, stem in payload["stems"].items():
                    audio_analysis.write_stem_wav(os.path.join(export_dir, f"{safe}-{key}.wav"), stem, payload["sr"])
                msg = t(
                    "已导出 {count} 个 WAV 文件到 {dir}",
                    count=len(payload["stems"]),
                    dir=os.path.basename(export_dir.rstrip(os.sep)) or export_dir,
                )
        except Exception as exc:
            self._set_status(self.sep_status, t("失败：{error}", error=str(exc)))
            return
        self._sep_result = None
        self.sep_apply_btn.setEnabled(False)
        self._set_status(self.sep_status, msg)

    # ------------------------------------------------------------------ 自动扒谱
    def _build_transcription_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.tr_source = _SourcePicker(self.project, page, default_dir=self._default_dir)
        self.tr_source.changed.connect(lambda _=None: self._invalidate("tr"))
        layout.addLayout(self._labeled_row(t("源音频"), self.tr_source))

        self.tr_kind = ComboBox()
        self.tr_kind.addItem(t("旋律 → 旋律轨"), "melody")
        self.tr_kind.addItem(t("鼓点 → 鼓轨"), "drum")
        self.tr_kind.currentIndexChanged.connect(lambda _i=0: self._on_tr_kind_changed())
        layout.addLayout(self._labeled_row(t("扒谱类型"), self.tr_kind))

        self.tr_isolate = QCheckBox(t("先分离人声"))
        self.tr_isolate.setChecked(True)
        self.tr_isolate.toggled.connect(lambda _c=True: self._invalidate("tr"))
        layout.addWidget(self.tr_isolate)

        self.tr_instrument = ComboBox()
        for key, label in instrument_choices():
            self.tr_instrument.addItem(t(label), key)
        default_idx = self.tr_instrument.findData("piano")
        if default_idx >= 0:
            self.tr_instrument.setCurrentIndex(default_idx)
        self.tr_instrument.currentIndexChanged.connect(lambda _i=0: self._invalidate("tr"))
        self.tr_instrument_label = QLabel(t("乐器"))
        self.tr_instrument_label.setMinimumWidth(92)
        inst_row = QHBoxLayout()
        inst_row.addWidget(self.tr_instrument_label)
        inst_row.addWidget(self.tr_instrument, 1)
        layout.addLayout(inst_row)

        self.tr_quantize = self._make_quantize_combo()
        self.tr_quantize.currentIndexChanged.connect(lambda _i=0: self._invalidate("tr"))
        layout.addLayout(self._labeled_row(t("量化"), self.tr_quantize))

        sens_row, self.tr_sens = self._make_sensitivity_row(lambda: self._invalidate("tr"))
        layout.addLayout(sens_row)

        self.tr_min = QSpinBox()
        self.tr_min.setRange(MIDI_MIN, MIDI_MAX)
        self.tr_min.setValue(MIDI_MIN)
        self.tr_min.valueChanged.connect(lambda _v=0: self._on_tr_pitch_changed())
        self.tr_max = QSpinBox()
        self.tr_max.setRange(MIDI_MIN, MIDI_MAX)
        self.tr_max.setValue(MIDI_MAX)
        self.tr_max.valueChanged.connect(lambda _v=0: self._on_tr_pitch_changed())
        self.tr_pitch_label = QLabel(t("音域"))
        self.tr_pitch_label.setMinimumWidth(92)
        self.tr_min_label = QLabel(t("最低音高"))
        self.tr_max_label = QLabel(t("最高音高"))
        pitch_row = QHBoxLayout()
        pitch_row.addWidget(self.tr_pitch_label)
        pitch_row.addWidget(self.tr_min_label)
        pitch_row.addWidget(self.tr_min)
        pitch_row.addSpacing(10)
        pitch_row.addWidget(self.tr_max_label)
        pitch_row.addWidget(self.tr_max)
        pitch_row.addStretch(1)
        layout.addLayout(pitch_row)

        buttons = QHBoxLayout()
        self.tr_run_btn = QPushButton(t("开始扒谱"))
        self.tr_run_btn.clicked.connect(self.run_transcription)
        self.tr_apply_btn = QPushButton(t("应用为轨道"))
        self.tr_apply_btn.setAutoDefault(False)
        self.tr_apply_btn.setEnabled(False)
        self.tr_apply_btn.clicked.connect(self.apply_transcription)
        buttons.addWidget(self.tr_run_btn)
        buttons.addWidget(self.tr_apply_btn)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        self.tr_status = QLabel(t("选择音频片段或文件，然后点击「开始扒谱」"))
        self.tr_status.setWordWrap(True)
        layout.addWidget(self.tr_status)
        layout.addStretch(1)
        return page

    def _on_tr_kind_changed(self) -> None:
        drum = str(self.tr_kind.currentData() or "melody") == "drum"
        self.tr_isolate.setText(t("先分离鼓（处理混音时推荐）") if drum else t("先分离人声"))
        self.tr_instrument.setEnabled(not drum)
        self.tr_instrument_label.setEnabled(not drum)
        self.tr_min.setEnabled(not drum)
        self.tr_max.setEnabled(not drum)
        self.tr_min_label.setEnabled(not drum)
        self.tr_max_label.setEnabled(not drum)
        self.tr_pitch_label.setEnabled(not drum)
        self._invalidate("tr")

    def _on_tr_pitch_changed(self) -> None:
        if self.tr_min.value() > self.tr_max.value():
            sender = self.sender()
            if sender is self.tr_min:
                self.tr_max.blockSignals(True)
                self.tr_max.setValue(self.tr_min.value())
                self.tr_max.blockSignals(False)
            else:
                self.tr_min.blockSignals(True)
                self.tr_min.setValue(self.tr_max.value())
                self.tr_min.blockSignals(False)
        self._invalidate("tr")

    def run_transcription(self) -> None:
        sel = self.tr_source.selection()
        if sel is None:
            self._set_status(self.tr_status, t("请先选择音频片段或文件"))
            return
        kind = str(self.tr_kind.currentData() or "melody")
        isolate = bool(self.tr_isolate.isChecked())
        quantize = float(self.tr_quantize.currentData() or 0.0)
        sensitivity = float(self.tr_sens.value()) / 100.0
        instrument = str(self.tr_instrument.currentData() or "piano")
        min_pitch = int(self.tr_min.value())
        max_pitch = int(self.tr_max.value())
        self.tr_run_btn.setEnabled(False)
        self.tr_apply_btn.setEnabled(False)
        self._set_status(self.tr_status, t("分析中…请稍候"))

        def work():
            audio, sr, start_beat, name = self._load_selection(sel)
            bpm = max(1.0, float(self.project.bpm_at_beat(start_beat)))
            if kind == "drum":
                if isolate:
                    audio = audio_analysis.separate_drums(audio, sr)
                result = audio_analysis.transcribe_drums(
                    audio, sr, bpm=bpm, start_beat=start_beat, quantize=quantize, sensitivity=sensitivity,
                )
            else:
                if isolate:
                    audio = audio_analysis.separate_stems(audio, sr, "2")["vocals"]
                result = audio_analysis.transcribe_melody(
                    audio, sr, bpm=bpm, start_beat=start_beat, quantize=quantize,
                    min_pitch=min_pitch, max_pitch=max_pitch, sensitivity=sensitivity,
                )
            return {"result": result, "kind": kind, "name": name, "instrument": instrument}

        self._run_async("tr", work, self._on_transcription_done, on_error=self._on_transcription_error)

    def _on_transcription_done(self, payload: dict) -> None:
        result = payload["result"]
        self._tr_result = payload
        self._tr_source_name = payload["name"]
        self.tr_run_btn.setEnabled(True)
        if result.kind == "drum":
            if not result.notes:
                self._tr_result = None
                self._set_status(self.tr_status, t("未识别到鼓点，可尝试提高灵敏度或先分离鼓"))
                return
            self._set_status(self.tr_status, t("识别到 {count} 个鼓点", count=len(result.notes)))
            self.tr_apply_btn.setEnabled(True)
            return
        if not result.notes:
            self._tr_result = None
            self._set_status(self.tr_status, t("未识别到音符，可尝试提高灵敏度或先分离人声"))
            return
        low = min(int(n.pitch) for n in result.notes)
        high = max(int(n.pitch) for n in result.notes)
        if result.key_tonic >= 0 and result.key_mode:
            mode_label = t("大调") if result.key_mode == "major" else t("小调")
            key = f"{audio_analysis.KEY_NAMES[result.key_tonic % 12]} {mode_label}"
        else:
            key = "—"
        self._set_status(
            self.tr_status,
            t(
                "识别到 {count} 个音符 · 音域 {low}–{high} · 估计调性 {key}",
                count=len(result.notes), low=low, high=high, key=key,
            ),
        )
        self.tr_apply_btn.setEnabled(True)

    def _on_transcription_error(self, message: str) -> None:
        self.tr_run_btn.setEnabled(True)
        self.tr_apply_btn.setEnabled(False)
        self._set_status(self.tr_status, t("失败：{error}", error=message))

    def apply_transcription(self) -> None:
        payload = self._tr_result
        if payload is None:
            self._set_status(self.tr_status, t("没有识别到音符"))
            return
        result = payload["result"]
        kind = payload["kind"]
        name = self._tr_source_name
        if kind == "drum":
            track_name = t("{name} 鼓点", name=name)
            instrument = "piano"
        else:
            track_name = t("{name} 扒谱", name=name)
            instrument = payload.get("instrument") or "piano"
        if self._apply_notes_cb is None:
            self._set_status(self.tr_status, t("没有识别到音符"))
            return
        try:
            self._apply_notes_cb(result.notes, kind=kind, name=track_name, instrument=instrument)
        except Exception as exc:
            self._set_status(self.tr_status, t("失败：{error}", error=str(exc)))
            return
        self._tr_result = None
        self.tr_apply_btn.setEnabled(False)
        self._set_status(self.tr_status, t("已添加到工程（可撤销）"))

    # ------------------------------------------------------------------ 歌词识别
    def _build_lyrics_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.ly_source = _SourcePicker(self.project, page, default_dir=self._default_dir)
        self.ly_source.changed.connect(lambda _=None: self._invalidate("ly"))
        layout.addLayout(self._labeled_row(t("源音频"), self.ly_source))

        self.ly_isolate = QCheckBox(t("先分离人声（推荐用于混音）"))
        self.ly_isolate.setChecked(True)
        self.ly_isolate.toggled.connect(lambda _c=True: self._invalidate("ly"))
        layout.addWidget(self.ly_isolate)

        self.ly_quantize = self._make_quantize_combo()
        self.ly_quantize.currentIndexChanged.connect(lambda _i=0: self._invalidate("ly"))
        layout.addLayout(self._labeled_row(t("量化"), self.ly_quantize))

        sens_row, self.ly_sens = self._make_sensitivity_row(lambda: self._invalidate("ly"))
        layout.addLayout(sens_row)

        hint = QLabel(t("离线引擎只识别人声的音节切分与元音（a / e / i / o / u），生成可演唱的元音歌词，可在「编辑歌词…」中改成正式歌词。"))
        hint.setWordWrap(True)
        hint.setProperty("muted", True)
        layout.addWidget(hint)

        self.ly_target = ComboBox()
        self.ly_target.addItem(t("新建人声轨（旋律 + 元音歌词）"), "new")
        track = self._current_track
        track_ok = bool(
            track is not None
            and getattr(track, "kind", "") == "melody"
            and track in getattr(self.project, "tracks", [])
            and getattr(track, "notes", None)
        )
        if track_ok:
            self.ly_target.addItem(t("写入当前旋律轨"), "track")
        self.ly_target.currentIndexChanged.connect(lambda _i=0: self._invalidate("ly"))
        layout.addLayout(self._labeled_row(t("目标"), self.ly_target))

        buttons = QHBoxLayout()
        self.ly_run_btn = QPushButton(t("开始识别"))
        self.ly_run_btn.clicked.connect(self.run_lyrics)
        self.ly_apply_btn = QPushButton(t("应用歌词"))
        self.ly_apply_btn.setAutoDefault(False)
        self.ly_apply_btn.setEnabled(False)
        self.ly_apply_btn.clicked.connect(self.apply_lyrics)
        self.ly_lrc_btn = QPushButton(t("导出 LRC…"))
        self.ly_lrc_btn.setAutoDefault(False)
        self.ly_lrc_btn.setEnabled(False)
        self.ly_lrc_btn.clicked.connect(lambda: self.export_lrc())
        buttons.addWidget(self.ly_run_btn)
        buttons.addWidget(self.ly_apply_btn)
        buttons.addWidget(self.ly_lrc_btn)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        self.ly_status = QLabel(t("选择音频片段或文件，然后点击「开始识别」"))
        self.ly_status.setWordWrap(True)
        layout.addWidget(self.ly_status)
        layout.addStretch(1)
        return page

    def run_lyrics(self) -> None:
        sel = self.ly_source.selection()
        if sel is None:
            self._set_status(self.ly_status, t("请先选择音频片段或文件"))
            return
        isolate = bool(self.ly_isolate.isChecked())
        quantize = float(self.ly_quantize.currentData() or 0.0)
        sensitivity = float(self.ly_sens.value()) / 100.0
        self.ly_run_btn.setEnabled(False)
        self.ly_apply_btn.setEnabled(False)
        self.ly_lrc_btn.setEnabled(False)
        self._set_status(self.ly_status, t("分析中…请稍候"))

        def work():
            audio, sr, start_beat, name = self._load_selection(sel)
            bpm = max(1.0, float(self.project.bpm_at_beat(start_beat)))
            if isolate:
                audio = audio_analysis.separate_stems(audio, sr, "2")["vocals"]
            result = audio_analysis.transcribe_lyrics(
                audio, sr, bpm=bpm, start_beat=start_beat, quantize=quantize, sensitivity=sensitivity,
            )
            return {"result": result, "start_beat": start_beat, "bpm": bpm, "name": name}

        self._run_async("ly", work, self._on_lyrics_done, on_error=self._on_lyrics_error)

    def _on_lyrics_done(self, payload: dict) -> None:
        result = payload["result"]
        self._ly_result = payload
        self._ly_source_name = payload["name"]
        self.ly_run_btn.setEnabled(True)
        if not result.syllables:
            self._ly_result = None
            self._set_status(self.ly_status, t("未识别到人声音节，可尝试提高灵敏度或先分离人声"))
            return
        tokens = [str(s.token) for s in result.syllables]
        preview = " ".join(tokens[:16]) + ("…" if len(tokens) > 16 else "")
        self._set_status(self.ly_status, t("识别到 {count} 个音节：{preview}", count=len(tokens), preview=preview))
        self.ly_apply_btn.setEnabled(True)
        self.ly_lrc_btn.setEnabled(True)

    def _on_lyrics_error(self, message: str) -> None:
        self.ly_run_btn.setEnabled(True)
        self.ly_apply_btn.setEnabled(False)
        self.ly_lrc_btn.setEnabled(False)
        self._set_status(self.ly_status, t("失败：{error}", error=message))

    def apply_lyrics(self) -> None:
        payload = self._ly_result
        if payload is None:
            self._set_status(self.ly_status, t("没有识别到歌词音节"))
            return
        mode = str(self.ly_target.currentData() or "new")
        if self._apply_lyrics_cb is None:
            self._set_status(self.ly_status, t("没有识别到歌词音节"))
            return
        try:
            if mode == "track":
                self._apply_lyrics_cb(payload["result"].syllables, mode="track", target=self._current_track)
            else:
                self._apply_lyrics_cb(
                    payload["result"].syllables, mode="new_track", target=None, name=t("人声歌词"),
                )
        except Exception as exc:
            self._set_status(self.ly_status, t("失败：{error}", error=str(exc)))
            return
        self._ly_result = None
        self.ly_apply_btn.setEnabled(False)
        self.ly_lrc_btn.setEnabled(False)
        self._set_status(self.ly_status, t("已添加到工程（可撤销）"))

    def export_lrc(self, path: str | None = None) -> bool:
        payload = self._ly_result
        if payload is None:
            self._set_status(self.ly_status, t("没有识别到歌词音节"))
            return False
        if not path:
            suggested = os.path.join(self._default_dir, f"{self._ly_source_name or 'lyrics'}.lrc")
            path, _ = QFileDialog.getSaveFileName(
                self, t("导出 LRC 歌词"), suggested, t("LRC 歌词 (*.lrc);;所有文件 (*)"),
            )
            if not path:
                return False
        if not str(path).lower().endswith(".lrc"):
            path = f"{path}.lrc"
        try:
            text = audio_analysis.syllables_to_lrc(payload["result"].syllables, self.project)
            with open(str(path), "w", encoding="utf-8") as fh:
                fh.write(text)
        except Exception as exc:
            self._set_status(self.ly_status, t("失败：{error}", error=str(exc)))
            return False
        self._default_dir = os.path.dirname(os.path.abspath(str(path)))
        self._set_status(self.ly_status, t("已导出 LRC：{name}", name=os.path.basename(str(path))))
        return True

    # ------------------------------------------------------------------ 通用
    def set_tab(self, index: int) -> None:
        self.tabs.setCurrentIndex(max(0, min(self.tabs.count() - 1, int(index))))

    @staticmethod
    def _set_status(label: QLabel, text: str) -> None:
        label.setText(str(text))

    def _run_async(self, key: str, fn, on_ok, on_error=None) -> None:
        token = self._tokens.get(key, 0) + 1
        self._tokens[key] = token
        if self._sync:
            try:
                value = fn()
            except Exception as exc:
                self._apply_task_error(key, token, str(exc), on_error)
                return
            self._apply_task_ok(key, token, value, on_ok)
            return
        self._pending[(key, token)] = (on_ok, on_error)

        def worker() -> None:
            try:
                value = fn()
            except Exception as exc:
                try:
                    self._bridge.failed.emit(key, token, str(exc))
                except RuntimeError:
                    pass
                return
            try:
                self._bridge.finished.emit(key, token, value)
            except RuntimeError:
                pass

        threading.Thread(target=worker, name=f"farismc-audio-{key}", daemon=True).start()

    def _apply_task_ok(self, key: str, token: int, value, on_ok) -> None:
        if self._tokens.get(key) != token:
            return
        if on_ok is not None:
            on_ok(value)

    def _apply_task_error(self, key: str, token: int, message: str, on_error) -> None:
        if self._tokens.get(key) != token:
            return
        if on_error is not None:
            on_error(message)

    def _discard_stale_task(self, key: str) -> None:
        if any(k == key for k, _token in self._pending):
            return
        message = t("参数已更改，请重新分析")
        if key == "sep":
            self.sep_run_btn.setEnabled(True)
            self._set_status(self.sep_status, message)
        elif key == "tr":
            self.tr_run_btn.setEnabled(True)
            self._set_status(self.tr_status, message)
        elif key == "ly":
            self.ly_run_btn.setEnabled(True)
            self._set_status(self.ly_status, message)

    def _on_task_finished(self, key: str, token: int, value) -> None:
        pending = self._pending.pop((key, token), None)
        if pending is None:
            return
        if self._tokens.get(key) != token:
            self._discard_stale_task(key)
            return
        self._apply_task_ok(key, token, value, pending[0])

    def _on_task_failed(self, key: str, token: int, message: str) -> None:
        pending = self._pending.pop((key, token), None)
        if pending is None:
            return
        if self._tokens.get(key) != token:
            self._discard_stale_task(key)
            return
        self._apply_task_error(key, token, message, pending[1])
