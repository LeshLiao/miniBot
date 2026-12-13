"""Finds the agents on this host: every Docker container and every custom Python program.

Each agent is a dict: kind, name, department, status (working | idle | error), state, detail.
Knows nothing about the backend, so it can be reused by any transport (REST now, MQTT later).
"""
from __future__ import annotations

import re
import subprocess
import time
from pathlib import Path

import psutil

# Tab separated so that values with spaces or commas stay intact.
_DOCKER_FORMAT = "\t".join([
    "{{.Names}}", "{{.State}}", "{{.Status}}", "{{.Image}}", "{{.Ports}}",
    '{{.Label "com.docker.compose.project"}}', '{{.Label "com.docker.compose.service"}}',
])
_SYSTEM_DIRS = ("/usr/", "/opt/", "/snap/", "/lib/")
_UNIT = re.compile(r"/([^/]+)\.service$")


def docker_status(state: str, status_text: str) -> str:
    """Docker state -> working (at the desk) | idle (stopped) | error."""
    if state == "running":
        return "error" if "(unhealthy)" in status_text else "working"
    if state in ("restarting", "dead"):
        return "error"
    return "idle"  # exited, created, paused


def parse_docker_line(line: str) -> dict:
    name, state, status_text, image, ports, project, service = (line.split("\t") + [""] * 7)[:7]
    return {
        "kind": "docker",
        "name": name,
        "department": project or "standalone",   # containers of one compose project sit together
        "status": docker_status(state, status_text),
        "state": status_text,
        "detail": {"image": image, "ports": ports, "service": service, "docker_state": state},
    }


def docker_agents(docker_bin: str = "docker") -> list[dict]:
    out = subprocess.run([docker_bin, "ps", "-a", "--format", _DOCKER_FORMAT],
                         capture_output=True, text=True, timeout=20, check=True).stdout
    return [parse_docker_line(line) for line in out.splitlines() if line.strip()]


def _cgroup(pid: int) -> str:
    try:
        return Path(f"/proc/{pid}/cgroup").read_text()
    except OSError:
        return ""


def _age(seconds: float) -> str:
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if seconds >= size:
            return f"{seconds / size:.0f}{unit}"
    return f"{seconds:.0f}s"


def process_agents(match: list[str] = (), ignore: list[str] = ("/tmp/",)) -> list[dict]:
    """Custom background programs running directly on the host (not inside a container).

    Kept: Python processes of normal users (not root) that are not system tools, plus any
    process whose command line contains one of `match`. Dropped: anything containing one of `ignore`.
    """
    found: dict[int, dict] = {}
    for proc in psutil.process_iter(["pid", "ppid", "name", "username", "cmdline", "cwd", "create_time"]):
        info = proc.info
        cmdline = info["cmdline"] or []
        cmd = " ".join(cmdline)
        if not cmd or any(word in cmd for word in ignore):
            continue
        wanted = any(word in cmd for word in match)
        if not wanted:
            is_python = (info["name"] or "").startswith("python")
            system_tool = any(arg.startswith(_SYSTEM_DIRS) for arg in cmdline[1:])
            wanted = is_python and info["username"] != "root" and not system_tool
        cgroup = _cgroup(info["pid"]) if wanted else ""
        if not wanted or "docker" in cgroup or "containerd" in cgroup:
            continue

        cwd = Path(info["cwd"] or "/")
        unit = _UNIT.search(cgroup.strip())
        unit_name = unit.group(1) if unit and not unit.group(1).startswith("user@") else ""
        script = next((Path(a).name for a in cmdline[1:] if not a.startswith("-")), "python")
        found[info["pid"]] = {
            "_ppid": info["ppid"],
            "kind": "process",
            "name": unit_name or f"{cwd.name or 'host'}/{script}",
            "department": cwd.name if cwd not in (Path("/"), Path.home()) else "host",
            "status": "working",   # a process that stops simply disappears; the backend then deletes it
            "state": f"pid {info['pid']}, up {_age(time.time() - info['create_time'])}",
            "detail": {"pid": info["pid"], "command": cmd[:300], "cwd": str(cwd), "systemd_unit": unit_name},
        }

    agents: dict[str, dict] = {}
    for agent in found.values():
        if agent.pop("_ppid") in found:     # a worker of a program already listed
            continue
        agents.setdefault(agent["name"], agent)   # names are the identity: keep one per name
    return list(agents.values())
