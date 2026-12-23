import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

# macOS 的临时目录位于 /var 符号链接下，同步按设计拒绝链接目录，因此统一取真实路径。
tempfile.tempdir = os.path.realpath(tempfile.gettempdir())

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "sync-local-config-platform-test", ROOT / "scripts" / "sync-local-config.py"
)
exporter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(exporter)
sync = exporter.sync


class PlatformPromptOverlayTests(unittest.TestCase):
    def test_repo_common_prompts_exclude_windows_pwsh_section(self):
        windows_overlay = (ROOT / "platform" / "windows.md").read_text(encoding="utf-8")
        macos_overlay = (ROOT / "platform" / "macos.md").read_text(encoding="utf-8")
        self.assertIn("Windows PowerShell 7", windows_overlay)
        self.assertNotIn("Windows PowerShell 7", macos_overlay)
        self.assertIn("macOS Shell 与工具链规范", macos_overlay)
        self.assertNotIn("macOS Shell 与工具链规范", windows_overlay)
        for rel in (
            "agy/GEMINI.md",
            "claude/CLAUDE.md",
            "codex/AGENTS.orca.md",
            "pi/AGENTS.md",
        ):
            raw = (ROOT / rel).read_bytes()
            content = raw.decode("utf-8")
            self.assertNotIn("Windows PowerShell 7", content, rel)
            self.assertNotIn("macOS Shell 与工具链规范", content, rel)
            self.assertNotIn(sync.PLATFORM_OVERLAY_BEGIN, content, rel)

            win_text = sync.render_prompt_for_platform(raw, ROOT, platform_name="win32").decode("utf-8")
            self.assertIn("Windows PowerShell 7", win_text, rel)
            self.assertNotIn("macOS Shell 与工具链规范", win_text, rel)

            mac_text = sync.render_prompt_for_platform(raw, ROOT, platform_name="darwin").decode("utf-8")
            self.assertIn("macOS Shell 与工具链规范", mac_text, rel)
            self.assertNotIn("Windows PowerShell 7", mac_text, rel)

    def test_render_and_strip_by_platform_and_roundtrip(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            (repo / "platform").mkdir()
            (repo / "platform" / "windows.md").write_text("## Win Rule\nUse pwsh 7.\n", encoding="utf-8")
            (repo / "platform" / "macos.md").write_text("<!-- macOS only -->\n", encoding="utf-8")
            common = b"# Common\n\nKeep portable.\n"

            win_rendered = sync.render_prompt_for_platform(common, repo, platform_name="win32")
            self.assertIn(b"## Win Rule", win_rendered)
            self.assertIn(sync.PLATFORM_OVERLAY_BEGIN.encode("utf-8"), win_rendered)
            # Idempotent on re-render
            self.assertEqual(
                sync.render_prompt_for_platform(win_rendered, repo, platform_name="win32"),
                win_rendered,
            )
            # Round-trip strip back to exact common bytes
            self.assertEqual(sync.strip_platform_overlay_bytes(win_rendered), common)

            # macOS with comment-only overlay gets pure common without Windows rules
            mac_rendered = sync.render_prompt_for_platform(common, repo, platform_name="darwin")
            self.assertEqual(mac_rendered, common)
            # macOS strips stale Windows overlay if present
            self.assertEqual(
                sync.render_prompt_for_platform(win_rendered, repo, platform_name="darwin"),
                common,
            )

            # macOS with actual content gets macOS overlay only
            (repo / "platform" / "macos.md").write_text("## macOS Rule\nUse zsh.\n", encoding="utf-8")
            mac_custom = sync.render_prompt_for_platform(common, repo, platform_name="darwin")
            self.assertIn(b"## macOS Rule", mac_custom)
            self.assertNotIn(b"## Win Rule", mac_custom)
            self.assertEqual(sync.strip_platform_overlay_bytes(mac_custom), common)

    def test_merge_updates_when_only_platform_overlay_changes_and_preserves_local_edits(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("remote", "local", "base", "backups", "merge"):
                (root / name).mkdir()
            for sub in ("remote/pi", "base/pi", "remote/platform", "base/platform"):
                (root / sub).mkdir(parents=True)

            common = "# Pi\n\n- Line 1\n- Line 2\n"
            (root / "remote/pi/AGENTS.md").write_text(common, encoding="utf-8")
            (root / "base/pi/AGENTS.md").write_text(common, encoding="utf-8")
            (root / "base/platform/windows.md").write_text("## Win\nOld rule.\n", encoding="utf-8")
            (root / "remote/platform/windows.md").write_text("## Win\nNew rule.\n", encoding="utf-8")

            local = root / "local/AGENTS.md"
            initial_base = sync.render_prompt_for_platform(
                common.encode("utf-8"), root / "base", platform_name="win32"
            ).decode("utf-8")
            local.write_text(
                initial_base.replace("- Line 1\n", "- Line 1\n- Local Chinese rule\n", 1),
                encoding="utf-8",
            )

            remote_file = root / "remote/pi/AGENTS.md"
            with patch.multiple(
                sync,
                TARGET="orca",
                REMOTE_REPO=root / "remote",
                LAST_REMOTE=root / "base",
                BACKUP_ROOT=root / "backups",
                MERGE_ROOT=root / "merge",
            ), patch.object(sync.sys, "platform", "win32"), \
               patch.object(sync, "get_managed_remote_files", return_value=[remote_file]), \
               patch.object(sync, "get_local_managed_path", return_value=local), \
               patch.object(sync, "seed_missing_project_ccb_config", return_value=False), \
               patch.object(sync, "write_log"):
                sync.merge_managed_files()

            merged = local.read_text(encoding="utf-8")
            self.assertIn("- Local Chinese rule", merged)
            self.assertIn("New rule.", merged)
            self.assertNotIn("Old rule.", merged)
            self.assertEqual(
                (root / "base/platform/windows.md").read_text(encoding="utf-8"),
                "## Win\nNew rule.\n",
            )

    def test_merge_on_macos_does_not_inject_windows_overlay(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("remote", "local", "base", "backups", "merge"):
                (root / name).mkdir()
            (root / "remote/agy").mkdir()
            (root / "remote/platform").mkdir()
            (root / "remote/agy/GEMINI.md").write_text("# AGY\n\nPortable.\n", encoding="utf-8")
            (root / "remote/platform/windows.md").write_text("## Win Only\n", encoding="utf-8")
            (root / "remote/platform/macos.md").write_text("<!-- empty -->\n", encoding="utf-8")
            local = root / "local/GEMINI.md"
            remote_file = root / "remote/agy/GEMINI.md"

            with patch.multiple(
                sync,
                TARGET="orca",
                REMOTE_REPO=root / "remote",
                LAST_REMOTE=root / "base",
                BACKUP_ROOT=root / "backups",
                MERGE_ROOT=root / "merge",
            ), patch.object(sync.sys, "platform", "darwin"), \
               patch.object(sync, "get_managed_remote_files", return_value=[remote_file]), \
               patch.object(sync, "get_local_managed_path", return_value=local), \
               patch.object(sync, "seed_missing_project_ccb_config", return_value=False), \
               patch.object(sync, "write_log"):
                sync.merge_managed_files()

            text = local.read_text(encoding="utf-8")
            self.assertEqual(text, "# AGY\n\nPortable.\n")
            self.assertNotIn("Win Only", text)

    def test_export_strips_platform_overlay_from_global_prompts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo = root / "repo"
            (repo / "codex").mkdir(parents=True)
            (repo / "agy").mkdir(parents=True)
            (repo / "platform").mkdir(parents=True)
            (repo / "platform/windows.md").write_text("## Win Only\n", encoding="utf-8")

            common_codex = b"# Codex Orca\n"
            common_agy = b"# AGY\n"
            (repo / "codex/AGENTS.orca.md").write_bytes(common_codex)
            (repo / "codex/AGENTS.ccb.md").write_bytes(b"# Codex CCB\n")
            (repo / "agy/GEMINI.md").write_bytes(common_agy)

            codex_home = root / "codex_home"
            agy_home = root / "agy_home"
            codex_home.mkdir()
            agy_home.mkdir()
            (codex_home / "AGENTS.md").write_bytes(
                sync.render_prompt_for_platform(common_codex, repo, platform_name="win32")
            )
            (agy_home / "GEMINI.md").write_bytes(
                sync.render_prompt_for_platform(common_agy, repo, platform_name="win32")
            )

            with patch.object(sync, "TARGET", "orca"), \
                    patch.object(sync, "CODEX_HOME", codex_home), \
                    patch.object(sync, "CODEX_MANAGED_DIRECTORIES", ()), \
                    patch.object(sync, "PI_MANAGED_FILES", ()), \
                    patch.object(sync, "PI_MANAGED_DIRECTORIES", ()), \
                    patch.object(sync, "CLAUDE_MANAGED_FILES", ()), \
                    patch.object(sync, "CLAUDE_MANAGED_DIRECTORIES", ()), \
                    patch.object(sync, "AGY_HOME", agy_home), \
                    patch.object(sync, "AGY_MANAGED_DIRECTORIES", ()), \
                    patch.object(sync, "ORCA_HOME", root / "orca"), \
                    patch.object(sync, "MAGIC_CONTEXT_HOME", root / "magic"), \
                    patch.object(sync, "get_project_root", return_value=root / "project"), \
                    patch.object(sync, "get_project_key", return_value="proj"):
                collected = exporter.collect_configuration(repo)

            self.assertEqual(collected[Path("codex/AGENTS.orca.md")], common_codex)
            self.assertEqual(collected[Path("agy/GEMINI.md")], common_agy)

    def test_rules_only_install_applies_platform_overlay_on_windows(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            env = dict(
                os.environ,
                CODEX_HOME=str(home / "codex"),
                PI_CODING_AGENT_DIR=str(home / "pi"),
                OMP_AGENT_DIR=str(home / "omp"),
                CLAUDE_CONFIG_DIR=str(home / "claude"),
                GEMINI_HOME=str(home / "gemini"),
                ORCA_TEAM_HOME=str(home / "orca"),
                CCB_HOME=str(home / "ccb"),
                PYTHONUTF8="1",
            )
            result = subprocess.run(
                [sys.executable, "-B", str(ROOT / "scripts/install-config.py"), "--target", "orca", "--rules-only"],
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            targets = [
                home / "codex/AGENTS.md",
                home / "pi/AGENTS.md",
                home / "omp/AGENTS.md",
                home / "claude/CLAUDE.md",
                home / "gemini/GEMINI.md",
            ]
            for target in targets:
                text = target.read_text(encoding="utf-8")
                self.assertIn("## Orca 任务派发约束", text)
                if sys.platform == "win32":
                    self.assertIn("Windows PowerShell 7", text)
                    self.assertEqual(text.count("Windows PowerShell 7 脚本与终端复制粘贴规范"), 1)
                    self.assertEqual(text.count(sync.PLATFORM_OVERLAY_BEGIN), 1)
                else:
                    self.assertNotIn("Windows PowerShell 7", text)
            # Second run must be 100% idempotent even for CLAUDE.md (which has no second heading)
            before = {target: target.read_bytes() for target in targets}
            second = subprocess.run(
                [sys.executable, "-B", str(ROOT / "scripts/install-config.py"), "--target", "orca", "--rules-only"],
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
            for target in targets:
                self.assertEqual(target.read_bytes(), before[target])


if __name__ == "__main__":
    unittest.main()
