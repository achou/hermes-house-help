"""The scheduled check: one no-AI cron job in the agent, created and kept in step through the
public `hermes cron` commands.

Hermes runs a script-only job from a file under `<hermes home>/scripts/`, so setup writes a
one-line starter there, `house-help-tick.sh`, which runs `hermes house-help tick` for this agent.
The job's id and schedule are remembered in `<data>/schedule.json`.
"""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

from . import core
from . import settings as S

SHIM = "house-help-tick.sh"
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def hermes_home() -> Path:
    from hermes_constants import get_hermes_home
    return Path(get_hermes_home())


def agent_name(home: Path) -> str:
    return home.name if home.parent.name == "profiles" else "default"


def launcher() -> str:
    found = shutil.which("hermes")
    if not found:
        raise RuntimeError("can't find the `hermes` command on PATH")
    return str(Path(found).resolve()) if not found.endswith("/hermes") else found


def _hermes(*args: str, timeout: int = 120) -> tuple[int, str]:
    env = {**os.environ, "HERMES_HOME": str(hermes_home())}
    r = subprocess.run([launcher(), *args], capture_output=True, text=True, timeout=timeout, env=env)
    return r.returncode, ANSI.sub("", (r.stdout or "") + (r.stderr or ""))


def write_shim(home: Path) -> Path:
    scripts = home / "scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    path = scripts / SHIM
    body = ("#!/bin/sh\n"
            "# House Help scheduled check, written by `hermes house-help setup`.\n"
            "# Remove with `hermes house-help schedule --off`.\n"
            f"HERMES_HOME={shlex.quote(str(home))} exec {shlex.quote(launcher())} house-help tick\n")
    if not path.exists() or path.read_text() != body:
        path.write_text(body)
        path.chmod(0o755)
    return path


def job_name(home: Path) -> str:
    name = agent_name(home)
    return "House help check" if name == "default" else f"[bot:{name}] House help check"


def saved() -> dict:
    return core.load("schedule.json", {})


def job_exists(job_id: str) -> bool:
    code, out = _hermes("cron", "list", "--all")
    return code == 0 and job_id in out


def ensure() -> str:
    """Create the job, or bring its schedule in line with the settings. Returns a one-line report."""
    home = hermes_home()
    write_shim(home)
    want = S.cron_schedule(core.ST)
    info = saved()
    job_id = info.get("job_id")
    if job_id and job_exists(job_id):
        if info.get("schedule") != want:
            code, out = _hermes("cron", "edit", job_id, "--schedule", want)
            if code != 0:
                raise RuntimeError(f"couldn't update the scheduled check: {out.strip()[-300:]}")
            core.save("schedule.json", {**info, "schedule": want})
            return f"scheduled check updated: {want} (job {job_id})"
        return f"scheduled check in place: {want} (job {job_id})"
    code, out = _hermes("cron", "create", want, "--name", job_name(home), "--script", SHIM, "--no-agent",
                        "--deliver", "bot-chat", "--catch-up", "off")
    m = re.search(r"Created job:\s*([0-9a-f]+)", out)
    if code != 0 or not m:
        raise RuntimeError(f"couldn't create the scheduled check: {out.strip()[-400:]}")
    core.save("schedule.json", {"job_id": m.group(1), "schedule": want, "name": job_name(home)})
    return f"scheduled check created: {want} (job {m.group(1)})"


def in_step() -> bool:
    return saved().get("schedule") == S.cron_schedule(core.ST)


def off() -> str:
    info = saved()
    msg = "no scheduled check to remove"
    if info.get("job_id"):
        code, out = _hermes("cron", "remove", info["job_id"])
        msg = f"scheduled check removed (job {info['job_id']})" if code == 0 else f"couldn't remove job: {out.strip()[-200:]}"
    (hermes_home() / "scripts" / SHIM).unlink(missing_ok=True)
    core.save("schedule.json", {})
    return msg