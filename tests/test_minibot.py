"""Run with: .venv/bin/python -m unittest discover tests"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from core import Bot  # noqa: E402
from modules.agent_status.collect import parse_docker_line, process_agents  # noqa: E402
from modules.claude_chat import parse_output  # noqa: E402
from modules.cpu_monitor import SustainedThreshold  # noqa: E402
from modules.slack_chat import clean_prompt, split_message  # noqa: E402


class CpuWatchdog(unittest.TestCase):
    def test_alert_needs_every_sample_then_recovers_once(self):
        s = SustainedThreshold(20, 3)
        self.assertEqual([s.feed(v) for v in (50, 50, 10, 50, 50, 50, 90, 20, 5)],
                         [None, None, None, None, None, "alert", None, "recovered", None])


class AgentStatus(unittest.TestCase):
    def line(self, state, status):
        return parse_docker_line(f"web-1\t{state}\t{status}\tnginx\t80/tcp\tshop\tweb")

    def test_docker_states(self):
        self.assertEqual(self.line("running", "Up 5 days")["status"], "working")
        self.assertEqual(self.line("running", "Up 5 days (unhealthy)")["status"], "error")
        self.assertEqual(self.line("exited", "Exited (0) 2 hours ago")["status"], "idle")
        self.assertEqual(self.line("restarting", "Restarting (1)")["status"], "error")
        self.assertEqual(self.line("running", "Up")["department"], "shop")
        self.assertEqual(parse_docker_line("solo\trunning\tUp\timg\t\t\t")["department"], "standalone")

    def test_this_test_process_is_found_once(self):
        agents = process_agents(ignore=[])
        self.assertEqual(len({a["name"] for a in agents}), len(agents))
        self.assertTrue(all(a["status"] == "working" for a in agents))


class Chat(unittest.TestCase):
    def test_commands(self):
        bot = Bot()
        bot.command("boom", "fails")(lambda args, conversation: 1 / 0)
        self.assertIsNone(bot.run_command("hello"))
        self.assertIn("!ping", bot.run_command("!help"))
        self.assertIn("Unknown", bot.run_command("!nope"))
        self.assertIn("failed", bot.run_command("!boom"))

    def test_device_id_is_stable(self):
        self.assertEqual(Bot().device_id, Bot().device_id)
        self.assertGreaterEqual(len(Bot().device_id), 8)

    def test_slack_text(self):
        self.assertEqual(clean_prompt("<@U123ABC> a &lt; b"), "a < b")
        self.assertEqual(split_message("aaaa\nbbbb\ncc", 10), ["aaaa\nbbbb", "cc"])

    def test_claude_output(self):
        self.assertEqual(parse_output('{"result": "hi", "session_id": "s1"}', "", 0), ("hi", "s1", True))
        self.assertFalse(parse_output("", "boom", 1)[2])


if __name__ == "__main__":
    unittest.main()
