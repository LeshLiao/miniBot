"""cpu-monitor: `!cpu` shows the CPU right now; a watchdog warns when it stays high.

Watchdog: CPU_ALERT_MINUTES (60) is cut into CPU_ALERT_SAMPLES (6) equal samples, each the
average CPU use over its slice. When every sample in a row is above CPU_ALERT_PERCENT (20)
the user gets one message (bot.notify), and one more when the CPU recovers. A single sample
at or below the threshold starts the count again; so does restarting the bot.
"""
from __future__ import annotations

import logging
import time

import psutil

log = logging.getLogger(__name__)


class SustainedThreshold:
    """Pure state machine: feed it one sample at a time, it says when to alert / recover."""

    def __init__(self, threshold: float, samples_needed: int):
        self.threshold = threshold
        self.samples_needed = max(1, samples_needed)
        self.streak = 0
        self.alerting = False

    def feed(self, value: float) -> str | None:
        if value > self.threshold:
            self.streak += 1
            if not self.alerting and self.streak >= self.samples_needed:
                self.alerting = True
                return "alert"
            return None
        self.streak = 0
        if self.alerting:
            self.alerting = False
            return "recovered"
        return None


def busy_total() -> tuple[float, float]:
    """(busy, total) CPU seconds since boot, summed over all cores. idle and iowait are not busy."""
    t = psutil.cpu_times()
    total = sum(t) - getattr(t, "guest", 0.0) - getattr(t, "guest_nice", 0.0)  # guest is inside user
    return total - t.idle - getattr(t, "iowait", 0.0), total


def cpu_snapshot(sample_seconds: float = 1.0, top: int = 5) -> dict:
    """Total CPU percent over a short sample, load, memory and the busiest processes."""
    procs = []
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            proc.cpu_percent(None)  # prime the per-process counter
            procs.append(proc)
        except psutil.Error:
            pass
    total = psutil.cpu_percent(interval=sample_seconds)
    busiest = []
    for proc in procs:
        try:
            busiest.append((proc.cpu_percent(None), proc.pid, proc.info["name"]))
        except psutil.Error:
            pass
    busiest.sort(reverse=True)
    return {"cpu_percent": total, "cpu_count": psutil.cpu_count(), "load": psutil.getloadavg(),
            "mem_percent": psutil.virtual_memory().percent, "top": busiest[:top]}


def setup(bot) -> None:
    threshold = float(bot.get("CPU_ALERT_PERCENT", "20"))
    minutes = max(1, int(bot.get("CPU_ALERT_MINUTES", "60")))
    samples = max(1, int(bot.get("CPU_ALERT_SAMPLES", "6")))
    state = SustainedThreshold(threshold, samples)
    @bot.command("cpu", "CPU usage of this host right now")
    def _cpu(args: str, conversation: str) -> str:
        s = cpu_snapshot()
        lines = [f"`{bot.host_name}` CPU *{s['cpu_percent']:.0f}%* ({s['cpu_count']} cores) | "
                 f"load {s['load'][0]:.2f} {s['load'][1]:.2f} {s['load'][2]:.2f} | memory {s['mem_percent']:.0f}%"]
        lines += [f"- {name} (pid {pid}): {percent:.0f}%" for percent, pid, name in s["top"] if percent >= 1]
        watch = f"alerting since the CPU stayed above {threshold:.0f}%" if state.alerting else \
                f"{state.streak}/{samples} samples above {threshold:.0f}%"
        return "\n".join(lines + [f"Watchdog: {watch} (alert after {minutes} min)."])

    previous = [busy_total()]

    def sample() -> None:
        current = busy_total()  # average since the previous call = one slice
        (busy0, total0), (busy1, total1) = previous[0], current
        previous[0] = current
        percent = 100.0 * (busy1 - busy0) / (total1 - total0) if total1 > total0 else 0.0
        event = state.feed(percent)
        log.debug("sample %.1f%% streak=%d", percent, state.streak)
        if event == "alert":
            bot.notify(f":warning: `{bot.host_name}`: CPU has been above {threshold:.0f}% "
                       f"for {minutes} minutes in a row (now {percent:.0f}%).")
        elif event == "recovered":
            bot.notify(f":white_check_mark: `{bot.host_name}`: CPU is back to {percent:.0f}% "
                       f"(at or below {threshold:.0f}%).")

    if bot.get_bool("CPU_ALERT_ENABLED"):
        bot.every(minutes * 60 / samples, sample, "cpu-monitor", run_now=False)
        log.info("watchdog on: alert when above %.0f%% for %d minutes (%d samples)", threshold, minutes, samples)
