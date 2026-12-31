import importlib.util
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("watch_xiaotiancai", ROOT / "watch_xiaotiancai.py")
watch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(watch)


class RouteSwitchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._state_path = watch.STATE_PATH
        self._log_path = watch.LOG_PATH
        watch.STATE_PATH = Path(self.tmp.name) / "state.json"
        watch.LOG_PATH = Path(self.tmp.name) / "watcher.log"
        self._send = watch.send_reply_to_xiaotiancai
        self._deliver = watch.deliver_to_dsh
        self._allowed = watch.ALLOWED_CONTACTS
        self._session_a = watch.SESSION_A
        self._session_b = watch.SESSION_B
        watch.ALLOWED_CONTACTS = {"联系人"}
        watch.SESSION_A = "session-test-a"
        watch.SESSION_B = "session-test-b"
        self.sent = []
        self.delivered = []
        def fake_send(name, bounds, reply):
            self.sent.append((name, reply))
            return True
        def fake_deliver(prompt, session_id):
            self.delivered.append((session_id, prompt))
            return "回复"
        watch.send_reply_to_xiaotiancai = fake_send
        watch.deliver_to_dsh = fake_deliver
        base = {"bounds": [24, 143, 696, 289], "time": "00:00", "preview": "旧消息", "unread": False}
        self.base = base
        self.state = {"mode": "list", "route_mode": "a", "list_snapshot": {"联系人": dict(base)}}

    def tearDown(self):
        watch.STATE_PATH = self._state_path
        watch.LOG_PATH = self._log_path
        watch.send_reply_to_xiaotiancai = self._send
        watch.deliver_to_dsh = self._deliver
        watch.ALLOWED_CONTACTS = self._allowed
        watch.SESSION_A = self._session_a
        watch.SESSION_B = self._session_b
        self.tmp.cleanup()

    def row(self, text, minute):
        return {"联系人": {**self.base, "preview": text, "time": f"00:{minute:02d}", "unread": True}}

    def test_switch_to_b_and_back_with_ack(self):
        self.assertTrue(watch.forward_list_changes(self.state, self.row("会话B", 1)))
        self.assertEqual(self.state["route_mode"], "b")
        self.assertEqual(self.sent[-1], ("联系人", "已切换至会话B"))
        self.assertEqual(self.delivered, [])

        self.state["list_snapshot"] = self.row("会话B", 1)
        self.assertTrue(watch.forward_list_changes(self.state, self.row("测试B", 2)))
        self.assertEqual(self.delivered[-1][0], "session-test-b")
        self.assertIn("测试B", self.delivered[-1][1])

        self.state["list_snapshot"] = self.row("测试B", 2)
        self.assertTrue(watch.forward_list_changes(self.state, self.row("会话A", 3)))
        self.assertEqual(self.state["route_mode"], "a")
        self.assertEqual(self.sent[-1], ("联系人", "已切换至会话A"))

        self.state["list_snapshot"] = self.row("会话A", 3)
        self.assertTrue(watch.forward_list_changes(self.state, self.row("测试A", 4)))
        self.assertEqual(self.delivered[-1][0], "session-test-a")

    def test_non_exact_command_is_normal_message(self):
        self.assertTrue(watch.forward_list_changes(self.state, self.row("会话A是什么", 1)))
        self.assertEqual(self.state["route_mode"], "a")
        self.assertFalse(any(text.startswith("已切换") for _, text in self.sent))
        self.assertEqual(self.delivered[-1][0], "session-test-a")

    def test_missed_read_message_is_recovered(self):
        self.state["auto_outgoing_texts"] = ["我自己发出的消息"]
        rows = {"联系人": {**self.base, "preview": "新来的消息", "time": "00:01", "unread": False}}
        self.assertTrue(watch.forward_list_changes(self.state, rows))
        self.assertEqual(self.delivered[-1][0], "session-test-a")
        self.assertIn("新来的消息", self.delivered[-1][1])


if __name__ == "__main__":
    unittest.main()
