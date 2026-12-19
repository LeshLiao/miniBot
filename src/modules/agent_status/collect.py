"""Finds the agents on this host: every Docker container, every custom Python program and every
Claude Code session.

Each agent is a dict: kind, name, department, status (working | idle | error), state, detail.
An agent may also have a key: its identity for the backend. Without one, the name is the identity.
Knows nothing about the backend, so it can be reused by any transport (REST now, MQTT later).
"""
from __future__ import annotations

import json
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


def _proc_start(pid: int) -> str:
    """Start time of a process in clock ticks, as Claude Code stores it in `procStart`."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return ""
    return stat.rpartition(")")[2].split()[19]   # field 22; the name before ")" may contain spaces


def parse_claude_session(data: dict, now: float) -> dict:
    """One ~/.claude/sessions/<pid>.json -> agent. `busy` is working; everything else waits for the user."""
    cwd = Path(data.get("cwd") or "/")
    headless = data.get("entrypoint") != "cli"      # `claude -p` and the SDK report "sdk-cli"
    waiting_for = data.get("waitingFor")
    busy = data.get("status") == "busy" and not waiting_for
    since = (data.get("statusUpdatedAt") or data.get("startedAt") or now * 1000) / 1000
    words = ["claude -p" if headless else "interactive",
             f"waiting for {waiting_for}" if waiting_for else f"{data.get('status') or 'unknown'} {_age(max(0, now - since))}"]
    if data.get("startedAt"):
        words.append(f"up {_age(max(0, now - data['startedAt'] / 1000))}")
    session_id = str(data.get("sessionId") or "")
    # Name: the one the user gave (in the CLI or the desktop app). Without one, the folder and the first
    # 7 characters of the session id, like a short git hash; Claude Code's own names change over time
    # ("minibot-fb", then a title written from the first message), so the title only goes into detail.
    if data.get("nameSource") == "user" and data.get("name"):
        name, title = str(data["name"]), ""
    else:
        name = f"{cwd.name or 'claude'} {session_id[:7]}".strip()
        title = str(data.get("name") or "") if data.get("nameSource") == "auto" else ""
    return {
        "kind": "claude",
        # The session id is the identity: when the user renames the session, the row and its history stay.
        "key": (session_id or f"pid-{data.get('pid')}")[:200],
        "name": name[:180],
        "department": cwd.name if cwd not in (Path("/"), Path.home()) else "host",
        "status": "working" if busy else "idle",
        "state": ", ".join(words),
        "detail": {"pid": data.get("pid"), "session_id": session_id, "title": title[:200], "cwd": str(cwd),
                   "entrypoint": data.get("entrypoint", ""), "version": data.get("version", ""),
                   "started_at": data.get("startedAt")},
    }


def claude_agents(sessions_dir: Path | None = None, skip_children_of: int | None = None) -> list[dict]:
    """Every running Claude Code session of this user: interactive ones and `claude -p` runs.

    Claude Code keeps one file per running session in ~/.claude/sessions. The format is internal to
    Claude Code and has no documentation, so a file that cannot be read is skipped, never an error.
    `skip_children_of`: leave out sessions started by that process (claude_chat reports its own).
    """
    sessions_dir = sessions_dir or Path.home() / ".claude" / "sessions"
    sessions = []
    for path in sessions_dir.glob("*.json"):
        try:
            data = json.loads(path.read_text())
            pid = int(data["pid"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        # A file left behind by a session that crashed: the pid is gone, or now belongs to another program.
        if not psutil.pid_exists(pid) or (data.get("procStart") and _proc_start(pid) != str(data["procStart"])):
            continue
        try:
            if skip_children_of is not None and psutil.Process(pid).ppid() == skip_children_of:
                continue
        except psutil.Error:
            continue
        sessions.append(data)

    now, agents, names = time.time(), [], set()
    for data in sorted(sessions, key=lambda d: d.get("startedAt") or 0):   # the oldest keeps the plain name
        agent = parse_claude_session(data, now)
        if agent["name"] in names:      # two rows with one name cannot be told apart on the dashboard
            agent["name"] += f" #{str(data.get('sessionId') or data['pid'])[:6]}"
        names.add(agent["name"])
        agents.append(agent)
    return agents


_MODEL = re.compile(rb'"model":"(claude-[^"]+)"')
_model_cache: dict[str, tuple[int, int, str]] = {}   # transcript path -> (mtime, size, model)


def model_label(model_id: str) -> str:
    """claude-fable-5-2 -> Fable 5.2, claude-opus-4-1-20250805 -> Opus 4.1."""
    words = [w for w in model_id.split("[")[0].split("-") if w != "claude" and not (w.isdigit() and len(w) == 8)]
    names = [w.capitalize() for w in words if not w.isdigit()]
    numbers = [w for w in words if w.isdigit()]
    return " ".join(names + ([".".join(numbers)] if numbers else []))


def claude_model(session_id: str, projects_dir: Path | None = None) -> str:
    """Model of the latest answer in a session, read from the end of its transcript. "" when unknown."""
    if not re.fullmatch(r"[0-9a-fA-F-]{8,64}", session_id or ""):
        return ""
    projects_dir = projects_dir or Path.home() / ".claude" / "projects"
    for path in projects_dir.glob(f"*/{session_id}.jsonl"):
        try:
            stat = path.stat()
            cached = _model_cache.get(str(path))
            if cached and cached[:2] == (stat.st_mtime_ns, stat.st_size):
                found_label = cached[2]     # the transcript has not changed: do not read 300 kB again
            else:
                with path.open("rb") as file:
                    file.seek(max(0, stat.st_size - 300_000))
                    found = _MODEL.findall(file.read())
                found_label = model_label(found[-1].decode()) if found else ""
                if len(_model_cache) > 500:
                    _model_cache.clear()
                _model_cache[str(path)] = (stat.st_mtime_ns, stat.st_size, found_label)
        except OSError:
            continue
        if found_label:
            return found_label
    return ""


def default_claude_model(pid: int | None = None, settings_file: Path | None = None) -> str:
    """Model a session starts with, for a session that has not answered yet: its --model argument,
    or the user's default in ~/.claude/settings.json. Often a short name, so "Fable" without a number."""
    try:
        args = psutil.Process(pid).cmdline() if pid else []
    except (psutil.Error, ValueError, TypeError):
        args = []
    model = ""
    for index, arg in enumerate(args):
        if arg == "--model" and index + 1 < len(args):
            model = args[index + 1]
        elif arg.startswith("--model="):
            model = arg.partition("=")[2]
    if not model:
        try:
            settings = json.loads((settings_file or Path.home() / ".claude" / "settings.json").read_text())
            model = settings.get("model") or ""
        except (OSError, ValueError, AttributeError):
            pass
    return model_label(model) if isinstance(model, str) else ""
