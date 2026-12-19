# -*- coding: utf-8 -*-
"""formatter.py 的纯文本单元测试。"""

import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from formatter import (  # noqa: E402
    apply_replacements,
    beautify_text,
    force_split_segments,
    normalize_options,
    parse_force_split_rules,
    parse_replace_rules,
    pick_split_delay_ms,
    split_llm_segments,
    split_messages,
)


class TestQuotes(unittest.TestCase):
    def test_double_quotes(self):
        self.assertEqual(
            beautify_text('他说："你好"，然后走了...'),
            "他说：“你好”，然后走了……",
        )

    def test_english_double_quotes(self):
        self.assertEqual(
            beautify_text('He said "hello" and left...'),
            "He said “hello” and left……",
        )

    def test_odd_quote_left_alone(self):
        out = beautify_text('He said "hello')
        self.assertIn('"', out)

    def test_quotes_inside_inline_code_untouched(self):
        out = beautify_text('代码 `print("hello")` 和 "引号"')
        self.assertEqual(out, '代码 print("hello") 和 “引号”')

    def test_quotes_inside_code_block_untouched(self):
        out = beautify_text('before "x"\n\n```python\nprint("hi...")\n```\n\nafter "y"')
        self.assertIn('print("hi...")', out)
        self.assertIn("“x”", out)
        self.assertIn("“y”", out)

    def test_url_not_altered(self):
        url = "https://example.com/a?x=1&y=2"
        out = beautify_text(f'访问 "{url}"')
        self.assertEqual(out, f"访问 “{url}”")

    def test_quotes_disabled(self):
        out = beautify_text('他说："你好"', {"convert_quotes": False})
        self.assertIn('"你好"', out)

    def test_single_quotes_optional(self):
        default = beautify_text("他说:'你好'")
        self.assertEqual(default, "他说：'你好'")
        out = beautify_text("他说:'你好'", {"convert_single_quotes": True})
        self.assertEqual(out, "他说：‘你好’")

    def test_single_quotes_need_double_quote_feature_enabled(self):
        # convert_quotes 是“引号转换”总开关；关闭后单引号也不转
        out = beautify_text(
            "他说:'你好'", {"convert_quotes": False, "convert_single_quotes": True}
        )
        self.assertEqual(out, "他说：'你好'")

    def test_english_apostrophe_not_single_quote(self):
        out = beautify_text("Don't stop, it's fine.", {"convert_single_quotes": True})
        self.assertEqual(out, "Don't stop, it's fine.")


class TestReplacement(unittest.TestCase):
    def test_basic_replacement(self):
        out = beautify_text('你好，"你"', {"replace_rules": "你=主人"})
        self.assertEqual(out, "主人好，“主人”")

    def test_parse_rule_formats(self):
        rules = parse_replace_rules(
            "# 注释\n\n你=主人\n我=>本喵\n他→TA\n她->她\n=空源\n"
        )
        self.assertEqual(
            rules,
            [("你", "主人"), ("我", "本喵"), ("他", "TA"), ("她", "她")],
        )

    def test_template_list_rules(self):
        rules = parse_replace_rules(
            [
                {"__template_key": "replace_rule", "find": "你", "replace": "主人"},
                {"__template_key": "replace_rule", "find": "我", "replace": ""},
            ]
        )
        self.assertEqual(rules, [("你", "主人"), ("我", "")])

    def test_rule_escapes(self):
        rules = parse_replace_rules(
            [
                {"find": "\\n", "replace": " / "},
                {"find": "\\t", "replace": "    "},
                {"find": "\\s", "replace": " "},
            ]
        )
        self.assertEqual(rules, [("\n", " / "), ("\t", "    "), (" ", " ")])

    def test_template_rule_in_beautify(self):
        out = beautify_text(
            '你好，"你"',
            {
                "replace_rules": [
                    {"__template_key": "replace_rule", "find": "你", "replace": "主人"}
                ]
            },
        )
        self.assertEqual(out, "主人好，“主人”")

    def test_replace_newline_before_split(self):
        out = beautify_text(
            "第一句。第二句。",
            {"replace_rules": [{"find": "。", "replace": "\\n\\n"}]},
        )
        self.assertEqual(out, "第一句\n\n第二句")
        segments = split_messages(
            out,
            {
                "replace_rules": [],
                "split_min_total_chars": 1,
            },
        )
        self.assertGreaterEqual(len(segments), 2)

    def test_multiple_rules_and_order(self):
        out = beautify_text(
            "我帮你看，他说你好。",
            {"replace_rules": "我=>本喵\n你→主人\n他->TA"},
        )
        self.assertEqual(out, "本喵帮主人看，TA说主人好。")

    def test_sequential_replacements(self):
        out = beautify_text("你好", {"replace_rules": "你=主人\n主人=大人"})
        self.assertEqual(out, "大人好")

    def test_replacement_target_is_beautified(self):
        out = beautify_text("你好", {"replace_rules": '你="主人"'})
        self.assertEqual(out, "“主人”好")

    def test_code_and_url_protected(self):
        text = '代码 `你` 和 "你" https://example.com/你'
        out = beautify_text(text, {"replace_rules": "你=主人"})
        self.assertEqual(out, "代码 你 和 “主人” https://example.com/你")

    def test_apply_replacements_standalone(self):
        out = apply_replacements("你 `你` https://example.com/你", "你=主人")
        self.assertEqual(out, "主人 `你` https://example.com/你")

    def test_replace_disabled(self):
        out = beautify_text(
            "你好", {"replace_enabled": False, "replace_rules": "你=主人"}
        )
        self.assertEqual(out, "你好")

    def test_empty_rules(self):
        out = beautify_text("你好", {"replace_rules": ""})
        self.assertEqual(out, "你好")


class TestEllipsisAndPunctuation(unittest.TestCase):
    def test_ellipsis(self):
        self.assertEqual(beautify_text("wait..."), "wait……")
        self.assertEqual(beautify_text("wait......"), "wait……")
        self.assertEqual(beautify_text("等等。。。"), "等等……")

    def test_punctuation_adjacent_to_chinese(self):
        self.assertEqual(beautify_text("你好,世界!"), "你好，世界！")
        self.assertEqual(beautify_text("真的吗?"), "真的吗？")
        self.assertEqual(beautify_text("注意:看这里;然后"), "注意：看这里；然后")
        self.assertEqual(beautify_text("这是(测试)"), "这是（测试）")

    def test_numbers_and_time_untouched(self):
        self.assertEqual(
            beautify_text("版本 1.2.3，时间 12:30，价格 1,000 元."),
            "版本 1.2.3，时间 12:30，价格 1,000 元。",
        )
        self.assertEqual(beautify_text("1,000 和 3.14"), "1,000 和 3.14")

    def test_spaces_around_cjk_punctuation(self):
        self.assertEqual(beautify_text("你好 ， 世界"), "你好，世界")
        self.assertEqual(beautify_text("你好， 世界"), "你好，世界")

    def test_punctuation_disabled(self):
        out = beautify_text("你好,世界!", {"normalize_punctuation": False})
        self.assertEqual(out, "你好,世界!")

    def test_url_with_query_not_split(self):
        url = "https://example.com/a?x=1&y=2"
        out = beautify_text(f"请看 {url} 谢谢")
        self.assertIn(url, out)
        self.assertEqual(out, f"请看 {url} 谢谢")


class TestMarkdown(unittest.TestCase):
    def test_bold_heading_italic_strike(self):
        self.assertEqual(beautify_text("**标题**"), "标题")
        self.assertEqual(beautify_text("### 小标题"), "小标题")
        self.assertEqual(beautify_text("*斜体*"), "斜体")
        self.assertEqual(beautify_text("~~删除~~"), "删除")

    def test_multiplication_and_identifier_untouched(self):
        self.assertEqual(beautify_text("2*3*4"), "2*3*4")
        self.assertEqual(beautify_text("snake_case_name"), "snake_case_name")
        self.assertEqual(beautify_text("2**3**4"), "2**3**4")

    def test_link_to_text(self):
        out = beautify_text("请看 [示例](https://example.com/a?x=1)")
        self.assertEqual(out, "请看 示例（https://example.com/a?x=1）")

    def test_clean_markdown_disabled(self):
        out = beautify_text("**标题** [示例](https://example.com)", {"clean_markdown": False})
        self.assertIn("**标题**", out)
        self.assertIn("[示例](https://example.com)", out)

    def test_markdown_table_and_list_not_destroyed(self):
        text = "- 项目1\n- 项目2\n\n| A | B |\n|---|---|\n| 1 | 2 |"
        out = beautify_text(text)
        self.assertIn("- 项目1", out)
        self.assertIn("| A | B |", out)


class TestWhitespace(unittest.TestCase):
    def test_trailing_and_blank_lines(self):
        self.assertEqual(beautify_text("第一行   \n\n\n\n第二行  "), "第一行\n\n第二行")

    def test_empty(self):
        self.assertEqual(beautify_text(""), "")
        self.assertEqual(beautify_text("   "), "   ")


class TestSplit(unittest.TestCase):
    def test_short_not_split(self):
        self.assertEqual(split_messages("短回复，不拆分。"), ["短回复，不拆分。"])

    def test_narrative_paragraphs_stay_together_by_default(self):
        text = (
            "第一段内容比较短。\n\n"
            "第二段内容也比较短，但是两段加起来超过六十字了吧？这样应该会被分成两条消息发送出去，看起来更舒服。"
        )
        # 默认按章节/内容逻辑：连续的解释性段落不再按 80 字乱切
        self.assertEqual(split_messages(text), [text])

    def test_two_paragraphs_length_mode(self):
        text = (
            "第一段内容比较短。\n\n"
            "第二段内容也比较短，但是两段加起来超过六十字了吧？这样应该会被分成两条消息发送出去，看起来更舒服。"
        )
        segments = split_messages(text, {"split_by_sections": False})
        self.assertEqual(len(segments), 2)
        self.assertEqual("\n\n".join(segments), text)

    def test_long_paragraph_sentences(self):
        sentence = "这是第一句话，包含一些内容。这是第二句话，也包含一些内容！这是第三句话，继续补充信息？这是第四句话，用来让段落变得足够长。"
        text = sentence + sentence
        # 单段超过目标长度时才继续按句子拆
        segments = split_messages(text, {"split_target_chars": 80})
        self.assertGreaterEqual(len(segments), 2)
        self.assertEqual("".join(segments), text)
        for seg in segments:
            self.assertLessEqual(len(seg), 80)

    def test_long_explanation_kept_whole_by_default(self):
        # 纯解释性长文（无标题/列表）默认整段保留，不再切碎
        text = (
            "出处：2024年3月11日，主播参加“仙术杯”第五届（集成战略肉鸽比赛），"
            "在第三层关底暴毙，结算只有325分喵，低得离谱，于是“325”就成了梗了喵。"
        )
        self.assertEqual(split_messages(beautify_text(text)), [text])

    def test_code_block_not_split(self):
        text = (
            "先看这段代码：\n\n"
            "```python\nfor i in range(10):\n    print(i)\n```\n\n"
            "然后解释一下代码的作用，这是一段比较长的解释文字。它应该被单独分成一条消息，而不是被拆开。"
        )
        segments = split_messages(text)
        # 开场白独立一条；代码块与它的解释归入同一节，代码完整保留
        self.assertEqual(len(segments), 2)
        code_segment = next(seg for seg in segments if "```python" in seg)
        self.assertIn("for i in range(10):", code_segment)
        self.assertIn("    print(i)", code_segment)
        self.assertIn("```\n\n然后解释一下代码的作用", code_segment)
        self.assertEqual(segments[0], "先看这段代码：")
        self.assertIn("解释一下代码的作用", code_segment)

    def test_url_never_split(self):
        sentence = "访问 https://example.com/very/long/path?with=query&and=more 获取更多信息。"
        text = sentence * 3
        segments = split_messages(text, {"split_target_chars": 80})
        self.assertEqual(len(segments), 3)
        for seg in segments:
            self.assertIn("https://example.com/very/long/path?with=query&and=more", seg)

    def test_headings_follow_next_paragraph(self):
        text = (
            "**标题一**\n\n这是第一段，包含\"引号\"和英文...\n\n"
            "### 小节\n- 项目1\n- 项目2\n- 项目3\n\n"
            "最后一段总结一下，内容稍微长一点点。"
        )
        cleaned = beautify_text(text)
        # 旧行为：开启 merge_short_headings 后，标题/小节跟随下一段
        segments = split_messages(cleaned, {"merge_short_headings": True})
        self.assertEqual(len(segments), 3)
        self.assertTrue(segments[0].startswith("标题一\n\n"))
        self.assertTrue(segments[1].startswith("小节\n- 项目1"))

    def test_paragraphs_split_by_default(self):
        text = (
            "**标题一**\n\n这是第一段，包含\"引号\"和英文...\n\n"
            "### 小节\n- 项目1\n- 项目2\n- 项目3\n\n"
            "最后一段总结一下，内容稍微长一点点。"
        )
        segments = split_messages(beautify_text(text))
        # 默认每个段落独立成条，不再把标题/引导语自动粘到下一段
        self.assertEqual(len(segments), 4)
        self.assertEqual(segments[0], "标题一")
        self.assertTrue(segments[1].startswith("这是第一段"))
        self.assertTrue(segments[2].startswith("小节"))
        self.assertTrue(segments[3].startswith("最后一段"))

    def test_first_paragraph_not_merged(self):
        text = (
            "喵~“325”是《明日方舟》圈的翻车梗喵🐱\n\n"
            "出处：2024年3月11日，主播参加“仙术杯”第五届（集成战略肉鸽比赛），"
            "在第三层关底暴毙，结算只有325分喵，低得离谱，于是“325”就成了梗了喵。"
        )
        segments = split_messages(beautify_text(text))
        self.assertGreaterEqual(len(segments), 2)
        self.assertEqual(segments[0], "喵~“325”是《明日方舟》圈的翻车梗喵🐱")

    def test_long_explanation_split_when_over_target(self):
        text = (
            "用法：谁翻车、低分、拉胯，就刷“325”；还有“苦也，这也言周”（ZC姓周）、"
            "“325大学”（凌晨3:25）这些衍生词喵；官方还专门给能天使模组加了325点血来玩梗喵🐱"
        )
        # 默认 300 字以内整段保留
        self.assertEqual(split_messages(beautify_text(text)), [text])
        # 单个章节超过目标长度时才继续拆
        segments = split_messages(beautify_text(text), {"split_target_chars": 80})
        self.assertGreaterEqual(len(segments), 2)
        self.assertEqual("".join(segments), text)
        for seg in segments:
            self.assertLessEqual(len(seg), 80)

    def test_overlong_single_sentence_prefers_comma(self):
        text = (
            "这是一句没有任何句号但是有逗号，而且非常非常长，需要拆成多条消息发送，"
            "否则会看起来很累，所以应该优先在逗号处断开，而不是把词从中间硬切开，"
            "这样才能保证每条消息读起来都比较自然舒服。"
        )
        segments = split_messages(text, {"split_target_chars": 80})
        self.assertGreaterEqual(len(segments), 2)
        self.assertEqual("".join(segments), text)
        self.assertTrue(segments[0].endswith(("，", ",", "；", ";", "、", "：", ":")))

    def test_max_segments(self):
        text = "\n\n".join(f"这是第{i}段，内容足够长，用来测试分段合并逻辑。" for i in range(1, 11))
        segments = split_messages(
            text, {"split_by_sections": False, "split_max_segments": 3}
        )
        self.assertEqual(len(segments), 3)
        self.assertEqual("\n\n".join(segments), text)

    def test_split_disabled(self):
        text = "第一段。\n\n第二段，内容也足够长，一起发送。" * 3
        self.assertEqual(split_messages(text, {"split_enabled": False}), [text])

    def test_split_below_min_total(self):
        text = "第一段。\n\n第二段。"
        self.assertEqual(split_messages(text), [text])

    def test_split_paragraphs_disabled(self):
        text = "第一段内容。\n\n第二段内容比较长，但是关闭按段落拆分后，只有超过目标长度才会按句子拆。"
        segments = split_messages(text, {"split_paragraphs": False})
        self.assertEqual(segments, [text])

    def test_sections_split_at_headings_and_keep_bullets(self):
        text = (
            "喵~好啦，人家认真讲一遍喵📖\n"
            "### 基本盘\n"
            "- 开发商：鹰角网络\n"
            "- 类型：策略塔防\n\n"
            "### 世界观（泰拉大陆）\n"
            "- 世界叫泰拉\n"
            "- 神秘的源石\n\n"
            "- 玩家是罗德岛的博士\n"
            "- 主要势力：整合运动\n\n"
            "### 玩法\n"
            "- 关卡里部署干员\n"
            "- 8大职业\n"
        )
        segments = split_messages(beautify_text(text))
        self.assertEqual(len(segments), 4)
        self.assertEqual(segments[0], "喵~好啦，人家认真讲一遍喵📖")
        self.assertTrue(segments[1].startswith("基本盘\n- 开发商：鹰角网络"))
        self.assertIn("- 类型：策略塔防", segments[1])
        self.assertTrue(segments[2].startswith("世界观（泰拉大陆）\n- 世界叫泰拉"))
        self.assertIn("- 神秘的源石", segments[2])
        self.assertIn("- 玩家是罗德岛的博士", segments[2])
        self.assertIn("- 主要势力：整合运动", segments[2])
        self.assertTrue(segments[3].startswith("玩法\n- 关卡里部署干员"))
        self.assertIn("- 8大职业", segments[3])

    def test_narrative_after_bullets_starts_new_section(self):
        text = (
            "### 基本盘\n"
            "- 项目一\n"
            "- 项目二\n\n"
            "以上就是基本介绍，希望有帮助。\n\n"
            "如果还想了解其他内容，可以继续问我。"
        )
        segments = split_messages(
            beautify_text(text), {"split_min_total_chars": 10}
        )
        self.assertEqual(len(segments), 2)
        self.assertTrue(segments[0].startswith("基本盘\n- 项目一"))
        self.assertIn("以上就是基本介绍", segments[1])
        self.assertIn("如果还想了解其他内容", segments[1])

    def test_split_llm_segments_uses_blank_lines_directly(self):
        text = (
            "桂林今天雨夹雪转多云，1～4℃，北风3～4级喵。\n\n"
            "这边很冷，主人记得穿厚点，出门要小心路滑喵。"
        )
        segments = split_llm_segments(text)
        self.assertEqual(len(segments), 2)
        self.assertEqual(segments[0], "桂林今天雨夹雪转多云，1～4℃，北风3～4级喵。")
        self.assertEqual(segments[1], "这边很冷，主人记得穿厚点，出门要小心路滑喵。")

    def test_split_llm_segments_ignores_auto_rules(self):
        # 少于 split_min_total_chars 也按模型空行发；9 段也不合并/不按 max 限制
        text = "\n\n".join(f"第{i}段。" for i in range(1, 10))
        self.assertEqual(len(split_llm_segments(text)), 9)
        # 单段再长也不按 split_target_chars 自动拆
        long_paragraph = "这是一段没有任何空行的长文字。" * 30
        self.assertEqual(split_llm_segments(long_paragraph), [long_paragraph])

    def test_split_llm_segments_keeps_code_block_intact(self):
        text = "先看代码：\n\n```python\nprint('a')\n\nprint('b')\n```\n\n然后解释一下。"
        segments = split_llm_segments(text)
        self.assertEqual(len(segments), 3)
        self.assertEqual(segments[0], "先看代码：")
        self.assertIn("print('a')\n\nprint('b')", segments[1])
        self.assertEqual(segments[2], "然后解释一下。")

    def test_parse_force_split_rules(self):
        rules = parse_force_split_rules(
            [
                {"__template_key": "force_split_rule", "text": "但是", "position": "前"},
                {"text": "喵。", "position": "后"},
                {"text": "\\n", "position": "前"},
                {"text": "", "position": "前"},
                "另外",
            ]
        )
        self.assertEqual(
            rules,
            [("但是", False), ("喵。", True), ("\n", False), ("另外", False)],
        )

    def test_force_split_before_and_after(self):
        self.assertEqual(
            force_split_segments(
                ["第一句。第二句。第三句。"],
                [{"text": "第二句", "position": "前"}],
            ),
            ["第一句。", "第二句。第三句。"],
        )
        self.assertEqual(
            force_split_segments(
                ["第一句。第二句。第三句。"],
                [{"text": "。", "position": "后"}],
            ),
            ["第一句。", "第二句。", "第三句。"],
        )

    def test_force_split_multiple_rules_sequential(self):
        segments = force_split_segments(
            ["甲，乙，丙。"],
            [
                {"text": "乙", "position": "前"},
                {"text": "，", "position": "后"},
            ],
        )
        self.assertEqual(segments, ["甲，", "乙，", "丙。"])

    def test_force_split_protects_code_url_and_plain_tokens(self):
        text = "访问 https://example.com/A 和 `code A`，A 在这里。"
        segments = force_split_segments(
            [text], [{"text": "A", "position": "前"}]
        )
        self.assertEqual(
            segments,
            ["访问 https://example.com/A 和 `code A`，", "A 在这里。"],
        )
        # 数字触发词不能把 URL/代码占位符里的数字当成分段点
        text2 = "第1段。链接 https://example.com/1 完。"
        segments2 = force_split_segments(
            [text2], [{"text": "1", "position": "前"}]
        )
        self.assertEqual(segments2, ["第", "1段。链接 https://example.com/1 完。"])

    def test_force_split_never_breaks_code_block(self):
        segments = [
            "前文。",
            "```python\nprint('A')\n\nprint('B')\n```",
            "后文。",
        ]
        self.assertEqual(
            force_split_segments(segments, [{"text": "print", "position": "前"}]),
            segments,
        )

    def test_force_split_empty_rules_returns_original(self):
        self.assertEqual(force_split_segments(["第一段。", "第二段。"], []), ["第一段。", "第二段。"])
        self.assertEqual(force_split_segments(["第一段。"], [{"text": ""}]), ["第一段。"])

    def test_options_normalization(self):
        opts = normalize_options({"split_target_chars": 1, "split_max_segments": 999})
        self.assertEqual(opts["split_target_chars"], 40)
        self.assertEqual(opts["split_max_segments"], 20)
        self.assertTrue(opts["split_enabled"])
        self.assertEqual(opts["split_min_total_chars"], 60)
        self.assertFalse(opts["merge_short_headings"])
        self.assertTrue(opts["split_by_sections"])
        self.assertTrue(opts["replace_enabled"])
        self.assertEqual(opts["replace_rules"], [])
        self.assertEqual(opts["split_target_chars"], 40)
        self.assertEqual(normalize_options()["split_target_chars"], 500)
        self.assertEqual(normalize_options()["split_max_segments"], 8)
        self.assertEqual(
            normalize_options({"split_target_chars": 5000})["split_target_chars"], 2000
        )

    def test_delay_range_normalization(self):
        opts = normalize_options({"split_delay_min_ms": 800, "split_delay_max_ms": 300})
        self.assertEqual(opts["split_delay_min_ms"], 300)
        self.assertEqual(opts["split_delay_max_ms"], 800)
        defaults = normalize_options()
        self.assertEqual(defaults["split_delay_min_ms"], 1000)
        self.assertEqual(defaults["split_delay_max_ms"], 30000)
        self.assertTrue(defaults["split_delay_by_chars"])
        self.assertEqual(defaults["split_delay_per_char_min_ms"], 40)
        self.assertEqual(defaults["split_delay_per_char_max_ms"], 100)

    def test_large_human_like_delay_range(self):
        opts = normalize_options(
            {
                "split_delay_by_chars": False,
                "split_delay_min_ms": 3000,
                "split_delay_max_ms": 15000,
            }
        )
        self.assertEqual(opts["split_delay_min_ms"], 3000)
        self.assertEqual(opts["split_delay_max_ms"], 15000)
        for _ in range(50):
            delay = pick_split_delay_ms(opts)
            self.assertGreaterEqual(delay, 3000)
            self.assertLessEqual(delay, 15000)
        # 上限为 60 秒，超过时夹到 60000
        opts = normalize_options(
            {"split_delay_min_ms": 5000, "split_delay_max_ms": 70000}
        )
        self.assertEqual(opts["split_delay_min_ms"], 5000)
        self.assertEqual(opts["split_delay_max_ms"], 60000)

    def test_pick_delay_by_char_count(self):
        opts = {
            "split_delay_by_chars": True,
            "split_delay_per_char_min_ms": 40,
            "split_delay_per_char_max_ms": 100,
            "split_delay_min_ms": 0,
            "split_delay_max_ms": 60000,
        }
        for _ in range(50):
            short_delay = pick_split_delay_ms(opts, char_count=10)
            self.assertGreaterEqual(short_delay, 400)
            self.assertLessEqual(short_delay, 1000)
            long_delay = pick_split_delay_ms(opts, char_count=100)
            self.assertGreaterEqual(long_delay, 4000)
            self.assertLessEqual(long_delay, 10000)
        # 字数少时被保底夹住，字数多时被上限封顶
        fixed = {
            "split_delay_by_chars": True,
            "split_delay_per_char_min_ms": 50,
            "split_delay_per_char_max_ms": 50,
            "split_delay_min_ms": 1000,
            "split_delay_max_ms": 30000,
        }
        self.assertEqual(pick_split_delay_ms(fixed, char_count=10), 1000)
        self.assertEqual(pick_split_delay_ms(fixed, char_count=100), 5000)
        self.assertEqual(pick_split_delay_ms(fixed, char_count=1000), 30000)
        self.assertEqual(pick_split_delay_ms(fixed, char_count=0), 1000)

    def test_pick_delay_fixed_range_mode(self):
        for _ in range(100):
            delay = pick_split_delay_ms(
                {
                    "split_delay_by_chars": False,
                    "split_delay_min_ms": 100,
                    "split_delay_max_ms": 300,
                }
            )
            self.assertGreaterEqual(delay, 100)
            self.assertLessEqual(delay, 300)
            self.assertIsInstance(delay, int)
        self.assertEqual(
            pick_split_delay_ms(
                {
                    "split_delay_by_chars": False,
                    "split_delay_min_ms": 321,
                    "split_delay_max_ms": 321,
                }
            ),
            321,
        )

    def test_legacy_delay_becomes_fixed_range(self):
        opts = normalize_options({"split_delay_ms": 123})
        self.assertEqual(opts["split_delay_min_ms"], 123)
        self.assertEqual(opts["split_delay_max_ms"], 123)
        # min=max 时无论字数多少都固定为 123ms
        self.assertEqual(pick_split_delay_ms(opts, char_count=1000), 123)
        opts = normalize_options(
            {"split_delay_ms": 123, "split_delay_min_ms": 300, "split_delay_max_ms": 600}
        )
        self.assertEqual(opts["split_delay_min_ms"], 300)
        self.assertEqual(opts["split_delay_max_ms"], 600)
        self.assertEqual(pick_split_delay_ms({"split_delay_ms": 50}), 50)


if __name__ == "__main__":
    unittest.main(verbosity=2)
