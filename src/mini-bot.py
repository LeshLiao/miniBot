#!/usr/bin/env python3
"""MiniBot: one small bot per host. Every ability is a module in modules/<name>/.

This file only loads the modules listed in MODULES (.env) and then waits forever;
the modules do the work in their own background threads. Run by systemd (see scripts/install.sh).
"""
from __future__ import annotations

import importlib
import logging
import signal
import sys
import threading
from pathlib import Path

from core import Bot, ModuleSkipped


def main() -> int:
    bot = Bot()
    logging.basicConfig(level=bot.get("LOG_LEVEL", "INFO").upper(),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    log = logging.getLogger("mini-bot")

    # MODULES empty = every folder in modules/. "slack-chat" and "slack_chat" both work.
    names = [n.replace("-", "_") for n in bot.get("MODULES").replace(",", " ").split()]
    if not names:
        names = sorted(p.name for p in (Path(__file__).resolve().parent / "modules").iterdir() if (p / "__init__.py").exists())

    for name in names:
        try:
            importlib.import_module(f"modules.{name}").setup(bot)
            bot.modules.append(name)
            log.info("module %s loaded", name)
        except ModuleSkipped as exc:
            log.warning("module %s skipped: %s", name, exc)
        except Exception:  # one broken module must not stop the others
            log.exception("module %s failed to load", name)

    if not bot.modules:
        log.error("no module loaded, nothing to do")
        return 2
    log.info("MiniBot running on host=%s with modules: %s", bot.host_name, ", ".join(bot.modules))

    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    stop.wait()
    log.info("stopping")
    return 0


if __name__ == "__main__":
    sys.exit(main())
