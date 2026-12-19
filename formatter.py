# -*- coding: utf-8 -*-
"""LLM 回复文本美化与分段的纯函数实现。

这个模块不依赖 AstrBot，方便单元测试；main.py 只负责接入 AstrBot 的输出钩子。

设计原则：
- 代码块、行内代码、URL、HTML 标签不改写、不拆开；
- 中文上下文中的直引号、省略号和半角标点做保守规范化；
- 自动分段优先按空行（段落），过长段落再按句子切分，避免切断句子/链接/代码；
- 所有转换都可用选项关闭，且尽量保持可逆/可预期。
"""

from __future__ import annotations

import random
import re
from typing import Any

TOKEN_START = "\ue000"
TOKEN_END = "\ue001"
TOKEN_RE = re.compile(f"{TOKEN_START}(\\d+){TOKEN_END}")
_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")

# fenced code block: ``` or ~~~ ... matching closing fence
_FENCE_RE = re.compile(
    r"(?ms)^[ \t]{0,3}(`{3,}|~{3,})[^\n]*\n.*?^[ \t]{0,3}\1[ \t]*$"
)
# 行内代码、HTML 标签、URL（URL 不跨空白/括号/中文标点）
_INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
_HTML_TAG_RE = re.compile(r"</?[A-Za-z][^>\n]*>")
_URL_RE = re.compile(r"https?://[^\s<>()\[\]\"'，。！？；：、]+")

DEFAULT_OPTIONS: dict[str, Any] = {
    "replace_enabled": True,
    "replace_rules": [],
    "clean_markdown": True,
    "convert_quotes": True,
    "convert_single_quotes": False,
    "convert_ellipsis": True,
    "normalize_punctuation": True,
    "normalize_whitespace": True,
    "split_enabled": True,
    "split_paragraphs": True,
    "split_by_sections": True,
    "merge_short_headings": False,
    "split_min_total_chars": 60,
    "split_target_chars": 500,
    "split_max_segments": 8,
    "split_delay_by_chars": True,
    "split_delay_per_char_min_ms": 40,
    "split_delay_per_char_max_ms": 100,
    "split_delay_min_ms": 1000,
    "split_delay_max_ms": 30000,
    "split_delay_ms": 1000,  # 旧版固定间隔，仅作兼容回退
}

# 单段之间的最大可配置间隔：60 秒。
# 真人节奏可以设到 10-30 秒甚至更久，不要限制在 3 秒内。
MAX_SPLIT_DELAY_MS = 60000
# 每字间隔的安全上限（毫秒）。
MAX_PER_CHAR_DELAY_MS = 1000
# 单个分段/章节的最大目标长度，避免超长回复一次发不完。
MAX_SPLIT_TARGET_CHARS = 2000


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on", "是", "开", "启用"}
    return bool(value)


def _as_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def normalize_options(options: dict[str, Any] | None = None) -> dict[str, Any]:
    """用默认值补齐并规范化选项，避免插件配置缺字段时出错。"""
    raw = options or {}
    result = dict(DEFAULT_OPTIONS)
    for key, default in DEFAULT_OPTIONS.items():
        if key not in raw:
            continue
        if isinstance(default, bool):
            result[key] = _as_bool(raw[key], default)
        elif isinstance(default, int):
            result[key] = _as_int(raw[key], default)
        else:
            result[key] = raw[key]
    result["split_min_total_chars"] = max(0, min(500, int(result["split_min_total_chars"])))
    result["split_target_chars"] = max(
        40, min(MAX_SPLIT_TARGET_CHARS, int(result["split_target_chars"]))
    )
    result["split_max_segments"] = max(1, min(20, int(result["split_max_segments"])))

    # 兼容旧版 split_delay_ms：未显式提供新范围时，把旧固定间隔当作 min=max。
    legacy_delay = raw.get("split_delay_ms") if isinstance(raw, dict) else None
    if legacy_delay is not None:
        if raw.get("split_delay_min_ms") is None:
            result["split_delay_min_ms"] = _as_int(legacy_delay, 2000)
        if raw.get("split_delay_max_ms") is None:
            result["split_delay_max_ms"] = _as_int(legacy_delay, 2000)
    delay_min = max(0, min(MAX_SPLIT_DELAY_MS, int(result["split_delay_min_ms"])))
    delay_max = max(0, min(MAX_SPLIT_DELAY_MS, int(result["split_delay_max_ms"])))
    if delay_max < delay_min:
        delay_min, delay_max = delay_max, delay_min
    result["split_delay_min_ms"] = delay_min
    result["split_delay_max_ms"] = delay_max
    result["split_delay_ms"] = max(
        0, min(MAX_SPLIT_DELAY_MS, int(result["split_delay_ms"]))
    )

    per_char_min = max(
        0, min(MAX_PER_CHAR_DELAY_MS, int(result["split_delay_per_char_min_ms"]))
    )
    per_char_max = max(
        0, min(MAX_PER_CHAR_DELAY_MS, int(result["split_delay_per_char_max_ms"]))
    )
    if per_char_max < per_char_min:
        per_char_min, per_char_max = per_char_max, per_char_min
    result["split_delay_per_char_min_ms"] = per_char_min
    result["split_delay_per_char_max_ms"] = per_char_max

    if not isinstance(result["replace_rules"], (str, list, tuple)):
        result["replace_rules"] = str(result["replace_rules"] or "")
    return result


def pick_split_delay_ms(
    options: dict[str, Any] | None = None,
    char_count: int = 0,
) -> int:
    """根据字数随机取一个分段间隔。

    按字数模式（split_delay_by_chars=true，默认）：
      delay = 上一段字数 × randint(每字最小间隔, 每字最大间隔)
      再夹到 [split_delay_min_ms, split_delay_max_ms]。

    固定区间模式（split_delay_by_chars=false）：
      直接在 [split_delay_min_ms, split_delay_max_ms] 内随机。

    区间两端都包含；min=max 时退化为固定间隔；每次调用独立取数。
    """
    opts = normalize_options(options)
    low = int(opts["split_delay_min_ms"])
    high = int(opts["split_delay_max_ms"])
    if high < low:
        low, high = high, low

    if opts["split_delay_by_chars"]:
        per_low = int(opts["split_delay_per_char_min_ms"])
        per_high = int(opts["split_delay_per_char_max_ms"])
        if per_high < per_low:
            per_low, per_high = per_high, per_low
        per_char = (
            per_low if per_high <= per_low else random.randint(per_low, per_high)
        )
        raw = max(0, int(char_count)) * per_char
        return int(max(low, min(high, raw)))

    if high <= low:
        return low
    return int(random.randint(low, high))


def _is_cjk(ch: str) -> bool:
    return bool(ch) and bool(_CJK_RE.match(ch))


def _stash(text: str, spans: list[str], value: str) -> str:
    token = f"{TOKEN_START}{len(spans)}{TOKEN_END}"
    spans.append(value)
    return token


def _protect(text: str, strip_inline_code: bool) -> tuple[str, list[str]]:
    """把代码块/行内代码/HTML/URL 替换成占位符。"""
    spans: list[str] = []

    def fence_repl(match: re.Match[str]) -> str:
        return _stash(text, spans, match.group(0))

    text = _FENCE_RE.sub(fence_repl, text)

    def inline_repl(match: re.Match[str]) -> str:
        # clean_markdown=true 时去掉反引号、保留内容并保护其不被改写；
        # clean_markdown=false 时保留反引号整体。
        value = match.group(1) if strip_inline_code else match.group(0)
        return _stash(text, spans, value)

    text = _INLINE_CODE_RE.sub(inline_repl, text)
    text = _HTML_TAG_RE.sub(lambda m: _stash(text, spans, m.group(0)), text)
    text = _URL_RE.sub(lambda m: _stash(text, spans, m.group(0)), text)
    return text, spans


def _restore(text: str, spans: list[str]) -> str:
    if not spans:
        return text

    def repl(match: re.Match[str]) -> str:
        try:
            return spans[int(match.group(1))]
        except (ValueError, IndexError):
            return match.group(0)

    return TOKEN_RE.sub(repl, text)


def _restored_len(text: str, spans: list[str]) -> int:
    return len(_restore(text, spans))


_RULE_ESCAPE_RE = re.compile(r"\\([nts\\])")


def _decode_rule_text(value: str) -> str:
    """解码替换规则里的 \\n / \\t / \\s / \\\\ 转义。"""
    mapping = {"n": "\n", "t": "\t", "s": " ", "\\": "\\"}
    return _RULE_ESCAPE_RE.sub(lambda m: mapping[m.group(1)], value)


def _parse_rule_lines(raw: str) -> list[tuple[str, str]]:
    rules: list[tuple[str, str]] = []
    for line in raw.splitlines():
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        source = ""
        target = ""
        for sep in ("=>", "→", "->", "="):
            if sep in text:
                source, target = text.split(sep, 1)
                break
        source = source.strip()
        if not source:
            continue
        rules.append(
            (_decode_rule_text(source), _decode_rule_text(target.strip()))
        )
    return rules


def parse_replace_rules(raw: Any) -> list[tuple[str, str]]:
    """解析替换规则。

    支持两种格式：

    1. 新版 WebUI 的 template_list（列表项为 ``{"find": ..., "replace": ...}``）；
    2. 旧版文本规则：每行 ``原词=替换词``，也支持 ``=>``、``→``、``->``。

    值里的 ``\\n``、``\\t``、``\\s`` 会被解码为换行、制表符、空格；
    按配置顺序依次执行，区分大小写，按字面量替换（不是正则）。
    """
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        rules: list[tuple[str, str]] = []
        for item in raw:
            if isinstance(item, dict):
                find = item.get("find")
                if find is None:
                    find = item.get("source", "")
                replace = item.get("replace")
                if replace is None:
                    replace = item.get("target", "")
                source_text = _decode_rule_text(str(find or ""))
                target_text = _decode_rule_text(str(replace or ""))
                if source_text:
                    rules.append((source_text, target_text))
            else:
                rules.extend(_parse_rule_lines(str(item)))
        return rules
    return _parse_rule_lines(str(raw))


def _replace_plain(segment: str, rules: list[tuple[str, str]]) -> str:
    for source, target in rules:
        segment = segment.replace(source, target)
    return segment


def _apply_replacements_protected(
    text: str, rules: list[tuple[str, str]]
) -> str:
    """在保留占位符（代码/URL/HTML）的前提下执行替换。"""
    if not rules:
        return text
    out: list[str] = []
    last = 0
    for match in TOKEN_RE.finditer(text):
        out.append(_replace_plain(text[last : match.start()], rules))
        out.append(match.group(0))
        last = match.end()
    out.append(_replace_plain(text[last:], rules))
    return "".join(out)


def apply_replacements(text: str, rules: Any) -> str:
    """独立替换入口：保护代码/行内代码/URL/HTML 后做字面量替换。"""
    parsed = parse_replace_rules(rules)
    if not text or not parsed:
        return text
    protected, spans = _protect(text, strip_inline_code=False)
    return _restore(_apply_replacements_protected(protected, parsed), spans)


def _clean_markdown(text: str) -> str:
    """把 QQ 等纯文本平台中难看的 Markdown 标记清理成可读文本。

    保留代码块、列表标记、引用块、缩进；去掉粗体/斜体/删除线标记、
    标题 #、行内代码反引号，并把 `[文字](URL)` 转为 `文字（URL）`。
    URL 此时已经是占位符。
    """
    # 标题
    text = re.sub(r"(?m)^[ \t]{0,3}#{1,6}[ \t]+", "", text)
    text = re.sub(r"(?m)[ \t]+#{1,6}[ \t]*$", "", text)

    # Markdown 链接（URL 已被保护成占位符）
    def link_repl(match: re.Match[str]) -> str:
        label = match.group(1).strip()
        target = match.group(2)
        if not label:
            return target
        return f"{label}（{target}）"

    text = re.sub(
        r"(?<!!)\[([^\]\n]+)\]\((" + TOKEN_START + r"\d+" + TOKEN_END + r")\)",
        link_repl,
        text,
    )

    # 粗体 / 删除线（限制边界，避免误伤 2**3 之类）
    text = re.sub(
        r"(?<![A-Za-z0-9*])\*\*(?=\S)([^\n]*?\S)\*\*(?![A-Za-z0-9*])",
        r"\1",
        text,
    )
    text = re.sub(
        r"(?<![A-Za-z0-9_])__(?=\S)([^\n]*?\S)__(?![A-Za-z0-9_])",
        r"\1",
        text,
    )
    text = re.sub(r"~~(?=\S)([^\n]*?\S)~~", r"\1", text)

    # 斜体：只用保守边界，避免把乘法/下划线变量吃掉
    text = re.sub(
        r"(?<![A-Za-z0-9*])\*(?!\s)([^*\n]{1,80}?)(?<!\s)\*(?![A-Za-z0-9*])",
        r"\1",
        text,
    )
    text = re.sub(
        r"(?<![A-Za-z0-9_])_(?!\s)([^_\n]{1,80}?)(?<!\s)_(?![A-Za-z0-9_])",
        r"\1",
        text,
    )

    return text


def _convert_quotes(text: str, *, single: bool) -> str:
    chars = list(text)

    double_positions = [i for i, ch in enumerate(text) if ch == '"']
    for pair in range(len(double_positions) // 2):
        chars[double_positions[2 * pair]] = "“"
        chars[double_positions[2 * pair + 1]] = "”"

    if single:
        candidates: list[int] = []
        for i, ch in enumerate(text):
            if ch != "'":
                continue
            prev = text[i - 1] if i > 0 else ""
            nxt = text[i + 1] if i + 1 < len(text) else ""
            # 英文缩写/所有格（don't、it's）不改
            if prev.isascii() and prev.isalnum() and nxt.isascii() and nxt.isalnum():
                continue
            # 英寸/角分等数字相邻的情况不动
            if prev.isdigit() and nxt.isdigit():
                continue
            candidates.append(i)
        for pair in range(len(candidates) // 2):
            chars[candidates[2 * pair]] = "‘"
            chars[candidates[2 * pair + 1]] = "’"

    return "".join(chars)


def _convert_ellipsis(text: str) -> str:
    text = re.sub(r"(?<!\.)\.{3,}(?!\.)", "……", text)
    text = re.sub(r"。{3,}", "……", text)
    return text


def _normalize_punctuation(text: str) -> str:
    chars = list(text)
    for i, ch in enumerate(chars):
        prev = chars[i - 1] if i > 0 else ""
        nxt = chars[i + 1] if i + 1 < len(chars) else ""
        adjacent_cjk = _is_cjk(prev) or _is_cjk(nxt)

        if ch == "," and adjacent_cjk:
            chars[i] = "，"
        elif ch == "!" and adjacent_cjk:
            chars[i] = "！"
        elif ch == "?" and adjacent_cjk:
            chars[i] = "？"
        elif ch == ":" and adjacent_cjk:
            chars[i] = "："
        elif ch == ";" and adjacent_cjk:
            chars[i] = "；"
        elif ch == "." and adjacent_cjk:
            # 避开小数、版本号、有序列表 1. 、英文缩写
            if prev.isdigit() or nxt.isdigit():
                continue
            if prev == "." or nxt == ".":
                continue
            chars[i] = "。"
        elif ch == "(" and _is_cjk(nxt):
            chars[i] = "（"
        elif ch == ")" and _is_cjk(prev):
            chars[i] = "）"

    text = "".join(chars)
    # 中文标点前后多余的空格
    text = re.sub(r"[ \t]+([，。！？；：、）】》」』])", r"\1", text)
    text = re.sub(r"([（【《「『])[ \t]+", r"\1", text)
    text = re.sub(r"([，。！？；：、])[ \t]+", r"\1", text)
    return text


def _normalize_whitespace(text: str) -> str:
    lines = [line.rstrip() for line in text.splitlines()]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def beautify_text(text: str, options: dict[str, Any] | None = None) -> str:
    """美化一段 LLM 输出文本（不负责分段发送）。"""
    if not text:
        return text
    opts = normalize_options(options)

    protected, spans = _protect(text, strip_inline_code=opts["clean_markdown"])

    if opts["clean_markdown"]:
        protected = _clean_markdown(protected)

    if opts["replace_enabled"]:
        protected = _apply_replacements_protected(
            protected, parse_replace_rules(opts["replace_rules"])
        )

    if opts["convert_quotes"]:
        protected = _convert_quotes(
            protected, single=opts["convert_single_quotes"]
        )

    if opts["convert_ellipsis"]:
        protected = _convert_ellipsis(protected)

    if opts["normalize_punctuation"]:
        protected = _normalize_punctuation(protected)

    if opts["normalize_whitespace"]:
        protected = _normalize_whitespace(protected)

    restored = _restore(protected, spans)
    if not restored.strip():
        return text
    return restored


_SENTENCE_UNIT_RE = re.compile(
    r".*?(?:[。！？!?…]+[”’」』】）)]*|\n)|.+$",
    re.S,
)


def _split_units(block: str) -> list[str]:
    units = [unit for unit in _SENTENCE_UNIT_RE.findall(block) if unit]
    return units or [block]


def _hard_split(text: str, spans: list[str], target: int) -> list[str]:
    """极长的无句读片段按占位符/字符切分；不会把 URL/代码占位符切开。"""
    tokens = re.findall(
        f"{TOKEN_START}\\d+{TOKEN_END}|.", text, flags=re.S
    )
    chunks: list[str] = []
    current = ""
    for token in tokens:
        if current and _restored_len(current + token, spans) > target:
            chunks.append(current)
            current = token
        else:
            current += token
    if current:
        chunks.append(current)
    return chunks or [text]


_SOFT_UNIT_RE = re.compile(r".*?[，,；;、：]|.+$", re.S)


def _split_oversize(unit: str, spans: list[str], target: int) -> list[str]:
    """超长单句优先在逗号/分号/顿号处拆，仍然过长才按字符切。"""
    chunks: list[str] = []
    current = ""
    for part in _SOFT_UNIT_RE.findall(unit):
        if not part:
            continue
        if _restored_len(part, spans) > target:
            parts = _hard_split(part, spans, target)
        else:
            parts = [part]
        for piece in parts:
            if not current:
                current = piece
            elif _restored_len(current + piece, spans) <= target:
                current += piece
            else:
                chunks.append(current)
                current = piece
    if current:
        chunks.append(current)
    return chunks or [unit]


def _split_block(block: str, spans: list[str], target: int) -> list[str]:
    if _restored_len(block, spans) <= target:
        return [block]

    # 代码块/行内代码整体作为一个占位符时不拆
    if TOKEN_RE.fullmatch(block.strip()):
        match = TOKEN_RE.fullmatch(block.strip())
        if match:
            value = spans[int(match.group(1))] if int(match.group(1)) < len(spans) else ""
            if "\n" in value or len(value) > target:
                return [block]

    chunks: list[str] = []
    current = ""
    for unit in _split_units(block):
        if _restored_len(unit, spans) <= target:
            parts = [unit]
        else:
            parts = _split_oversize(unit, spans, target)
        for part in parts:
            if not current:
                current = part
            elif _restored_len(current + part, spans) <= target:
                current += part
            else:
                chunks.append(current)
                current = part
    if current:
        chunks.append(current)
    return chunks or [block]


def _looks_like_heading(block: str) -> bool:
    """判断一个短段落是否像标题/引导语，应和下一段合并而不是单独成条。"""
    text = block.strip()
    if not text or "\n" in text or len(text) > 24:
        return False
    if TOKEN_RE.fullmatch(text):
        return False
    if any(p in text for p in "。！？!?…"):
        return False
    if text.startswith(("- ", "* ", "+ ", "> ", "|")):
        return False
    if re.match(r"^\d+[.)、]\s*", text):
        return False
    return True


_LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+•]\s+|\d+[.)、]\s+|>\s*|\|)")


def _group_sections(protected: str) -> list[str]:
    """按“标题 + 条目/解释”的逻辑章节分组，而不是按字数乱切。

    规则：
    - 短标题/引导语行开始新章节；
    - 标题后的列表条目（可跨空行）全部归入该章节；
    - 第一段若是引导语，永远独立成条，不粘到后面的“基本盘”等章节；
    - 列表结束后的解释/总结段落另起一节；连续的说明段落归入同一节；
    - 标题后直接跟说明（非列表）时，非首节会归入该标题章节。
    """
    sections: list[str] = []
    current: list[str] = []
    heading_only = False
    has_list = False

    def finish() -> None:
        nonlocal current, heading_only, has_list
        if current:
            text = "\n".join(current).strip("\n")
            if text.strip():
                sections.append(text)
        current = []
        heading_only = False
        has_list = False

    for raw_line in protected.split("\n"):
        line = raw_line.rstrip()
        stripped = line.strip()
        if not stripped:
            if current:
                current.append("")
            continue

        is_list = bool(_LIST_ITEM_RE.match(stripped))
        is_heading = (not is_list) and _looks_like_heading(stripped)

        start_new = False
        if not current:
            start_new = True
        elif is_heading:
            start_new = True
        elif is_list:
            start_new = False
        else:
            # 非列表、非标题：说明/解释/总结段落
            if heading_only:
                # 首节是“喵~...”这类开场白时，后面的解释另起一条；
                # 非首节的标题直接跟说明时，说明属于该标题。
                start_new = not sections
            elif has_list:
                start_new = True
            else:
                start_new = False

        if start_new:
            finish()

        current.append(line)
        if is_heading:
            heading_only = True
        else:
            heading_only = False
        if is_list:
            has_list = True

    finish()
    return sections


def _merge_to_limit(chunks: list[str], spans: list[str], max_segments: int) -> list[str]:
    while len(chunks) > max_segments:
        best = min(
            range(len(chunks) - 1),
            key=lambda i: _restored_len(chunks[i] + "\n\n" + chunks[i + 1], spans),
        )
        chunks[best : best + 2] = [chunks[best] + "\n\n" + chunks[best + 1]]
    return chunks


def split_messages(
    text: str, options: dict[str, Any] | None = None
) -> list[str]:
    """把美化后的文本按段落/句子拆成适合多条发送的片段。

    返回至少一个字符串；当 split_enabled=false、总长小于
    split_min_total_chars，或只产生一个片段时，返回 [text]。
    """
    if not text or not text.strip():
        return [text]
    opts = normalize_options(options)
    if not opts["split_enabled"]:
        return [text]
    if len(text.strip()) < opts["split_min_total_chars"]:
        return [text]

    target = opts["split_target_chars"]
    protected, spans = _protect(text, strip_inline_code=False)

    if opts["split_paragraphs"] and opts["split_by_sections"]:
        # 章节模式：按标题/条目/解释的逻辑结构分段，保留完整介绍/解释/引用资料。
        sections = _group_sections(protected)
        if opts["merge_short_headings"]:
            merged_sections: list[str] = []
            for section in sections:
                if merged_sections and _looks_like_heading(merged_sections[-1]):
                    merged_sections[-1] = merged_sections[-1] + "\n\n" + section
                else:
                    merged_sections.append(section)
            sections = merged_sections
        blocks = sections
    elif opts["split_paragraphs"]:
        blocks = [
            block.strip()
            for block in re.split(r"\n[ \t]*\n+", protected)
            if block.strip()
        ]
        # 旧的按长度模式：默认每个段落独立成条；只有显式开启
        # merge_short_headings 时，才把短标题/引导语和下一段合并。
        if opts["merge_short_headings"]:
            merged_blocks: list[str] = []
            for block in blocks:
                if merged_blocks and _looks_like_heading(merged_blocks[-1]):
                    merged_blocks[-1] = merged_blocks[-1] + "\n\n" + block
                else:
                    merged_blocks.append(block)
            blocks = merged_blocks
    else:
        blocks = [protected.strip()]

    chunks: list[str] = []
    for block in blocks:
        chunks.extend(_split_block(block, spans, target))

    chunks = _merge_to_limit(chunks, spans, opts["split_max_segments"])

    restored = [_restore(chunk, spans).strip() for chunk in chunks]
    restored = [chunk for chunk in restored if chunk]
    if len(restored) <= 1:
        return [text]
    return restored


def split_llm_segments(text: str) -> list[str]:
    """按润色模型自己给出的空行分段直接切分，不再走自动分段规则。

    - 空行（可含空格/制表符）就是润色模型给出的分段边界；
    - 不再按字数、章节标题、最小/最大分段数做二次切分或合并；
    - 代码块内部的空行不会被切开（代码块作为整体占位符保护）；
    - 没有空行时返回单条，即使文本很长也不再自动拆。
    """
    if not text or not text.strip():
        return []
    protected, spans = _protect(text, strip_inline_code=False)
    parts = [
        part.strip()
        for part in re.split(r"\n[ \t]*\n+", protected)
        if part.strip()
    ]
    restored = [_restore(part, spans).strip() for part in parts]
    restored = [part for part in restored if part]
    return restored or [text.strip()]


def parse_force_split_rules(raw: Any) -> list[tuple[str, bool]]:
    """解析强制分段规则，返回 ``(触发文本, 是否在词后切)``。

    新版 WebUI 为 template_list：
    ``{"__template_key": "force_split_rule", "text": "...", "position": "前"/"后"}``。
    也兼容简单字符串列表（默认在词前切）。规则里的 \\n / \\t / \\s 会解码。
    """
    if raw is None:
        return []
    items = raw if isinstance(raw, (list, tuple)) else [raw]
    rules: list[tuple[str, bool]] = []
    for item in items:
        if isinstance(item, dict):
            text = item.get("text")
            if text is None:
                text = item.get("trigger", item.get("find", ""))
            pos = str(item.get("position", item.get("pos", "前")) or "前").strip().lower()
            trigger = _decode_rule_text(str(text or ""))
            after = pos in {"后", "后面", "after", "post", "suffix", "right"}
            if trigger:
                rules.append((trigger, after))
        else:
            trigger = _decode_rule_text(str(item))
            if trigger:
                rules.append((trigger, False))
    return rules


def _split_protected_part(
    part: str, trigger: str, after: bool
) -> list[str]:
    """在单个（已保护代码/URL 的）片段中按触发词切分。

    只在占位符之外的普通文本里查找触发词，绝不会切进代码块/URL/HTML；
    触发词在片段开头/结尾时不会产生空分段。
    """
    plain_spans: list[tuple[int, int]] = []
    last = 0
    for match in TOKEN_RE.finditer(part):
        plain_spans.append((last, match.start()))
        last = match.end()
    plain_spans.append((last, len(part)))

    boundaries: set[int] = set()
    for start, end in plain_spans:
        if end <= start:
            continue
        plain = part[start:end]
        search_from = 0
        while True:
            idx = plain.find(trigger, search_from)
            if idx < 0:
                break
            boundary = start + idx + (len(trigger) if after else 0)
            if 0 < boundary < len(part):
                boundaries.add(boundary)
            search_from = idx + 1

    if not boundaries:
        return [part]
    parts: list[str] = []
    prev = 0
    for boundary in sorted(boundaries):
        if boundary > prev:
            parts.append(part[prev:boundary])
            prev = boundary
    if prev < len(part):
        parts.append(part[prev:])
    return [piece for piece in parts if piece]


def force_split_segments(segments: list[str], raw_rules: Any) -> list[str]:
    """按配置的字/词，在它的前面或后面强制切成新的消息段。

    - 不受 ``split_enabled``、自动分段、LLM 直接分段以及分段数上限影响；
    - 规则按配置顺序依次生效；
    - 触发词为字面量、区分大小写；不切代码块、URL、HTML 标签内部；
    - 触发词在分段开头/结尾时不会产生空消息。
    """
    rules = parse_force_split_rules(raw_rules)
    if not rules or not segments:
        return list(segments)

    current = list(segments)
    for trigger, after in rules:
        next_segments: list[str] = []
        for segment in current:
            if not segment:
                continue
            protected, spans = _protect(segment, strip_inline_code=False)
            for piece in _split_protected_part(protected, trigger, after):
                restored = _restore(piece, spans).strip()
                if restored:
                    next_segments.append(restored)
        current = next_segments
    return current or list(segments)
