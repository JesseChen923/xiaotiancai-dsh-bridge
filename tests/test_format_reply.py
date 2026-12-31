import importlib.util
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("watch_xiaotiancai", ROOT / "watch_xiaotiancai.py")
watch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(watch)


class FormatReplyTests(unittest.TestCase):
    def test_markdown_is_removed(self):
        raw = "# 标题\n> 引用\n- **项目一**\n- `code` [链接](https://example.com)"
        plain = watch.format_reply_for_watch(raw)
        self.assertEqual(plain, "标题 引用 • 项目一 • code 链接（https://example.com）")

    def test_latex_math_becomes_readable_text(self):
        raw = r"\[ \tan\theta=\frac{\text{对边}}{\text{邻边}} \]"
        self.assertEqual(watch.format_reply_for_watch(raw), "tanθ=对边/邻边")

    def test_more_common_math_forms(self):
        raw = r"\(\tan 30^\circ=\frac{\sqrt3}{3}\)，当 \(|x|<\frac{\pi}{2}\) 时：\(x+\frac{x^3}{3}+\cdots\)"
        plain = watch.format_reply_for_watch(raw)
        self.assertIn("tan 30°=√3/3", plain)
        self.assertIn("|x|<π/2", plain)
        self.assertIn("x+x³/3+…", plain)
        self.assertNotIn("\\frac", plain)

    def test_formatter_is_idempotent(self):
        raw = r"**重点**：\(\sqrt3\) 和 \(90^\circ\)"
        once = watch.format_reply_for_watch(raw)
        self.assertEqual(watch.format_reply_for_watch(once), once)


if __name__ == "__main__":
    unittest.main()
