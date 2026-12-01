from pathlib import Path

import pytest

from ai_rules.agents.claude import ClaudeAgent
from ai_rules.agents.goose import GooseAgent
from ai_rules.agents.shared import SharedAgent
from ai_rules.config import Config
from ai_rules.profiles import ProfileLoader
from ai_rules.symlinks import create_file_copy, create_symlink
from ai_rules.targets.base import ConfigTarget


def _install(agent: ConfigTarget, home: Path) -> None:
    for target, source in agent.symlinks:
        target_path = Path(str(target).replace("~", str(home)))
        if target.expanduser() in agent.copy_mode_targets:
            create_file_copy(target_path, source, force=True, dry_run=False)
        else:
            create_symlink(target_path, source, dry_run=False, force=False)


@pytest.mark.integration
class TestInstallFlow:
    """Test end-to-end installation workflow."""

    def test_complete_install_creates_all_symlinks(self, test_repo, mock_home):
        config = Config(exclude_symlinks=[])
        claude = ClaudeAgent(test_repo, config)
        goose = GooseAgent(test_repo, config)
        shared = SharedAgent(test_repo, config)

        for agent in [claude, goose, shared]:
            _install(agent, mock_home)

        claude_md = mock_home / ".claude" / "CLAUDE.md"
        assert claude_md.is_symlink()
        assert claude_md.resolve() == (test_repo / "claude" / "CLAUDE.md").resolve()

        claude_settings = mock_home / ".claude" / "settings.json"
        assert claude_settings.is_symlink()

        claude_agent = mock_home / ".claude" / "agents" / "test-agent.md"
        assert claude_agent.is_symlink()

        claude_command = mock_home / ".claude" / "commands" / "test-command.md"
        assert claude_command.is_symlink()

        goose_hints = mock_home / ".config" / "goose" / ".goosehints"
        assert not goose_hints.is_symlink()
        assert goose_hints.read_bytes() == (test_repo / "AGENTS.md").read_bytes()

        goose_config = mock_home / ".config" / "goose" / "config.yaml"
        assert goose_config.is_symlink()

        agents_md = mock_home / "AGENTS.md"
        assert agents_md.is_symlink()
        assert agents_md.resolve() == (test_repo / "AGENTS.md").resolve()

    def test_install_creates_backups_for_existing_files(self, test_repo, mock_home):
        claude_dir = mock_home / ".claude"
        claude_dir.mkdir(parents=True, exist_ok=True)
        existing_file = claude_dir / "CLAUDE.md"
        existing_file.write_text("existing content")

        config = Config(exclude_symlinks=[])
        claude = ClaudeAgent(test_repo, config)
        target, source = claude.symlinks[0]
        target_path = Path(str(target).replace("~", str(mock_home)))

        create_symlink(target_path, source, force=True, dry_run=False)

        assert target_path.is_symlink()
        backup_files = list(claude_dir.glob("CLAUDE.md.ai-agent-rules-backup.*"))
        assert len(backup_files) == 1
        assert backup_files[0].read_text() == "existing content"

    def test_dry_run_reports_changes_without_modifying_filesystem(
        self, test_repo, mock_home
    ):
        config = Config(exclude_symlinks=[])
        claude = ClaudeAgent(test_repo, config)

        results = []
        for target, source in claude.symlinks:
            target_path = Path(str(target).replace("~", str(mock_home)))
            result, message = create_symlink(
                target_path, source, dry_run=True, force=False
            )
            results.append((result, target_path))

        for _result, target_path in results:
            assert not target_path.exists()

    @pytest.mark.parametrize(
        "agent_type,exclusions,expected_created,expected_skipped",
        [
            (
                "multi",
                ["~/.claude/settings.json", "~/.config/goose/config.yaml"],
                ["~/.claude/CLAUDE.md", "~/.config/goose/.goosehints"],
                ["~/.claude/settings.json", "~/.config/goose/config.yaml"],
            ),
            (
                "shared",
                ["~/AGENTS.md"],
                [],
                ["~/AGENTS.md"],
            ),
        ],
    )
    def test_excluded_symlinks_are_skipped(
        self,
        test_repo,
        mock_home,
        agent_type,
        exclusions,
        expected_created,
        expected_skipped,
    ):
        """Test that excluded symlinks are properly skipped for different agents."""
        config = Config(exclude_symlinks=exclusions)

        if agent_type == "multi":
            agents = [ClaudeAgent(test_repo, config), GooseAgent(test_repo, config)]
        else:
            agents = [SharedAgent(test_repo, config)]

        for agent in agents:
            for target, source in agent.get_filtered_symlinks():
                target_path = Path(str(target).replace("~", str(mock_home)))
                create_symlink(target_path, source, dry_run=False, force=False)

        for path in expected_created:
            assert (Path(str(path).replace("~", str(mock_home)))).exists()

        for path in expected_skipped:
            assert not (Path(str(path).replace("~", str(mock_home)))).exists()

    def test_install_with_multiple_agent_files(self, test_repo, mock_home):
        agents_dir = test_repo / "claude" / "agents"
        (agents_dir / "agent1.md").write_text("# Agent 1")
        (agents_dir / "agent2.md").write_text("# Agent 2")
        (agents_dir / "agent3.md").write_text("# Agent 3")

        config = Config(exclude_symlinks=[])
        claude = ClaudeAgent(test_repo, config)

        for target, source in claude.symlinks:
            target_path = Path(str(target).replace("~", str(mock_home)))
            create_symlink(target_path, source, dry_run=False, force=False)

        agent_dir = mock_home / ".claude" / "agents"
        agent_files = list(agent_dir.glob("*.md"))
        assert len(agent_files) == 4
        assert all(f.is_symlink() for f in agent_files)

    def test_install_updates_wrong_symlinks(self, test_repo, mock_home):
        wrong_source = test_repo / "wrong.txt"
        wrong_source.write_text("wrong content")

        target_path = mock_home / "CLAUDE.md"
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.symlink_to(wrong_source)

        config = Config(exclude_symlinks=[])
        claude = ClaudeAgent(test_repo, config)
        target, source = claude.symlinks[0]
        target_path = Path(str(target).replace("~", str(mock_home)))

        result, message = create_symlink(target_path, source, force=True, dry_run=False)

        assert target_path.is_symlink()
        assert target_path.resolve() == (test_repo / "claude" / "CLAUDE.md").resolve()

    def test_install_leaves_correct_symlinks_unchanged(self, test_repo, mock_home):
        config = Config(exclude_symlinks=[])
        claude = ClaudeAgent(test_repo, config)
        target, source = claude.symlinks[0]
        target_path = Path(str(target).replace("~", str(mock_home)))
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.symlink_to(source)

        original_mtime = target_path.lstat().st_mtime

        result, message = create_symlink(
            target_path, source, force=False, dry_run=False
        )

        new_mtime = target_path.lstat().st_mtime
        assert result.name == "ALREADY_CORRECT"
        assert original_mtime == new_mtime

    def test_install_with_agents_md_profile_symlinks_to_cache(
        self, test_repo, mock_home, tmp_path, monkeypatch
    ):
        profiles_dir = tmp_path / "profiles"
        profiles_dir.mkdir()
        (profiles_dir / "with-agents-md.yaml").write_text(
            "name: with-agents-md\nagents_md: |\n  ## Profile Rules\n  Extra content\n"
        )

        monkeypatch.setattr(
            "ai_rules.profiles.ProfileLoader._profiles_dir",
            profiles_dir,
            raising=False,
        )
        original_init = ProfileLoader.__init__

        def patched_init(self, profiles_dir=None):
            original_init(self, profiles_dir=profiles_dir or tmp_path / "profiles")

        monkeypatch.setattr(ProfileLoader, "__init__", patched_init)

        config = Config.load(profile="with-agents-md")
        shared = SharedAgent(test_repo, config)
        shared.build_merged_agents_md()

        for agent in [shared, GooseAgent(test_repo, config)]:
            _install(agent, mock_home)

        agents_md = mock_home / "AGENTS.md"
        assert agents_md.is_symlink()

        expected_cache = (
            mock_home / ".ai-agent-rules" / "cache" / "shared" / "AGENTS.md"
        )
        assert agents_md.resolve() == expected_cache.resolve()

        cache_content = expected_cache.read_text(encoding="utf-8")
        base_content = (test_repo / "AGENTS.md").read_text(encoding="utf-8")
        assert cache_content.startswith(base_content.rstrip("\n"))
        assert "\n\n" in cache_content
        assert "Extra content" in cache_content

        goose_hints = mock_home / ".config" / "goose" / ".goosehints"
        assert not goose_hints.is_symlink()
        assert goose_hints.read_bytes() == expected_cache.read_bytes()

    def test_install_without_agents_md_profile_symlinks_to_base_config(
        self, test_repo, mock_home, tmp_path, monkeypatch
    ):
        profiles_dir = tmp_path / "profiles"
        profiles_dir.mkdir()
        original_init = ProfileLoader.__init__

        def patched_init(self, profiles_dir=None):
            original_init(self, profiles_dir=profiles_dir or tmp_path / "profiles")

        monkeypatch.setattr(ProfileLoader, "__init__", patched_init)

        config = Config.load(profile="default")
        shared = SharedAgent(test_repo, config)

        for target, source in shared.symlinks:
            target_path = Path(str(target).replace("~", str(mock_home)))
            create_symlink(target_path, source, dry_run=False, force=False)

        agents_md = mock_home / "AGENTS.md"
        assert agents_md.is_symlink()
        assert agents_md.resolve() == (test_repo / "AGENTS.md").resolve()

        cache_file = mock_home / ".ai-agent-rules" / "cache" / "shared" / "AGENTS.md"
        assert not cache_file.exists()


@pytest.mark.integration
class TestGooseHintsCopy:
    """~/.config/goose/.goosehints is a real copy of the resolved AGENTS.md."""

    @pytest.fixture
    def managed_repo(self, test_repo):
        (test_repo / "AGENTS.md").write_text(
            "<!-- This file is managed by ai-agent-rules. Do not edit manually. -->\n"
            "# Rules\n"
        )
        return test_repo

    @pytest.fixture
    def hints(self, mock_home):
        path = mock_home / ".config" / "goose" / ".goosehints"
        path.parent.mkdir(parents=True)
        return path

    def test_install_without_agents_md_copies_base_file(self, managed_repo, mock_home):
        _install(GooseAgent(managed_repo, Config()), mock_home)

        hints = mock_home / ".config" / "goose" / ".goosehints"
        assert not hints.is_symlink()
        assert hints.read_bytes() == (managed_repo / "AGENTS.md").read_bytes()

    @pytest.mark.parametrize("dangling", [False, True])
    def test_install_over_legacy_symlink_writes_copy(
        self, managed_repo, mock_home, hints, tmp_path, dangling
    ):
        legacy = tmp_path / "legacy-goosehints"
        if not dangling:
            legacy.write_text("@~/AGENTS.md\n")
        hints.symlink_to(legacy)

        _install(GooseAgent(managed_repo, Config()), mock_home)

        assert not hints.is_symlink()
        assert hints.read_bytes() == (managed_repo / "AGENTS.md").read_bytes()
        assert not list(hints.parent.glob(".goosehints.ai-agent-rules-backup.*"))

    def test_install_over_managed_copy_updates_without_backup(
        self, managed_repo, mock_home, hints
    ):
        agent = GooseAgent(managed_repo, Config())
        _install(agent, mock_home)
        (managed_repo / "AGENTS.md").write_text(
            "<!-- This file is managed by ai-agent-rules. Do not edit manually. -->\n"
            "# Rules v2\n"
        )

        _install(agent, mock_home)

        assert "Rules v2" in hints.read_text()
        assert not list(hints.parent.glob(".goosehints.ai-agent-rules-backup.*"))
