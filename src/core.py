"""The small shared part of MiniBot: the `Bot` object every module receives in setup(bot).

A module is a folder modules/<name>/ whose __init__.py defines `setup(bot)`. Inside it can:

    bot.get("KEY", "default")            read a setting from .env
    @bot.command("cpu", "help text")     add a `!cpu` chat command: func(args, conversation) -> reply text
    bot.notify("text")                   push a message to the user (through slack_chat when loaded)
    bot.notifiers.append(func)           become a way to reach the user (slack_chat does this)
    bot.text_handler = func              answer free text: func(text, conversation) -> reply (claude_chat does this)
    bot.every(seconds, func, "name")     run func again and again in a background thread
                                         (seconds may be a function, for a pause that can change)
    bot.agent_sources.append(func)       add agents to the AgentSpace report: func() -> list of agent dicts
    bot.device_id                        fixed id of this installation (bot.host_name is only a display name)
    raise ModuleSkipped("why")           when the module cannot run here (missing token, missing program...)

Modules never import each other; they only meet through this object.
"""
from __future__ import annotations

import logging
import os
import socket
import threading
import time
import uuid
from pathlib import Path
from typing import Callable

from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).resolve().parent.parent   # the miniBot folder (.env, state/, workspace/)
VERSION = "0.5.0"
log = logging.getLogger("core")


class ModuleSkipped(Exception):
    """Raised by setup(bot) when a module cannot run on this host."""


class Bot:
    def __init__(self) -> None:
        load_dotenv(PROJECT_DIR / ".env")
        self.host_name = self.get("BOT_HOST_NAME") or socket.gethostname()
        self.state_dir = PROJECT_DIR / "state"
        self.state_dir.mkdir(exist_ok=True)
        self.device_id = self._device_id()
        self.started_at = time.time()
        self.modules: list[str] = []
        self.commands: dict[str, tuple[Callable[[str, str], str], str]] = {}
        self.notifiers: list[Callable[[str], None]] = []
        self.text_handler: Callable[[str, str], str] | None = None
        self.agent_sources: list[Callable[[], list[dict]]] = []

        @self.command("help", "list the commands")
        def _help(args: str, conversation: str) -> str:
            lines = [f"`!{name}` - {text}" for name, (_, text) in sorted(self.commands.items())]
            if self.text_handler:
                lines.append("Anything else is answered by claude.")
            return "\n".join(lines)

        @self.command("ping", "check that this host's MiniBot is alive")
        def _ping(args: str, conversation: str) -> str:
            hours = (time.time() - self.started_at) / 3600
            return (f":white_check_mark: MiniBot {VERSION} on `{self.host_name}` is up ({hours:.1f} h). "
                    f"Modules: {', '.join(self.modules)}")

    def _device_id(self) -> str:
        """Identity of this installation. Created once and kept, so renaming the host
        (BOT_HOST_NAME) never looks like a new device to AgentSpace."""
        path = self.state_dir / "device_id"
        try:
            device_id = path.read_text().strip()
        except OSError:
            device_id = ""
        if not device_id:
            device_id = uuid.uuid4().hex
            path.write_text(device_id + "\n")
        return device_id

    # --- settings -------------------------------------------------------------
    @staticmethod
    def get(key: str, default: str = "") -> str:
        return os.environ.get(key, "").strip() or default

    def get_bool(self, key: str, default: bool = True) -> bool:
        return self.get(key, str(default)).lower() not in ("0", "false", "no", "off")

    # --- chat commands ----------------------------------------------------------
    def command(self, name: str, help_text: str):
        def register(func):
            self.commands[name] = (func, help_text)
            return func
        return register

    def run_command(self, text: str, conversation: str = "") -> str | None:
        """Reply for a `!command`, or None when the text is not a command."""
        if not text.startswith("!"):
            return None
        name, _, args = text[1:].partition(" ")
        entry = self.commands.get(name.lower())
        if entry is None:
            return f"Unknown command `!{name}`. Try `!help`."
        try:
            return entry[0](args.strip(), conversation)
        except Exception as exc:
            log.exception("command !%s failed", name)
            return f":warning: `!{name}` failed: {exc}"

    # --- reaching the user --------------------------------------------------------
    def notify(self, text: str) -> None:
        log.info("notify: %s", text)
        for send in self.notifiers:
            try:
                send(text)
            except Exception:
                log.exception("a notifier failed")

    # --- background work ------------------------------------------------------------
    def every(self, seconds: float | Callable[[], float], func: Callable[[], None], name: str,
              run_now: bool = True) -> None:
        pause = seconds if callable(seconds) else lambda: seconds   # asked again before every sleep

        def loop() -> None:
            if not run_now:
                time.sleep(pause())
            while True:
                try:
                    func()
                except Exception:  # a failed round must not kill the thread
                    log.exception("%s failed", name)
                time.sleep(pause())
        threading.Thread(target=loop, name=name, daemon=True).start()
