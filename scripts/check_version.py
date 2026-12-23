"""Does this push need a new version? Freefall updates itself to releases, and a release is made for each new version,
so a change to the app under an old version would reach nobody. GitHub runs this; run it before a push too.

Usage: check_version.py          fails when the version has to go up
       check_version.py --show   prints the version
"""

import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION_FILE = "freefall_win/__init__.py"
VERSION_LINE = re.compile(r'^__version__ = "(\d{1,4}\.\d{1,4}\.\d{1,4})"$', re.MULTILINE | re.ASCII)
TAG = re.compile(r"v(\d{1,4}\.\d{1,4}\.\d{1,4})", re.ASCII)
NOT_INSTALLED = ("dependency-groups", "tool.ruff", "tool.pytest")  # parts of pyproject.toml only for working on it


def git(*command: str) -> str:
    done = subprocess.run(["git", *command], cwd=ROOT, capture_output=True, encoding="utf-8", check=True)
    return done.stdout


def number(version: str) -> tuple[int, ...]:
    return tuple(map(int, version.split(".")))


def packaging(pyproject: str) -> dict:
    """What pyproject.toml says about the package that people install."""
    data = tomllib.loads(pyproject)
    data.pop("dependency-groups", None)
    data["tool"] = {name: part for name, part in data.get("tool", {}).items() if f"tool.{name}" not in NOT_INSTALLED}
    return data


def verdict(version: str, released: str, changed: bool) -> str:
    """What is wrong, or "" when this can be pushed. `released`: the newest release, "" when there is none."""
    if not version:
        return f"{VERSION_FILE} has no __version__ of the form 1.2.3."
    if not released or number(version) > number(released):
        return ""
    if number(version) < number(released):
        return f"The version is {version}, but {released} is already released."
    return (
        f"The app changed since {released} was released. Raise __version__ in {VERSION_FILE}, or nobody gets the change."
        if changed
        else ""
    )


def main() -> int:
    found = VERSION_LINE.search((ROOT / VERSION_FILE).read_text(encoding="utf-8"))
    version = found[1] if found else ""
    if sys.argv[1:] == ["--show"]:
        print(version)
        return 0 if version else 1
    tags = [found[1] for tag in git("tag", "--list", "v*").split() if (found := TAG.fullmatch(tag))]
    released = max(tags, key=number, default="")
    changed = False
    if released:
        app = git("diff", "--name-only", f"v{released}", "--", "freefall_win").strip()
        before = packaging(git("show", f"v{released}:pyproject.toml"))
        changed = bool(app) or packaging((ROOT / "pyproject.toml").read_text(encoding="utf-8")) != before
    problem = verdict(version, released, changed)
    print(problem or f"Version {version} is fine. Released before: {released or 'nothing'}.")
    return 1 if problem else 0


if __name__ == "__main__":
    raise SystemExit(main())
