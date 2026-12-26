"""LRC 同步歌词：构建（标准行级 + Enhanced LRC 逐字时间戳 + 双语翻译行）与解析（导入）。"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# 日文行拆分假名/汉字为逐字音节时忽略的标点
_JP_PUNCT = set("、。，．！？「」『』（）【】《》・…—―〜～,.;:!?\"'")
_EDGE_PUNCT = ",.;:!?，。；：！？、…\"'"

_TIME_TAG = re.compile(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")
_WORD_TAG = re.compile(r"<(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?>")
_LINE_TAG = re.compile(r"^\[([A-Za-z#]+):([^\]]*)\]\s*$")


@dataclass
class LyricLine:
    """一行歌词（对应一个小节）：开始时间、文本、逐字/逐词（时间, 文本）与翻译。"""

    time: float
    text: str = ""
    tokens: list[str] = field(default_factory=list)
    words: list[tuple[float, str]] = field(default_factory=list)
    end: float | None = None
    translation: str = ""


def format_time(seconds: float) -> str:
    """秒 → LRC 时间码 mm:ss.xx。"""
    cs = int(round(max(0.0, float(seconds)) * 100.0))
    minutes, rem = divmod(cs, 6000)
    secs, hund = divmod(rem, 100)
    return f"{minutes:02d}:{secs:02d}.{hund:02d}"


def format_length(seconds: float) -> str:
    """秒 → LRC [length:] 使用的 mm:ss。"""
    total = int(round(max(0.0, float(seconds))))
    minutes, secs = divmod(total, 60)
    return f"{minutes:02d}:{secs:02d}"


def _tag_seconds(minutes: str, seconds: str, frac: str | None) -> float:
    value = int(minutes) * 60 + int(seconds)
    if frac:
        value += int(frac) / (10 ** len(frac))
    return float(value)


def _clean_token(token: str) -> str:
    return token.strip().strip(_EDGE_PUNCT).strip()


def _has_kana(text: str) -> bool:
    for ch in text:
        code = ord(ch)
        if 0x3041 <= code <= 0x309F or 0x30A1 <= code <= 0x30F6:
            return True
    return False


def split_lyric_tokens(text: str) -> list[str]:
    """把一行普通歌词拆成音节：日文行按字符（假名 / 汉字一字一音），其余按空格分词。"""
    s = (text or "").strip()
    if not s:
        return []
    if _has_kana(s):
        return [ch for ch in s if not ch.isspace() and ch not in _JP_PUNCT]
    return [tok for tok in (_clean_token(part) for part in s.split()) if tok]


def _meta_value(value: object) -> str:
    return " ".join(str(value or "").split()).replace("[", "(").replace("]", ")")


def build_lrc(
    lines: list[LyricLine],
    *,
    title: str = "",
    artist: str = "",
    album: str = "",
    by: str = "FarisMC",
    editor: str = "FarisMC",
    length: float | None = None,
    offset: int = 0,
) -> str:
    """生成 LRC 文本：逐字行用 Enhanced LRC 的 <mm:ss.xx> 时间戳，翻译行与歌词行同时间码相邻。"""
    out: list[str] = []
    if title:
        out.append(f"[ti:{_meta_value(title)}]")
    if artist:
        out.append(f"[ar:{_meta_value(artist)}]")
    if album:
        out.append(f"[al:{_meta_value(album)}]")
    if by:
        out.append(f"[by:{_meta_value(by)}]")
    if editor:
        out.append(f"[re:{_meta_value(editor)}]")
    if length is not None:
        out.append(f"[length:{format_length(length)}]")
    out.append(f"[offset:{int(offset)}]")

    for line in sorted(lines, key=lambda ln: ln.time):
        stamp = format_time(line.time)
        words = [(ts, str(tok).strip()) for ts, tok in line.words if str(tok).strip()]
        if words:
            parts = [f"<{format_time(ts)}>{tok}" for ts, tok in words]
            if line.end is not None and line.end >= line.time:
                parts.append(f"<{format_time(line.end)}>")
            out.append(f"[{stamp}]" + " ".join(parts))
        else:
            text = " ".join(str(line.text or "").split())
            if not text:
                continue
            out.append(f"[{stamp}]{text}")
        translation = " ".join(str(line.translation or "").split())
        if translation:
            out.append(f"[{stamp}]{translation}")
    return "\n".join(out) + "\n"


def parse_lrc(text: str) -> list[LyricLine]:
    """解析标准 LRC / Enhanced LRC：返回按时间排序的歌词行，同一时间码的纯文本行作为上一行的翻译。"""
    raw_lines = (text or "").lstrip("\ufeff").splitlines()
    entries: list[tuple[float, str, list[str], list[tuple[float, str]], float | None, bool]] = []
    for raw in raw_lines:
        line = raw.strip()
        if not line:
            continue
        pos = 0
        times: list[float] = []
        while True:
            m = _TIME_TAG.match(line, pos)
            if m is None:
                break
            times.append(_tag_seconds(m.group(1), m.group(2), m.group(3)))
            pos = m.end()
        if not times:
            continue
        body = line[pos:].strip()
        word_matches = list(_WORD_TAG.finditer(body))
        if word_matches:
            words: list[tuple[float, str]] = []
            end: float | None = None
            for i, wm in enumerate(word_matches):
                seg_end = word_matches[i + 1].start() if i + 1 < len(word_matches) else len(body)
                seg = body[wm.end():seg_end].strip()
                wt = _tag_seconds(wm.group(1), wm.group(2), wm.group(3))
                if not seg:
                    end = wt
                    continue
                for part in seg.split():
                    tok = _clean_token(part)
                    if tok:
                        words.append((wt, tok))
            tokens = [tok for _, tok in words]
            plain = " ".join(tokens)
            has_words = True
        else:
            end = None
            tokens = split_lyric_tokens(body)
            plain = " ".join(body.split())
            words = []
            has_words = False
        for ts in times:
            entries.append((ts, plain, list(tokens), list(words), end, has_words))

    entries.sort(key=lambda e: e[0])
    lines: list[LyricLine] = []
    for ts, plain, tokens, words, end, has_words in entries:
        prev = lines[-1] if lines else None
        if (
            prev is not None
            and abs(prev.time - ts) < 0.011
            and not has_words
            and not prev.translation
            and plain
            and (prev.text or prev.words)
        ):
            prev.translation = plain
            continue
        lines.append(
            LyricLine(
                time=ts,
                text=plain,
                tokens=tokens,
                words=words,
                end=end,
                translation="",
            )
        )
    return lines


def parse_lrc_meta(text: str) -> dict[str, str]:
    """读取 LRC 头部的 [ti:] [ar:] [al:] [offset:] 等标签。"""
    meta: dict[str, str] = {}
    for raw in (text or "").lstrip("\ufeff").splitlines():
        m = _LINE_TAG.match(raw.strip())
        if m:
            meta[m.group(1).lower()] = m.group(2).strip()
    return meta
