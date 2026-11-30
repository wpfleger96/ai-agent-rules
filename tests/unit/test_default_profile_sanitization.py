"""Regression guard: generic default deployment must contain no personal markers."""

from __future__ import annotations

from importlib.resources import files as resource_files
from pathlib import Path

import pytest

from ai_rules.profiles import ProfileLoader

# The provenance header intentionally names the managing repo; its URL is
# public repo identity, not leaked personal config. Strip it before scanning.
PROVENANCE_URL = "https://github.com/wpfleger96/ai-agent-rules"

PERSONAL_MARKERS: list[str] = [
    "wpfleger",
    "will pfleger",
    "eastwood",
    "data-lake",
    "enpass",
    "gh-infra",
    "warp-cli",
    "development/personal",
    "gemini_cli.key",
    "escalates to will",
    "path resolution",
]

# Files (relative to config/) that legitimately contain the given marker.
MARKER_EXEMPTIONS: dict[str, set[str]] = {
    "gemini_cli.key": {
        "skills/code-reviewer/SKILL.md",
    },
    # The learn skill also finds a journal under the work laptop's Personal folder.
    "development/personal": {
        "profiles/skills/learn/SKILL.md",
    },
}

# Files (relative to config/) exempt from the sweep entirely: author metadata
# and personal reference material that the CLI never deploys to users.
EXEMPT_FILES: set[str] = {
    "chat_agent_hints.md",
}


@pytest.fixture(scope="module")
def config_root() -> Path:
    return Path(str(resource_files("ai_rules") / "config"))


@pytest.mark.unit
class TestDefaultProfileSanitization:
    def test_config_tree_outside_profiles_has_no_personal_markers(
        self, config_root: Path
    ) -> None:
        """Walk config/ (excluding profiles/ and exempt files) and assert no personal markers appear."""
        profiles_dir = config_root / "profiles"

        violations: list[str] = []

        for path in sorted(config_root.rglob("*")):
            if not path.is_file():
                continue
            if path.is_relative_to(profiles_dir):
                continue
            if path.relative_to(config_root).as_posix() in EXEMPT_FILES:
                continue
            # Skip bytecode artifacts: test runs compile config/skills scripts,
            # and .pyc files embed absolute source paths from the local checkout.
            if "__pycache__" in path.parts or path.suffix == ".pyc":
                continue

            rel_str = path.relative_to(config_root).as_posix()
            text = path.read_text(encoding="utf-8", errors="ignore")
            text_lower = text.replace(PROVENANCE_URL, "").lower()

            for marker in PERSONAL_MARKERS:
                exempted = MARKER_EXEMPTIONS.get(marker, set())
                if rel_str in exempted:
                    continue
                if marker.lower() in text_lower:
                    violations.append(f"{rel_str}: contains marker {marker!r}")

        assert not violations, (
            "Personal markers found in generic config tree:\n" + "\n".join(violations)
        )

    def test_default_profile_content_has_no_personal_markers(
        self, config_root: Path
    ) -> None:
        """The default profile's agents_md and skills must carry no personal markers."""
        profile = ProfileLoader().load_profile("default")
        texts = {"default agents_md": profile.agents_md}
        for name in profile.skills:
            skill_dir = config_root / "profiles" / "skills" / name
            for path in sorted(skill_dir.rglob("*.md")):
                texts[path.relative_to(config_root).as_posix()] = path.read_text(
                    encoding="utf-8"
                )

        violations = [
            f"{label}: contains marker {marker!r}"
            for label, text in texts.items()
            for marker in PERSONAL_MARKERS
            if label not in MARKER_EXEMPTIONS.get(marker, set())
            and marker.lower() in text.replace(PROVENANCE_URL, "").lower()
        ]
        assert not violations, (
            "Personal markers found in default profile content:\n"
            + "\n".join(violations)
        )
