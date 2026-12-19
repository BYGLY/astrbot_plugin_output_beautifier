# -*- coding: utf-8 -*-
"""AstrBot 输出钩子测试（AstrBot 接口桩，不需要安装 AstrBot）。"""

import asyncio
import copy
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _install_astrbot_stubs():
    class Plain:
        def __init__(self, text=""):
            self.text = text

    class MessageChain:
        def __init__(self, chain=None):
            self.chain = list(chain or [])

    class AstrMessageEvent:
        pass

    class _Filter:
        @staticmethod
        def on_decorating_result(*args, **kwargs):
            def decorator(func):
                return func

            return decorator

    logger = types.SimpleNamespace(
        error=lambda *a, **k: None,
        warning=lambda *a, **k: None,
        info=lambda *a, **k: None,
        debug=lambda *a, **k: None,
    )

    class Star:
        def __init__(self, context=None):
            self.context = context

    astrbot = types.ModuleType("astrbot")
    astrbot.__path__ = []

    api = types.ModuleType("astrbot.api")
    api.AstrBotConfig = dict
    api.logger = logger

    event_mod = types.ModuleType("astrbot.api.event")
    event_mod.AstrMessageEvent = AstrMessageEvent
    event_mod.MessageChain = MessageChain
    event_mod.filter = _Filter

    components = types.ModuleType("astrbot.api.message_components")
    components.Plain = Plain

    star_mod = types.ModuleType("astrbot.api.star")
    star_mod.Context = type("Context", (), {})
    star_mod.Star = Star

    sys.modules["astrbot"] = astrbot
    sys.modules["astrbot.api"] = api
    sys.modules["astrbot.api.event"] = event_mod
    sys.modules["astrbot.api.message_components"] = components
    sys.modules["astrbot.api.star"] = star_mod


_install_astrbot_stubs()

from astrbot.api.event import MessageChain  # noqa: E402
from astrbot.api.message_components import Plain  # noqa: E402

_spec = importlib.util.spec_from_file_location("output_beautifier_under_test", ROOT / "main.py")
mod = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = mod
_spec.loader.exec_module(mod)


class FakeResult:
    def __init__(self, text="", *, llm=True, streaming=False, chain=None):
        self.chain = chain if chain is not None else [Plain(text)]
        self._llm = llm
        self.async_stream = object() if streaming else None
        self.result_content_type = types.SimpleNamespace(
            name="STREAMING_FINISH" if streaming else ("LLM_RESULT" if llm else "GENERAL_RESULT")
        )

    def is_llm_result(self):
        return self._llm


class FakeEvent:
    def __init__(self, result, umo="bot:GroupMessage:123"):
        self.result = result
        self.unified_msg_origin = umo

    def get_result(self):
        return self.result

    def get_sender_name(self):
        return "测试用户"

    def get_sender_id(self):
        return "123"

    def _outline_chain(self, chain):
        return "".join(getattr(component, "text", str(component)) for component in chain)


class FakeContext:
    def __init__(self, fail_at=None, providers=None, using_provider=None):
        self.sent = []
        self.fail_at = fail_at
        self.providers = providers or {}
        self.using_provider = using_provider

    async def send_message(self, umo, chain):
        if self.fail_at is not None and len(self.sent) == self.fail_at:
            raise RuntimeError("send failed")
        self.sent.append(("".join(c.text for c in chain.chain if isinstance(c, Plain)), umo))

    def get_provider_by_id(self, provider_id):
        return self.providers.get(provider_id)

    def get_using_provider(self, umo=None):
        return self.using_provider


class FakeProvider:
    def __init__(self, reply="", fail=False, usage=None):
        self.reply = reply
        self.fail = fail
        self.usage = usage
        self.calls = []

    async def text_chat(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail:
            raise RuntimeError("provider failed")
        data = {"completion_text": self.reply}
        if self.usage is not None:
            data["usage"] = self.usage
        return types.SimpleNamespace(**data)


class Image:
    """非 Plain 组件占位。"""


DEFAULT_CONFIG = {
    "llm_polish": {
        "llm_polish_enabled": False,
        "llm_polish_provider_id": "",
        "llm_polish_prompt": mod.LLM_POLISH_SYSTEM_PROMPT,
        "llm_polish_always": False,
        "llm_polish_min_chars": 20,
        "llm_polish_max_chars": 1200,
    },
    "basic": {
        "enabled": True,
        "only_llm": True,
    },
    "replacement": {
        "replace_enabled": True,
        "replace_rules": [
            {"__template_key": "replace_rule", "find": "你", "replace": "主人"}
        ],
    },
    "beautify": {
        "clean_markdown": True,
        "convert_quotes": True,
        "convert_single_quotes": False,
        "convert_ellipsis": True,
        "normalize_punctuation": True,
        "normalize_whitespace": True,
    },
    "force_split": {
        "force_split_enabled": True,
        "force_split_rules": [],
    },
    "segmentation": {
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
        "split_delay_min_ms": 0,
        "split_delay_max_ms": 0,
    },
}


def make_plugin(context=None, **overrides):
    config = copy.deepcopy(DEFAULT_CONFIG)
    for key, value in overrides.items():
        if key in config and isinstance(config[key], dict):
            config[key].update(value)
            continue
        placed = False
        for section in config.values():
            if isinstance(section, dict) and key in section:
                section[key] = value
                placed = True
                break
        if not placed:
            config[key] = value
    return mod.OutputBeautifier(context, config)


def run_hook(plugin, event):
    asyncio.run(plugin.on_decorating_result(event))


class TestHook(unittest.TestCase):
    def test_short_llm_text_beautified_without_split(self):
        ctx = FakeContext()
        plugin = make_plugin(ctx)
        result = FakeResult('他说："你好"...')
        run_hook(plugin, FakeEvent(result))
        self.assertEqual(result.chain[0].text, "他说：“主人好”……")
        self.assertEqual(ctx.sent, [])

    def test_long_text_split_and_send(self):
        ctx = FakeContext()
        plugin = make_plugin(ctx, split_by_sections=False)
        text = (
            "第一段内容比较短。\n\n"
            "第二段内容也比较短，但是两段加起来超过六十字了吧？这样应该会被分成两条消息发送出去，看起来更舒服。"
        )
        result = FakeResult(text)
        run_hook(plugin, FakeEvent(result))
        self.assertEqual(len(ctx.sent), 1)
        self.assertTrue(ctx.sent[0][0].startswith("第一段内容比较短。"))
        self.assertTrue(result.chain[0].text.startswith("第二段内容也比较短"))
        combined = ctx.sent[0][0] + "\n\n" + result.chain[0].text
        self.assertEqual(combined, text)

    def test_section_mode_groups_screenshot_sections(self):
        ctx = FakeContext()
        plugin = make_plugin(ctx, split_min_total_chars=10)
        text = (
            "喵~好啦，人家认真讲一遍喵📖\n"
            "### 基本盘\n"
            "- 开发商：鹰角网络，2019年5月1日国服公测喵\n"
            "- 类型：策略塔防 + 卡牌养成 + 重剧情喵\n\n"
            "### 世界观（泰拉大陆）\n"
            "- 世界叫泰拉，有移动城市、天灾喵\n"
            "- 神秘的源石既是能源，也会导致矿石病，感染者被歧视喵\n\n"
            "- 玩家是罗德岛的博士，带阿米娅、凯尔希等干员四处行动喵\n"
            "- 主要势力：整合运动、龙门、乌萨斯等喵\n\n"
            "### 玩法\n"
            "- 关卡里部署干员在格子地图上挡敌人，看朝向、挡数、技能时机喵\n"
            "- 8大职业：先锋、近卫、重装、狙击、术师、医疗、辅助、特种喵\n\n"
            "### 常驻/活动玩法\n"
            "- 主线 + SideStory/故事集/插曲 + 限时活动喵\n"
            "- 危机合约、集成战略、保全派驻、剿灭作战、基建喵\n\n"
            "社区梗：前面说的 325、苦也这也言周 都是方舟圈的喵😺\n\n"
            "想了解某一块（剧情/干员/入坑建议）人家再展开喵~🐰"
        )
        result = FakeResult(text)
        run_hook(plugin, FakeEvent(result))
        all_messages = [item[0] for item in ctx.sent] + [result.chain[0].text]
        self.assertEqual(len(all_messages), 6)
        self.assertEqual(all_messages[0], "喵~好啦，人家认真讲一遍喵📖")
        self.assertTrue(all_messages[1].startswith("基本盘\n- 开发商"))
        self.assertIn("- 类型：策略塔防", all_messages[1])
        self.assertTrue(all_messages[2].startswith("世界观（泰拉大陆）\n- 世界叫泰拉"))
        self.assertIn("- 玩家是罗德岛的博士", all_messages[2])
        self.assertIn("- 主要势力：整合运动", all_messages[2])
        self.assertTrue(all_messages[3].startswith("玩法\n- 关卡里部署干员"))
        self.assertIn("- 8大职业", all_messages[3])
        self.assertTrue(all_messages[4].startswith("常驻/活动玩法\n- 主线"))
        self.assertIn("- 危机合约", all_messages[4])
        self.assertTrue(all_messages[5].startswith("社区梗："))
        self.assertIn("想了解某一块", all_messages[5])

    def test_delay_option_zero(self):
        ctx = FakeContext()
        plugin = make_plugin(
            ctx,
            split_by_sections=False,
            split_delay_min_ms=0,
            split_delay_max_ms=0,
            split_min_total_chars=10,
        )
        text = "\n\n".join(["第一段。", "第二段。", "第三段。"] * 3)
        result = FakeResult(text)
        run_hook(plugin, FakeEvent(result))
        self.assertGreater(len(ctx.sent), 0)

    def test_random_delay_uses_segment_length(self):
        ctx = FakeContext()
        plugin = make_plugin(
            ctx,
            split_by_sections=False,
            split_delay_by_chars=True,
            split_delay_per_char_min_ms=40,
            split_delay_per_char_max_ms=100,
            split_delay_min_ms=0,
            split_delay_max_ms=60000,
            split_min_total_chars=1,
        )
        calls = []

        def fake_pick(options, char_count=0):
            calls.append(char_count)
            return 0

        text = "第一段。\n\n第二段。\n\n第三段。"
        with mock.patch.object(mod, "pick_split_delay_ms", side_effect=fake_pick):
            run_hook(plugin, FakeEvent(FakeResult(text)))
        self.assertEqual(len(ctx.sent), 2)
        # 每次按“刚发出的那一段”的字数取间隔
        self.assertEqual(calls, [len("第一段。"), len("第二段。")])

    def test_random_delay_drawn_per_segment(self):
        ctx = FakeContext()
        plugin = make_plugin(
            ctx,
            split_by_sections=False,
            split_delay_min_ms=100,
            split_delay_max_ms=700,
            split_min_total_chars=1,
        )
        sleeps = []

        async def fake_sleep(seconds):
            sleeps.append(seconds)

        text = "第一段。\n\n第二段。\n\n第三段。"
        with mock.patch.object(mod, "pick_split_delay_ms", side_effect=[100, 700]) as picker, mock.patch.object(
            mod.asyncio, "sleep", new=fake_sleep
        ):
            run_hook(plugin, FakeEvent(FakeResult(text)))
        self.assertEqual(len(ctx.sent), 2)
        self.assertEqual(picker.call_count, 2)
        self.assertEqual(sleeps, [0.1, 0.7])

    def test_human_like_large_delay_range(self):
        ctx = FakeContext()
        plugin = make_plugin(
            ctx, split_delay_min_ms=3000, split_delay_max_ms=15000
        )
        opts = plugin._formatter_options()
        self.assertEqual(opts["split_delay_min_ms"], 3000)
        self.assertEqual(opts["split_delay_max_ms"], 15000)

    def test_legacy_fixed_delay_fallback(self):
        ctx = FakeContext()
        # 没有 min/max 时，旧 split_delay_ms 作为 min=max 使用
        plugin = make_plugin(
            ctx,
            split_by_sections=False,
            split_delay_ms=150,
            split_min_total_chars=1,
        )
        plugin.config["segmentation"].pop("split_delay_min_ms", None)
        plugin.config["segmentation"].pop("split_delay_max_ms", None)
        sleeps = []

        async def fake_sleep(seconds):
            sleeps.append(seconds)

        text = "第一段。\n\n第二段。\n\n第三段。"
        with mock.patch.object(mod, "pick_split_delay_ms", wraps=mod.pick_split_delay_ms), mock.patch.object(
            mod.asyncio, "sleep", new=fake_sleep
        ):
            run_hook(plugin, FakeEvent(FakeResult(text)))
        self.assertEqual(sleeps, [0.15, 0.15])

    def _llm_weather_plugin(self, provider, **overrides):
        ctx = FakeContext(providers={"cheap": provider})
        config = {
            "llm_polish_enabled": True,
            "llm_polish_provider_id": "cheap",
            "split_min_total_chars": 60,
        }
        config.update(overrides)
        return ctx, make_plugin(ctx, **config)

    def test_llm_polish_splits_weather_message(self):
        weather = (
            "桂林今天雨夹雪转多云，1 ~ 4℃，北风3-4级喵。"
            "这边很冷，你记得穿厚点，出门要小心路滑喵。"
        )
        reply = (
            "桂林今天雨夹雪转多云，1～4℃，北风3～4级喵。\n\n"
            "这边很冷，主人记得穿厚点，出门要小心路滑喵。"
        )
        provider = FakeProvider(reply=reply)
        ctx, plugin = self._llm_weather_plugin(provider)
        result = FakeResult(weather)
        run_hook(plugin, FakeEvent(result))
        self.assertEqual(len(provider.calls), 1)
        kwargs = provider.calls[0]
        self.assertEqual(kwargs["contexts"], [])
        self.assertIn("排版", kwargs["system_prompt"])
        self.assertIn("桂林今天", kwargs["prompt"])
        self.assertIn("主人", kwargs["prompt"])
        self.assertEqual(kwargs["max_tokens"], 256)
        all_messages = [item[0] for item in ctx.sent] + [result.chain[0].text]
        self.assertEqual(len(all_messages), 2)
        self.assertEqual(all_messages[0], "桂林今天雨夹雪转多云，1～4℃，北风3～4级喵。")
        self.assertEqual(
            all_messages[1], "这边很冷，主人记得穿厚点，出门要小心路滑喵。"
        )

    def test_prepare_to_send_logged_for_each_segment(self):
        ctx = FakeContext()
        plugin = make_plugin(
            ctx,
            split_by_sections=False,
            split_min_total_chars=1,
            split_max_segments=8,
            split_delay_min_ms=0,
            split_delay_max_ms=0,
        )
        text = "第一段内容。\n\n第二段内容。\n\n第三段内容。"
        result = FakeResult(text)
        with mock.patch.object(mod.logger, "info") as info:
            run_hook(plugin, FakeEvent(result))
        self.assertEqual(len(ctx.sent), 2)
        logs = [
            str(call.args[0])
            for call in info.call_args_list
            if call.args and "Prepare to send" in str(call.args[0])
        ]
        self.assertEqual(len(logs), 2)
        self.assertIn("测试用户/123", logs[0])
        self.assertTrue(logs[0].endswith("第一段内容。"))
        self.assertTrue(logs[1].endswith("第二段内容。"))
        # 最后一段由 AstrBot RespondStage 负责打印，插件本身不重复打印
        self.assertFalse(any("第三段内容" in log for log in logs))

    def test_token_usage_values_from_token_usage_object(self):
        usage = types.SimpleNamespace(input_other=196, input_cached=4, output=42)
        self.assertEqual(mod._token_usage_values(types.SimpleNamespace(usage=usage)), (196, 4, 42, 242))
        usage2 = types.SimpleNamespace(input_other=100, input_cached=0, output=20, total=120)
        self.assertEqual(mod._token_usage_values(types.SimpleNamespace(usage=usage2)), (100, 0, 20, 120))

    def test_token_usage_values_from_dict_and_missing(self):
        resp = types.SimpleNamespace(
            usage={"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}
        )
        self.assertEqual(mod._token_usage_values(resp), (100, 0, 20, 120))
        self.assertIsNone(
            mod._token_usage_values(types.SimpleNamespace(completion_text="x"))
        )

    def test_llm_polish_logs_token_usage(self):
        reply = (
            "桂林今天雨夹雪转多云，1～4℃，北风3～4级喵。\n\n"
            "这边很冷，主人记得穿厚点，出门要小心路滑喵。"
        )
        usage = types.SimpleNamespace(input_other=196, input_cached=4, output=42)
        provider = FakeProvider(reply=reply, usage=usage)
        ctx, plugin = self._llm_weather_plugin(provider)
        result = FakeResult(
            "桂林今天雨夹雪转多云，1 ~ 4℃，北风3-4级喵。"
            "这边很冷，你记得穿厚点，出门要小心路滑喵。"
        )
        with mock.patch.object(mod.logger, "info") as info:
            run_hook(plugin, FakeEvent(result))
        joined = " ".join(
            " ".join(str(arg) for arg in call.args) for call in info.call_args_list
        )
        self.assertIn("token", joined)
        self.assertIn("input=196", joined)
        self.assertIn("cached=4", joined)
        self.assertIn("output=42", joined)
        self.assertIn("total=242", joined)
        self.assertIn("cheap", joined)

    def test_llm_polish_missing_usage_logs_unknown(self):
        reply = (
            "桂林今天雨夹雪转多云，1～4℃，北风3～4级喵。\n\n"
            "这边很冷，主人记得穿厚点，出门要小心路滑喵。"
        )
        provider = FakeProvider(reply=reply)
        ctx, plugin = self._llm_weather_plugin(provider)
        with mock.patch.object(mod.logger, "info") as info:
            run_hook(
                plugin,
                FakeEvent(
                    FakeResult(
                        "桂林今天雨夹雪转多云，1 ~ 4℃，北风3-4级喵。"
                        "这边很冷，你记得穿厚点，出门要小心路滑喵。"
                    )
                ),
            )
        joined = " ".join(
            " ".join(str(arg) for arg in call.args) for call in info.call_args_list
        )
        self.assertIn("token", joined)
        self.assertIn("未返回 usage", joined)

    def test_llm_polish_uses_custom_prompt(self):
        reply = (
            "桂林今天雨夹雪转多云，1～4℃，北风3～4级喵。\n\n"
            "这边很冷，主人记得穿厚点，出门要小心路滑喵。"
        )
        provider = FakeProvider(reply=reply)
        ctx, plugin = self._llm_weather_plugin(
            provider, llm_polish_prompt="自定义排版提示词"
        )
        result = FakeResult(
            "桂林今天雨夹雪转多云，1 ~ 4℃，北风3-4级喵。"
            "这边很冷，你记得穿厚点，出门要小心路滑喵。"
        )
        run_hook(plugin, FakeEvent(result))
        self.assertEqual(provider.calls[0]["system_prompt"], "自定义排版提示词")
        self.assertEqual(len(ctx.sent), 1)

    def test_llm_polish_empty_prompt_uses_default(self):
        reply = (
            "桂林今天雨夹雪转多云，1～4℃，北风3～4级喵。\n\n"
            "这边很冷，主人记得穿厚点，出门要小心路滑喵。"
        )
        provider = FakeProvider(reply=reply)
        ctx, plugin = self._llm_weather_plugin(provider, llm_polish_prompt="   ")
        run_hook(
            plugin,
            FakeEvent(
                FakeResult(
                    "桂林今天雨夹雪转多云，1 ~ 4℃，北风3-4级喵。"
                    "这边很冷，你记得穿厚点，出门要小心路滑喵。"
                )
            ),
        )
        self.assertEqual(
            provider.calls[0]["system_prompt"], mod.LLM_POLISH_SYSTEM_PROMPT
        )

    def test_force_split_before_trigger_on_short_message(self):
        ctx = FakeContext()
        plugin = make_plugin(
            ctx,
            force_split_enabled=True,
            force_split_rules=[
                {"__template_key": "force_split_rule", "text": "第一部分", "position": "前"}
            ],
            split_delay_min_ms=0,
            split_delay_max_ms=0,
        )
        result = FakeResult("开场白。第一部分内容。")
        run_hook(plugin, FakeEvent(result))
        all_messages = [item[0] for item in ctx.sent] + [result.chain[0].text]
        self.assertEqual(all_messages, ["开场白。", "第一部分内容。"])

    def test_force_split_after_trigger(self):
        ctx = FakeContext()
        plugin = make_plugin(
            ctx,
            force_split_rules=[
                {"__template_key": "force_split_rule", "text": "。", "position": "后"}
            ],
            split_delay_min_ms=0,
            split_delay_max_ms=0,
        )
        result = FakeResult("第一句。第二句。第三句。")
        run_hook(plugin, FakeEvent(result))
        all_messages = [item[0] for item in ctx.sent] + [result.chain[0].text]
        self.assertEqual(all_messages, ["第一句。", "第二句。", "第三句。"])

    def test_force_split_works_with_split_disabled(self):
        ctx = FakeContext()
        plugin = make_plugin(
            ctx,
            split_enabled=False,
            force_split_enabled=True,
            force_split_rules=[{"text": "第二段", "position": "前"}],
            split_delay_min_ms=0,
            split_delay_max_ms=0,
        )
        result = FakeResult("第一段。第二段。")
        run_hook(plugin, FakeEvent(result))
        all_messages = [item[0] for item in ctx.sent] + [result.chain[0].text]
        self.assertEqual(all_messages, ["第一段。", "第二段。"])

    def test_force_split_disabled(self):
        ctx = FakeContext()
        plugin = make_plugin(
            ctx,
            force_split_enabled=False,
            force_split_rules=[{"text": "第二段", "position": "前"}],
        )
        result = FakeResult("第一段。第二段。")
        run_hook(plugin, FakeEvent(result))
        self.assertEqual(ctx.sent, [])
        self.assertEqual(result.chain[0].text, "第一段。第二段。")

    def test_force_split_after_llm_segments(self):
        reply = (
            "桂林今天雨夹雪转多云，1～4℃，北风3～4级喵。\n\n"
            "这边很冷，主人记得穿厚点，出门要小心路滑喵。"
        )
        provider = FakeProvider(reply=reply)
        ctx, plugin = self._llm_weather_plugin(
            provider,
            force_split_enabled=True,
            force_split_rules=[{"text": "主人", "position": "前"}],
            split_delay_min_ms=0,
            split_delay_max_ms=0,
        )
        result = FakeResult(
            "桂林今天雨夹雪转多云，1 ~ 4℃，北风3-4级喵。"
            "这边很冷，你记得穿厚点，出门要小心路滑喵。"
        )
        run_hook(plugin, FakeEvent(result))
        all_messages = [item[0] for item in ctx.sent] + [result.chain[0].text]
        self.assertEqual(
            all_messages,
            [
                "桂林今天雨夹雪转多云，1～4℃，北风3～4级喵。",
                "这边很冷，",
                "主人记得穿厚点，出门要小心路滑喵。",
            ],
        )

    def test_llm_polish_uses_llm_segments_without_auto_rules(self):
        reply = "\n\n".join(f"第{i}段。" for i in range(1, 10))
        provider = FakeProvider(reply=reply)
        ctx = FakeContext(providers={"cheap": provider})
        plugin = make_plugin(
            ctx,
            llm_polish_enabled=True,
            llm_polish_provider_id="cheap",
            llm_polish_always=True,
            split_max_segments=3,
            split_target_chars=40,
            split_min_total_chars=60,
            split_delay_min_ms=0,
            split_delay_max_ms=0,
        )
        original = "原来的回复内容比较长，包含多个句子。第二句话也在这里，用来测试润色。"
        result = FakeResult(original)
        run_hook(plugin, FakeEvent(result))
        all_messages = [item[0] for item in ctx.sent] + [result.chain[0].text]
        # 润色后直接按 LLM 的 9 个空行分段发送：不合并到 max_segments=3、
        # 不因 min_total=60 合并、也不按 target=40 再拆。
        self.assertEqual(len(all_messages), 9)
        self.assertEqual(all_messages[0], "第1段。")
        self.assertEqual(all_messages[-1], "第9段。")

    def test_llm_polish_single_paragraph_not_auto_split(self):
        reply = (
            "第一句话比较长一些，包含了足够多的内容。"
            "第二句话也比较长一些，继续补充说明。"
            "第三句话还在这里，用来测试长段落不会被自动拆分。"
        )
        provider = FakeProvider(reply=reply)
        ctx = FakeContext(providers={"cheap": provider})
        plugin = make_plugin(
            ctx,
            llm_polish_enabled=True,
            llm_polish_provider_id="cheap",
            llm_polish_always=True,
            split_target_chars=40,
            split_min_total_chars=1,
            split_delay_min_ms=0,
            split_delay_max_ms=0,
        )
        original = "桂林今天雨夹雪转多云。这边很冷，出门要小心路滑喵。"
        result = FakeResult(original)
        run_hook(plugin, FakeEvent(result))
        # LLM 只给了一段（没有空行），不再走自动分段按长度切
        self.assertEqual(ctx.sent, [])
        self.assertEqual(result.chain[0].text, reply)

    def test_llm_polish_split_disabled_sends_single(self):
        reply = "第一段。\n\n第二段。"
        provider = FakeProvider(reply=reply)
        ctx = FakeContext(providers={"cheap": provider})
        plugin = make_plugin(
            ctx,
            llm_polish_enabled=True,
            llm_polish_provider_id="cheap",
            llm_polish_always=True,
            llm_polish_min_chars=0,
            split_enabled=False,
            split_delay_min_ms=0,
            split_delay_max_ms=0,
        )
        result = FakeResult(reply)
        run_hook(plugin, FakeEvent(result))
        self.assertEqual(ctx.sent, [])
        self.assertEqual(result.chain[0].text, reply)

    def test_llm_polish_auto_skips_structured_sections(self):
        provider = FakeProvider(reply="不应该被调用")
        ctx = FakeContext(providers={"cheap": provider})
        plugin = make_plugin(
            ctx,
            llm_polish_enabled=True,
            llm_polish_provider_id="cheap",
            split_min_total_chars=10,
        )
        text = (
            "### 基本盘\n- 开发商：鹰角网络，内容比较长一些喵\n- 类型：策略塔防，内容也比较长喵\n\n"
            "### 玩法\n- 关卡部署干员，内容比较长一些喵\n- 8大职业，内容也比较长一些喵"
        )
        result = FakeResult(text)
        run_hook(plugin, FakeEvent(result))
        self.assertEqual(provider.calls, [])
        self.assertGreater(len(ctx.sent), 0)

    def test_llm_polish_auto_skips_short_single_message(self):
        provider = FakeProvider(reply="不应该被调用")
        ctx, plugin = self._llm_weather_plugin(provider)
        result = FakeResult("晚安喵。")
        run_hook(plugin, FakeEvent(result))
        self.assertEqual(provider.calls, [])
        self.assertEqual(ctx.sent, [])

    def test_llm_polish_always_calls_structured_text(self):
        reply = (
            "基本盘\n- 开发商：鹰角网络，内容比较长一些喵\n- 类型：策略塔防，内容也比较长喵\n\n"
            "玩法\n- 关卡部署干员，内容比较长一些喵\n- 8大职业，内容也比较长一些喵"
        )
        provider = FakeProvider(reply=reply)
        ctx = FakeContext(providers={"cheap": provider})
        plugin = make_plugin(
            ctx,
            llm_polish_enabled=True,
            llm_polish_provider_id="cheap",
            llm_polish_always=True,
            split_min_total_chars=10,
        )
        result = FakeResult(reply)
        run_hook(plugin, FakeEvent(result))
        self.assertEqual(len(provider.calls), 1)
        self.assertGreater(len(ctx.sent), 0)

    def test_llm_polish_failure_falls_back(self):
        provider = FakeProvider(fail=True)
        ctx, plugin = self._llm_weather_plugin(provider)
        weather = (
            "桂林今天雨夹雪转多云，1 ~ 4℃，北风3-4级喵。"
            "这边很冷，你记得穿厚点，出门要小心路滑喵。"
        )
        result = FakeResult(weather)
        run_hook(plugin, FakeEvent(result))
        self.assertEqual(len(provider.calls), 1)
        self.assertEqual(ctx.sent, [])
        self.assertIn("桂林今天", result.chain[0].text)
        self.assertIn("主人", result.chain[0].text)

    def test_llm_polish_empty_reply_falls_back(self):
        provider = FakeProvider(reply="")
        ctx, plugin = self._llm_weather_plugin(provider)
        result = FakeResult("桂林今天雨夹雪转多云。这边很冷，出门要小心路滑喵。")
        run_hook(plugin, FakeEvent(result))
        self.assertEqual(ctx.sent, [])
        self.assertIn("桂林今天", result.chain[0].text)

    def test_llm_polish_disabled_does_not_call(self):
        provider = FakeProvider(reply="不应该被调用")
        ctx, plugin = self._llm_weather_plugin(
            provider, llm_polish_enabled=False
        )
        result = FakeResult("桂林今天雨夹雪转多云。这边很冷，出门要小心路滑喵。")
        run_hook(plugin, FakeEvent(result))
        self.assertEqual(provider.calls, [])
        self.assertEqual(ctx.sent, [])

    def test_llm_polish_uses_current_provider_when_unset(self):
        provider = FakeProvider(
            reply="桂林今天雨夹雪转多云。\n\n这边很冷，出门要小心路滑喵。"
        )
        ctx = FakeContext(using_provider=provider)
        plugin = make_plugin(
            ctx,
            llm_polish_enabled=True,
            llm_polish_provider_id="",
            split_min_total_chars=60,
        )
        result = FakeResult("桂林今天雨夹雪转多云。这边很冷，出门要小心路滑喵。")
        run_hook(plugin, FakeEvent(result))
        self.assertEqual(len(provider.calls), 1)
        self.assertEqual(len(ctx.sent), 1)

    def test_llm_sanitize_output(self):
        self.assertEqual(
            mod._sanitize_llm_polish_output("```text\n你好，世界。\n```", "你好，世界。"),
            "你好，世界。",
        )
        self.assertEqual(
            mod._sanitize_llm_polish_output("排版后：\n你好，世界。", "你好，世界。"),
            "你好，世界。",
        )
        self.assertIsNone(mod._sanitize_llm_polish_output("", "你好，世界。"))
        self.assertIsNone(mod._sanitize_llm_polish_output("抱歉，我无法处理。", "你好，世界。"))

    def test_config_groups_nested_and_legacy(self):
        nested = mod.OutputBeautifier(
            FakeContext(),
            {
                "basic": {"enabled": False, "only_llm": False},
                "segmentation": {"split_target_chars": 200},
            },
        )
        self.assertFalse(nested._cfg("enabled"))
        self.assertEqual(nested._cfg("split_target_chars"), 200)
        flat = mod.OutputBeautifier(
            FakeContext(), {"enabled": False, "split_target_chars": 123}
        )
        self.assertFalse(flat._cfg("enabled"))
        self.assertEqual(flat._cfg("split_target_chars"), 123)
        both = mod.OutputBeautifier(
            None, {"segmentation": {"split_target_chars": 200}, "split_target_chars": 100}
        )
        self.assertEqual(both._cfg("split_target_chars"), 200)

    def test_only_llm_skips_other_results(self):
        ctx = FakeContext()
        plugin = make_plugin(ctx)
        result = FakeResult('"固定文案"', llm=False)
        run_hook(plugin, FakeEvent(result))
        self.assertEqual(result.chain[0].text, '"固定文案"')
        self.assertEqual(ctx.sent, [])

    def test_only_llm_false_processes_other_results(self):
        ctx = FakeContext()
        plugin = make_plugin(ctx, only_llm=False)
        result = FakeResult('"固定文案"', llm=False)
        run_hook(plugin, FakeEvent(result))
        self.assertEqual(result.chain[0].text, "“固定文案”")

    def test_streaming_skipped(self):
        ctx = FakeContext()
        plugin = make_plugin(ctx)
        result = FakeResult('"流式"', streaming=True)
        run_hook(plugin, FakeEvent(result))
        self.assertEqual(result.chain[0].text, '"流式"')
        self.assertEqual(ctx.sent, [])

    def test_non_plain_chain_only_beautifies_text(self):
        ctx = FakeContext()
        plugin = make_plugin(ctx)
        result = FakeResult(chain=[Image(), Plain('看"这里"'), Image()])
        run_hook(plugin, FakeEvent(result))
        self.assertEqual(len(result.chain), 3)
        self.assertIsInstance(result.chain[0], Image)
        self.assertEqual(result.chain[1].text, "看“这里”")
        self.assertEqual(ctx.sent, [])

    def test_split_disabled(self):
        ctx = FakeContext()
        plugin = make_plugin(ctx, split_enabled=False)
        text = "第一段。\n\n第二段，" * 20
        result = FakeResult(text)
        run_hook(plugin, FakeEvent(result))
        self.assertEqual(ctx.sent, [])
        self.assertEqual(result.chain[0].text, text)

    def test_no_context_falls_back_to_single_message(self):
        plugin = make_plugin(None, split_by_sections=False)
        text = "第一段。\n\n第二段内容比较长一些，应该被自动分段，但是这里没有 context 可以发送。" * 2
        result = FakeResult(text)
        run_hook(plugin, FakeEvent(result))
        self.assertEqual(len(result.chain), 1)
        self.assertIn("第一段。", result.chain[0].text)

    def test_send_failure_falls_back_to_remaining(self):
        ctx = FakeContext(fail_at=0)
        plugin = make_plugin(ctx, split_by_sections=False)
        text = "第一段内容。\n\n第二段内容比较长，这里测试发送失败时的回退逻辑，不能丢失正文。" * 3
        result = FakeResult(text)
        run_hook(plugin, FakeEvent(result))
        self.assertEqual(ctx.sent, [])
        self.assertEqual(len(result.chain), 1)
        self.assertIn("第一段内容。", result.chain[0].text)

    def test_send_partial_failure_keeps_remaining(self):
        ctx = FakeContext(fail_at=1)
        plugin = make_plugin(ctx, split_by_sections=False, split_max_segments=4)
        text = "\n\n".join(["第一段。", "第二段。", "第三段。", "第四段。"] * 3)
        result = FakeResult(text)
        run_hook(plugin, FakeEvent(result))
        self.assertEqual(len(ctx.sent), 1)
        remaining = result.chain[0].text
        self.assertTrue(remaining)

    def test_idempotent(self):
        ctx = FakeContext()
        plugin = make_plugin(ctx, split_by_sections=False)
        result = FakeResult('第一段。\n\n第二段内容比较长一些，应该被自动分段发送出去，看起来更舒服。' * 2)
        event = FakeEvent(result)
        run_hook(plugin, event)
        first = [c.text for c in result.chain]
        sent_first = list(ctx.sent)
        run_hook(plugin, event)
        self.assertEqual([c.text for c in result.chain], first)
        self.assertEqual(ctx.sent, sent_first)

    def test_disabled(self):
        ctx = FakeContext()
        plugin = make_plugin(ctx, enabled=False)
        result = FakeResult('"你好"')
        run_hook(plugin, FakeEvent(result))
        self.assertEqual(result.chain[0].text, '"你好"')

    def test_options_passed(self):
        ctx = FakeContext()
        plugin = make_plugin(
            ctx, convert_quotes=False, clean_markdown=False, replace_enabled=False
        )
        result = FakeResult('**"你好"**')
        run_hook(plugin, FakeEvent(result))
        self.assertEqual(result.chain[0].text, '**"你好"**')

    def test_replacement_rules(self):
        ctx = FakeContext()
        plugin = make_plugin(
            ctx,
            replace_rules=[
                {"__template_key": "replace_rule", "find": "你", "replace": "主人"},
                {"__template_key": "replace_rule", "find": "我", "replace": "本喵"},
            ],
        )
        result = FakeResult("你好，我是猫猫。")
        run_hook(plugin, FakeEvent(result))
        self.assertEqual(result.chain[0].text, "主人好，本喵是猫猫。")

    def test_legacy_string_rules_still_supported(self):
        ctx = FakeContext()
        plugin = make_plugin(ctx, replace_rules="你=主人\n我=本喵")
        result = FakeResult("你好，我是猫猫。")
        run_hook(plugin, FakeEvent(result))
        self.assertEqual(result.chain[0].text, "主人好，本喵是猫猫。")

    def test_replacement_in_split_messages(self):
        ctx = FakeContext()
        plugin = make_plugin(ctx, split_by_sections=False, split_min_total_chars=10)
        text = "你好，今天过得怎么样？\n\n我很好，谢谢你的关心，主人！"
        result = FakeResult(text)
        run_hook(plugin, FakeEvent(result))
        sent = ctx.sent[0][0] + "\n\n" + result.chain[0].text
        self.assertIn("主人", sent)
        self.assertNotIn("你", sent)


if __name__ == "__main__":
    unittest.main(verbosity=2)
