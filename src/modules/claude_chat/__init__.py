"""claude-chat: answers free text by running `claude -p` on this host.

Sets bot.text_handler, so slack_chat sends every message that is not a `!command` here.
One chat conversation (a DM, or a channel thread) keeps one continuous claude session.
Each conversation is also shown in AgentSpace (through bot.agent_sources): Running while claude
answers, then Idle for a day, so a short `claude -p` run is not missed between two reports.
"""
from __future__ import annotations

import json
import logging
import shlex
import shutil
import subprocess
import threading
import time
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from core import ModuleSkipped, PROJECT_DIR

log = logging.getLogger(__name__)
MAX_SESSIONS = 500
SHOWN_SECONDS = 86400   # a conversation stays in AgentSpace this long after its last message


def _age(seconds: float) -> str:
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if seconds >= size:
            return f"{seconds / size:.0f}{unit}"
    return f"{seconds:.0f}s"


def chat_agents(activity: dict[str, dict], department: str, now: float) -> list[dict]:
    """Conversations used lately -> agents. activity: conversation -> {running, ok, at, session_id}."""
    agents = []
    for conversation, run in activity.items():
        if not run["running"] and now - run["at"] > SHOWN_SECONDS:
            continue
        age = _age(max(0, now - run["at"]))
        if run["running"]:
            status, state = "working", f"claude -p, answering for {age}"
        elif run["ok"]:
            status, state = "idle", f"claude -p, last answer {age} ago"
        else:
            status, state = "error", f"claude -p, failed {age} ago"
        agents.append({"kind": "claude", "key": f"chat {conversation}"[:200], "name": f"chat {conversation}"[:180], "department": department,
                       "status": status, "state": state,
                       "detail": {"conversation": conversation, "session_id": run["session_id"] or "",
                                  "entrypoint": "claude_chat"}})
    return agents


def parse_output(stdout: str, stderr: str, returncode: int) -> tuple[str, str | None, bool]:
    """Turn `claude -p --output-format json` output into (text, session_id, ok)."""
    try:
        data = json.loads(stdout)
    except ValueError:
        data = None
    if isinstance(data, list):  # tolerate an array of events: the result is the last one
        data = next((d for d in reversed(data) if isinstance(d, dict) and d.get("type") == "result"), None)
    if isinstance(data, dict):
        text = str(data.get("result") or "").strip()
        ok = returncode == 0 and not data.get("is_error")
        if not text:
            text = "(claude returned no text)" if ok else f"claude failed ({data.get('subtype') or returncode})."
        return text, data.get("session_id"), ok
    text = (stdout.strip() or stderr.strip() or f"claude exited with code {returncode}")[-3000:]
    return text, None, returncode == 0 and bool(stdout.strip())


def setup(bot) -> None:
    claude_bin = bot.get("CLAUDE_BIN") or shutil.which("claude") or ""
    if not claude_bin or not Path(claude_bin).exists():
        raise ModuleSkipped("cannot find the claude CLI (set CLAUDE_BIN in .env)")
    workdir = Path(bot.get("CLAUDE_WORKDIR") or PROJECT_DIR / "workspace").expanduser()
    workdir.mkdir(parents=True, exist_ok=True)
    timeout = int(bot.get("CLAUDE_TIMEOUT", "600"))
    slots = threading.BoundedSemaphore(max(1, int(bot.get("MAX_CONCURRENT", "2"))))

    # conversation -> claude session id, saved so conversations survive a restart
    sessions_file = bot.state_dir / "sessions.json"
    try:
        sessions: dict[str, str] = json.loads(sessions_file.read_text())
    except (OSError, ValueError):
        sessions = {}
    lock = threading.Lock()
    conversation_locks: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)

    def save_session(conversation: str, session_id: str | None) -> None:
        with lock:
            sessions.pop(conversation, None)
            if session_id:
                sessions[conversation] = session_id  # re-insert so the newest is last
            while len(sessions) > MAX_SESSIONS:
                sessions.pop(next(iter(sessions)))
            tmp = sessions_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(sessions, indent=1))
            tmp.replace(sessions_file)

    def run_once(prompt: str, session_id: str | None) -> tuple[str, str | None, bool]:
        cmd = [claude_bin, "-p", "--output-format", "json"]
        if bot.get("CLAUDE_ALLOWED_TOOLS"):
            cmd += ["--allowedTools", bot.get("CLAUDE_ALLOWED_TOOLS")]
        if bot.get("CLAUDE_MODEL"):
            cmd += ["--model", bot.get("CLAUDE_MODEL")]
        if bot.get("CLAUDE_PERMISSION_MODE"):
            cmd += ["--permission-mode", bot.get("CLAUDE_PERMISSION_MODE")]
        cmd += ["--append-system-prompt",
                f"You are answering through a chat bot running on the host '{bot.host_name}'. "
                "Nobody can answer follow-up permission prompts, so do not wait for any. "
                "Keep answers concise and formatted as Markdown that reads well in Slack."]
        cmd += shlex.split(bot.get("CLAUDE_EXTRA_ARGS"))
        if session_id:
            cmd += ["--resume", session_id]
        log.info("running claude (resume=%s, %d chars)", session_id, len(prompt))
        try:  # the prompt goes through stdin so it can never be parsed as a flag
            proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, cwd=workdir, timeout=timeout)
        except subprocess.TimeoutExpired:
            return f"claude timed out after {timeout}s.", None, False
        except OSError as exc:
            return f"Could not start claude: {exc}", None, False
        return parse_output(proc.stdout, proc.stderr, proc.returncode)

    # conversation -> its latest run, for AgentSpace. In memory only: empty again after a restart.
    activity: dict[str, dict] = {}

    def mark(conversation: str, **values) -> None:
        with lock:
            activity[conversation] = {"at": time.time(), **values}

    def answer(prompt: str, conversation: str) -> str:
        with lock:
            conversation_lock = conversation_locks[conversation]
        with conversation_lock, slots:  # one prompt at a time per conversation
            session_id = sessions.get(conversation)
            mark(conversation, running=True, ok=True, session_id=session_id)
            text, new_id, ok = "claude_chat failed", None, False
            try:
                text, new_id, ok = run_once(prompt, session_id)
                if not ok and session_id:
                    log.warning("resume of session %s failed, starting a fresh session", session_id)
                    text, new_id, ok = run_once(prompt, None)
                if new_id:
                    save_session(conversation, new_id)
            finally:
                mark(conversation, running=False, ok=ok, session_id=new_id or session_id)
        return text if ok else f":warning: {text}"

    def agents() -> list[dict]:
        with lock:
            snapshot = dict(activity)
        return chat_agents(snapshot, PROJECT_DIR.name, time.time())

    bot.text_handler = answer
    bot.agent_sources.append(agents)

    @bot.command("new", "forget this conversation and start a fresh claude session")
    def _new(args: str, conversation: str) -> str:
        save_session(conversation, None)
        with lock:
            activity.pop(conversation, None)
        return "Started a fresh session."

    @bot.command("token", "days left on the Claude token")
    def _token(args: str, conversation: str) -> str:
        # The token is opaque, so its age is counted from the day scripts/set-claude-token.sh saved it.
        try:
            info = json.loads((bot.state_dir / "claude_token.json").read_text())
            created = date.fromisoformat(info["created_at"])
        except (OSError, ValueError, KeyError):
            return "Claude token: no install date recorded (run scripts/set-claude-token.sh)"
        expires = created + timedelta(days=int(info.get("lifetime_days", 365)))
        days_left = (expires - date.today()).days
        state = "EXPIRED" if days_left < 0 else f"{days_left} days left"
        return f"Claude token: created {created}, expires {expires} ({state})"
