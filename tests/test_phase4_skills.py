"""Tests for Phase 4 operational skills: fork-diff, replay, audit, coordination."""

import os
from pathlib import Path

import pytest
import yaml

SKILLS_DIR = Path("~/.hermes/skills/esg").expanduser()

# ── Skill metadata ────────────────────────────────────────────────────

SKILLS = {
    "esg-fork-diff": {
        "name": "esg-fork-diff",
        "version": "1.0.0",
        "required_sections": [
            "Forking at a Decision Point",
            "Diffing Two Branches",
            "A/B Model Testing",
        ],
        "required_frontmatter": ["name", "description", "version"],
    },
    "esg-replay": {
        "name": "esg-replay",
        "version": "1.0.0",
        "required_sections": [
            "Replaying a Session",
            "Deterministic Replay",
            "Crash Recovery",
        ],
        "required_frontmatter": ["name", "description", "version"],
    },
    "esg-audit": {
        "name": "esg-audit",
        "version": "1.0.0",
        "required_sections": [
            "Compliance Audit",
            "Chain of Responsibility",
            "Cost Analysis",
        ],
        "required_frontmatter": ["name", "description", "version"],
    },
    "esg-coordination": {
        "name": "esg-coordination",
        "version": "1.0.0",
        "required_sections": [
            "Reactive Cron Jobs",
            "Event Pattern Subscription",
            "Multi-Agent Workflows",
        ],
        "required_frontmatter": ["name", "description", "version"],
    },
}

# Map skill name to directory on disk (names omit esg- prefix)
SKILL_NAME_TO_DIR = {
    "esg-fork-diff": "fork-diff",
    "esg-replay": "replay",
    "esg-audit": "audit",
    "esg-coordination": "coordination",
}


def _parse_frontmatter(path: Path) -> dict:
    """Parse YAML frontmatter from a SKILL.md file."""
    text = path.read_text()
    if not text.startswith("---"):
        return {}
    end = text.find("---", 3)
    if end == -1:
        return {}
    return yaml.safe_load(text[3:end]) or {}


def _has_section(path: Path, heading: str) -> bool:
    """Check if a markdown file contains a given section heading (## Heading)."""
    content = path.read_text()
    return f"## {heading}" in content


# ── Tests ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("skill_name,spec", list(SKILLS.items()))
def test_skill_file_exists(skill_name, spec):
    """SKILL.md must exist for each operational skill."""
    path = SKILLS_DIR / SKILL_NAME_TO_DIR[skill_name] / "SKILL.md"
    assert path.exists(), f"Missing {path}"


@pytest.mark.parametrize("skill_name,spec", list(SKILLS.items()))
def test_skill_frontmatter_valid(skill_name, spec):
    """Skill must have valid YAML frontmatter with required fields."""
    path = SKILLS_DIR / SKILL_NAME_TO_DIR[skill_name] / "SKILL.md"
    frontmatter = _parse_frontmatter(path)
    for field in spec["required_frontmatter"]:
        assert field in frontmatter, (
            f"{skill_name}: missing frontmatter field '{field}'"
        )


@pytest.mark.parametrize("skill_name,spec", list(SKILLS.items()))
def test_skill_correct_name_in_frontmatter(skill_name, spec):
    """Frontmatter name must match the skill directory name."""
    path = SKILLS_DIR / SKILL_NAME_TO_DIR[skill_name] / "SKILL.md"
    frontmatter = _parse_frontmatter(path)
    assert frontmatter.get("name") == spec["name"], (
        f"{skill_name}: frontmatter name mismatch"
    )


@pytest.mark.parametrize("skill_name,spec", list(SKILLS.items()))
def test_skill_has_required_sections(skill_name, spec):
    """Skill must document all required operational use cases."""
    path = SKILLS_DIR / SKILL_NAME_TO_DIR[skill_name] / "SKILL.md"
    for section in spec["required_sections"]:
        assert _has_section(path, section), (
            f"{skill_name}: missing required section '{section}'"
        )
