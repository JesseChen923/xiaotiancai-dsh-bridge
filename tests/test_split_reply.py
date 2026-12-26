import importlib.util
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("watch_xiaotiancai", ROOT / "watch_xiaotiancai.py")
watch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(watch)


class SplitReplyTests(unittest.TestCase):
    def test_short_text_is_unchanged(self):
        self.assertEqual(watch.split_reply("短回复。", 100), ["短回复。"])

    def test_empty_text_has_no_chunks(self):
        self.assertEqual(watch.split_reply(" \n\r\t ", 100), [])

    def test_long_text_never_exceeds_limit_and_keeps_content(self):
        text = "这是一个用来测试分段逻辑的句子。" * 18
        chunks = watch.split_reply(text, 100)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(0 < len(chunk) <= 100 for chunk in chunks))
        self.assertEqual("".join(chunks), text)

    def test_prefers_sentence_boundary(self):
        text = "甲" * 80 + "。" + "乙" * 80
        chunks = watch.split_reply(text, 100)
        self.assertEqual(chunks[0], "甲" * 80 + "。")
        self.assertTrue(all(len(chunk) <= 100 for chunk in chunks))

    def test_newlines_and_repeated_spaces_are_normalized(self):
        text = "第一行\r\n\r\n第二段  内容"
        self.assertEqual(watch.split_reply(text, 100), ["第一行 第二段 内容"])

    def test_cut_without_punctuation_uses_limit(self):
        text = "甲" * 230
        chunks = watch.split_reply(text, 100)
        self.assertEqual([len(chunk) for chunk in chunks], [100, 100, 30])
        self.assertEqual("".join(chunks), text)


if __name__ == "__main__":
    unittest.main()
