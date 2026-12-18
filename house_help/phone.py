"""Drive the Android phone over adb.

The phone, the adb binary and the screen size come from `device.json`, which `setup` writes.
Positions in this code and in the screen maps were measured on a 720x1650 screen; X() and Y()
scale them to the phone in use. Buttons are found by their on-screen labels wherever possible,
so scaling only matters for swipes and screen regions.
"""
from __future__ import annotations

import html
import re
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path

from . import core

REF_W, REF_H = 720, 1650
SETTLE = 3.0
ADB_CANDIDATES = ("/opt/homebrew/bin/adb", "/usr/local/bin/adb", "/usr/bin/adb")


class PhoneError(RuntimeError):
    pass


def device() -> dict:
    return core.load("device.json", {})


def adb_path() -> str:
    saved = device().get("adb")
    if saved and Path(saved).exists():
        return saved
    found = shutil.which("adb") or next((p for p in ADB_CANDIDATES if Path(p).exists()), None)
    if not found:
        raise PhoneError("adb not found. Install it: macOS `brew install android-platform-tools`, "
                         "Debian/Ubuntu `sudo apt install adb`.")
    return found


def serial() -> str | None:
    return core.ST.get("phone_serial") or device().get("serial") or None


def adb(*args: str, raw: bool = False, timeout: int = 60, check_serial: bool = True):
    cmd = [adb_path()]
    s = serial()
    if s and check_serial:
        cmd += ["-s", s]
    r = subprocess.run([*cmd, *args], capture_output=True, timeout=timeout)
    if raw:
        return r.stdout
    out = r.stdout.decode(errors="replace")
    err = r.stderr.decode(errors="replace")
    if "SecurityException" in out + err and "INJECT_EVENTS" in out + err:
        raise PhoneError("the phone refuses taps from the computer. On Xiaomi phones turn on "
                         "Developer options → USB debugging (Security settings).")
    return out


def devices() -> list[dict]:
    """Every phone adb sees: serial, state (device / unauthorized / offline) and model."""
    out = []
    for line in adb("devices", "-l", check_serial=False).splitlines()[1:]:
        parts = line.split()
        if len(parts) < 2:
            continue
        info = dict(p.split(":", 1) for p in parts[2:] if ":" in p)
        out.append({"serial": parts[0], "state": parts[1], "model": info.get("model", "").replace("_", " ")})
    return out


def connected() -> bool:
    s = serial()
    return any(d["state"] == "device" and (not s or d["serial"] == s) for d in devices())


# -- screen size + scaling -----------------------------------------------------------------------

def screen_size() -> tuple[int, int]:
    out = adb("shell", "wm", "size")
    m = re.search(r"Override size: (\d+)x(\d+)", out) or re.search(r"Physical size: (\d+)x(\d+)", out)
    if not m:
        raise PhoneError(f"couldn't read the screen size: {out.strip()}")
    return int(m.group(1)), int(m.group(2))


def _size() -> tuple[int, int]:
    d = device()
    return int(d.get("width") or REF_W), int(d.get("height") or REF_H)


def X(x: float) -> int:
    return round(x * _size()[0] / REF_W)


def Y(y: float) -> int:
    return round(y * _size()[1] / REF_H)


# -- basic actions -------------------------------------------------------------------------------

def wake() -> None:
    adb("shell", "input", "keyevent", "KEYCODE_WAKEUP")
    time.sleep(0.5)
    adb("shell", "wm", "dismiss-keyguard")
    time.sleep(0.5)


def screen_off() -> None:
    """Home, then (if the setting says so) screen off."""
    adb("shell", "input", "keyevent", "KEYCODE_HOME")
    if core.ST.get("screen_off", True):
        time.sleep(0.5)
        adb("shell", "input", "keyevent", "KEYCODE_SLEEP")


def tap(x: int, y: int) -> None:
    adb("shell", "input", "tap", str(x), str(y))


def swipe(x1: int, y1: int, x2: int, y2: int, ms: int = 400) -> None:
    adb("shell", "input", "swipe", str(x1), str(y1), str(x2), str(y2), str(ms))


def focus() -> str:
    out = adb("shell", "dumpsys", "window")
    m = re.search(r"mCurrentFocus=Window\{\S+ \S+ ([^}]+)\}", out)
    return m.group(1) if m else "?"


def ensure_animations_off() -> bool:
    """Animated screens can't be read with uiautomator; keep all three scales at 0. True if changed."""
    changed = False
    for key in ("window_animation_scale", "transition_animation_scale", "animator_duration_scale"):
        if adb("shell", "settings", "get", "global", key).strip() not in ("0", "0.0"):
            adb("shell", "settings", "put", "global", key, "0")
            changed = True
    return changed


def parse(xml: str) -> list[dict]:
    nodes = []
    for m in re.finditer(r"<node ([^>]*)>", xml):
        attrs = dict(re.findall(r'([\w-]+)="([^"]*)"', m.group(1)))
        label = html.unescape(attrs.get("text") or attrs.get("content-desc") or "").replace("\n", " | ")
        b = list(map(int, re.findall(r"\d+", attrs.get("bounds", "[0,0][0,0]"))))
        nodes.append({"label": label, "click": attrs.get("clickable") == "true",
                      "x": (b[0] + b[2]) // 2, "y": (b[1] + b[3]) // 2,
                      "cls": attrs.get("class", "").rsplit(".", 1)[-1],
                      "selected": attrs.get("selected") == "true" or attrs.get("checked") == "true",
                      "enabled": attrs.get("enabled", "true") == "true"})
    return nodes


def dump(tries: int = 3) -> list[dict] | None:
    for _ in range(tries):
        adb("shell", "rm", "-f", "/sdcard/ui.xml")
        if "dumped" in adb("shell", "uiautomator", "dump", "/sdcard/ui.xml"):
            return parse(adb("shell", "cat", "/sdcard/ui.xml"))
        time.sleep(2)
    return None


def shots_dir() -> Path:
    return core.DATA / "shots"


def shot(name: str = "") -> Path:
    """Screenshot, saved at 3/4 size when Pillow is available. Keeps the newest 300."""
    d = shots_dir()
    d.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = d / f"{stamp}-{name or 'screen'}.png"
    path.write_bytes(adb("exec-out", "screencap", "-p", raw=True))
    try:
        from PIL import Image
        with Image.open(path) as im:
            im.thumbnail((im.width * 3 // 4, im.height * 3 // 4))
            im.save(path)
    except Exception:  # Pillow missing or the image unreadable: keep the full-size file
        pass
    for old in sorted(d.glob("*.png"))[:-300]:
        old.unlink()
    return path


def show(nodes: list[dict] | None, rx: re.Pattern | None = None) -> str:
    if nodes is None:
        return "DUMP FAILED (animated screen) - use `phone shot` and read the screenshot"
    lines = []
    for n in nodes:
        if (n["label"] or n["click"]) and (rx is None or rx.search(n["label"])):
            flags = ("✓" if n["selected"] else "") + ("✗" if not n["enabled"] else "")
            lines.append(f"{'*' if n['click'] else ' '}{flags} [{n['x']},{n['y']}] {n['cls']}: {n['label'][:200]}")
    return "\n".join(lines)


def battery() -> str:
    m = re.search(r"level: (\d+)", adb("shell", "dumpsys", "battery"))
    return f"{m.group(1)}%" if m else "?"


def status_line() -> str:
    if not connected():
        return "PHONE NOT CONNECTED (adb sees no phone) - check the USB cable and USB debugging"
    m = re.search(r"mWakefulness=(\w+)", adb("shell", "dumpsys", "power"))
    awake = m.group(1).lower() if m else "?"
    return f"connected; {awake}; battery {battery()}; focus {focus()}"


def lock_file() -> Path:
    """Every phone run holds this lock so two runs never type over each other."""
    core.DATA.mkdir(parents=True, exist_ok=True)
    return core.DATA / ".phone.lock"
