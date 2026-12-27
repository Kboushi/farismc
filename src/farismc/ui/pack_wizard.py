"""最小扩展包打包向导：把采样音频或 ONNX 语音模型运行库目录打成可分享的 .zip（pack.json v2）。"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QPushButton, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

from .. import voice_packs
from ..i18n import t
from .widgets import ComboBox


class VoicePackWizardDialog(QDialog):
    """选择引擎、填写元信息、添加素材 → 导出 .fmcpkg / .zip。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(t("制作扩展包…"))
        self.setMinimumWidth(520)
        self.result_path: str = ""
        self._auto_slug = True
        self._sample_paths: list[str] = []

        root = QVBoxLayout(self)
        intro = QLabel(t("把采样音频或 ONNX 语音模型目录打包成 .zip，分享给别人后用「导入扩展包…」安装"))
        intro.setWordWrap(True)
        root.addWidget(intro)

        form = QFormLayout()
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(t("例如：我的采样人声"))
        form.addRow(t("名称"), self.name_edit)
        self.id_edit = QLineEdit()
        self.id_edit.setPlaceholderText(t("英文 / 数字 / 短横线，例如 my-voice"))
        form.addRow(t("标识（英文 / 数字 / 短横线）"), self.id_edit)
        self.version_edit = QLineEdit("1.0.0")
        form.addRow(t("版本"), self.version_edit)
        self.desc_edit = QLineEdit()
        form.addRow(t("简介"), self.desc_edit)
        self.vocal_check = QCheckBox(t("人声乐器（可唱歌词）"))
        self.vocal_check.setChecked(True)
        form.addRow("", self.vocal_check)
        root.addLayout(form)

        self.engine_combo = ComboBox()
        self.engine_combo.addItem(t("采样音色（samples）：用现成 WAV 录音做音色，体积小，无需额外运行库"), "samples")
        self.engine_combo.addItem(t("ONNX 语音模型（onnx-tts）：自带 Kokoro 运行库目录，按歌词合成后逐音高演唱"), "onnx-tts")
        root.addWidget(QLabel(t("引擎")))
        root.addWidget(self.engine_combo)

        self.stack = QStackedWidget()
        root.addWidget(self.stack)
        self.stack.addWidget(self._build_samples_page())
        self.stack.addWidget(self._build_onnx_page())
        self.engine_combo.currentIndexChanged.connect(self.stack.setCurrentIndex)
        self.stack.setCurrentIndex(0)

        self.auto_import_check = QCheckBox(t("打包后立即导入"))
        self.auto_import_check.setChecked(True)
        root.addWidget(self.auto_import_check)

        buttons = QDialogButtonBox()
        self.cancel_btn = buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        self.ok_btn = buttons.addButton(t("打包…"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.cancel_btn.setText(t("取消"))
        self.cancel_btn.clicked.connect(self.reject)
        self.ok_btn.clicked.connect(self._on_accept)
        root.addWidget(buttons)

        self.name_edit.textEdited.connect(self._on_name_edited)
        self.id_edit.textEdited.connect(self._on_id_edited)

    # -- pages -------------------------------------------------------------
    def _build_samples_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        hint = QLabel(t("默认把文件名 a/e/i/o/u 作为元音映射；只有一个或其它命名时作为默认采样"))
        hint.setWordWrap(True)
        lay.addWidget(QLabel(t("采样文件")))
        lay.addWidget(hint)
        self.sample_list = QListWidget()
        self.sample_list.setMinimumHeight(110)
        lay.addWidget(self.sample_list)
        row = QHBoxLayout()
        self.add_sample_btn = QPushButton(t("添加音频…"))
        self.remove_sample_btn = QPushButton(t("移除"))
        row.addWidget(self.add_sample_btn)
        row.addWidget(self.remove_sample_btn)
        row.addStretch(1)
        lay.addLayout(row)
        self.add_sample_btn.clicked.connect(self._pick_samples)
        self.remove_sample_btn.clicked.connect(self._remove_samples)
        sform = QFormLayout()
        self.root_spin = QSpinBox()
        self.root_spin.setRange(24, 96)
        self.root_spin.setValue(60)
        sform.addRow(t("根音（采样本身的音高）"), self.root_spin)
        self.loop_check = QCheckBox(t("循环延长长音"))
        self.loop_check.setChecked(True)
        sform.addRow("", self.loop_check)
        lay.addLayout(sform)
        return page

    def _build_onnx_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        hint = QLabel(t("选择包含 kokoro_helper.py / model.onnx / voices.bin 的文件夹"))
        hint.setWordWrap(True)
        lay.addWidget(QLabel(t("运行库目录")))
        lay.addWidget(hint)
        row = QHBoxLayout()
        self.runtime_edit = QLineEdit()
        self.runtime_edit.setPlaceholderText(t("选择包含 kokoro_helper.py / model.onnx / voices.bin 的文件夹"))
        self.browse_btn = QPushButton(t("浏览…"))
        row.addWidget(self.runtime_edit, 1)
        row.addWidget(self.browse_btn)
        lay.addLayout(row)
        self.browse_btn.clicked.connect(self._pick_runtime_dir)
        oform = QFormLayout()
        self.voice_edit = QLineEdit("af_heart")
        oform.addRow(t("默认音色（voice）"), self.voice_edit)
        self.lang_edit = QLineEdit("en-us")
        oform.addRow(t("语言（lang）"), self.lang_edit)
        self.rate_spin = QSpinBox()
        self.rate_spin.setRange(8000, 96000)
        self.rate_spin.setSingleStep(1000)
        self.rate_spin.setValue(24000)
        oform.addRow(t("采样率"), self.rate_spin)
        lay.addLayout(oform)
        return page

    # -- interactions ------------------------------------------------------
    def _effective_id(self) -> str:
        explicit = voice_packs.slugify(self.id_edit.text().strip(), "")
        if explicit:
            return explicit
        name = self.name_edit.text().strip()
        if not name:
            return ""
        slug = voice_packs.slugify(name, "")
        if slug:
            return slug
        return "pack-" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:6]

    def _on_name_edited(self, text: str) -> None:
        if not self._auto_slug:
            return
        slug = voice_packs.slugify(text, "")
        if not slug and text.strip():
            slug = "pack-" + hashlib.sha1(text.strip().encode("utf-8")).hexdigest()[:6]
        self.id_edit.setText(slug)

    def _on_id_edited(self, _text: str) -> None:
        self._auto_slug = False

    def add_sample_files(self, files: list[str]) -> None:
        for path in files:
            if path and path not in self._sample_paths:
                self._sample_paths.append(path)
                self.sample_list.addItem(QListWidgetItem(os.path.basename(path)))

    def _pick_samples(self) -> None:
        files, _flt = QFileDialog.getOpenFileNames(
            self, t("添加音频…"), "", t("音频文件 (*.wav *.mp3 *.flac *.ogg);;所有文件 (*)")
        )
        self.add_sample_files(files)

    def _remove_samples(self) -> None:
        row = self.sample_list.currentRow()
        if 0 <= row < len(self._sample_paths):
            self._sample_paths.pop(row)
            self.sample_list.takeItem(row)

    def _pick_runtime_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, t("选择运行库目录"), self.runtime_edit.text().strip())
        if path:
            self.runtime_edit.setText(path)

    # -- build -------------------------------------------------------------
    def engine_name(self) -> str:
        return str(self.engine_combo.currentData() or "samples")

    def validate(self) -> str:
        """返回错误提示文本；空字符串表示通过。"""
        name = self.name_edit.text().strip()
        if not name:
            return t("请填写扩展包名称")
        if not self._effective_id():
            return t("请填写英文 / 数字 / 短横线形式的标识")
        if self.engine_name() == "samples":
            if not self._sample_paths:
                return t("至少添加一个 WAV 音频文件")
            for p in self._sample_paths:
                if not Path(p).is_file():
                    return t("找不到音频文件：{path}", path=os.path.basename(p))
        else:
            rt = self.runtime_edit.text().strip()
            if not rt or not (Path(rt) / "kokoro_helper.py").is_file():
                return t("请选择包含 kokoro_helper.py 的运行库目录")
        return ""

    def build_pack(self, dest: str | os.PathLike) -> Path:
        """把当前设置写成 zip；校验失败抛 ValueError。"""
        err = self.validate()
        if err:
            raise ValueError(err)
        dest = Path(dest)
        name = self.name_edit.text().strip()
        pid = self._effective_id()
        version = self.version_edit.text().strip() or "1.0.0"
        desc = self.desc_edit.text().strip()
        vocal = self.vocal_check.isChecked()
        if self.engine_name() == "samples":
            mapping: dict[str, str] = {}
            for path in self._sample_paths:
                stem = Path(path).stem.lower()
                key = stem if stem not in mapping else f"{stem}_{len(mapping) + 1}"
                mapping[key] = path
            return voice_packs.create_samples_pack_zip(
                dest, pack_id=pid, name=name, version=version, description=desc,
                samples=mapping, vocal=vocal, root_note=int(self.root_spin.value()),
                loop=self.loop_check.isChecked(),
            )
        return voice_packs.create_onnx_tts_pack_zip(
            dest, pack_id=pid, name=name, version=version, description=desc,
            runtime_dir=self.runtime_edit.text().strip(), voice=self.voice_edit.text().strip() or "af_heart",
            lang=self.lang_edit.text().strip() or "en-us", sample_rate=int(self.rate_spin.value()),
            vocal=vocal,
        )

    def _on_accept(self) -> None:
        err = self.validate()
        if err:
            QMessageBox.warning(self, t("制作扩展包…"), err)
            return
        name = self.name_edit.text().strip()
        pid = self._effective_id()
        path, _flt = QFileDialog.getSaveFileName(
            self, t("保存扩展包"), f"{pid}.fmcpkg", t("FarisMC 扩展包 (*.zip *.fmcpkg)")
        )
        if not path:
            return
        if not path.lower().endswith((".zip", ".fmcpkg")):
            path += ".fmcpkg"
        try:
            out = self.build_pack(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, t("制作扩展包…"), t("打包失败：{error}", error=str(exc)))
            return
        self.result_path = str(out)
        self.accept()
