"""Temporary: what ends a program that asks macOS for a key on another thread, and whether Freefall's way does not."""

import json
import subprocess
import sys
import time
from pathlib import Path

PROGRAM = """
import sys, threading, Quartz
before, where, letters = sys.argv[1:]
if before == "qt":
    from PySide6.QtWidgets import QApplication
    app = QApplication([])
elif before == "appkit":
    import AppKit
    AppKit.NSApplication.sharedApplication()
module = __import__(where, fromlist=["make_input_backend"])
if before == "asked":
    module.make_input_backend(True).character_stroke("a")
found = []
def ask():
    backend = module.make_input_backend(True)
    found.extend(backend.character_stroke(letter) for letter in letters)
session = threading.Thread(target=ask, daemon=True)
session.start()
for _ in range(100):
    if session.is_alive():
        Quartz.CFRunLoopRunInMode(Quartz.kCFRunLoopDefaultMode, 0.1, False)
print(found)
"""


def main() -> None:
    for before in ("nothing", "appkit", "qt", "asked"):
        for where in ("freefall.act.backend", "freefall_win.mac_keys"):
            codes, said = [], ""
            for _ in range(6):
                done = subprocess.run(
                    [sys.executable, "-c", PROGRAM, before, where, "n7"], capture_output=True, text=True, check=False
                )
                codes.append(done.returncode)
                said = done.stdout.strip() or done.stderr.strip()[-300:]
            print(f"{before:8} {where:22} {codes} {said}", flush=True)
    time.sleep(15)
    reports = [each for each in (Path.home() / "Library/Logs/DiagnosticReports").glob("*") if each.is_file()]
    print(len(reports), "crash reports")
    for path in reports[:2]:
        report = json.loads(path.read_text(encoding="utf-8").partition("\n")[2])
        print(path.name, report.get("exception"), report.get("asi"))
        for thread in report["threads"]:
            if thread.get("triggered"):
                print(*(f"  {frame.get('symbol', '?')}" for frame in thread["frames"][:22]), sep="\n")


if __name__ == "__main__":
    main()
