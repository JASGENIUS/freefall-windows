"""Facts about a Mac that the Mac version is built on. Not part of the app; removed before the branch is merged."""

import os
import platform
import subprocess
import sys
import time
import wave
from pathlib import Path


def run(*command: str) -> str:
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    return (done.stdout + done.stderr).strip()


def facts() -> None:
    print("macOS", platform.mac_ver()[0], platform.machine(), run("sysctl", "-n", "machdep.cpu.brand_string"), os.cpu_count())
    print("python", sys.executable, sys.base_prefix)
    real = os.path.realpath(sys.executable)
    print(run("codesign", "-dv", real))
    print(run("otool", "-L", real))
    print(run("ls", "-la", f"{sys.base_prefix}/lib"))
    for tool in ("codesign", "iconutil", "sips", "say", "open"):
        print(tool, run("which", tool))


def permissions() -> None:
    import ApplicationServices
    import Quartz

    print("screen", Quartz.CGPreflightScreenCaptureAccess(), "post", Quartz.CGPreflightPostEventAccess())
    print("listen", Quartz.CGPreflightListenEventAccess(), "accessibility", ApplicationServices.AXIsProcessTrusted())


def pictures() -> None:
    from freefall.capture.backends import MSSBackend, SCKBackend
    from freefall.capture.displays import list_displays

    displays = list_displays()
    print(displays)
    for backend in (SCKBackend(), MSSBackend()):
        for edge in (1280, 1280, 1280, 2560):
            began = time.perf_counter()
            try:
                size = backend.grab(displays[0], edge).size
            except Exception as exc:  # noqa: BLE001
                print(backend.name, "failed:", exc)
                break
            print(backend.name, size, f"{(time.perf_counter() - began) * 1000:.0f} ms")


SAID = ("Freefall, open Notes", "Freefall, open Safari and go to YouTube", "Stop", "Goodbye Freefall")
VOICES = ("Samantha", "Daniel", "Karen", "Rishi", "Fred")


def speech() -> None:
    from freefall.audio import local_speech

    folder = Path("probe-audio")
    folder.mkdir(exist_ok=True)
    clips = []
    for voice in VOICES:
        for number, text in enumerate(SAID):
            path = folder / f"{voice}-{number}.wav"
            print(run("say", "-v", voice, "-o", str(path), "--data-format=LEI16@16000", text) or "", end="")
            if path.is_file():
                with wave.open(str(path)) as sound:
                    clips.append((voice, text, sound.readframes(sound.getnframes())))
    import onnxruntime

    print("onnxruntime", onnxruntime.__version__, onnxruntime.get_available_providers())
    for spec in sys.argv[1:]:
        began = time.perf_counter()
        local_speech.install(spec, lambda _done: None)
        downloaded = time.perf_counter()
        local_speech.preload(spec)
        print(f"== {spec}: download {downloaded - began:.0f} s, load {time.perf_counter() - downloaded:.1f} s")
        for voice, text, pcm in clips:
            began = time.perf_counter()
            heard = local_speech._run(spec, pcm)
            print(f"{time.perf_counter() - began:5.2f} s  {len(pcm) / 32000:4.1f} s long  {voice:9} {text!r} -> {heard!r}")


for part in (facts, permissions, pictures, speech):
    print(f"\n######## {part.__name__}", flush=True)
    try:
        part()
    except Exception as exc:  # noqa: BLE001 - a fact in itself
        print(f"{type(exc).__name__}: {exc}")
