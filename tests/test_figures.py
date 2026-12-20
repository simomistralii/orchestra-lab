"""The README's pictures and tables are the code's, and its claims are checked."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True, text=True, timeout=300)


def test_figures_and_readme_blocks_are_current() -> None:
    result = _run(str(ROOT / "tools" / "figures.py"), "--check")
    assert result.returncode == 0, result.stderr


def test_readme_images_exist_and_respect_reduced_motion() -> None:
    names = set(re.findall(r"docs/assets/([\w-]+\.svg)", README))
    assert names == {"banner.svg", "topology.svg", "startup.svg"}
    for name in names:
        svg = (ROOT / "docs" / "assets" / name).read_text(encoding="utf-8")
        assert svg.startswith("<svg") and "prefers-reduced-motion" in svg, name


def test_the_test_count_in_the_readme_is_the_real_one() -> None:
    claimed = {int(n) for n in re.findall(r"\b(\d+) tests\b", README)}
    assert claimed, "the README should say how many tests there are"
    result = _run("-m", "pytest", "--collect-only", "-q", "-o", "addopts=", str(ROOT / "tests"))
    match = re.search(r"(\d+) tests? collected", result.stdout)
    assert match, result.stdout[-500:]
    assert claimed == {int(match.group(1))}, f"README says {claimed}, pytest collects {match.group(1)}"


def test_every_check_the_demo_makes_is_in_the_readme() -> None:
    from orchestralab.demo import CHECKS

    for _, check in CHECKS:
        assert check in README, check


def test_readme_links_to_files_that_exist() -> None:
    for target in re.findall(r"\]\(((?!https?:|#)[^)]+)\)", README):
        assert (ROOT / target.split("#")[0]).exists(), target
