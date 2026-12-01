from pathlib import Path

import pytest

from ai_rules.agents.claude import ClaudeAgent
from ai_rules.cli import cleanup_deprecated_symlinks
from ai_rules.config import Config
from ai_rules.symlinks import (
    SymlinkResult,
    check_file_copy,
    check_symlink,
    create_file_copy,
    create_symlink,
    get_content_diff,
    remove_file_copy,
    remove_symlink,
)
from ai_rules.utils import is_managed_target


@pytest.mark.unit
class TestCreateSymlink:
    """Test symlink creation with critical safety and correctness scenarios."""

    def test_creates_new_symlink_successfully(self, tmp_path):
        source = tmp_path / "source.txt"
        source.write_text("test content")
        target = tmp_path / "target.txt"

        result, message = create_symlink(target, source, force=False, dry_run=False)

        assert result == SymlinkResult.CREATED
        assert target.is_symlink()
        assert target.resolve() == source.resolve()

    def test_handles_existing_correct_symlink(self, tmp_path):
        source = tmp_path / "source.txt"
        source.write_text("test content")
        target = tmp_path / "target.txt"
        target.symlink_to(source)

        result, message = create_symlink(target, source, force=False, dry_run=False)

        assert result == SymlinkResult.ALREADY_CORRECT
        assert target.is_symlink()
        assert target.resolve() == source.resolve()

    def test_creates_backup_when_replacing_existing_file(self, tmp_path):
        source = tmp_path / "source.txt"
        source.write_text("source content")
        target = tmp_path / "target.txt"
        target.write_text("original content")

        result, message = create_symlink(target, source, force=True, dry_run=False)

        assert result == SymlinkResult.CREATED
        assert target.is_symlink()
        backup_files = list(tmp_path.glob("target.txt.ai-agent-rules-backup.*"))
        assert len(backup_files) == 1
        assert backup_files[0].read_text() == "original content"

    def test_updates_wrong_symlink(self, tmp_path):
        source = tmp_path / "source.txt"
        source.write_text("source content")
        wrong_source = tmp_path / "wrong.txt"
        wrong_source.write_text("wrong content")
        target = tmp_path / "target.txt"
        target.symlink_to(wrong_source)

        result, message = create_symlink(target, source, force=True, dry_run=False)

        assert result == SymlinkResult.CREATED
        assert target.is_symlink()
        assert target.resolve() == source.resolve()

    def test_dry_run_does_not_modify_filesystem(self, tmp_path):
        source = tmp_path / "source.txt"
        source.write_text("test content")
        target = tmp_path / "target.txt"

        result, message = create_symlink(target, source, force=False, dry_run=True)

        assert result == SymlinkResult.CREATED
        assert not target.exists()

    def test_dry_run_with_existing_file_no_backup(self, tmp_path):
        source = tmp_path / "source.txt"
        source.write_text("source content")
        target = tmp_path / "target.txt"
        target.write_text("original content")

        result, message = create_symlink(target, source, force=True, dry_run=True)

        assert result == SymlinkResult.CREATED
        assert target.read_text() == "original content"
        backup_files = list(tmp_path.glob("target.txt.ai-agent-rules-backup.*"))
        assert len(backup_files) == 0

    def test_fails_when_source_does_not_exist(self, tmp_path):
        source = tmp_path / "nonexistent.txt"
        target = tmp_path / "target.txt"

        result, message = create_symlink(target, source, force=False, dry_run=False)

        assert result == SymlinkResult.ERROR
        assert not target.exists()
        assert "does not exist" in message.lower()

    def test_dry_run_pending_source_without_cache_dir_reports_create(self, tmp_path):
        source = tmp_path / "state" / "cache" / "shared" / "AGENTS.md"
        target = tmp_path / "AGENTS.md"

        result, _ = create_symlink(
            target, source, force=True, dry_run=True, pending_sources={source}
        )

        assert result == SymlinkResult.CREATED
        assert not target.exists()
        assert not (tmp_path / "state").exists()

    def test_dry_run_pending_source_in_existing_cache_dir_reports_create(
        self, tmp_path
    ):
        source = tmp_path / "state" / "cache" / "shared" / "AGENTS.md"
        source.parent.mkdir(parents=True)
        target = tmp_path / "AGENTS.md"

        result, _ = create_symlink(
            target, source, force=True, dry_run=True, pending_sources={source}
        )

        assert result == SymlinkResult.CREATED
        assert not target.exists()

    def test_dry_run_pending_source_over_other_link_reports_update(self, tmp_path):
        source = tmp_path / "state" / "cache" / "shared" / "AGENTS.md"
        other = tmp_path / "other.md"
        other.write_text("other")
        target = tmp_path / "AGENTS.md"
        target.symlink_to(other)

        result, _ = create_symlink(
            target, source, force=True, dry_run=True, pending_sources={source}
        )

        assert result == SymlinkResult.UPDATED
        assert target.resolve() == other.resolve()

    def test_dry_run_pending_source_over_file_reports_backup(self, tmp_path):
        source = tmp_path / "state" / "cache" / "shared" / "AGENTS.md"
        target = tmp_path / "AGENTS.md"
        target.write_text("mine")

        result, message = create_symlink(
            target, source, force=True, dry_run=True, pending_sources={source}
        )

        assert result == SymlinkResult.CREATED
        assert "backup" in message.lower()
        assert target.read_text() == "mine"

    def test_dry_run_link_already_at_pending_source_is_correct(self, tmp_path):
        source = tmp_path / "state" / "cache" / "shared" / "AGENTS.md"
        target = tmp_path / "AGENTS.md"
        target.symlink_to(source)

        result, _ = create_symlink(
            target, source, force=True, dry_run=True, pending_sources={source}
        )

        assert result == SymlinkResult.ALREADY_CORRECT

    def test_dry_run_missing_source_other_than_pending_errors(self, tmp_path):
        pending = tmp_path / "state" / "cache" / "shared" / "AGENTS.md"
        source = tmp_path / "state" / "cache" / "claude" / "settings.json"
        target = tmp_path / "AGENTS.md"

        result, _ = create_symlink(
            target, source, force=True, dry_run=True, pending_sources={pending}
        )

        assert result == SymlinkResult.ERROR

    def test_dry_run_each_of_several_pending_sources_reports_create(self, tmp_path):
        cache = tmp_path / "state" / "cache"
        agents_md = cache / "shared" / "AGENTS.md"
        settings = cache / "claude" / "settings.json"
        pending = {agents_md, settings}

        for source in (agents_md, settings):
            target = tmp_path / source.name
            result, _ = create_symlink(
                target, source, force=True, dry_run=True, pending_sources=pending
            )

            assert result == SymlinkResult.CREATED
            assert not target.is_symlink()

    def test_dry_run_sibling_of_pending_sources_errors(self, tmp_path):
        cache = tmp_path / "state" / "cache"
        pending = {cache / "shared" / "AGENTS.md", cache / "claude" / "settings.json"}
        source = cache / "codex" / "config.toml"

        result, _ = create_symlink(
            tmp_path / "config.toml",
            source,
            force=True,
            dry_run=True,
            pending_sources=pending,
        )

        assert result == SymlinkResult.ERROR

    def test_dry_run_pending_source_blocked_by_file_errors(self, tmp_path):
        source = tmp_path / "state" / "cache" / "shared" / "AGENTS.md"
        source.parent.parent.mkdir(parents=True)
        source.parent.write_text("a file where the shared folder should be")
        target = tmp_path / "AGENTS.md"

        result, _ = create_symlink(
            target, source, force=True, dry_run=True, pending_sources={source}
        )

        assert result == SymlinkResult.ERROR

    def test_real_run_missing_pending_source_errors(self, tmp_path):
        source = tmp_path / "state" / "cache" / "shared" / "AGENTS.md"
        target = tmp_path / "AGENTS.md"

        result, _ = create_symlink(
            target, source, force=True, dry_run=False, pending_sources={source}
        )

        assert result == SymlinkResult.ERROR
        assert not target.is_symlink()

    def test_creates_parent_directories_for_target(self, tmp_path):
        source = tmp_path / "source.txt"
        source.write_text("test content")
        target = tmp_path / "nested" / "dir" / "target.txt"

        result, message = create_symlink(target, source, force=False, dry_run=False)

        assert result == SymlinkResult.CREATED
        assert target.is_symlink()
        assert target.parent.exists()


@pytest.mark.unit
class TestCheckSymlink:
    """Test symlink status detection."""

    def test_detects_correct_symlink(self, tmp_path):
        source = tmp_path / "source.txt"
        source.write_text("test")
        target = tmp_path / "target.txt"
        target.symlink_to(source)

        status, message = check_symlink(target, source)

        assert status == "correct"

    def test_detects_missing_symlink(self, tmp_path):
        source = tmp_path / "source.txt"
        source.write_text("test")
        target = tmp_path / "target.txt"

        status, message = check_symlink(target, source)

        assert status == "missing"

    @pytest.mark.parametrize(
        "symlink_type,expected_status",
        [
            (
                "broken",
                ["broken", "wrong_target"],
            ),  # Broken symlink (nonexistent target)
            ("wrong_target", ["wrong_target"]),  # Wrong target (different file)
        ],
    )
    def test_detects_symlink_issues(self, tmp_path, symlink_type, expected_status):
        """Test detection of broken symlinks and wrong targets."""
        source = tmp_path / "source.txt"
        source.write_text("test")
        target = tmp_path / "target.txt"

        if symlink_type == "broken":
            nonexistent = tmp_path / "nonexistent.txt"
            target.symlink_to(nonexistent)
        elif symlink_type == "wrong_target":
            wrong = tmp_path / "wrong.txt"
            wrong.write_text("wrong")
            target.symlink_to(wrong)

        status, message = check_symlink(target, source)
        assert status in expected_status

    def test_detects_regular_file_instead_of_symlink(self, tmp_path):
        source = tmp_path / "source.txt"
        source.write_text("test")
        target = tmp_path / "target.txt"
        target.write_text("not a symlink")

        status, message = check_symlink(target, source)

        assert status == "not_symlink"


@pytest.mark.unit
class TestRemoveSymlink:
    """Test symlink removal safety mechanisms."""

    def test_removes_valid_symlink(self, tmp_path):
        source = tmp_path / "source.txt"
        source.write_text("test")
        target = tmp_path / "target.txt"
        target.symlink_to(source)

        success, message = remove_symlink(target, force=True)

        assert success is True
        assert not target.exists()
        assert source.exists()

    def test_never_removes_regular_files(self, tmp_path):
        target = tmp_path / "target.txt"
        target.write_text("important data")

        success, message = remove_symlink(target, force=True)

        assert success is False
        assert target.exists()
        assert target.read_text() == "important data"
        assert "not a symlink" in message.lower()

    def test_removes_broken_symlink(self, tmp_path):
        source = tmp_path / "source.txt"
        target = tmp_path / "target.txt"
        target.symlink_to(source)

        success, message = remove_symlink(target, force=True)

        assert success is True
        assert not target.exists()


@pytest.mark.unit
class TestCleanupDeprecatedSymlinks:
    """Test deprecated symlink cleanup with safety checks."""

    def test_removes_deprecated_symlink_pointing_to_our_file(
        self, test_repo, tmp_path, monkeypatch
    ):
        """Test that deprecated symlinks pointing to our AGENTS.md are removed."""
        agents_md = test_repo / "config" / "AGENTS.md"
        agents_md.parent.mkdir(parents=True, exist_ok=True)
        agents_md.write_text("# Test Agents")

        deprecated_path = tmp_path / "CLAUDE.md"
        deprecated_path.symlink_to(agents_md)

        def mock_expanduser(self):
            if str(self) == "~/CLAUDE.md":
                return deprecated_path
            return Path(str(self).replace("~", str(tmp_path)))

        monkeypatch.setattr(Path, "expanduser", mock_expanduser)

        config = Config(exclude_symlinks=[])
        agent = ClaudeAgent(test_repo, config)
        removed = cleanup_deprecated_symlinks(
            [agent], test_repo / "config", dry_run=False
        )

        assert removed == 1
        assert not deprecated_path.exists()

    def test_does_not_remove_regular_file_at_deprecated_location(
        self, test_repo, tmp_path, monkeypatch
    ):
        """Test that regular files at deprecated locations are NOT removed."""
        agents_md = test_repo / "config" / "AGENTS.md"
        agents_md.parent.mkdir(parents=True, exist_ok=True)
        agents_md.write_text("# Test Agents")

        deprecated_path = tmp_path / "CLAUDE.md"
        deprecated_path.write_text("# User's own file")

        def mock_expanduser(self):
            if str(self) == "~/CLAUDE.md":
                return deprecated_path
            return Path(str(self).replace("~", str(tmp_path)))

        monkeypatch.setattr(Path, "expanduser", mock_expanduser)

        config = Config(exclude_symlinks=[])
        agent = ClaudeAgent(test_repo, config)
        removed = cleanup_deprecated_symlinks(
            [agent], test_repo / "config", dry_run=False
        )

        assert removed == 0
        assert deprecated_path.exists()
        assert deprecated_path.read_text() == "# User's own file"

    def test_does_not_remove_symlink_pointing_elsewhere(
        self, test_repo, tmp_path, monkeypatch
    ):
        """Test that symlinks pointing to other files are NOT removed."""
        agents_md = test_repo / "config" / "AGENTS.md"
        agents_md.parent.mkdir(parents=True, exist_ok=True)
        agents_md.write_text("# Test Agents")

        other_file = tmp_path / "other.md"
        other_file.write_text("# Other file")
        deprecated_path = tmp_path / "CLAUDE.md"
        deprecated_path.symlink_to(other_file)

        def mock_expanduser(self):
            if str(self) == "~/CLAUDE.md":
                return deprecated_path
            return Path(str(self).replace("~", str(tmp_path)))

        monkeypatch.setattr(Path, "expanduser", mock_expanduser)

        config = Config(exclude_symlinks=[])
        agent = ClaudeAgent(test_repo, config)
        removed = cleanup_deprecated_symlinks(
            [agent], test_repo / "config", dry_run=False
        )

        assert removed == 0
        assert deprecated_path.exists()
        assert deprecated_path.is_symlink()

    def test_dry_run_does_not_remove_symlinks(self, test_repo, tmp_path, monkeypatch):
        """Test that dry run doesn't actually remove symlinks."""
        agents_md = test_repo / "config" / "AGENTS.md"
        agents_md.parent.mkdir(parents=True, exist_ok=True)
        agents_md.write_text("# Test Agents")

        deprecated_path = tmp_path / "CLAUDE.md"
        deprecated_path.symlink_to(agents_md)

        def mock_expanduser(self):
            if str(self) == "~/CLAUDE.md":
                return deprecated_path
            return Path(str(self).replace("~", str(tmp_path)))

        monkeypatch.setattr(Path, "expanduser", mock_expanduser)

        config = Config(exclude_symlinks=[])
        agent = ClaudeAgent(test_repo, config)
        removed = cleanup_deprecated_symlinks(
            [agent], test_repo / "config", dry_run=True
        )

        assert removed == 1
        assert deprecated_path.exists()


class TestGetContentDiffJsonNormalization:
    """Test JSON normalization in get_content_diff."""

    def test_formatting_only_diff_returns_none(self, tmp_path):
        """Semantically identical JSON with different formatting returns None."""
        compact = tmp_path / "compact.json"
        compact.write_text('{"a": 1, "b": [1, 2]}')

        expanded = tmp_path / "expanded.json"
        expanded.write_text('{\n  "a": 1,\n  "b": [\n    1,\n    2\n  ]\n}\n')

        assert get_content_diff(compact, expanded) is None

    def test_semantic_diff_still_shown(self, tmp_path):
        """JSON files with actual content differences produce a diff."""
        file_a = tmp_path / "a.json"
        file_a.write_text('{"key": "value1"}')

        file_b = tmp_path / "b.json"
        file_b.write_text('{"key": "value2"}')

        result = get_content_diff(file_a, file_b)
        assert result is not None
        assert "value1" in result
        assert "value2" in result

    def test_non_json_files_not_normalized(self, tmp_path):
        """Non-JSON files are compared as raw text."""
        file_a = tmp_path / "a.yaml"
        file_a.write_text("key: value\n")

        file_b = tmp_path / "b.yaml"
        file_b.write_text("key:  value\n")

        result = get_content_diff(file_a, file_b)
        assert result is not None


@pytest.mark.unit
class TestIsManagedTarget:
    """Test is_managed_target() ownership detection, including cross-version fallback."""

    def test_same_version_path_returns_true(self, tmp_path):
        config_dir = tmp_path / "python3.14" / "site-packages" / "ai_rules" / "config"
        config_dir.mkdir(parents=True)
        target = config_dir / "hooks" / "foo.py"

        assert is_managed_target(target, config_dir) is True

    def test_cross_version_path_returns_true(self, tmp_path):
        # config_dir moved to python3.14, symlink still points to python3.13
        config_dir = tmp_path / "python3.14" / "site-packages" / "ai_rules" / "config"
        old_target = (
            tmp_path
            / "python3.13"
            / "site-packages"
            / "ai-agent-rules"
            / "ai_rules"
            / "config"
            / "hooks"
            / "foo.py"
        )

        assert is_managed_target(old_target, config_dir) is True

    def test_unrelated_path_returns_false(self, tmp_path):
        config_dir = tmp_path / "ai_rules" / "config"
        unrelated = Path("/usr/share/other-package/file.md")

        assert is_managed_target(unrelated, config_dir) is False

    def test_legacy_package_name_returns_true(self, tmp_path):
        config_dir = tmp_path / "python3.14" / "site-packages" / "ai_rules" / "config"
        # Old path with legacy package name "ai-rules" (no "ai-agent-rules")
        legacy_target = (
            tmp_path
            / "python3.13"
            / "site-packages"
            / "ai-rules"
            / "config"
            / "hooks"
            / "foo.py"
        )

        assert is_managed_target(legacy_target, config_dir) is True

    def test_relative_path_with_markers_returns_true(self, tmp_path):
        config_dir = tmp_path / "python3.14" / "site-packages" / "ai_rules" / "config"
        # Raw readlink result — relative path containing the package marker
        relative_target = Path(
            "../../.local/share/uv/tools/ai-agent-rules/lib/python3.13"
            "/site-packages/ai_rules/config/hooks/foo.py"
        )

        assert is_managed_target(relative_target, config_dir) is True


@pytest.mark.unit
class TestCreateFileCopy:
    """Test file copy operations for Windows Gemini copy-mode."""

    def test_creates_copy(self, tmp_path):
        source = tmp_path / "source.json"
        source.write_text('{"key": "value"}')
        target = tmp_path / "target.json"

        result, message = create_file_copy(target, source, force=False, dry_run=False)
        assert result == SymlinkResult.CREATED
        assert target.exists()
        assert not target.is_symlink()
        assert target.read_text() == '{"key": "value"}'

    def test_already_correct(self, tmp_path):
        source = tmp_path / "source.json"
        source.write_text('{"key": "value"}')
        target = tmp_path / "target.json"
        target.write_text('{"key": "value"}')

        result, message = create_file_copy(target, source, force=False, dry_run=False)
        assert result == SymlinkResult.ALREADY_CORRECT

    def test_replaces_stale_symlink(self, tmp_path):
        source = tmp_path / "source.json"
        source.write_text('{"key": "value"}')
        old_source = tmp_path / "old.json"
        old_source.write_text("old")
        target = tmp_path / "target.json"
        target.symlink_to(old_source)

        result, message = create_file_copy(target, source, force=False, dry_run=False)
        assert result == SymlinkResult.CREATED
        assert not target.is_symlink()
        assert target.read_text() == '{"key": "value"}'

    def test_source_missing(self, tmp_path):
        target = tmp_path / "target.json"
        source = tmp_path / "nonexistent.json"

        result, message = create_file_copy(target, source, force=False, dry_run=False)
        assert result == SymlinkResult.ERROR

    def test_dry_run(self, tmp_path):
        source = tmp_path / "source.json"
        source.write_text('{"key": "value"}')
        target = tmp_path / "target.json"

        result, message = create_file_copy(target, source, force=False, dry_run=True)
        assert result == SymlinkResult.CREATED
        assert not target.exists()

    def test_dry_run_pending_source_over_file_reports_copy(self, tmp_path):
        source = tmp_path / "state" / "cache" / "gemini" / "settings.json"
        target = tmp_path / "settings.json"
        target.write_text("mine")

        result, _ = create_file_copy(
            target, source, force=True, dry_run=True, pending_sources={source}
        )

        assert result == SymlinkResult.CREATED
        assert target.read_text() == "mine"
        assert not (tmp_path / "state").exists()

    def test_real_run_missing_pending_source_errors(self, tmp_path):
        source = tmp_path / "state" / "cache" / "gemini" / "settings.json"
        target = tmp_path / "settings.json"

        result, message = create_file_copy(
            target, source, force=True, dry_run=False, pending_sources={source}
        )

        assert result == SymlinkResult.ERROR
        assert "Source file does not exist" in message
        assert not target.exists()


@pytest.mark.unit
class TestCheckFileCopy:
    """Test file copy status checking."""

    def test_correct(self, tmp_path):
        source = tmp_path / "source.json"
        source.write_text("content")
        target = tmp_path / "target.json"
        target.write_text("content")

        status, message = check_file_copy(target, source)
        assert status == "correct"

    def test_stale(self, tmp_path):
        source = tmp_path / "source.json"
        source.write_text("new content")
        target = tmp_path / "target.json"
        target.write_text("old content")

        status, message = check_file_copy(target, source)
        assert status == "stale_copy"

    def test_missing(self, tmp_path):
        source = tmp_path / "source.json"
        source.write_text("content")
        target = tmp_path / "nonexistent.json"

        status, message = check_file_copy(target, source)
        assert status == "missing"

    def test_is_symlink(self, tmp_path):
        source = tmp_path / "source.json"
        source.write_text("content")
        target = tmp_path / "target.json"
        target.symlink_to(source)

        status, message = check_file_copy(target, source)
        assert status == "not_copy"


@pytest.mark.unit
class TestRemoveFileCopy:
    """Test file copy removal."""

    def test_removes_file(self, tmp_path):
        target = tmp_path / "target.json"
        target.write_text("content")

        success, message = remove_file_copy(target, force=True)
        assert success is True
        assert not target.exists()

    def test_refuses_symlink(self, tmp_path):
        source = tmp_path / "source.json"
        source.write_text("content")
        target = tmp_path / "target.json"
        target.symlink_to(source)

        success, message = remove_file_copy(target, force=True)
        assert success is False
        assert "symlink" in message.lower()

    def test_nonexistent(self, tmp_path):
        target = tmp_path / "nonexistent.json"

        success, message = remove_file_copy(target, force=True)
        assert success is False


@pytest.mark.unit
class TestGooseHintsFileCopy:
    """Managed-header handling for non-JSON file copies."""

    HEADER = "<!-- This file is managed by ai-agent-rules. Do not edit manually. -->\n"

    def test_check_dangling_symlink_reports_not_copy(self, tmp_path):
        target = tmp_path / ".goosehints"
        target.symlink_to(tmp_path / "gone")
        source = tmp_path / "AGENTS.md"
        source.write_text(self.HEADER)

        status, _ = check_file_copy(target, source)

        assert status == "not_copy"

    def test_managed_stale_copy_updates_without_backup(self, tmp_path):
        target = tmp_path / ".goosehints"
        target.write_text(self.HEADER + "old\n")
        source = tmp_path / "AGENTS.md"
        source.write_text(self.HEADER + "new\n")

        result, _ = create_file_copy(target, source, force=False)

        assert result == SymlinkResult.UPDATED
        assert target.read_text() == self.HEADER + "new\n"
        assert not list(tmp_path.glob("*.ai-agent-rules-backup.*"))

    def test_remove_hand_written_copy_refuses(self, tmp_path):
        target = tmp_path / ".goosehints"
        target.write_text("mine\n")

        removed, _ = remove_file_copy(target, force=True)

        assert not removed
        assert target.exists()

    def test_remove_managed_copy_removes(self, tmp_path):
        target = tmp_path / ".goosehints"
        target.write_text(self.HEADER)

        removed, _ = remove_file_copy(target, force=True)

        assert removed
        assert not target.exists()


class TestWindowsPermissionError:
    """Test Windows-specific symlink permission error messaging."""

    def test_windows_permission_error_shows_developer_mode_hint(
        self, tmp_path, monkeypatch
    ):
        from ai_rules.platform import Platform

        monkeypatch.setattr(
            "ai_rules.platform.detect_platform", lambda: Platform.WINDOWS
        )
        from ai_rules.symlinks import SymlinkResult, _symlink_permission_error

        result, message = _symlink_permission_error(PermissionError("test"))
        assert result == SymlinkResult.ERROR
        assert "Developer Mode" in message

    def test_unix_permission_error_no_developer_mode(self, tmp_path, monkeypatch):
        from ai_rules.platform import Platform

        monkeypatch.setattr("ai_rules.platform.detect_platform", lambda: Platform.LINUX)
        from ai_rules.symlinks import SymlinkResult, _symlink_permission_error

        result, message = _symlink_permission_error(PermissionError("test"))
        assert result == SymlinkResult.ERROR
        assert "Developer Mode" not in message
