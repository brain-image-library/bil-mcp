"""The skills in skills/ stay in step with the code.

* Generated reference files and blocks match what scripts/build_skills.py would write now.
* Every `scripts/bil <command> --option` written in a SKILL.md exists in cli.py.
* Each SKILL.md has the frontmatter skills need (name = folder name, a description).
"""

import importlib.util
import re
from pathlib import Path

import pytest
import yaml

from bil_mcp import cli

ROOT = Path(__file__).resolve().parent.parent
SKILL_DIRS = sorted(p for p in (ROOT / "skills").iterdir() if (p / "SKILL.md").exists())


def _build_skills():
    spec = importlib.util.spec_from_file_location("build_skills", ROOT / "scripts" / "build_skills.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_generated_files_are_current():
    stale = [str(p.relative_to(ROOT)) for p, content in _build_skills().targets().items()
             if not p.exists() or p.read_text() != content]
    assert not stale, f"Out of date, run `uv run python scripts/build_skills.py`: {stale}"


def test_both_skills_exist():
    assert {p.name for p in SKILL_DIRS} == {"bil-cli", "bil-api-guide"}


@pytest.mark.parametrize("skill", SKILL_DIRS, ids=lambda p: p.name)
def test_frontmatter(skill):
    text = (skill / "SKILL.md").read_text()
    front = yaml.safe_load(text.split("---")[1])
    assert front["name"] == skill.name
    assert 50 < len(front["description"]) <= 1024


@pytest.mark.parametrize("skill", SKILL_DIRS, ids=lambda p: p.name)
def test_linked_references_exist(skill):
    for link in re.findall(r"\]\((references/[^)]+)\)", (skill / "SKILL.md").read_text()):
        assert (skill / link).exists(), link


def test_commands_and_options_in_skill_exist():
    parser = cli.build_parser()
    subs = parser._subparsers._group_actions[0].choices
    text = (ROOT / "skills" / "bil-cli" / "SKILL.md").read_text()
    used = re.findall(r"scripts/bil ([a-z-]+)([^`\n]*)", text)
    assert used
    for cmd, rest in used:
        if cmd.startswith("<"):
            continue
        assert cmd in subs, f"SKILL.md uses unknown command: bil {cmd}"
        known = {o for a in subs[cmd]._actions for o in a.option_strings}
        for opt in re.findall(r"(--[a-z-]+)", rest):
            assert opt in known, f"SKILL.md uses unknown option: bil {cmd} {opt}"


def test_launcher_is_executable():
    launcher = ROOT / "skills" / "bil-cli" / "scripts" / "bil"
    assert launcher.stat().st_mode & 0o111
