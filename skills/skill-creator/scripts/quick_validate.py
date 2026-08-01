#!/usr/bin/env python3
"""Validate an AgentSkill and emit advisory quality warnings."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any, Optional

try:
    import yaml
except ModuleNotFoundError:
    yaml = None

MAX_SKILL_NAME_LENGTH = 64
MAX_DESCRIPTION_LENGTH = 1024
MAX_COMPATIBILITY_LENGTH = 500
MAX_BODY_WORDS = 5000
ALLOWED_PROPERTIES = {
    "name",
    "description",
    "compatibility",
    "homepage",
    "license",
    "allowed-tools",
    "user-invocable",
    "metadata",
}


def _extract_frontmatter(content: str) -> Optional[str]:
    lines = content.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            return "\n".join(lines[1:i])
    return None


def _parse_simple_frontmatter(
    frontmatter_text: str,
) -> Optional[dict[str, Any]]:
    """Fallback parser for simple mappings when PyYAML is unavailable."""
    parsed: dict[str, Any] = {}
    current_key: Optional[str] = None
    for raw_line in frontmatter_text.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        if raw_line[:1].isspace():
            if current_key is None:
                return None
            current_value = parsed[current_key]
            parsed[current_key] = (
                f"{current_value}\n{stripped}" if current_value else stripped
            )
            continue

        if ":" not in stripped:
            return None
        key, value = stripped.split(":", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            return None
        if (value.startswith('"') and value.endswith('"')) or (
            value.startswith("'") and value.endswith("'")
        ):
            value = value[1:-1]
        parsed[key] = value
        current_key = key
    return parsed


def _load_frontmatter(
    frontmatter_text: str,
) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    if yaml is not None:
        try:
            frontmatter = yaml.safe_load(frontmatter_text)
        except yaml.YAMLError as exc:
            return None, f"Invalid YAML in frontmatter: {exc}"
        if not isinstance(frontmatter, dict):
            return None, "Frontmatter must be a YAML dictionary"
        return frontmatter, None

    frontmatter = _parse_simple_frontmatter(frontmatter_text)
    if frontmatter is None:
        return (
            None,
            "Invalid YAML in frontmatter: unsupported syntax without PyYAML installed",
        )
    return frontmatter, None


def collect_warnings(
    skill_path: str | Path,
    content: str | None = None,
    frontmatter: dict[str, Any] | None = None,
) -> list[str]:
    """Return guide-aligned quality warnings without changing validity."""
    skill_path = Path(skill_path)
    if content is None:
        content = (skill_path / "SKILL.md").read_text(encoding="utf-8-sig")
    if frontmatter is None:
        frontmatter_text = _extract_frontmatter(content) or ""
        frontmatter, _ = _load_frontmatter(frontmatter_text)
    if not isinstance(frontmatter, dict):
        return []

    warnings: list[str] = []
    description = str(frontmatter.get("description", "")).strip()
    lower_description = description.lower()
    if len(description) < 24:
        warnings.append(
            "Description is very short; state what the skill does and when it triggers."
        )
    if not any(
        token in lower_description
        for token in (
            "use when",
            "when user",
            "when asked",
            "use for",
            "requests",
            "asks",
        )
    ):
        warnings.append(
            "Description may be missing explicit trigger conditions (what + when)."
        )
    if skill_path.name != str(frontmatter.get("name", "")).strip():
        warnings.append("Frontmatter name does not match the skill folder name.")
    if (skill_path / "README.md").exists():
        warnings.append(
            "README.md should normally live at repository level, not inside the skill folder."
        )

    body = content.split("---", 2)[-1] if content.startswith("---") else content
    if len(body.split()) > MAX_BODY_WORDS:
        warnings.append(
            f"SKILL.md exceeds the rough {MAX_BODY_WORDS}-word budget; move detail to references/."
        )
    if not re.search(r"(?im)^#{1,6}\s+", body):
        warnings.append(
            "SKILL.md has no Markdown headings; consider a visible workflow structure."
        )
    if not re.search(r"(?i)example|scenario|user says", body):
        warnings.append("No concrete example is visible in SKILL.md.")
    if not re.search(r"(?i)error|failure|troubleshoot|validate|check", body):
        warnings.append(
            "No explicit validation or error-handling guidance is visible in SKILL.md."
        )
    return warnings


def validate_skill(skill_path: str | Path) -> tuple[bool, str]:
    """Validate required structure and security constraints."""
    skill_path = Path(skill_path)
    if not skill_path.exists():
        return False, f"Skill folder not found: {skill_path}"
    if not skill_path.is_dir():
        return False, f"Skill path is not a directory: {skill_path}"

    skill_md = skill_path / "SKILL.md"
    if not skill_md.exists():
        return False, "SKILL.md not found"

    try:
        content = skill_md.read_text(encoding="utf-8-sig")
    except OSError as exc:
        return False, f"Could not read SKILL.md: {exc}"

    frontmatter_text = _extract_frontmatter(content)
    if frontmatter_text is None:
        return False, "Invalid frontmatter format"
    if "<" in frontmatter_text or ">" in frontmatter_text:
        return False, "Frontmatter cannot contain angle brackets (< or >)"

    frontmatter, error = _load_frontmatter(frontmatter_text)
    if error:
        return False, error
    assert frontmatter is not None

    unexpected_keys = set(frontmatter) - ALLOWED_PROPERTIES
    if unexpected_keys:
        allowed = ", ".join(sorted(ALLOWED_PROPERTIES))
        unexpected = ", ".join(sorted(unexpected_keys))
        return (
            False,
            f"Unexpected key(s) in SKILL.md frontmatter: {unexpected}. "
            f"Allowed properties are: {allowed}",
        )

    if "name" not in frontmatter:
        return False, "Missing 'name' in frontmatter"
    if "description" not in frontmatter:
        return False, "Missing 'description' in frontmatter"

    name = frontmatter.get("name", "")
    if not isinstance(name, str):
        return False, f"Name must be a string, got {type(name).__name__}"
    name = name.strip()
    if not name:
        return False, "Name must not be empty"
    if not re.fullmatch(r"[a-z0-9-]+", name):
        return (
            False,
            f"Name '{name}' should be hyphen-case (lowercase letters, digits, and hyphens only)",
        )
    if name.startswith("-") or name.endswith("-") or "--" in name:
        return (
            False,
            f"Name '{name}' cannot start/end with hyphen or contain consecutive hyphens",
        )
    if len(name) > MAX_SKILL_NAME_LENGTH:
        return (
            False,
            f"Name is too long ({len(name)} characters). "
            f"Maximum is {MAX_SKILL_NAME_LENGTH} characters.",
        )
    if "claude" in name or "anthropic" in name:
        return False, "Skill names containing 'claude' or 'anthropic' are reserved"

    description = frontmatter.get("description", "")
    if not isinstance(description, str):
        return False, f"Description must be a string, got {type(description).__name__}"
    description = description.strip()
    if not description:
        return False, "Description must not be empty"
    if len(description) > MAX_DESCRIPTION_LENGTH:
        return (
            False,
            f"Description is too long ({len(description)} characters). "
            f"Maximum is {MAX_DESCRIPTION_LENGTH} characters.",
        )

    compatibility = frontmatter.get("compatibility")
    if compatibility not in (None, ""):
        if not isinstance(compatibility, str):
            return (
                False,
                f"Compatibility must be a string, got {type(compatibility).__name__}",
            )
        if len(compatibility.strip()) > MAX_COMPATIBILITY_LENGTH:
            return (
                False,
                f"Compatibility is too long ({len(compatibility.strip())} characters). "
                f"Maximum is {MAX_COMPATIBILITY_LENGTH} characters.",
            )

    warnings = collect_warnings(skill_path, content, frontmatter)
    if warnings:
        return True, "Skill is valid with advisory warnings: " + " | ".join(warnings)
    return True, "Skill is valid!"


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python quick_validate.py <skill_directory>")
        sys.exit(1)

    valid, message = validate_skill(sys.argv[1])
    print(message)
    if valid:
        for warning in collect_warnings(sys.argv[1]):
            print(f"[WARN] {warning}")
    sys.exit(0 if valid else 1)
