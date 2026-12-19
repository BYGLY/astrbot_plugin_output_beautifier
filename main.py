# -*- coding: utf-8 -*-
"""astrbot_plugin_output_beautifier — LLM 输出美化（作者 BYGLY）

在 LLM 回复发送前进行轻量文本美化：

- 直引号 "..." → 中文弯引号 “...”；可选单引号 '...' → ‘...’
- ... / 。。。 → ……
- 中文语境中的半角 , . ! ? : ; 与括号转为全角，清理中文标点周围空格
- 可选清理 Markdown 粗体/标题/斜体/行内代码反引号，把 [文字](URL) 转成
  「文字（URL）」；代码块、URL、HTML 标签保持原样
- 自动分段：短回复保持一条；长回复按段落/标题/句子拆成多条消息发送，
  代码块、链接不会被拆开

只使用 AstrBot 的输出装饰钩子，不注册聊天指令，不发送除分段发送之外的消息。
"""

from __future__ import annotations

import asyncio
from typing import Any

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, MessageChain, filter
from astrbot.api.message_components import Plain
from astrbot.api.star import Context, Star

try:  # AstrBot 以包形式加载插件
    from .formatter import (
        beautify_text,
        normalize_options,
        pick_split_delay_ms,
        split_messages,
    )
except ImportError:  # 方便直接作为脚本/测试模块加载
    from formatter import (
        beautify_text,
        normalize_options,
        pick_split_delay_ms,
        split_messages,
    )

PLUGIN_VERSION = "1.2.0"


class OutputBeautifier(Star):
    """LLM 回复美化插件主类。"""

    def __init__(self, context: Context, config: AstrBotConfig | None = None):
        super().__init__(context)
        self.config = config if config is not None else {}

    def _cfg(self, key: str, default: Any = None) -> Any:
        try:
            value = self.config.get(key, default)
            return default if value is None else value
        except Exception:
            return default

    def _cfg_bool(self, key: str, default: bool) -> bool:
        value = self._cfg(key, default)
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on", "是", "开", "启用"}
        return bool(value)

    def _formatter_options(self) -> dict[str, Any]:
        keys = (
            "replace_enabled",
            "replace_rules",
            "clean_markdown",
            "convert_quotes",
            "convert_single_quotes",
            "convert_ellipsis",
            "normalize_punctuation",
            "normalize_whitespace",
            "split_enabled",
            "split_paragraphs",
            "split_by_sections",
            "merge_short_headings",
            "split_min_total_chars",
            "split_target_chars",
            "split_max_segments",
            "split_delay_by_chars",
            "split_delay_per_char_min_ms",
            "split_delay_per_char_max_ms",
            "split_delay_min_ms",
            "split_delay_max_ms",
            "split_delay_ms",
        )
        options = {key: self._cfg(key) for key in keys}
        # 旧配置里没有 replace_rules 时使用示例规则“你=主人”；
        # 兼容旧版字符串规则、支持新版 WebUI template_list。
        if options.get("replace_rules") is None:
            options["replace_rules"] = [
                {"__template_key": "replace_rule", "find": "你", "replace": "主人"}
            ]
        return normalize_options(options)

    @staticmethod
    def _is_llm_result(result: Any) -> bool:
        func = getattr(result, "is_llm_result", None)
        if callable(func):
            try:
                return bool(func())
            except Exception:
                pass
        content_type = getattr(result, "result_content_type", None)
        return getattr(content_type, "name", "") == "LLM_RESULT"

    @staticmethod
    def _is_streaming(result: Any) -> bool:
        if getattr(result, "async_stream", None) is not None:
            return True
        content_type = getattr(result, "result_content_type", None)
        return "STREAMING" in getattr(content_type, "name", "")

    async def _send_preceding(
        self,
        event: AstrMessageEvent,
        segments: list[str],
        options: dict[str, Any],
    ) -> int:
        """发送除最后一段以外的分段，返回成功发送的条数。

        每发送完一段后，按该段字数随机取一个间隔再发下一段：
        开启 split_delay_by_chars 时约为“字数 × 每字随机间隔”，再夹到
        [split_delay_min_ms, split_delay_max_ms]；min=max 时即为固定间隔。
        最后一段保留在 result.chain 里，由 AstrBot 的正常发送流程处理。
        没有可用的 context.send_message 时返回 0，调用方会回退为单条消息。
        """
        if self.context is None or not hasattr(self.context, "send_message"):
            return 0
        umo = getattr(event, "unified_msg_origin", None)
        if not umo:
            return 0
        sent = 0
        try:
            for segment in segments[:-1]:
                await self.context.send_message(
                    umo, MessageChain(chain=[Plain(segment)])
                )
                sent += 1
                # 每发完一段都重新按该段字数抽随机间隔；最后一段由 AstrBot
                # 紧接着发送，因此这里最后抽出的间隔正好作为
                # “本插件最后一段 → 框架最后一段”的间隔。
                delay_ms = pick_split_delay_ms(options, char_count=len(segment))
                if delay_ms > 0:
                    await asyncio.sleep(delay_ms / 1000.0)
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "[output_beautifier] 分段发送中断（已发送 %s 条）: %s: %s",
                sent,
                type(exc).__name__,
                exc,
            )
        return sent

    @filter.on_decorating_result(priority=5)
    async def on_decorating_result(self, event: AstrMessageEvent):
        """在消息发送前美化 LLM 输出，并按需分成多条发送。"""
        try:
            if not self._cfg_bool("enabled", True):
                return
            result = event.get_result()
            if result is None or not getattr(result, "chain", None):
                return
            if getattr(result, "_output_beautifier_done", False):
                return
            if self._cfg_bool("only_llm", True) and not self._is_llm_result(result):
                return
            if self._is_streaming(result):
                return

            chain = list(result.chain)
            plain_indexes = [
                i for i, component in enumerate(chain) if isinstance(component, Plain)
            ]
            if not plain_indexes:
                return

            options = self._formatter_options()

            # 仅在结果只有一个 Plain 文本段时自动分段；带 At/Reply/Image/卡片
            # 等组件的链保持结构，只做文本美化，避免把组件顺序拆乱。
            if len(chain) == 1 and isinstance(chain[0], Plain):
                original = chain[0].text or ""
                if not original.strip():
                    return
                cleaned = beautify_text(original, options)
                if not cleaned.strip():
                    cleaned = original
                segments = split_messages(cleaned, options)

                if len(segments) > 1:
                    sent = await self._send_preceding(event, segments, options)
                    if sent == len(segments) - 1:
                        result.chain = [Plain(segments[-1])]
                    elif sent > 0:
                        # 发送中途失败：把尚未发送的分段合并成最后一条交给框架发送，
                        # 避免正文丢失（前面的分段已经成功发出）。
                        result.chain = [Plain("\n\n".join(segments[sent:]))]
                    else:
                        # 无法主动发送（例如没有 context）：回退为单条完整消息。
                        result.chain = [Plain(cleaned)]
                else:
                    result.chain = [Plain(segments[0] if segments else cleaned)]
            else:
                for index in plain_indexes:
                    chain[index].text = beautify_text(
                        chain[index].text or "", options
                    )
                result.chain = chain

            setattr(result, "_output_beautifier_done", True)
        except Exception as exc:  # noqa: BLE001
            # 不记录聊天正文；只记录异常类型和信息，避免泄漏用户内容。
            logger.error(
                "[output_beautifier] 处理失败: %s: %s",
                type(exc).__name__,
                exc,
            )
