"""agent-status: watches every Docker container and custom Python program on this host and
reports them to the AgentSpace backend, which stores them in PostgreSQL.

Phase 1 transport is a plain REST call every AGENT_STATUS_INTERVAL seconds: the whole
snapshot in one POST (see send()). `!agents` shows the same snapshot in the chat.
"""
from __future__ import annotations

import json
import logging
import platform
import socket
import urllib.request

import psutil

from core import VERSION

from .collect import docker_agents, process_agents

log = logging.getLogger(__name__)
ICONS = {"working": ":large_green_circle:", "idle": ":white_circle:", "error": ":red_circle:"}


def send(url: str, token: str, payload: dict) -> dict:
    """POST one snapshot to the backend. The only function to replace when moving to MQTT."""
    request = urllib.request.Request(
        url.rstrip("/") + "/api/v1/report", data=json.dumps(payload).encode(), method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


def setup(bot) -> None:
    url, token = bot.get("AGENT_SPACE_URL"), bot.get("AGENT_SPACE_TOKEN")
    interval = max(5, int(bot.get("AGENT_STATUS_INTERVAL", "20")))
    match = bot.get("AGENT_PROCESS_MATCH").replace(",", " ").split()
    ignore = bot.get("AGENT_PROCESS_IGNORE", "/tmp/").replace(",", " ").split()
    last = {"result": "no report sent yet", "ok": None}

    def collect() -> list[dict]:
        agents = []
        try:
            agents += docker_agents(bot.get("DOCKER_BIN", "docker"))
        except Exception as exc:  # no Docker here, or no permission: still report the processes
            log.warning("cannot list docker containers: %s", exc)
        return agents + process_agents(match, ignore)

    def report() -> None:
        payload = {
            "device_id": bot.device_id,   # identity; the name below can change at any time
            "host": bot.host_name,
            "info": {"hostname": socket.gethostname(), "os": platform.platform(), "cpu_count": psutil.cpu_count(), "bot_version": VERSION,
                     "modules": bot.modules},
            "cpu_percent": psutil.cpu_percent(interval=None),   # average since the previous report
            "mem_percent": psutil.virtual_memory().percent,
            "load1": psutil.getloadavg()[0],
            "report_interval": interval,
            "agents": collect(),
        }
        try:
            result = send(url, token, payload)
            ok, text = True, f"sent {result['agents']} agents ({result['changed']} changed)"
        except Exception as exc:
            ok, text = False, f"backend unreachable: {exc}"
        if ok != last["ok"]:   # log only when it starts or stops working, not every round
            (log.info if ok else log.warning)("report to %s: %s", url, text)
        last.update(ok=ok, result=text)

    @bot.command("agents", "status of every docker container and python program on this host")
    def _agents(args: str, conversation: str) -> str:
        departments: dict[str, list[dict]] = {}
        for agent in collect():
            departments.setdefault(agent["department"], []).append(agent)
        lines = [f"*Agents on `{bot.host_name}`*"]
        for name in sorted(departments):
            lines.append(f"*{name}*")
            lines += [f"- {ICONS[a['status']]} `{a['name']}` ({a['kind']}) {a['state']}"
                      for a in sorted(departments[name], key=lambda a: a["name"])]
        return "\n".join(lines + [f"Backend: {last['result'] if url else 'AGENT_SPACE_URL is not set'}"])

    if url and token:
        psutil.cpu_percent(interval=None)  # start measuring
        bot.every(interval, report, "agent-status")
        log.info("reporting to %s every %ds", url, interval)
    else:
        log.warning("AGENT_SPACE_URL / AGENT_SPACE_TOKEN not set: `!agents` works, nothing is reported")
