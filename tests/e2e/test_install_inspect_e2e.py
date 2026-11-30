"""End-to-end install-and-inspect tests.

Unlike the dry-run/informational E2E tests, these drive a *real* ``install``
(no ``--dry-run``) against a standalone config dir into an isolated HOME and
then assert against the resulting filesystem: that symlinks exist, resolve to
the right content, survive re-installs, and honor backups/repair/exclude/
override/agent-selection. This is the coverage that gives confidence a
refactor of the symlink/merge pipeline preserves real on-disk behavior.
"""

from __future__ import annotations

import json
import sys

from pathlib import Path

import pytest

from tests.e2e.helpers import (
    CORE_COMPONENTS,
    CliResult,
    CliRunner,
    build_config_dir,
    find_backups,
    is_windows,
    strip_ansi,
)


def _install(run: CliRunner, config_dir: Path, *extra: str) -> CliResult:
    return run(
        [
            "install",
            "-y",
            "--skip-completions",
            "--only",
            CORE_COMPONENTS,
            "--config-dir",
            str(config_dir),
            *extra,
        ]
    )


@pytest.mark.e2e
class TestRealInstallSymlinks:
    def test_install_succeeds_and_reports_created(self, cli_with_toy_config):
        run, home, config = cli_with_toy_config
        result = _install(run, config)
        output = strip_ansi(result.stdout + result.stderr)
        assert result.returncode == 0, output
        assert "Created" in output

    def test_markdown_symlinks_resolve_to_sources(self, cli_with_toy_config):
        """Instruction/markdown files symlink straight to their source files."""
        run, home, config = cli_with_toy_config
        _install(run, config)

        cases = {
            home / ".claude" / "CLAUDE.md": config / "claude" / "CLAUDE.md",
            home / ".codex" / "AGENTS.md": config / "codex" / "AGENTS.md",
            home / ".gemini" / "GEMINI.md": config / "gemini" / "GEMINI.md",
        }
        for target, source in cases.items():
            assert target.is_symlink(), f"{target} is not a symlink"
            assert target.resolve() == source.resolve()
            assert target.read_text(encoding="utf-8") == source.read_text(
                encoding="utf-8"
            )

    def test_shared_agents_md_links_to_cache_with_default_fragment(
        self, cli_with_toy_config
    ):
        """~/AGENTS.md links to the cache: base rules plus the default profile's fragment."""
        run, home, config = cli_with_toy_config
        _install(run, config)

        link = home / "AGENTS.md"
        assert link.is_symlink()
        assert (
            link.resolve()
            == (home / ".ai-agent-rules/cache/shared/AGENTS.md").resolve()
        )
        text = link.read_text(encoding="utf-8")
        assert text.startswith((config / "AGENTS.md").read_text(encoding="utf-8"))
        assert "## Learning Mode" in text

    def test_settings_symlink_resolves_with_source_keys(self, cli_with_toy_config):
        """Merged settings keep the source keys and gain the managed marker path."""
        run, home, config = cli_with_toy_config
        _install(run, config)

        settings_link = home / ".claude" / "settings.json"
        assert settings_link.exists()
        data = json.loads(settings_link.read_text(encoding="utf-8"))
        assert data["theme"] == "dark"

    def test_claude_extensions_symlinked(self, cli_with_toy_config):
        run, home, config = cli_with_toy_config
        _install(run, config)

        agent = home / ".claude" / "agents" / "demo-agent.md"
        command = home / ".claude" / "commands" / "hello.md"
        assert agent.is_symlink()
        assert command.is_symlink()
        assert agent.resolve() == (config / "claude" / "agents" / "demo-agent.md")
        assert command.resolve() == (config / "claude" / "commands" / "hello.md")

    def test_skills_symlinked_into_agent_dirs(self, cli_with_toy_config):
        """The shared skill is fanned out to each agent's skills dir."""
        run, home, config = cli_with_toy_config
        _install(run, config)

        source = config / "skills" / "demo-skill"
        expected = [
            home / ".claude" / "skills" / "demo-skill",
            home / ".agents" / "skills" / "demo-skill",  # codex (+ gemini alias)
        ]
        if not is_windows():
            expected.append(home / ".config" / "agents" / "skills" / "demo-skill")
        for link in expected:
            assert link.is_symlink(), f"missing skill link {link}"
            assert link.resolve() == source.resolve()


@pytest.mark.e2e
class TestInstallIdempotency:
    def test_reinstall_is_idempotent(self, cli_with_toy_config):
        run, home, config = cli_with_toy_config
        first = _install(run, config)
        assert first.returncode == 0

        second = _install(run, config)
        output = strip_ansi(second.stdout + second.stderr)
        assert second.returncode == 0, output
        assert "up to date" in output.lower() or "unchanged" in output.lower()

    def test_reinstall_creates_no_backups(self, cli_with_toy_config):
        """A second install over correct symlinks must not back anything up."""
        run, home, config = cli_with_toy_config
        _install(run, config)
        _install(run, config)
        assert find_backups(home) == []


@pytest.mark.e2e
class TestBackupAndRepair:
    def test_existing_real_file_is_backed_up(self, cli_with_toy_config):
        run, home, config = cli_with_toy_config
        target = home / ".claude" / "CLAUDE.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("PRE-EXISTING USER CONTENT\n", encoding="utf-8")

        _install(run, config)

        assert target.is_symlink()
        assert target.resolve() == (config / "claude" / "CLAUDE.md").resolve()
        backups = find_backups(home / ".claude")
        assert len(backups) == 1
        assert backups[0].read_text(encoding="utf-8") == "PRE-EXISTING USER CONTENT\n"

    def test_dangling_symlink_is_repaired(self, cli_with_toy_config):
        run, home, config = cli_with_toy_config
        target = home / ".claude" / "CLAUDE.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(home / "does-not-exist.md")
        assert target.is_symlink() and not target.exists()

        _install(run, config)

        assert target.is_symlink()
        assert target.resolve() == (config / "claude" / "CLAUDE.md").resolve()
        assert target.exists()


@pytest.mark.e2e
class TestExcludeAndOverride:
    def test_excluded_symlink_is_skipped(self, isolated_home, toy_config, tmp_path):
        from tests.e2e.helpers import make_cli_runner

        home, env = isolated_home
        # User config in HOME excludes a specific target.
        (home / ".ai-agent-rules-config.yaml").write_text(
            "version: 1\nexclude_symlinks:\n  - ~/.gemini/GEMINI.md\n",
            encoding="utf-8",
        )
        run = make_cli_runner(home, env)
        _install(run, toy_config)

        assert not (home / ".gemini" / "GEMINI.md").exists()
        # Non-excluded targets are still installed.
        assert (home / ".claude" / "CLAUDE.md").is_symlink()

    def test_settings_override_is_merged(self, isolated_home, tmp_path):
        from tests.e2e.helpers import make_cli_runner

        home, env = isolated_home
        config = build_config_dir(tmp_path / "rules", claude_settings={"theme": "dark"})
        (home / ".ai-agent-rules-config.yaml").write_text(
            "version: 1\n"
            "settings_overrides:\n"
            "  claude:\n"
            "    theme: light\n"
            "    extra: added\n",
            encoding="utf-8",
        )
        run = make_cli_runner(home, env)
        _install(run, config)

        data = json.loads((home / ".claude" / "settings.json").read_text("utf-8"))
        assert data["theme"] == "light"  # override wins
        assert data["extra"] == "added"  # override adds keys


@pytest.mark.e2e
class TestAgentSelection:
    def test_agents_flag_limits_install(self, cli_with_toy_config):
        """``--agents claude`` installs claude (+ shared) but not other agents."""
        run, home, config = cli_with_toy_config
        run(
            [
                "install",
                "-y",
                "--skip-completions",
                "--only",
                CORE_COMPONENTS,
                "--agents",
                "claude",
                "--config-dir",
                str(config),
            ]
        )

        assert (home / ".claude" / "CLAUDE.md").is_symlink()
        assert (home / "AGENTS.md").is_symlink()  # shared always included
        assert not (home / ".codex" / "AGENTS.md").exists()
        assert not (home / ".gemini" / "GEMINI.md").exists()


def _legacy_pack_links(home: Path) -> list[Path]:
    """The stale persona-pack links SharedAgent tombstones, for the host OS."""
    if is_windows():
        app_data = home / "AppData" / "Roaming"
    elif sys.platform == "darwin":
        app_data = home / "Library" / "Application Support"
    else:
        app_data = home / ".local" / "share"
    return [
        app_data / bundle / "agents" / "teams" / "com.wpfleger.sietch-tabr"
        for bundle in (
            "xyz.block.buzz.app",
            "xyz.block.buzz.app.dev",
            "xyz.block.sprout.app",
            "xyz.block.sprout.app.dev",
        )
    ]


@pytest.mark.e2e
@pytest.mark.skipif(is_windows(), reason="symlink creation needs privileges")
class TestDeprecatedSymlinkCleanup:
    def test_cleanup_only_install_removes_stale_links(
        self, isolated_home, toy_config, tmp_path
    ):
        """Cleanup runs even when no ordinary config symlinks remain to plan."""
        from tests.e2e.helpers import make_cli_runner

        home, env = isolated_home
        (home / ".ai-agent-rules-config.yaml").write_text(
            "version: 1\nexclude_symlinks:\n  - ~/AGENTS.md\n", encoding="utf-8"
        )
        links = _legacy_pack_links(home)
        for link in links:
            link.parent.mkdir(parents=True)
            link.symlink_to(tmp_path / "gone", target_is_directory=True)
        run = make_cli_runner(home, env)
        args = [
            "install",
            "-y",
            "--skip-completions",
            "--only",
            "config",
            "--agents",
            "shared",
            "--config-dir",
            str(toy_config),
        ]

        dry = run([*args, "--dry-run"])
        dry_out = strip_ansi(dry.stdout + dry.stderr)
        assert dry.returncode == 0, dry_out
        assert all(link.is_symlink() for link in links)
        # The default profile also builds the AGENTS.md cache ("Would update 1").
        assert "remove 4" in dry_out

        real = run(args)
        real_out = strip_ansi(real.stdout + real.stderr)
        assert real.returncode == 0, real_out
        assert not any(link.is_symlink() for link in links)
        assert "removed 4" in real_out
        assert "No changes" not in real_out

        repeat = run(args)
        repeat_out = strip_ansi(repeat.stdout + repeat.stderr)
        assert repeat.returncode == 0, repeat_out
        assert "Summary: No changes" in repeat_out


@pytest.mark.e2e
class TestAgentsMdOverrideDryRun:
    def test_dry_run_without_state_dir_reports_pending_cache_link(self, tmp_path):
        """Dry-run cannot build the AGENTS.md cache, so its link is still planned."""
        from tests.e2e.helpers import make_cli_runner, make_home_env

        home = tmp_path / "home"
        home.mkdir()
        (home / ".ai-agent-rules-config.yaml").write_text(
            'version: 1\nagents_md: "## Extra"\n', encoding="utf-8"
        )
        run = make_cli_runner(home, make_home_env(home, columns=1000))
        config = build_config_dir(tmp_path / "rules")
        args = ["install", "--skip-completions", "--agents", "shared"]
        args += ["--only", CORE_COMPONENTS, "--config-dir", str(config)]
        cache = Path("cache") / "shared" / "AGENTS.md"

        dry_run = run([*args, "--dry-run"])

        out = strip_ansi(dry_run.stdout + dry_run.stderr)
        assert dry_run.returncode == 0, out
        assert "Would build AGENTS.md cache" in out
        expected = f"{Path('~', 'AGENTS.md')} → {home / '.ai-agent-rules' / cache}"
        assert expected in out
        assert "error(s)" not in out
        assert not (home / ".ai-agent-rules").exists()
        assert not (home / "AGENTS.md").is_symlink()

        real = run([*args, "-y"])

        out = strip_ansi(real.stdout + real.stderr)
        assert real.returncode == 0, out
        assert (home / "AGENTS.md").resolve() == (
            home / ".ai-agent-rules" / cache
        ).resolve()
        assert "## Extra" in (home / "AGENTS.md").read_text("utf-8")


@pytest.mark.e2e
class TestSettingsOverrideDryRun:
    def test_dry_run_without_state_dir_reports_pending_cache_link(self, tmp_path):
        """Dry-run cannot build the settings cache, so its link is still planned."""
        from tests.e2e.helpers import make_cli_runner, make_home_env

        home = tmp_path / "home"
        home.mkdir()
        (home / ".ai-agent-rules-config.yaml").write_text(
            "version: 1\nsettings_overrides:\n  claude:\n    model: opus\n",
            encoding="utf-8",
        )
        run = make_cli_runner(home, make_home_env(home, columns=1000))
        config = build_config_dir(tmp_path / "rules")
        args = ["install", "--skip-completions", "--agents", "claude"]
        args += ["--only", CORE_COMPONENTS, "--config-dir", str(config)]
        cache = home / ".ai-agent-rules" / "cache" / "claude" / "settings.json"
        link = home / ".claude" / "settings.json"

        dry_run = run([*args, "--dry-run"])

        out = strip_ansi(dry_run.stdout + dry_run.stderr)
        assert dry_run.returncode == 0, out
        assert "Would build settings cache" in out
        assert f"{Path('~', '.claude', 'settings.json')} → {cache}" in out
        assert "error(s)" not in out
        assert not (home / ".ai-agent-rules").exists()
        assert not link.is_symlink()

        real = run([*args, "-y"])

        out = strip_ansi(real.stdout + real.stderr)
        assert real.returncode == 0, out
        assert link.resolve() == cache.resolve()
        assert json.loads(link.read_text("utf-8"))["model"] == "opus"

    def test_unparseable_bundled_settings_fails_install(self, tmp_path):
        """Linking the bundled file would silently drop the user's override."""
        from tests.e2e.helpers import make_cli_runner, make_home_env

        home = tmp_path / "home"
        home.mkdir()
        (home / ".ai-agent-rules-config.yaml").write_text(
            "version: 1\nsettings_overrides:\n  claude:\n    model: opus\n",
            encoding="utf-8",
        )
        run = make_cli_runner(home, make_home_env(home, columns=1000))
        config = build_config_dir(tmp_path / "rules")
        bundled = config / "claude" / "settings.json"
        bundled.write_text("{not json", encoding="utf-8")

        result = _install(run, config, "--agents", "claude")

        out = strip_ansi(result.stdout + result.stderr)
        assert result.returncode != 0, out
        assert f"Error building Claude Code config: cannot parse {bundled}" in out
        assert not (home / ".claude" / "settings.json").is_symlink()
