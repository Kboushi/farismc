"""DAWproject 1.0 工程导出（v1.0 FR-X5）。

生成 DAWproject 开放格式 zip 包：
  project.xml  —— 应用信息 / 速度与拍号 / 结构（轨道与通道）/ 编排（音符片段、音频片段、段落标记）
  metadata.xml —— 工程元数据（标题等）
  audio/…      —— 音频轨引用的音频文件（随包内嵌）
DAWproject 1.0 规范：https://github.com/bitwig/dawproject
"""
from __future__ import annotations

import logging
import math
import os
import tempfile
import wave
import zipfile
import xml.etree.ElementTree as ET

from . import APP_NAME, VERSION
from . import audio_io
from .i18n import t
from .midi import sanitize_filename
from .model import AUDIO_KIND, Project, audio_clip_source_bounds, effective_notes

log = logging.getLogger("farismc.dawproject")

DAWPROJECT_VERSION = "1.0"
MASTER_CHANNEL_ID = "master_channel"
_ZIP_DATE = (1980, 1, 1, 0, 0, 0)


def _num(value: float, digits: int = 6) -> str:
    return f"{float(value):.{digits}f}"


def _xml_text(root: ET.Element, *, indent: bool = True) -> str:
    if indent:
        ET.indent(root, space="  ")
    body = ET.tostring(root, encoding="unicode")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + body + "\n"


def _audio_info(path: str, fallback_duration: float) -> tuple[int, int, float]:
    """返回音频文件的 (声道数, 采样率, 时长秒)；无法解析时退回片段记录的时长。"""
    if path.lower().endswith(".wav"):
        try:
            with wave.open(path, "rb") as wf:
                channels = wf.getnchannels()
                rate = wf.getframerate()
                frames = wf.getnframes()
                if rate > 0:
                    return max(1, channels), rate, frames / float(rate)
        except Exception:
            pass
    try:
        audio, rate = audio_io.load_audio(path)
        channels = int(audio.shape[1]) if getattr(audio, "ndim", 1) == 2 else 1
        if rate > 0 and len(audio) > 0:
            return max(1, channels), int(rate), len(audio) / float(rate)
    except Exception:
        pass
    return 2, 44100, max(0.0, float(fallback_duration))


def _track_content_type(track) -> str:
    types: list[str] = []
    if track.kind == AUDIO_KIND and track.audio_clips:
        types.append("audio")
    if track.kind != AUDIO_KIND or track.notes:
        types.append("notes")
    return " ".join(types) or "notes"


def _has_audio_clips(track) -> bool:
    return track.kind == AUDIO_KIND and bool(track.audio_clips)


def project_xml(project: Project, clip_files: dict[str, str] | None = None) -> str:
    """生成 project.xml 文本。clip_files 为音频片段 id -> 包内音频路径（缺失的音频片段不写入）。"""
    clip_files = clip_files or {}
    root = ET.Element("Project", {"version": DAWPROJECT_VERSION})
    ET.SubElement(root, "Application", {"name": APP_NAME, "version": VERSION})

    transport = ET.SubElement(root, "Transport")
    ET.SubElement(transport, "Tempo", {
        "max": "999",
        "min": "20",
        "unit": "bpm",
        "value": f"{float(project.bpm):g}",
        "id": "tempo",
        "name": "Tempo",
    })
    ts = list(project.time_signature) if project.time_signature else [4, 4]
    ET.SubElement(transport, "TimeSignature", {
        "denominator": str(max(1, int(ts[1]))),
        "numerator": str(max(1, int(ts[0]))),
        "id": "timesig",
        "name": "Time Signature",
    })

    structure = ET.SubElement(root, "Structure")
    for index, track in enumerate(project.tracks, start=1):
        tid = f"track{index}"
        te = ET.SubElement(structure, "Track", {
            "contentType": _track_content_type(track),
            "loaded": "true",
            "id": tid,
            "name": track.name or f"Track {index}",
        })
        ch = ET.SubElement(te, "Channel", {
            "audioChannels": "2",
            "destination": MASTER_CHANNEL_ID,
            "role": "regular",
            "solo": "true" if track.solo else "false",
            "id": f"channel_{tid}",
        })
        ET.SubElement(ch, "Mute", {
            "value": "true" if track.mute else "false",
            "id": f"mute_{tid}",
            "name": "Mute",
        })
        ET.SubElement(ch, "Pan", {
            "max": "1.0",
            "min": "-1.0",
            "unit": "normalized",
            "value": _num(max(-1.0, min(1.0, float(track.pan))), 4),
            "id": f"pan_{tid}",
            "name": "Pan",
        })
        ET.SubElement(ch, "Volume", {
            "max": "1.5",
            "min": "0.0",
            "unit": "linear",
            "value": _num(max(0.0, float(track.volume)), 4),
            "id": f"volume_{tid}",
            "name": "Volume",
        })
    master = ET.SubElement(structure, "Track", {
        "contentType": "audio notes",
        "loaded": "true",
        "id": "master",
        "name": "Master",
    })
    mch = ET.SubElement(master, "Channel", {
        "audioChannels": "2",
        "destination": MASTER_CHANNEL_ID,
        "role": "master",
        "solo": "false",
        "id": MASTER_CHANNEL_ID,
    })
    ET.SubElement(mch, "Mute", {"value": "false", "id": "mute_master", "name": "Mute"})
    ET.SubElement(mch, "Pan", {
        "max": "1.0", "min": "-1.0", "unit": "normalized", "value": "0.0000",
        "id": "pan_master", "name": "Pan",
    })
    ET.SubElement(mch, "Volume", {
        "max": "1.5", "min": "0.0", "unit": "linear",
        "value": _num(max(0.0, float(project.master_volume)), 4),
        "id": "volume_master", "name": "Volume",
    })

    arrangement = ET.SubElement(root, "Arrangement", {"id": "arrangement"})
    lanes = ET.SubElement(arrangement, "Lanes", {"timeUnit": "beats", "id": "lanes"})
    for index, track in enumerate(project.tracks, start=1):
        tid = f"track{index}"
        track_lanes = ET.SubElement(lanes, "Lanes", {"track": tid, "id": f"lanes_{tid}"})
        clips_el = ET.SubElement(track_lanes, "Clips", {"id": f"clips_{tid}"})
        if _has_audio_clips(track):
            for ci, clip in enumerate(track.audio_clips):
                zip_path = clip_files.get(clip.id)
                if not zip_path:
                    continue
                abs_path = project.audio_clip_abs_path(clip)
                channels, rate, duration = _audio_info(abs_path, clip.duration)
                cid = f"clip_{tid}_{ci}"
                length = max(0.01, float(clip.length))
                start = max(0.0, float(clip.start))
                bpm = project.bpm_at_beat(start)
                # 原音频秒数映射：offset + 片段实际消耗的源秒数（含 stretch / follow_bpm，截断到文件时长）
                offset, end_content = audio_clip_source_bounds(clip, bpm)
                end_content = max(offset + 0.001, end_content)
                clip_attrs = {
                    "time": _num(start),
                    "duration": _num(length),
                    "playStart": "0.0",
                    "name": clip.name or os.path.basename(clip.path),
                }
                if clip.muted:
                    clip_attrs["enable"] = "false"
                if float(clip.fade_in) > 1e-9 or float(clip.fade_out) > 1e-9:
                    clip_attrs["fadeTimeUnit"] = "beats"
                    if float(clip.fade_in) > 1e-9:
                        clip_attrs["fadeInTime"] = _num(min(float(clip.fade_in), length))
                    if float(clip.fade_out) > 1e-9:
                        clip_attrs["fadeOutTime"] = _num(min(float(clip.fade_out), length))
                ce = ET.SubElement(clips_el, "Clip", clip_attrs)
                warps = ET.SubElement(ce, "Warps", {
                    "contentTimeUnit": "seconds",
                    "timeUnit": "beats",
                    "id": f"warps_{cid}",
                })
                audio_el = ET.SubElement(warps, "Audio", {
                    "algorithm": "stretch",
                    "channels": str(channels),
                    "duration": _num(duration),
                    "sampleRate": str(rate),
                    "id": f"audio_{cid}",
                    "name": clip.name or os.path.basename(clip.path),
                })
                ET.SubElement(audio_el, "File", {"path": zip_path})
                ET.SubElement(warps, "Warp", {"time": "0.000000", "contentTime": _num(offset)})
                ET.SubElement(warps, "Warp", {"time": _num(length), "contentTime": _num(end_content)})
        else:
            notes = effective_notes(track)
            if notes:
                max_end = max(float(n.start) + float(n.length) for n in notes)
                cid = f"clip_{tid}_0"
                ce = ET.SubElement(clips_el, "Clip", {
                    "time": "0.000000",
                    "duration": _num(max(0.25, math.ceil(max_end * 4.0) / 4.0)),
                    "playStart": "0.0",
                })
                notes_el = ET.SubElement(ce, "Notes", {"id": f"notes_{tid}_0"})
                channel = 9 if track.kind == "drum" else 0
                for note in sorted(notes, key=lambda n: (n.start, n.pitch)):
                    vel = max(1, min(127, int(note.velocity))) / 127.0
                    ET.SubElement(notes_el, "Note", {
                        "time": _num(max(0.0, float(note.start))),
                        "duration": _num(max(0.01, float(note.length))),
                        "channel": str(channel),
                        "key": str(max(0, min(127, int(note.pitch)))),
                        "vel": _num(vel),
                        "rel": _num(vel),
                    })

    sections = sorted(project.sections, key=lambda s: s.bar)
    if sections:
        markers = ET.SubElement(arrangement, "Markers", {"timeUnit": "beats", "id": "markers"})
        for section in sections:
            ET.SubElement(markers, "Marker", {
                "time": _num(project.bar_start_beat(section.bar)),
                "name": section.display_name(),
            })

    ET.SubElement(root, "Scenes")
    return _xml_text(root)


def metadata_xml(project: Project) -> str:
    root = ET.Element("MetaData")
    title = (project.title or "").strip() or t("未命名工程")
    ET.SubElement(root, "Title").text = title
    ET.SubElement(root, "Comment").text = f"Exported by {APP_NAME} {VERSION} (DAWproject {DAWPROJECT_VERSION})"
    return _xml_text(root)


def _zip_write(zf: zipfile.ZipFile, name: str, data: bytes) -> None:
    info = zipfile.ZipInfo(name, date_time=_ZIP_DATE)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    zf.writestr(info, data)


def write_dawproject(project: Project, path: str | os.PathLike) -> tuple[int, int]:
    """写入 DAWproject 1.0 包（原子替换），返回 (轨道数, 内嵌音频文件数)。"""
    if not project.tracks:
        raise ValueError(t("工程中没有轨道，无法导出 DAWproject"))
    clip_files: dict[str, str] = {}
    files: dict[str, bytes] = {}
    sources: dict[str, str] = {}
    for track in project.tracks:
        if track.kind != AUDIO_KIND:
            continue
        for clip in track.audio_clips:
            abs_path = project.audio_clip_abs_path(clip)
            zip_name = sources.get(abs_path)
            if zip_name is None:
                if not abs_path or not os.path.isfile(abs_path):
                    continue
                ext = os.path.splitext(abs_path)[1].lower() or ".wav"
                stem = sanitize_filename(os.path.splitext(os.path.basename(abs_path))[0], "audio")
                zip_name = f"audio/{len(files) + 1:02d} {stem}{ext}"
                try:
                    with open(abs_path, "rb") as fh:
                        files[zip_name] = fh.read()
                except OSError:
                    continue
                sources[abs_path] = zip_name
            clip_files[clip.id] = zip_name
    xml_data = project_xml(project, clip_files).encode("utf-8")
    meta_data = metadata_xml(project).encode("utf-8")
    path = os.fspath(path)
    directory = os.path.dirname(os.path.abspath(path)) or "."
    fd, tmp = tempfile.mkstemp(prefix=".farismc-", suffix=".dawproject.tmp", dir=directory)
    try:
        with os.fdopen(fd, "wb") as fh:
            with zipfile.ZipFile(fh, "w", zipfile.ZIP_DEFLATED) as zf:
                _zip_write(zf, "project.xml", xml_data)
                _zip_write(zf, "metadata.xml", meta_data)
                for name, data in files.items():
                    _zip_write(zf, name, data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return len(project.tracks), len(files)
