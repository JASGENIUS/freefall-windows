"""The check on GitHub that a change to the app comes with a new version."""

import runpy
import tomllib
from pathlib import Path

import pytest
from packaging.markers import Marker

from freefall_win import updates

CHECK = runpy.run_path(str(Path(__file__).parent.parent / "scripts" / "check_version.py"), run_name="check")


@pytest.mark.parametrize(
    ("version", "released", "changed", "says"),
    [
        ("0.3.0", "", True, ""),
        ("0.4.0", "0.3.0", True, ""),
        ("0.10.0", "0.9.0", True, ""),
        ("0.3.0", "0.3.0", False, ""),  # only the README or a test
        ("0.3.0", "0.3.0", True, "Raise __version__"),
        ("0.2.0", "0.3.0", False, "already released"),
        ("", "0.3.0", True, "no __version__"),
    ],
)
def test_a_change_to_the_app_needs_a_higher_version(version, released, changed, says):
    said = CHECK["verdict"](version, released, changed)

    assert says in said and bool(said) == bool(says)


def test_only_what_people_install_counts_as_a_change_to_the_package():
    before = '[project]\nname = "x"\n[dependency-groups]\ndev = ["a"]\n[tool.ruff]\nline-length = 1\n[tool.setuptools]\nx = 1\n'
    tools = before.replace('"a"', '"b"').replace("length = 1", "length = 2")

    assert CHECK["packaging"](before) == CHECK["packaging"](tools)
    assert CHECK["packaging"](before) != CHECK["packaging"](before.replace("x = 1", "x = 2"))


def test_the_script_and_the_app_read_the_same_version():
    root = Path(__file__).parent.parent
    text = (root / CHECK["VERSION_FILE"]).read_text(encoding="utf-8")

    assert CHECK["VERSION_LINE"].search(text)[1] == updates.version_on_disk(root / "freefall_win")


def is_for(system: str, marker: str) -> bool:
    return not marker or Marker(marker).evaluate({"sys_platform": system, "platform_machine": "arm64"})


@pytest.mark.parametrize("system", ["win32", "darwin"])
def test_everything_an_install_brings_in_is_pinned(system):
    """uv.lock is only used here and on GitHub. A copy that updates itself goes by pyproject.toml alone."""
    root = Path(__file__).parent.parent
    lock = tomllib.loads((root / "uv.lock").read_text(encoding="utf-8"))
    packages = {package["name"]: package for package in lock["package"]}
    needed, todo = set(), [{"name": "freefall-win"}]
    while todo:
        wanted = todo.pop()
        package = packages[wanted["name"]]
        needed.add(wanted["name"])
        extras = [package["optional-dependencies"][extra] for extra in wanted.get("extra", [])]
        for part in [package.get("dependencies", []), *extras]:
            todo += [d for d in part if d["name"] not in needed and is_for(system, d.get("marker", ""))]
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    lines = [line.lower().partition(";") for line in project["project"]["dependencies"] if "==" in line]
    pinned = {what for what, _, marker in lines if is_for(system, marker.strip())}

    by_address = {"freefall-win", "freefall"}  # this one, and upstream at one commit
    assert pinned == {f"{name}=={packages[name]['version']}" for name in needed - by_address}
    assert all("==" in line for line in project["build-system"]["requires"])
