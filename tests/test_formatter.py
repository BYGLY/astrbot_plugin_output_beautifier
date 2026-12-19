# -*- coding: utf-8 -*-
"""formatter.py 的纯文本单元测试。"""

import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from formatter import beautify_text, normalize_options, split_messages  # noqa: E402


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

    def test_english_apostrophe_not_single_quote(self):
        out = beautify_text("Don't stop, it's fine.", {"convert_single_quotes": True})
        self.assertEqual(out, "Don't stop, it's fine.")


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

    def test_two_paragraphs(self):
        text = (
            "第一段内容比较短。\n\n"
            "第二段内容也比较短，但是两段加起来超过六十字了吧？这样应该会被分成两条消息发送出去，看起来更舒服。"
        )
        segments = split_messages(text)
        self.assertEqual(len(segments), 2)
        self.assertEqual("\n\n".join(segments), text)

    def test_long_paragraph_sentences(self):
        sentence = "这是第一句话，包含一些内容。这是第二句话，也包含一些内容！这是第三句话，继续补充信息？这是第四句话，用来让段落变得足够长。"
        text = sentence + sentence
        segments = split_messages(text)
        self.assertGreaterEqual(len(segments), 2)
        self.assertEqual("".join(segments), text)
        for seg in segments:
            self.assertLessEqual(len(seg), 120)

    def test_code_block_not_split(self):
        text = (
            "先看这段代码：\n\n"
            "```python\nfor i in range(10):\n    print(i)\n```\n\n"
            "然后解释一下代码的作用，这是一段比较长的解释文字。它应该被单独分成一条消息，而不是被拆开。"
        )
        segments = split_messages(text)
        self.assertEqual(len(segments), 2)
        code_segment = next(seg for seg in segments if "```python" in seg)
        self.assertIn("for i in range(10):", code_segment)
        self.assertIn("    print(i)", code_segment)
        self.assertTrue(code_segment.rstrip().endswith("```"))

    def test_url_never_split(self):
        sentence = "访问 https://example.com/very/long/path?with=query&and=more 获取更多信息。"
        text = sentence * 3
        segments = split_messages(text)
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
        segments = split_messages(cleaned)
        self.assertEqual(len(segments), 3)
        self.assertTrue(segments[0].startswith("标题一\n\n"))
        self.assertTrue(segments[1].startswith("小节\n- 项目1"))

    def test_max_segments(self):
        text = "\n\n".join(f"这是第{i}段，内容足够长，用来测试分段合并逻辑。" for i in range(1, 11))
        segments = split_messages(text, {"split_max_segments": 3})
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

    def test_options_normalization(self):
        opts = normalize_options({"split_target_chars": 1, "split_max_segments": 999})
        self.assertEqual(opts["split_target_chars"], 40)
        self.assertEqual(opts["split_max_segments"], 20)
        self.assertTrue(opts["split_enabled"])
        self.assertEqual(opts["split_min_total_chars"], 60)


if __name__ == "__main__":
    unittest.main(verbosity=2)
