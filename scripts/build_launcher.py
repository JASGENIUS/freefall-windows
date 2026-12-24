"""Build the Mac launcher from launcher/launcher.c. Works on any computer, and gives the same bytes on each: the program
that comes with Freefall can be checked against its source.

Usage: python -m uv tool run --from ziglang==0.17.1 python scripts/build_launcher.py [--check]
"""

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "launcher" / "launcher.c"
BUILT = ROOT / "freefall_win" / "mac_app" / "launcher"
TARGET = "aarch64-macos.14.0"


def build(out: Path) -> bytes:
    command = [sys.executable, "-m", "ziglang", "cc", "-target", TARGET, "-Os", "-Wall", "-Wextra", "-Werror", "-s"]
    # Relative names only: a folder of this computer must not end up in the program.
    subprocess.run([*command, "-o", str(out), SOURCE.name], cwd=SOURCE.parent, check=True)
    return out.read_bytes()


def main() -> int:
    with tempfile.TemporaryDirectory() as folder:
        program = build(Path(folder) / "launcher")
    if sys.argv[1:] == ["--check"]:
        same = BUILT.read_bytes() == program
        print("The launcher is what its source gives." if same else "The launcher is not what its source gives.")
        return 0 if same else 1
    BUILT.parent.mkdir(exist_ok=True)
    BUILT.write_bytes(program)
    print(f"{BUILT.relative_to(ROOT)}: {len(program):,} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
