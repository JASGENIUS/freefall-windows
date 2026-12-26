"""How long Freefall takes to open as an app: the first time, again, and with nothing of it in memory. GitHub's Macs only."""

import os
import signal
import subprocess
import sys
import time
from datetime import datetime

import Quartz
import run as live

from freefall_win import mac_app, settings, updates


def since(began: float) -> dict[str, float]:
    log, found = settings.log_dir() / "app.log", {}
    for line in log.read_text(encoding="utf-8").splitlines() if log.is_file() else ():
        try:
            at = datetime.strptime(line[:23], "%Y-%m-%d %H:%M:%S,%f").timestamp()
        except ValueError:
            continue
        what = line[24:].split(" ")[0]
        if at >= began and what in ("started", "connected"):
            found.setdefault(what, at - began)
    return found


def in_menu_bar(pid: int) -> bool:
    shown = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionAll, 0) or ()
    return any(w["kCGWindowOwnerPID"] == pid and w["kCGWindowLayer"] == 25 for w in shown)


def once(app, name: str) -> None:
    (updates.folder() / "running.json").unlink(missing_ok=True)
    began = time.time()
    subprocess.run(["/usr/bin/open", "-n", "-a", str(app)], check=True)
    times = {}
    while time.time() - began < 60 and "connected" not in times:
        if pid := live.pid_of(app):
            times.setdefault("process", time.time() - began)
            if "icon" not in times and in_menu_bar(pid):
                times["icon"] = time.time() - began
        times |= since(began)
        time.sleep(0.01)
    print(f"{name:34}", ", ".join(f"{k} {v:.2f}" for k, v in sorted(times.items(), key=lambda x: x[1])), flush=True)
    time.sleep(6)
    os.kill(live.pid_of(app), signal.SIGKILL)
    live.wait_for(lambda: not live.run("/usr/bin/pgrep", "-f", "freefall_win.brain|freefall.cli"), 20)


def timed(name: str, *words: str) -> None:
    took = []
    for _ in range(3):
        began = time.perf_counter()
        subprocess.run([sys.executable, *words], check=False, capture_output=True, stdin=subprocess.DEVNULL)
        took.append(round(time.perf_counter() - began, 2))
    print(f"{name:34}", took, flush=True)


live.prepare()
live.allow(mac_app.IDENTIFIER)
app = mac_app.install()
once(app, "the first time")
once(app, "again")
once(app, "again")
for _ in range(2):
    live.run("sudo", "purge")
    once(app, "nothing in memory")
timed("the app's code", "-I", "-c", "import freefall_win.main")
timed("tools for Claude, as now", "-I", "-B", "-c", "import freefall.cli, freefall.mcp, mcp.server")
timed("the brain, as now", "-I", "-B", "-c", "import freefall_win.brain, freefall.cli, freefall.server.session")
print(live.run(sys.executable, "-m", "compileall", "-q", "-j", "3", sys.prefix)[-300:])
timed("tools for Claude, compiled", "-I", "-B", "-c", "import freefall.cli, freefall.mcp, mcp.server")
timed("the brain, compiled", "-I", "-B", "-c", "import freefall_win.brain, freefall.cli, freefall.server.session")
once(app, "again, all compiled")
once(app, "again, all compiled")
for _ in range(2):
    live.run("sudo", "purge")
    once(app, "nothing in memory, all compiled")
