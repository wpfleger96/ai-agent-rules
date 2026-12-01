"""Goose agent implementation."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

from ai_rules.agents.base import Agent
from ai_rules.platform import get_goose_config_dir

if TYPE_CHECKING:
    from ai_rules.mcp import MCPManager


class GooseAgent(Agent):
    """Agent for Goose configuration."""

    name = "Goose"
    agent_id = "goose"
    config_file_name = "config.yaml"
    config_file_format = "yaml"
    skills_dir: ClassVar[Path | None] = get_goose_config_dir() / "skills"
    preserved_fields = ["extensions"]

    @property
    def settings_symlink_target(self) -> Path:
        # Resolved at runtime: the Goose config dir is platform-specific.
        return get_goose_config_dir() / "config.yaml"

    @property
    def copy_mode_targets(self) -> set[Path]:
        # Goose ignores hints files that resolve outside its config dir.
        return {(get_goose_config_dir() / ".goosehints").expanduser()}

    def _instruction_symlinks(self) -> list[tuple[Path, Path]]:
        return [
            (
                get_goose_config_dir() / ".goosehints",
                self.config.get_agents_md_source(self.config_dir),
            )
        ]

    def get_mcp_manager(self) -> MCPManager:
        from ai_rules.mcp import GooseMCPManager

        return GooseMCPManager()
