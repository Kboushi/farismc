"""FarisMC 扩展机制：外接音色 / 人声扩展包。

扩展模块只需导出一个 `Extension`（或 `extensions` 列表），其中每个 `ExtensionInstrument`
提供 `key`、`label`、`vocal`（是否按歌词演唱）和 `render(pitch, duration_s, velocity, lyric)`。

发现位置（启动时自动加载）：
1. 目录：环境变量 `FARISMC_EXTENSIONS_DIR`（设置后只扫描该目录），否则依次扫描
   `~/Library/Application Support/FarisMC/extensions` 与随应用打包的 `assets/extensions`
   （DMG 内置的系统语音 / 真人语音 / 神经人声扩展，用户目录中的同名扩展优先）。
   `*.py` 文件或含 `__init__.py` 的包目录均可。
2. 已安装 Python 包注册的 entry point（组 `farismc.extensions`），返回值同上。

另外支持「扩展包」（.zip / .fmcpkg）：`install_extension_pack()` 把包内的 `extensions/**`
安装到用户扩展目录、`examples/**` 安装到用户示例目录、`runtime/<名称>/**`（可选，如神经人声
运行库）安装到用户运行库目录 `~/Library/Application Support/FarisMC/runtimes/<名称>`，
并立即重新加载扩展（热生效）。

注册后扩展音色会出现在乐器下拉框里，并参与渲染 / 试听 / 歌词面板；卸载或删除扩展文件后，
工程里引用的扩展音色自动回退为内置音色。
"""
from __future__ import annotations

import importlib.util
import json
import logging
import os
import shutil
import sys
import threading
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Callable

import numpy as np

from . import model

log = logging.getLogger(__name__)

ENTRY_POINT_GROUP = "farismc.extensions"
_CORE_MELODIC_KEYS = frozenset(key for key, _ in model.MELODIC_INSTRUMENTS)


@dataclass
class PhraseNote:
    """乐句级渲染中的一个音符：start_s 为相对乐句起点的秒数，duration_s 为音符时值（秒）。"""

    pitch: int
    start_s: float
    duration_s: float
    velocity: int
    lyric: str = ""


@dataclass
class ExtensionInstrument:
    """扩展提供的一个音色。render 返回单声道波形（float 数组），返回 None 表示无法渲染（回退内置音色）。
    phrase_render（可选）接收整条乐句的音符列表，一次返回覆盖整个乐句的单声道波形（含尾音），
    用于保留词与词之间的协同发音与连续音高；返回 None 时回退逐音渲染。"""

    key: str
    label: str
    vocal: bool = False
    render: Callable[[int, float, int, str], np.ndarray | None] | None = None
    phrase_render: Callable[[list[PhraseNote]], np.ndarray | None] | None = None


@dataclass
class Extension:
    id: str
    name: str
    version: str = ""
    description: str = ""
    instruments: list[ExtensionInstrument] = field(default_factory=list)
    available: Callable[[], bool] | None = None
    clear_cache: Callable[[], None] | None = None
    source: str = ""  # 加载来源条目名（*.py 文件名或包目录名），用于识别扩展包安装结果


_extensions: dict[str, Extension] = {}
_instruments: dict[str, tuple[Extension, ExtensionInstrument]] = {}
_errors: list[tuple[str, str]] = []
_loaded = False


def extensions_dir() -> Path:
    override = os.environ.get("FARISMC_EXTENSIONS_DIR")
    if override:
        return Path(override).expanduser()
    return Path.home() / "Library" / "Application Support" / "FarisMC" / "extensions"


def bundled_extensions_dir() -> Path:
    """随应用打包的内置扩展目录（DMG 资源里的 assets/extensions）。"""
    return Path(__file__).resolve().parent / "assets" / "extensions"


def examples_dir() -> Path:
    """用户额外示例工程目录（导入的扩展包里的示例工程放在这里）。"""
    return Path.home() / "Library" / "Application Support" / "FarisMC" / "examples"


def runtimes_dir() -> Path:
    """用户运行库目录（扩展包里的 runtime/<名称>/** 安装到这里，供扩展以子进程调用）。"""
    return Path.home() / "Library" / "Application Support" / "FarisMC" / "runtimes"


def packs_dir() -> Path:
    """声明式扩展包（pack.json v2）的安装目录；测试设置了 FARISMC_EXTENSIONS_DIR 时跟随其父目录隔离。"""
    override = os.environ.get("FARISMC_PACKS_DIR")
    if override:
        return Path(override).expanduser()
    if os.environ.get("FARISMC_EXTENSIONS_DIR"):
        return extensions_dir().parent / "packs"
    return Path.home() / "Library" / "Application Support" / "FarisMC" / "packs"


def extension_dirs() -> list[Path]:
    """启动时扫描的扩展目录（按优先级）；设置 FARISMC_EXTENSIONS_DIR 时只扫描该目录。"""
    user = extensions_dir()
    if os.environ.get("FARISMC_EXTENSIONS_DIR"):
        return [user]
    bundled = bundled_extensions_dir()
    if bundled == user:
        return [user]
    return [user, bundled]


def register_extension(ext: Extension) -> bool:
    """注册一个扩展；可用性检查失败、id 重复、音色 key 冲突时拒绝并返回 False。"""
    if not isinstance(ext, Extension) or not ext.id:
        _errors.append((getattr(ext, "id", "?"), "不是有效的 Extension"))
        return False
    if ext.id in _extensions:
        return False
    if ext.available is not None:
        try:
            if not ext.available():
                log.info("扩展 %s 当前不可用，已跳过", ext.id)
                return False
        except Exception as exc:  # noqa: BLE001
            _errors.append((ext.id, f"可用性检查失败: {exc}"))
            log.warning("扩展 %s 可用性检查失败: %s", ext.id, exc)
            return False
    accepted: list[ExtensionInstrument] = []
    for inst in ext.instruments:
        if not isinstance(inst, ExtensionInstrument) or not isinstance(inst.key, str) or not inst.key.strip():
            _errors.append((ext.id, "音色定义无效"))
            continue
        if inst.key in _CORE_MELODIC_KEYS or inst.key in _instruments or inst.key == model.SAMPLER_INSTRUMENT:
            _errors.append((ext.id, f"音色 key 冲突: {inst.key}"))
            log.warning("扩展 %s 的音色 key %s 与已有音色冲突，已忽略", ext.id, inst.key)
            continue
        if not inst.label:
            inst.label = inst.key
        accepted.append(inst)
    if not accepted:
        return False
    ext.instruments = accepted
    _extensions[ext.id] = ext
    for inst in accepted:
        _instruments[inst.key] = (ext, inst)
        model.MELODIC_INSTRUMENTS.append((inst.key, inst.label))
        model._MELODIC_KEYS.add(inst.key)
        if inst.vocal:
            model.VOCAL_INSTRUMENTS.add(inst.key)
    log.info("已加载扩展 %s（%s）：%s", ext.id, ext.name, ", ".join(i.key for i in accepted))
    return True


def reset_extensions() -> None:
    """卸载所有已注册扩展（音色表恢复为内置），主要供测试与重新加载使用。"""
    global _loaded
    for key, _entry in list(_instruments.items()):
        model.MELODIC_INSTRUMENTS[:] = [(k, l) for k, l in model.MELODIC_INSTRUMENTS if k != key]
        model._MELODIC_KEYS.discard(key)
        model.VOCAL_INSTRUMENTS.discard(key)
    _instruments.clear()
    _extensions.clear()
    _errors.clear()
    _loaded = False
    vp = sys.modules.get(__package__ + ".voice_packs") if __package__ else None
    if vp is not None:
        try:
            vp.shutdown_all()
        except Exception:  # noqa: BLE001
            log.warning("关闭扩展引擎失败", exc_info=True)


def _with_source(ext: Extension, source: str) -> Extension:
    if not ext.source:
        ext.source = source
    return ext


def _register_loaded(obj: object, source: str) -> None:
    if isinstance(obj, Extension):
        register_extension(_with_source(obj, source))
        return
    if callable(obj) and not isinstance(obj, (list, tuple)):
        try:
            obj = obj()
        except Exception as exc:  # noqa: BLE001
            _errors.append((source, f"扩展工厂调用失败: {exc}"))
            log.warning("扩展 %s 工厂调用失败: %s", source, exc)
            return
    if isinstance(obj, Extension):
        register_extension(_with_source(obj, source))
        return
    if isinstance(obj, (list, tuple)):
        if not obj:
            _errors.append((source, "扩展列表为空"))
        for item in obj:
            if isinstance(item, Extension):
                register_extension(_with_source(item, source))
            else:
                _errors.append((source, "扩展列表中有非 Extension 对象"))
        return
    _errors.append((source, "未导出 Extension（需要模块级 extension 或 extensions）"))


def _module_name(path: Path) -> str:
    raw = str(path.parent) if path.name == "__init__.py" else str(path)
    return "_farismc_ext_" + "".join(ch if ch.isalnum() else "_" for ch in raw)


def _load_path(path: Path, source: str | None = None) -> None:
    is_pkg = path.name == "__init__.py"
    name = _module_name(path)
    sys.modules.pop(name, None)
    try:
        spec = importlib.util.spec_from_file_location(
            name, path, submodule_search_locations=[str(path.parent)] if is_pkg else None
        )
        if spec is None or spec.loader is None:
            _errors.append((path.name, "无法创建模块 spec"))
            return
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    except Exception as exc:  # noqa: BLE001
        sys.modules.pop(name, None)
        _errors.append((path.name, f"{type(exc).__name__}: {exc}"))
        log.warning("加载扩展 %s 失败: %s", path, exc)
        return
    label = source or path.name
    if hasattr(module, "extension"):
        _register_loaded(module.extension, label)
    elif hasattr(module, "extensions"):
        _register_loaded(module.extensions, label)
    else:
        _errors.append((path.name, "未导出 extension / extensions"))


def load_extensions(force: bool = False) -> None:
    """扫描扩展目录与 entry points 并注册；重复调用无副作用（force=True 先卸载再重扫）。"""
    global _loaded
    if force:
        reset_extensions()
    if _loaded:
        return
    _loaded = True
    dirs = extension_dirs()
    for idx, directory in enumerate(dirs):
        if directory.is_dir():
            for entry in sorted(directory.iterdir()):
                if entry.name.startswith((".", "_")):
                    continue
                if entry.is_file() and entry.suffix == ".py":
                    _load_path(entry, entry.name)
                elif entry.is_dir() and (entry / "__init__.py").is_file():
                    _load_path(entry / "__init__.py", entry.name)
        if idx == 0:
            _load_declarative_packs()
    if not dirs:
        _load_declarative_packs()
    try:
        from importlib.metadata import entry_points

        eps = entry_points()
        selected = eps.select(group=ENTRY_POINT_GROUP) if hasattr(eps, "select") else eps.get(ENTRY_POINT_GROUP, [])
        for ep in selected:
            try:
                obj = ep.load()
            except Exception as exc:  # noqa: BLE001
                _errors.append((ep.name, f"加载失败: {exc}"))
                log.warning("加载扩展 entry point %s 失败: %s", ep.name, exc)
                continue
            _register_loaded(obj, f"entry point {ep.name}")
    except Exception as exc:  # noqa: BLE001
        log.warning("枚举扩展 entry points 失败: %s", exc)


def _load_declarative_packs() -> None:
    """扫描 packs/<id>/pack.json 并注册声明式扩展（加载失败记录到 load_errors）。"""
    root = packs_dir()
    if not root.is_dir():
        return
    from . import voice_packs

    for entry in sorted(root.iterdir()):
        if entry.name.startswith((".", "_")) or not entry.is_dir() or not (entry / "pack.json").is_file():
            continue
        try:
            ext = voice_packs.load_pack_extension(entry)
        except Exception as exc:  # noqa: BLE001
            _errors.append((f"pack:{entry.name}", f"{type(exc).__name__}: {exc}"))
            log.warning("声明式扩展包 %s 加载失败: %s", entry.name, exc)
            continue
        register_extension(ext)


PACK_MANIFEST_NAME = "manifest.json"
PACK_FORMAT_V2 = 2
PACK_MAX_FILES = 20000
PACK_MAX_BYTES = 1024 * 1024 * 1024
_PACK_EXAMPLE_SUFFIXES = (".fmc", ".lrc", ".md", ".txt")
_SYMLINK_MODE = 0o120000


@dataclass
class PackInfo:
    """扩展包 manifest.json 里的元信息。"""

    id: str = ""
    name: str = ""
    version: str = ""
    description: str = ""
    requires: list[str] = field(default_factory=list)
    format: int = 1
    license: str = ""
    min_app_version: str = ""


@dataclass
class PackInstallResult:
    """扩展包导入结果。"""

    pack: PackInfo
    extensions: list[str] = field(default_factory=list)
    examples: list[str] = field(default_factory=list)
    runtimes: list[str] = field(default_factory=list)
    loaded_extensions: list[Extension] = field(default_factory=list)
    unavailable: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    has_scripts: bool = False


def _pack_members(zf: zipfile.ZipFile, warnings: list[str]) -> list[tuple[zipfile.ZipInfo, PurePosixPath]]:
    members: list[tuple[zipfile.ZipInfo, PurePosixPath]] = []
    for info in zf.infolist():
        if info.is_dir():
            continue
        raw = info.filename.replace("\\", "/")
        path = PurePosixPath(raw)
        parts = path.parts
        if (
            not parts
            or raw.startswith("/")
            or any(part in ("..", "") for part in parts)
            or ":" in parts[0]
            or ((info.external_attr >> 16) & 0o170000) == _SYMLINK_MODE
        ):
            warnings.append(info.filename)
            continue
        if any(part == "__MACOSX" or part.startswith(".") for part in parts):
            continue
        members.append((info, path))
    if members:
        firsts = {path.parts[0] for _info, path in members}
        if len(firsts) == 1 and all(len(path.parts) > 1 for _info, path in members):
            root = next(iter(firsts))
            if root not in ("extensions", "examples", "runtime"):
                members = [(info, PurePosixPath(*path.parts[1:])) for info, path in members]
    return members


def _parse_pack_manifest(raw: bytes, fallback_name: str) -> PackInfo:
    info = PackInfo(name=fallback_name)
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return info
    if not isinstance(data, dict):
        return info
    for key in ("id", "name", "version", "description"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            setattr(info, key, value.strip()[:200])
    requires = data.get("requires")
    if isinstance(requires, list):
        info.requires = [item.strip() for item in requires if isinstance(item, str) and item.strip()][:16]
    return info


def install_extension_pack(source: str | Path, *, reload: bool = True) -> PackInstallResult:
    """导入扩展包（.zip / .fmcpkg）：支持声明式 pack.json（v2）与旧版 Python 扩展包（v1）。

    v2 包：pack.json（format=2）+ 采样 / 模型资源（如 samples/*.wav）复制到用户 packs/<id>/ 目录，
    可选 extensions/**、examples/**、runtime/<名称>/** 按旧规则安装。
    v1 包：manifest.json（可选）、extensions/**（*.py 或包目录）、examples/**、runtime/<名称>/**，
    也接受根目录 *.py / *.fmc。单个顶层目录会自动剥离。
    """
    source = Path(source)
    if not source.is_file() or not zipfile.is_zipfile(source):
        raise ValueError(f"不是有效的扩展包（需要 zip）：{source.name}")
    ext_target = extensions_dir()
    ex_target = examples_dir()
    rt_target_root = runtimes_dir()
    warnings: list[str] = []
    pack = PackInfo(name=source.stem)
    decl_spec: dict | None = None
    decl_raw = b""
    ext_entries: list[tuple[zipfile.ZipInfo, PurePosixPath]] = []
    ex_entries: list[tuple[zipfile.ZipInfo, PurePosixPath]] = []
    rt_entries: list[tuple[zipfile.ZipInfo, str, PurePosixPath]] = []
    asset_entries: list[tuple[zipfile.ZipInfo, PurePosixPath]] = []
    pending_entries: list[tuple[zipfile.ZipInfo, PurePosixPath]] = []
    total_bytes = 0
    with zipfile.ZipFile(source) as zf:
        members = _pack_members(zf, warnings)
        if len(members) > PACK_MAX_FILES:
            raise ValueError(f"扩展包文件过多（{len(members)} > {PACK_MAX_FILES}）")
        for info, path in members:
            total_bytes += max(0, int(info.file_size))
            if total_bytes > PACK_MAX_BYTES:
                raise ValueError("扩展包解压后体积过大")
            parts = path.parts
            if parts == (PACK_MANIFEST_NAME,):
                if decl_spec is None and info.file_size <= 65536:
                    pack = _parse_pack_manifest(zf.read(info), source.stem)
                continue
            if parts == ("pack.json",):
                if info.file_size > 262144:
                    raise ValueError("pack.json 过大")
                raw = zf.read(info)
                from . import voice_packs

                decl_spec = voice_packs.parse_pack_spec(raw, source.stem)
                decl_raw = raw
                continue
            if len(parts) >= 2 and parts[0] == "extensions":
                rel = parts[1:]
                if "__pycache__" in rel or rel[-1].endswith((".pyc", ".pyo")) or rel[-1].startswith("."):
                    continue
                ext_entries.append((info, PurePosixPath(*rel)))
            elif len(parts) >= 2 and parts[0] == "examples":
                rel = parts[1:]
                if rel[-1].lower().endswith(_PACK_EXAMPLE_SUFFIXES) and not rel[-1].startswith("."):
                    ex_entries.append((info, PurePosixPath(*rel)))
            elif len(parts) >= 3 and parts[0] == "runtime":
                rt_name = parts[1]
                rel = parts[2:]
                if "__pycache__" in rel or rel[-1].endswith((".pyc", ".pyo")) or rel[-1].startswith("."):
                    continue
                rt_entries.append((info, rt_name, PurePosixPath(*rel)))
            elif len(parts) == 1 and parts[0].lower().endswith(".py") and not parts[0].startswith("_"):
                ext_entries.append((info, path))
            elif len(parts) == 1 and parts[0].lower().endswith(".fmc") and not parts[0].startswith("."):
                ex_entries.append((info, path))
            elif not parts[0].startswith((".", "_")):
                if "__pycache__" in parts or parts[-1].endswith((".pyc", ".pyo")):
                    continue
                pending_entries.append((info, path))
        if decl_spec is not None:
            asset_entries.extend(pending_entries)
        is_declarative = decl_spec is not None
        if not is_declarative and not ext_entries and not ex_entries and not rt_entries:
            raise ValueError("扩展包里没有可导入的扩展或示例工程")
        result = PackInstallResult(pack=pack, has_scripts=bool(ext_entries))
        pack_source = ""
        if is_declarative:
            assert decl_spec is not None
            from . import voice_packs

            pid = voice_packs.slugify(decl_spec["id"], source.stem)
            pack_dir = packs_dir() / pid
            if pack_dir.is_dir():
                shutil.rmtree(pack_dir)
            elif pack_dir.exists():
                pack_dir.unlink()
            pack_dir.mkdir(parents=True, exist_ok=True)
            for info, rel in asset_entries:
                dest = pack_dir.joinpath(*rel.parts)
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, open(dest, "wb") as out:
                    shutil.copyfileobj(src, out)
                mode = (info.external_attr >> 16) & 0o777
                os.chmod(dest, (mode | 0o700) if mode & 0o111 else 0o644)
            (pack_dir / "pack.json").write_bytes(decl_raw)
            pack = PackInfo(
                id=decl_spec["id"], name=decl_spec["name"], version=decl_spec["version"],
                description=decl_spec["description"], requires=list(decl_spec["requires"]),
                format=PACK_FORMAT_V2, license=decl_spec["license"],
                min_app_version=decl_spec["min_app_version"],
            )
            result.pack = pack
            pack_source = f"pack:{pid}"
        for rt_name in sorted({name for _info, name, _rel in rt_entries}):
            rt_dir = rt_target_root / rt_name
            if rt_dir.is_dir():
                shutil.rmtree(rt_dir)
            elif rt_dir.exists():
                rt_dir.unlink()
            rt_dir.mkdir(parents=True, exist_ok=True)
            result.runtimes.append(rt_name)
        for info, rt_name, rel in rt_entries:
            dest = rt_target_root.joinpath(rt_name, *rel.parts)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)
            mode = (info.external_attr >> 16) & 0o777
            if mode & 0o111:
                mode |= 0o700
            else:
                mode = 0o644
            os.chmod(dest, mode)
        ext_target.mkdir(parents=True, exist_ok=True)
        for pkg in sorted({rel.parts[0] for _info, rel in ext_entries if len(rel.parts) > 1}):
            target_dir = ext_target / pkg
            if target_dir.is_dir():
                shutil.rmtree(target_dir)
            elif target_dir.exists():
                target_dir.unlink()
        for info, rel in ext_entries:
            dest = ext_target.joinpath(*rel.parts)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)
            top = rel.parts[0]
            if top not in result.extensions:
                result.extensions.append(top)
        if ex_entries:
            ex_target.mkdir(parents=True, exist_ok=True)
        for info, rel in ex_entries:
            dest = ex_target.joinpath(*rel.parts)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)
            rel_name = "/".join(rel.parts)
            if rel_name not in result.examples:
                result.examples.append(rel_name)
    for name in result.extensions:
        # 旧字节码缓存可能因 mtime / 大小相同被误用，覆盖安装后清掉
        cache_dir = ext_target / ("__pycache__" if name.endswith(".py") else f"{name}/__pycache__")
        if cache_dir.is_dir():
            shutil.rmtree(cache_dir)
    result.warnings = warnings
    if reload:
        load_extensions(force=True)
        wanted = list(result.extensions)
        if pack_source:
            wanted.append(pack_source)
        result.loaded_extensions = [ext for ext in _extensions.values() if ext.source in wanted]
        loaded_sources = {ext.source for ext in result.loaded_extensions}
        result.unavailable = [name for name in result.extensions if name not in loaded_sources]
        if pack_source and pack_source not in loaded_sources:
            result.unavailable.append(result.pack.id or pack_source)
    return result


def extension_instrument(key: str) -> ExtensionInstrument | None:
    entry = _instruments.get(key)
    return entry[1] if entry is not None else None


def loaded_extensions() -> list[Extension]:
    return list(_extensions.values())


def load_errors() -> list[tuple[str, str]]:
    return list(_errors)


def clear_extension_caches() -> None:
    for ext in _extensions.values():
        if ext.clear_cache is not None:
            try:
                ext.clear_cache()
            except Exception:  # noqa: BLE001
                log.warning("扩展 %s 清理缓存失败", ext.id, exc_info=True)


_render_lock = threading.RLock()  # 后台渲染线程与主线程试听可能同时调用扩展，串行化单音渲染


def _validate_rendered_wave(wave: object) -> np.ndarray | None:
    if wave is None:
        return None
    arr = np.asarray(wave, dtype=np.float32)
    if arr.ndim != 1 or arr.size < 16:
        return None
    if not np.all(np.isfinite(arr)):
        arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
    peak = float(np.max(np.abs(arr)))
    if peak > 0.95:
        arr = (arr * (0.95 / peak)).astype(np.float32)
    return np.ascontiguousarray(arr, dtype=np.float32)


def render_extension(key: str, pitch: int, duration_s: float, velocity: int, lyric: str = "") -> np.ndarray | None:
    """调用扩展音色渲染一个音；返回校验过的单声道 float32 波形，不可用或失败返回 None。"""
    entry = _instruments.get(key)
    if entry is None:
        return None
    ext, inst = entry
    if inst.render is None:
        return None
    try:
        with _render_lock:
            wave = inst.render(int(pitch), float(duration_s), int(velocity), lyric or "")
    except Exception:  # noqa: BLE001
        log.warning("扩展音色 %s 渲染失败", key, exc_info=True)
        return None
    return _validate_rendered_wave(wave)


def render_phrase_extension(key: str, notes: list[PhraseNote]) -> np.ndarray | None:
    """调用扩展音色的乐句级渲染（phrase_render）；不可用、未实现或失败返回 None（调用方回退逐音渲染）。"""
    entry = _instruments.get(key)
    if entry is None:
        return None
    ext, inst = entry
    if inst.phrase_render is None or not notes:
        return None
    try:
        with _render_lock:
            wave = inst.phrase_render(list(notes))
    except Exception:  # noqa: BLE001
        log.warning("扩展音色 %s 乐句渲染失败", key, exc_info=True)
        return None
    return _validate_rendered_wave(wave)


load_extensions()
