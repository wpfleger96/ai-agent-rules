from pathlib import Path

import pytest

from ai_rules.agents.claude import ClaudeAgent
from ai_rules.agents.goose import GooseAgent
from ai_rules.config import Config
from ai_rules.symlinks import (
    create_file_copy,
    create_symlink,
    remove_file_copy,
    remove_symlink,
)


@pytest.mark.integration
class TestUninstallSafety:
    """Test uninstall safety mechanisms to prevent data loss."""

    def test_uninstall_only_removes_symlinks(self, test_repo, mock_home):
        config = Config(exclude_symlinks=[])
        claude = ClaudeAgent(test_repo, config)

        for target, source in claude.symlinks:
            target_path = Path(str(target).replace("~", str(mock_home)))
            create_symlink(target_path, source, force=False, dry_run=False)

        for target, _source in claude.symlinks:
            target_path = Path(str(target).replace("~", str(mock_home)))
            success, message = remove_symlink(target_path, force=True)
            assert success is True

        for target, _source in claude.symlinks:
            target_path = Path(str(target).replace("~", str(mock_home)))
            assert not target_path.exists()

    def test_uninstall_never_removes_real_files(self, test_repo, mock_home):
        important_file = mock_home / "CLAUDE.md"
        important_file.parent.mkdir(parents=True, exist_ok=True)
        important_file.write_text("IMPORTANT USER DATA")

        success, message = remove_symlink(important_file, force=True)

        assert success is False
        assert important_file.exists()
        assert important_file.read_text() == "IMPORTANT USER DATA"
        assert not important_file.is_symlink()

    def test_uninstall_removes_broken_symlinks(self, test_repo, mock_home):
        target_path = mock_home / "CLAUDE.md"
        target_path.parent.mkdir(parents=True, exist_ok=True)
        nonexistent = test_repo / "nonexistent.md"
        target_path.symlink_to(nonexistent)

        success, message = remove_symlink(target_path, force=True)

        assert success is True
        assert not target_path.exists()

    def test_complete_uninstall_cleanup(self, test_repo, mock_home):
        config = Config(exclude_symlinks=[])
        claude = ClaudeAgent(test_repo, config)
        goose = GooseAgent(test_repo, config)

        for agent in [claude, goose]:
            for target, source in agent.symlinks:
                if target.expanduser() in agent.copy_mode_targets:
                    continue
                target_path = Path(str(target).replace("~", str(mock_home)))
                create_symlink(target_path, source, force=False, dry_run=False)

        claude_files = [
            mock_home / ".claude" / "CLAUDE.md",
            mock_home / ".claude" / "settings.json",
            mock_home / ".claude" / "agents" / "test-agent.md",
            mock_home / ".claude" / "commands" / "test-command.md",
        ]
        goose_files = [
            mock_home / ".config" / "goose" / "config.yaml",
        ]

        for file in claude_files + goose_files:
            assert file.is_symlink()

        for agent in [claude, goose]:
            for target, _source in agent.symlinks:
                if target.expanduser() in agent.copy_mode_targets:
                    continue
                target_path = Path(str(target).replace("~", str(mock_home)))
                remove_symlink(target_path, force=True)

        for file in claude_files + goose_files:
            assert not file.exists()

    def test_uninstall_preserves_source_files(self, test_repo, mock_home):
        config = Config(exclude_symlinks=[])
        claude = ClaudeAgent(test_repo, config)

        for target, source in claude.symlinks:
            target_path = Path(str(target).replace("~", str(mock_home)))
            create_symlink(target_path, source, force=False, dry_run=False)

        source_files = [source for _, source in claude.symlinks]

        for target, _source in claude.symlinks:
            target_path = Path(str(target).replace("~", str(mock_home)))
            remove_symlink(target_path, force=True)

        for source in source_files:
            assert source.exists()
            assert not source.is_symlink()


@pytest.mark.integration
class TestGooseHintsUninstallSafety:
    def test_hand_written_goosehints_backed_up_on_install_and_kept_on_uninstall(
        self, test_repo, mock_home
    ):
        hints = mock_home / ".config" / "goose" / ".goosehints"
        hints.parent.mkdir(parents=True)
        hints.write_text("my own hints\n")
        (test_repo / "AGENTS.md").write_text(
            "<!-- This file is managed by ai-agent-rules. Do not edit manually. -->\n"
        )
        goose = GooseAgent(test_repo, Config())
        target, source = next(
            (t, s) for t, s in goose.symlinks if t.name == ".goosehints"
        )

        create_file_copy(target, source, force=True, dry_run=False)
        backups = list(hints.parent.glob(".goosehints.ai-agent-rules-backup.*"))
        assert len(backups) == 1
        assert backups[0].read_text() == "my own hints\n"

        hints.write_text("edited by hand again\n")
        removed, _ = remove_file_copy(target, force=True)

        assert not removed
        assert hints.read_text() == "edited by hand again\n"
