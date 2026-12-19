"""agent-status: watches every Docker container, custom Python program and Claude Code session on
this host and reports them to the AgentSpace backend, which stores them in PostgreSQL.
Other modules add their own agents through bot.agent_sources (claude_chat adds its conversations).

Phase 1 transport is a plain REST call every AGENT_STATUS_INTERVAL seconds: the whole
snapshot in one POST (see send()). `!agents` shows the same snapshot in the chat.

The interval can be changed on the AgentSpace dashboard, per device. The backend cannot reach
MiniBot, so it puts the wanted interval in the answer to each report; MiniBot then follows it
and remembers it in state/report_interval. From then on it wins over AGENT_STATUS_INTERVAL.
"""
from __future__ import annotations

import json
import logging
import os
import platform
import socket
import urllib.request

import psutil

from core import VERSION

from .collect import claude_agents, claude_model, default_claude_model, docker_agents, process_agents

log = logging.getLogger(__name__)
ICONS = {"working": ":large_green_circle:", "idle": ":white_circle:", "error": ":red_circle:"}


def send(url: str, token: str, payload: dict) -> dict:
    """POST one snapshot to the backend. The only function to replace when moving to MQTT."""
    request = urllib.request.Request(
        url.rstrip("/") + "/api/v1/report", data=json.dumps(payload).encode(), method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


def accepted_interval(wanted, current: int) -> int | None:
    """The interval the backend asks for, when it is a usable number of seconds that differs from the current one."""
    if isinstance(wanted, bool) or not isinstance(wanted, int) or not 5 <= wanted <= 3600 or wanted == current:
        return None
    return wanted


def setup(bot) -> None:
    url, token = bot.get("AGENT_SPACE_URL"), bot.get("AGENT_SPACE_TOKEN")
    interval_file = bot.state_dir / "report_interval"   # the interval chosen on the dashboard, when there is one
    try:
        chosen = accepted_interval(int(interval_file.read_text().strip()), 0)
    except (OSError, ValueError):
        chosen = None
    current = {"interval": chosen or max(5, int(bot.get("AGENT_STATUS_INTERVAL", "20")))}
    match = bot.get("AGENT_PROCESS_MATCH").replace(",", " ").split()
    ignore = bot.get("AGENT_PROCESS_IGNORE", "/tmp/").replace(",", " ").split()
    last = {"result": "no report sent yet", "ok": None}
    try:    # CPU percent this host can use all day (a burstable cloud instance); drawn as a line in AgentSpace
        sustainable = float(bot.get("CPU_SUSTAINABLE_PERCENT"))
        sustainable = sustainable if 0 < sustainable <= 100 else None
    except ValueError:
        sustainable = None

    def collect() -> list[dict]:
        agents = []
        try:
            agents += docker_agents(bot.get("DOCKER_BIN", "docker"))
        except Exception as exc:  # no Docker here, or no permission: still report the processes
            log.warning("cannot list docker containers: %s", exc)
        agents += process_agents(match, ignore)
        if bot.get_bool("AGENT_CLAUDE_SESSIONS"):
            try:   # claude_chat's own `claude -p` runs are left out here: it reports them per conversation
                agents += claude_agents(skip_children_of=os.getpid() if bot.agent_sources else None)
            except Exception as exc:
                log.warning("cannot list claude sessions: %s", exc)
        for source in bot.agent_sources:
            try:
                agents += source()
            except Exception:
                log.exception("an agent source failed")
        unique: dict[tuple[str, str], dict] = {}
        for agent in agents:    # the backend keeps one agent per (kind, key); the key is the name when there is none
            if agent["kind"] == "claude" and not agent["detail"].get("model"):
                # Kept out of the name, so that the dashboard can show it in its own style.
                agent["detail"]["model"] = (claude_model(agent["detail"].get("session_id", ""))
                                            or default_claude_model(agent["detail"].get("pid")))
            unique.setdefault((agent["kind"], agent.get("key") or agent["name"]), agent)
        return list(unique.values())

    def report() -> None:
        payload = {
            "device_id": bot.device_id,   # identity; the name below can change at any time
            "host": bot.host_name,
            "info": {"hostname": socket.gethostname(), "os": platform.platform(), "cpu_count": psutil.cpu_count(), "bot_version": VERSION,
                     "modules": bot.modules, **({"cpu_sustainable_percent": sustainable} if sustainable else {})},
            "cpu_percent": psutil.cpu_percent(interval=None),   # average since the previous report
            "mem_percent": psutil.virtual_memory().percent,
            "load1": psutil.getloadavg()[0],
            "report_interval": current["interval"],
            "agents": collect(),
        }
        try:
            result = send(url, token, payload)
            ok, text = True, f"sent {result['agents']} agents ({result['changed']} changed)"
            wanted = accepted_interval(result.get("report_interval"), current["interval"])
            if wanted:
                log.info("report interval changed on the dashboard: %ds -> %ds", current["interval"], wanted)
                current["interval"] = wanted    # used for the next pause
                interval_file.write_text(f"{wanted}\n")
        except Exception as exc:
            ok, text = False, f"backend unreachable: {exc}"
        if ok != last["ok"]:   # log only when it starts or stops working, not every round
            (log.info if ok else log.warning)("report to %s: %s", url, text)
        last.update(ok=ok, result=text)

    @bot.command("agents", "status of every docker container, python program and claude session on this host")
    def _agents(args: str, conversation: str) -> str:
        departments: dict[str, list[dict]] = {}
        for agent in collect():
            departments.setdefault(agent["department"], []).append(agent)
        lines = [f"*Agents on `{bot.host_name}`*"]
        for name in sorted(departments):
            lines.append(f"*{name}*")
            lines += [f"- {ICONS[a['status']]} `{a['name']}` ({a['detail'].get('model') or a['kind']}) {a['state']}"
                      for a in sorted(departments[name], key=lambda a: a["name"])]
        return "\n".join(lines + [f"Backend: {last['result'] if url else 'AGENT_SPACE_URL is not set'}"])

    if url and token:
        psutil.cpu_percent(interval=None)  # start measuring
        bot.every(lambda: current["interval"], report, "agent-status")
        log.info("reporting to %s every %ds", url, current["interval"])
    else:
        log.warning("AGENT_SPACE_URL / AGENT_SPACE_TOKEN not set: `!agents` works, nothing is reported")
