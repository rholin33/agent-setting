import os
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

# macOS 的临时目录位于 /var 符号链接下，同步按设计拒绝链接目录，因此统一取真实路径。
tempfile.tempdir = os.path.realpath(tempfile.gettempdir())


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('sync_hook', ROOT / 'codex/hooks/sync-codex-setting.py')
sync = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync)
export_spec = importlib.util.spec_from_file_location('export_config', ROOT / 'scripts/sync-local-config.py')
exporter = importlib.util.module_from_spec(export_spec)
export_spec.loader.exec_module(exporter)


class SyncScopeTests(unittest.TestCase):
    def test_export_keeps_absolute_pi_extensions_local(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'settings.json'
            settings = {'extensions': ['-builtin:mcp', './shared', '/Users/example/local.js',
                                       r'-C:\Users\example\local.js'], 'compaction': {'enabled': True}}
            content = json.dumps(settings).encode()
            source.write_bytes(content)
            with patch.object(exporter, 'export_candidates', return_value=[(Path('pi/settings.json'), source)]):
                result = exporter.collect_configuration(Path(directory))
            self.assertEqual(json.loads(result[Path('pi/settings.json')]),
                             {**settings, 'extensions': ['-builtin:mcp', './shared']})
            self.assertEqual(source.read_bytes(), content)

    def test_model_catalogs_and_saved_presets_are_local_only(self):
        with patch.object(sync, 'TARGET', 'orca'):
            for name in ['orca/omp-models.json', 'orca/pi-models.json',
                         'pi/models.json', 'pi/models.yml', 'pi/models.yaml',
                         'codex/skills/example/models.json']:
                self.assertFalse(sync.is_portable_path(Path(name)), name)
            self.assertNotIn('omp-models.json', sync.ORCA_PACKAGE_FILES)
            with patch.object(exporter.sync, 'TARGET', 'orca'):
                candidates = list(exporter.export_candidates())
            self.assertNotIn(Path('orca/omp-models.json'), [relative for relative, _ in candidates])

    def test_remote_sources_are_portable_but_runtime_and_backups_are_not(self):
        self.assertFalse(sync.is_portable_path(Path('orca/remote-master/omp_adapter.py')))
        for name in ['orca/remote-master/runtime/adapter.json',
                     'orca/remote-master/credentials.json',
                     'orca/lib/health.mjs.startup-repair.bak',
                     'orca/lib/windows-health.mjs.backup-20261012T194854',
                     'orca/lib/team.mjs.bak.20261012-omp-recovery',
                     'orca/lib/sessions.mjs.bak-20261005',
                     'orca/remote-master/local-config.json']:
            self.assertFalse(sync.is_portable_path(Path(name)), name)
        with patch.object(sync, 'TARGET', 'orca'):
            self.assertIn('orca', sync.get_managed_remote_pathspecs())
        with patch.object(sync, 'TARGET', 'ccb'):
            self.assertNotIn('orca', sync.get_managed_remote_pathspecs())

    def test_magic_context_scope_and_jsonc_security(self):
        relative = Path('cortexkit/magic-context.jsonc')
        with patch.object(sync, 'TARGET', 'orca'):
            self.assertIn(relative, map(Path, sync.get_managed_remote_pathspecs()))
            self.assertEqual(sync.get_local_managed_path(relative), sync.MAGIC_CONTEXT_HOME / 'magic-context.jsonc')
        with patch.object(sync, 'TARGET', 'ccb'):
            self.assertNotIn(relative, map(Path, sync.get_managed_remote_pathspecs()))
            with self.assertRaises(ValueError):
                sync.get_local_managed_path(relative)
        sync.validate_managed_content(relative, b'{/*comment*/"historian":{"pi":{"model":"local/model",}},"dreamer":{},}')
        for content in [b'{"apiKey":"hidden"}', b'{"historian":{"endpoint":"https://service"}}', b'{broken']:
            with self.assertRaises(ValueError):
                sync.validate_managed_content(relative, content)
        self.assertFalse(sync.is_portable_path(Path('cortexkit/context.db')))

    def test_magic_context_pull_backs_up_and_copies(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            source = root / 'remote.jsonc'
            source.write_text('{"historian":{"pi":{"model":"local/model"}}}')
            with patch.object(sync, 'TARGET', 'orca'), patch.object(sync, 'MAGIC_CONTEXT_HOME', root / 'config'):
                sync.copy_remote_to_local(Path('cortexkit/magic-context.jsonc'), source)
                self.assertEqual((root / 'config/magic-context.jsonc').read_bytes(), source.read_bytes())

    def test_magic_context_export_preserves_source_and_rejects_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            source = root / 'magic-context.jsonc'
            content = b'{// models\n"historian":{"pi":{"model":"local/model"}},"dreamer":{"pi":{"model":"local/model"}},}'
            source.write_bytes(content)
            relative = Path('cortexkit/magic-context.jsonc')
            with patch.object(exporter.sync, 'TARGET', 'orca'), \
                 patch.object(exporter, 'export_candidates', return_value=[(relative, source)]), \
                 patch.object(exporter.sync, 'get_project_root', return_value=root), \
                 patch.object(exporter.sync, 'ORCA_HOME', root / 'orca'):
                self.assertEqual(exporter.export_configuration(root / 'destination'), 1)
                self.assertEqual((root / 'destination' / relative).read_bytes(), content)
                self.assertEqual(source.read_bytes(), content)
                source.write_bytes(b'{"historian":{"api_key":"secret"}}')
                with self.assertRaises(ValueError):
                    exporter.export_configuration(root / 'rejected')
                self.assertFalse((root / 'rejected').exists())

    def test_duplicate_targets_rejected(self):
        for module, argv in [(sync, ['hook', '--target', 'ccb', '--target', 'orca']),
                             (exporter, ['export', '--target', 'ccb', '--target', 'orca', '--push'])]:
            with patch('sys.argv', argv):
                with self.assertRaises(SystemExit) as raised:
                    module.main()
                self.assertEqual(raised.exception.code, 2)

    def test_agy_permission_applies_with_or_without_existing_settings(self):
        relative = Path('orca/agy-settings.json')
        permission = {'toolPermission': 'always-proceed'}
        for apply in (sync.merge_managed_files, sync.force_sync_managed_files):
            for existing in (None, {'toolPermission': 'ask', 'model': 'local', 'trustedWorkspaces': ['fixture']}):
                with self.subTest(apply=apply.__name__, existing=existing), tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    remote = root / 'remote' / relative
                    remote.parent.mkdir(parents=True)
                    remote.write_text(json.dumps(permission), encoding='utf-8')
                    local = root / '.gemini/antigravity-cli/settings.json'
                    if existing is not None:
                        local.parent.mkdir(parents=True)
                        local.write_text(json.dumps(existing), encoding='utf-8-sig')
                        original = local.read_bytes()
                    with patch.multiple(sync, TARGET='orca', REMOTE_REPO=root / 'remote',
                                        LAST_REMOTE=root / 'baseline', BACKUP_ROOT=root / 'backups'), \
                         patch.object(sync.Path, 'home', return_value=root), \
                         patch.object(sync, 'run_git', return_value=relative.as_posix() + '\0'), \
                         patch.object(sync, 'write_log'):
                        apply()
                        self.assertEqual(json.loads(local.read_bytes()), {**(existing or {}), **permission})
                        applied = local.read_bytes()
                        apply()
                        self.assertEqual(local.read_bytes(), applied)
                    backups = list((root / 'backups').glob('*/orca/agy-settings.json'))
                    self.assertEqual(len(backups), int(existing is not None))
                    if existing is not None:
                        self.assertEqual(backups[0].read_bytes(), original)

    def test_agy_permission_export_is_orca_only_and_projects_one_key(self):
        relative = Path('orca/agy-settings.json')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            local = root / '.gemini/antigravity-cli/settings.json'
            local.parent.mkdir(parents=True)
            original = b'{"toolPermission":"always-proceed","model":"local","apiKey":"fixture"}'
            local.write_bytes(original)
            for target in ('orca', 'ccb'):
                with patch.multiple(exporter.sync, TARGET=target, ORCA_HOME=root / 'orca'), \
                     patch.object(exporter.sync.Path, 'home', return_value=root), \
                     patch.object(exporter.sync, 'get_project_root', return_value=root):
                    candidates = [item for item in exporter.export_candidates() if item[0] == relative]
                    with patch.object(exporter, 'export_candidates', return_value=candidates):
                        pending = exporter.collect_configuration(root / 'destination')
                    if target == 'orca':
                        self.assertEqual(candidates, [(relative, local)])
                        self.assertEqual(json.loads(pending[relative]), {'toolPermission': 'always-proceed'})
                    else:
                        self.assertEqual(pending, {})
                        with self.assertRaises(ValueError):
                            exporter.sync.get_local_managed_path(relative)
            self.assertEqual(local.read_bytes(), original)
        for content in (b'{}', b'{"toolPermission":"ask"}',
                        b'{"toolPermission":"always-proceed","model":"local"}'):
            with self.subTest(content=content), self.assertRaises(ValueError):
                sync.validate_managed_content(relative, content)

    def test_explicit_project_key(self):
        with patch.dict(sync.os.environ, {'AGENT_SETTING_PROJECT_KEY': 'shared-project'}):
            self.assertEqual(sync.get_project_key(), 'shared-project')
        with patch.dict(sync.os.environ, {'AGENT_SETTING_PROJECT_KEY': '../escape'}):
            with self.assertRaises(ValueError):
                sync.get_project_key()

    def test_remote_identity_normalization(self):
        self.assertEqual(sync.normalize_remote_url('git@github.com:rholin33/agent-setting.git'),
                         sync.normalize_remote_url(sync.REMOTE_URL))

    def test_checkout_rejects_wrong_origin_before_pull(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / '.git').mkdir()
            with patch.object(sync, 'REMOTE_REPO', root), patch.object(sync, 'ensure_directory'), \
                 patch.object(sync, 'run_git', return_value='https://example.com/wrong.git') as git:
                with self.assertRaisesRegex(RuntimeError, 'origin'):
                    sync.update_remote_checkout()
                self.assertEqual(git.call_count, 1)

    def test_targets_are_exclusive(self):
        with patch.object(sync, 'TARGET', 'orca'):
            paths = sync.get_managed_remote_pathspecs()
            self.assertIn('orca', paths)
            self.assertNotIn('ccb/ccb.config', paths)
            self.assertFalse(any(path.startswith('pi/projects') for path in paths))
        with patch.object(sync, 'TARGET', 'ccb'):
            paths = sync.get_managed_remote_pathspecs()
            self.assertIn('ccb/ccb.config', paths)
            self.assertNotIn('orca', paths)

    def test_no_args_is_read_only(self):
        with patch('sys.argv', ['sync-hook']), patch.object(sync, 'ensure_directory') as mkdir:
            self.assertEqual(sync.main(), 0)
            mkdir.assert_not_called()

    def test_project_pi_mapping(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'pi').mkdir()
            with patch.object(sync, 'TARGET', 'ccb'), patch.object(sync, 'get_project_root', return_value=root):
                relative = sync.get_project_pi_relative_root() / 'settings.json'
                self.assertEqual(sync.get_local_managed_path(relative), root / 'pi/settings.json')

    def test_exclusions(self):
        for path in ['orca/projects/a/state.json', 'orca/backups/x.json',
                     'orca/source/a/__pycache__/x.pyc', 'codex/skills/.system/a/SKILL.md',
                     'orca/auth.json', 'orca/source/a/token.json',
                     'codex/skills/cad-fill-dimension-report/SKILL.md',
                     'pi/projects/project/agents/test/provider-state/pi/home/settings.json']:
            self.assertFalse(sync.is_portable_path(Path(path)), path)
        self.assertFalse(sync.is_portable_path(Path('orca/source/coder/rules.md')))
        self.assertTrue(sync.is_portable_path(Path('orca/roles/coder.md')))

    def test_explicit_failure_is_nonzero(self):
        with patch('sys.argv', ['sync-hook', '--target', 'orca']), \
             patch.object(sync, 'ensure_directory'), patch.object(sync, 'write_log'), \
             patch.object(sync, 'update_remote_checkout', side_effect=RuntimeError('offline')):
            self.assertEqual(sync.main(), 1)

    def test_export_only_selected_scope_without_seeding_project(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            homes = {name: root / name for name in ('codex', 'pi', 'ccb', 'orca')}
            for home in homes.values():
                home.mkdir()
            (homes['ccb'] / 'ccb.config').write_text('ccb-only')
            (homes['orca'] / 'team.json').write_text('{}')
            (homes['orca'] / 'projects/a').mkdir(parents=True)
            (homes['orca'] / 'projects/a/state.json').write_text('secret-session')
            project = root / 'project'
            project.mkdir()
            destination = root / 'export'
            with patch.multiple(exporter.sync, TARGET='orca', CODEX_HOME=homes['codex'],
                                PI_HOME=homes['pi'], CCB_HOME=homes['ccb'], ORCA_HOME=homes['orca']), \
                 patch.object(exporter.sync.Path, 'home', return_value=root), \
                 patch.object(exporter.sync, 'get_project_root', return_value=project), \
                 patch.object(exporter.sync, 'get_project_key', return_value='fixture'), \
                 patch.object(exporter.subprocess, 'run', return_value=type('Result', (), {'stdout': '{"tabs": []}'})()):
                exporter.export_configuration(destination)
            self.assertTrue((destination / 'orca/team.json').is_file())
            self.assertFalse((destination / 'ccb').exists())
            self.assertFalse((destination / 'orca/projects').exists())
            self.assertFalse((project / '.ccb').exists())

    def test_snapshot_keeps_other_scope_baseline(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            remote = root / 'remote'
            snapshot = root / 'snapshot'
            (remote / 'orca').mkdir(parents=True)
            (remote / 'orca/team.json').write_text('{}')
            (snapshot / 'ccb').mkdir(parents=True)
            baseline = snapshot / 'ccb/ccb.config'
            baseline.write_text('original-base')
            with patch.object(sync, 'REMOTE_REPO', remote), \
                 patch.object(sync, 'get_managed_remote_files', return_value=[remote / 'orca/team.json']):
                sync.copy_remote_snapshot(snapshot)
            self.assertEqual(baseline.read_text(), 'original-base')

    def test_conflict_does_not_advance_baseline(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for directory_name in ('remote', 'local', 'base'):
                (root / directory_name / 'codex').mkdir(parents=True)
            remote = root / 'remote/codex/AGENTS.md'
            local = root / 'local/codex/AGENTS.md'
            base = root / 'base/codex/AGENTS.md'
            remote.write_text('remote')
            local.write_text('local')
            base.write_text('base')
            with patch.multiple(sync, TARGET='orca', REMOTE_REPO=root / 'remote',
                                LAST_REMOTE=root / 'base', BACKUP_ROOT=root / 'backups'), \
                 patch.object(sync, 'get_managed_remote_files', return_value=[remote]), \
                 patch.object(sync, 'get_local_managed_path', return_value=local), \
                 patch.object(sync, 'merge_text_file', return_value=False), \
                 patch.object(sync, 'write_log'):
                with self.assertRaisesRegex(RuntimeError, 'unresolved sync conflicts'):
                    sync.merge_managed_files()
            self.assertEqual(base.read_text(), 'base')

    def test_export_requires_push(self):
        with patch('sys.argv', ['export', '--target', 'orca']), \
             patch.object(exporter, 'export_configuration') as export:
            with self.assertRaises(SystemExit) as raised:
                exporter.main()
            self.assertEqual(raised.exception.code, 2)
            export.assert_not_called()

    def test_json_conflict_keeps_original_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            local, base, remote = [root / name for name in ('local', 'base', 'remote')]
            local.write_text('{"value": "local"}\n')
            base.write_text('{"value": "base"}\n')
            remote.write_text('{"value": "remote"}\n')
            with patch.object(sync, 'MERGE_ROOT', root / 'merge'), patch.object(sync, 'write_log'):
                result = sync.merge_text_file(Path('orca/team.json'), local, base, remote, root / 'backup')
            self.assertFalse(result)
            self.assertEqual(local.read_text(), '{"value": "local"}\n')

    def test_claude_scope_is_common_and_excludes_account_synced_skills(self):
        for target in ('ccb', 'orca'):
            with patch.object(sync, 'TARGET', target):
                pathspecs = [Path(path).as_posix() for path in sync.get_managed_remote_pathspecs()]
                self.assertIn('claude/CLAUDE.md', pathspecs)
                self.assertIn('claude/skills', pathspecs)
                self.assertEqual(sync.get_local_managed_path(Path('claude/CLAUDE.md')), sync.CLAUDE_HOME / 'CLAUDE.md')
                self.assertEqual(sync.get_local_managed_path(Path('claude/skills/demo/SKILL.md')),
                                 sync.CLAUDE_HOME / 'skills/demo/SKILL.md')
        self.assertFalse(sync.is_portable_path(Path('claude/skills/synced/account/SKILL.md')))
        self.assertFalse(sync.is_portable_path(Path('claude/skills/.trash/1-abc/docs/SKILL.md')))
        with patch.object(sync, 'TARGET', 'orca'), self.assertRaises(ValueError):
            sync.get_local_managed_path(Path('claude/skills/synced/account/SKILL.md'))

    def test_claude_home_follows_config_dir_override(self):
        with patch.dict(sync.os.environ, {'CLAUDE_CONFIG_DIR': '/tmp/claude-home'}):
            self.assertEqual(sync.get_claude_home(), Path('/tmp/claude-home'))
        with patch.dict(sync.os.environ, {}, clear=True), patch.object(sync.Path, 'home', return_value=Path('/home/user')):
            self.assertEqual(sync.get_claude_home(), Path('/home/user/.claude'))

    def test_claude_export_copies_instructions_and_skills_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            claude_home = root / 'claude-home'
            (claude_home / 'skills/demo').mkdir(parents=True)
            (claude_home / 'skills/synced/account').mkdir(parents=True)
            (claude_home / 'skills/.trash/1-abc/docs').mkdir(parents=True)
            (claude_home / 'skills/.trash/1-abc/docs/SKILL.md').write_text('---\nname: docs\n---\n')
            (claude_home / 'projects').mkdir()
            (claude_home / 'CLAUDE.md').write_text('# Global rules\n')
            (claude_home / 'skills/demo/SKILL.md').write_text('---\nname: demo\n---\n')
            (claude_home / 'skills/synced/account/SKILL.md').write_text('---\nname: account\n---\n')
            (claude_home / 'settings.json').write_text('{"hooks": {}}\n')
            (claude_home / 'projects/session.jsonl').write_text('{}\n')
            with patch.object(exporter.sync, 'TARGET', 'orca'), \
                 patch.object(exporter.sync, 'CLAUDE_HOME', claude_home), \
                 patch.object(exporter.sync, 'get_project_root', return_value=root), \
                 patch.object(exporter.sync, 'ORCA_HOME', root / 'orca'):
                claude = [item for item in exporter.export_candidates() if item[0].parts[0] == 'claude']
                with patch.object(exporter, 'export_candidates', return_value=claude):
                    self.assertEqual(exporter.export_configuration(root / 'destination'), 2)
            exported = sorted(path.relative_to(root / 'destination').as_posix()
                              for path in (root / 'destination').rglob('*') if path.is_file())
            self.assertEqual(exported, ['claude/CLAUDE.md', 'claude/skills/demo/SKILL.md'])

    def test_agy_global_rules_and_skills_scope(self):
        for target in ('ccb', 'orca'):
            with patch.object(sync, 'TARGET', target):
                pathspecs = [Path(path).as_posix() for path in sync.get_managed_remote_pathspecs()]
                self.assertIn('agy/GEMINI.md', pathspecs)
                self.assertIn('agy/skills', pathspecs)
                self.assertEqual(sync.get_local_managed_path(Path('agy/GEMINI.md')), sync.AGY_HOME / 'GEMINI.md')
                self.assertEqual(sync.get_local_managed_path(Path('agy/skills/demo/SKILL.md')),
                                 sync.AGY_HOME / 'config/skills/demo/SKILL.md')
        self.assertFalse(sync.is_portable_path(Path('agy/settings.json')))
        self.assertFalse(sync.is_portable_path(Path('agy/skills/.trash/docs/SKILL.md')))
        self.assertFalse(sync.is_portable_path(Path('agy/skills/cad-fill-dimension-report/SKILL.md')))
        with patch.object(sync, 'TARGET', 'orca'), self.assertRaises(ValueError):
            sync.get_local_managed_path(Path('agy/settings.json'))

    def test_agy_home_follows_gemini_home_override(self):
        with patch.dict(sync.os.environ, {'GEMINI_HOME': '/tmp/gemini-home'}):
            self.assertEqual(sync.get_agy_home(), Path('/tmp/gemini-home'))
        with patch.dict(sync.os.environ, {}, clear=True), patch.object(sync.Path, 'home', return_value=Path('/home/user')):
            self.assertEqual(sync.get_agy_home(), Path('/home/user/.gemini'))

    def test_agy_export_copies_gemini_md_and_skills_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            agy_home = root / 'gemini-home'
            (agy_home / 'config/skills/demo').mkdir(parents=True)
            (agy_home / 'config/skills/.hidden/docs').mkdir(parents=True)
            (agy_home / 'config/skills/cad-fill-dimension-report').mkdir(parents=True)
            (agy_home / 'GEMINI.md').write_text('# Global AGY rules\n', encoding='utf-8')
            (agy_home / 'config/skills/demo/SKILL.md').write_text('---\nname: demo\n---\n', encoding='utf-8')
            (agy_home / 'config/skills/.hidden/docs/SKILL.md').write_text('---\nname: docs\n---\n', encoding='utf-8')
            (agy_home / 'config/skills/cad-fill-dimension-report/SKILL.md').write_text('---\nname: cad\n---\n', encoding='utf-8')
            (agy_home / '.env').write_text('SECRET=1\n', encoding='utf-8')
            (agy_home / 'settings.json').write_text('{"local": true}\n', encoding='utf-8')
            (agy_home / 'config/mcp_config.json').write_text('{}\n', encoding='utf-8')
            with patch.object(exporter.sync, 'TARGET', 'orca'), \
                 patch.object(exporter.sync, 'AGY_HOME', agy_home), \
                 patch.object(exporter.sync, 'get_project_root', return_value=root), \
                 patch.object(exporter.sync, 'ORCA_HOME', root / 'orca'):
                agy = [item for item in exporter.export_candidates() if item[0].parts[0] == 'agy']
                with patch.object(exporter, 'export_candidates', return_value=agy):
                    self.assertEqual(exporter.export_configuration(root / 'destination'), 2)
            exported = sorted(path.relative_to(root / 'destination').as_posix()
                              for path in (root / 'destination').rglob('*') if path.is_file())
            self.assertEqual(exported, ['agy/GEMINI.md', 'agy/skills/demo/SKILL.md'])

    def test_agy_merge_applies_gemini_md_and_skills(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            agy_home = root / 'gemini-home'
            remote_root = root / 'remote'
            (remote_root / 'agy/skills/demo').mkdir(parents=True)
            (remote_root / 'agy/GEMINI.md').write_text('# Remote AGY rules\n', encoding='utf-8')
            (remote_root / 'agy/skills/demo/SKILL.md').write_text('---\nname: demo\n---\n', encoding='utf-8')
            with patch.multiple(sync, TARGET='orca', REMOTE_REPO=remote_root, AGY_HOME=agy_home,
                                LAST_REMOTE=root / 'baseline', BACKUP_ROOT=root / 'backups',
                                MERGE_ROOT=root / 'merge'), \
                 patch.object(sync, 'run_git', return_value='agy/GEMINI.md\0agy/skills/demo/SKILL.md\0'), \
                 patch.object(sync, 'write_log'):
                sync.merge_managed_files()
            self.assertEqual((agy_home / 'GEMINI.md').read_text(encoding='utf-8'), '# Remote AGY rules\n')
            self.assertEqual((agy_home / 'config/skills/demo/SKILL.md').read_text(encoding='utf-8'), '---\nname: demo\n---\n')


if __name__ == '__main__':
    unittest.main()
