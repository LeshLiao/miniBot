"""Run with: .venv/bin/python -m unittest discover tests"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from core import Bot  # noqa: E402
from modules.agent_status import accepted_interval  # noqa: E402
from modules.agent_status.collect import parse_claude_session, _proc_start, claude_agents, claude_model, default_claude_model, model_label, parse_docker_line, process_agents  # noqa: E402
from modules.claude_chat import chat_agents, parse_output  # noqa: E402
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

    def test_claude_sessions(self):
        me = {"pid": os.getpid(), "procStart": _proc_start(os.getpid()), "sessionId": "abcdef12", "name": "shop", "nameSource": "user",
              "cwd": "/srv/shop", "entrypoint": "cli", "status": "busy", "startedAt": 1000}
        with tempfile.TemporaryDirectory() as folder:
            files = {"1": me,
                     "2": {**me, "sessionId": "9999aaaa", "entrypoint": "sdk-cli", "status": "idle", "startedAt": 2000},
                     "3": {**me, "procStart": "1"},        # the pid now belongs to another program
                     "4": {**me, "pid": 2 ** 22 + 1}}      # the session is gone
            for name, data in files.items():
                (Path(folder) / f"{name}.json").write_text(json.dumps(data))
            (Path(folder) / "broken.json").write_text("{")
            agents = claude_agents(Path(folder))
            self.assertEqual([(a["name"], a["status"], a["department"]) for a in agents],
                             [("shop", "working", "shop"), ("shop #9999aa", "idle", "shop")])
            self.assertEqual([a["key"] for a in agents], ["abcdef12", "9999aaaa"])   # the session id, not the name
            self.assertTrue(agents[0]["state"].startswith("interactive, busy"))
            self.assertTrue(agents[1]["state"].startswith("claude -p, idle"))
            self.assertEqual(claude_agents(Path(folder), skip_children_of=os.getppid()), [])

    def test_report_interval_from_the_dashboard(self):
        self.assertEqual([accepted_interval(v, 20) for v in (5, 60, 20, None, 4, 99999, "10", True, 7.5)],
                         [5, 60, None, None, None, None, None, None, None])

    def test_every_asks_for_the_pause_each_round(self):
        import threading
        bot, rounds, done = Bot(), [], threading.Event()
        def pause():
            rounds.append(1)
            if len(rounds) >= 3:
                done.set()
            return 0.01
        bot.every(pause, lambda: None, "test")
        self.assertTrue(done.wait(2))

    def test_claude_session_names(self):
        session = {"pid": 1, "sessionId": "2b345494-3e60-4ea4", "cwd": "/srv/miniBot", "name": "minibot-fb", "nameSource": "derived"}
        named = lambda **changes: parse_claude_session({**session, **changes}, 0)
        self.assertEqual((named()["name"], named()["detail"]["title"]), ("miniBot 2b34549", ""))
        titled = named(name="Fix the login", nameSource="auto")
        self.assertEqual((titled["name"], titled["detail"]["title"]), ("miniBot 2b34549", "Fix the login"))
        self.assertEqual(named(name="shop", nameSource="user")["name"], "shop")
        self.assertEqual({named(**c)["key"] for c in ({}, {"name": "x", "nameSource": "user"})}, {"2b345494-3e60-4ea4"})

    def test_claude_model(self):
        self.assertEqual(model_label("claude-fable-5-2"), "Fable 5.2")
        self.assertEqual(model_label("claude-opus-4-1-20250805[1m]"), "Opus 4.1")
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "proj").mkdir()
            (Path(folder) / "proj" / "abcdef12.jsonl").write_text(
                '{"message":{"model":"claude-opus-5-5"}}\n{"message":{"model":"<synthetic>"}}\n'
                '{"message":{"model":"claude-fable-5-2"}}\n')
            self.assertEqual(claude_model("abcdef12", Path(folder)), "Fable 5.2")
            self.assertEqual(claude_model("00000000", Path(folder)), "")
            self.assertEqual(claude_model("../../x", Path(folder)), "")
            settings = Path(folder) / "settings.json"
            self.assertEqual(default_claude_model(None, settings), "")      # no settings file
            settings.write_text('{"model": "fable"}')
            self.assertEqual(default_claude_model(None, settings), "Fable")

    def test_chat_conversations(self):
        activity = {"D1:dm": {"running": True, "ok": True, "at": 990, "session_id": None},
                    "C1:5.5": {"running": False, "ok": False, "at": 900, "session_id": "s1"},
                    "old:dm": {"running": False, "ok": True, "at": 1000 - 90000, "session_id": "s2"}}
        self.assertEqual([(a["name"], a["status"], a["state"]) for a in chat_agents(activity, "miniBot", 1000)],
                         [("chat D1:dm", "working", "claude -p, answering for 10s"),
                          ("chat C1:5.5", "error", "claude -p, failed 2m ago")])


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
