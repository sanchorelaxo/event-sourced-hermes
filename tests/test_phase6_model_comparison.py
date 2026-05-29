"""Tests for Phase 6 model-comparison skill: Model A/B harness."""

import os
from pathlib import Path

import pytest
import yaml

SKILLS_DIR = Path("~/.hermes/skills/esg").expanduser()

SKILL = {
    "esg-model-comparison": {
        "name": "esg-model-comparison",
        "version": "1.0.0",
        "required_sections": [
            "Model A/B Harness",
            "Parallel Subagents",
            "Diffing Results",
        ],
        "required_frontmatter": ["name", "description", "version"],
        "dir": "model-comparison",
    },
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


@pytest.mark.parametrize("skill_name,spec", list(SKILL.items()))
def test_skill_file_exists(skill_name, spec):
    """SKILL.md must exist for the model-comparison skill."""
    path = SKILLS_DIR / spec["dir"] / "SKILL.md"
    assert path.exists(), f"Missing {path}"


@pytest.mark.parametrize("skill_name,spec", list(SKILL.items()))
def test_skill_frontmatter_valid(skill_name, spec):
    """Skill must have valid YAML frontmatter with required fields."""
    path = SKILLS_DIR / spec["dir"] / "SKILL.md"
    frontmatter = _parse_frontmatter(path)
    for field in spec["required_frontmatter"]:
        assert field in frontmatter, (
            f"{skill_name}: missing frontmatter field '{field}'"
        )


@pytest.mark.parametrize("skill_name,spec", list(SKILL.items()))
def test_skill_correct_name_in_frontmatter(skill_name, spec):
    """Frontmatter name must match the skill name."""
    path = SKILLS_DIR / spec["dir"] / "SKILL.md"
    frontmatter = _parse_frontmatter(path)
    assert frontmatter.get("name") == spec["name"], (
        f"{skill_name}: frontmatter name mismatch"
    )


@pytest.mark.parametrize("skill_name,spec", list(SKILL.items()))
def test_skill_has_required_sections(skill_name, spec):
    """Skill must document all required operational use cases."""
    path = SKILLS_DIR / spec["dir"] / "SKILL.md"
    for section in spec["required_sections"]:
        assert _has_section(path, section), (
            f"{skill_name}: missing required section '{section}'"
        )
