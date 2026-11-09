import copy
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

PACKAGE = Path(__file__).resolve().parents[1] / 'skill-update-notifier'
sys.path.insert(0, str(PACKAGE / 'scripts'))
import setup_codex as setup
import secure_launch


class FirstUseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root / 'different-user-home'
        self.home.mkdir()
        (self.home / 'config.toml').write_text('model = "synthetic-test"\n', encoding='utf-8')
        self.package = self.root / 'installed skill 中文'
        for name in secure_launch.FILES:
            path = self.package / name
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(PACKAGE / name, path)

    def plan(self):
        return setup.build(self.home, self.package)

    def test_explicit_environment_and_missing_override(self):
        found = setup.discover(environ={'CODEX_HOME': str(self.home)}, root=self.package)
        self.assertEqual(found['home'], str(self.home.resolve()))
        self.assertEqual(found['host_execution'], 'not_verified')
        with self.assertRaises(ValueError):
            setup.discover(environ={'CODEX_HOME': str(self.root / 'missing')}, root=self.package)
        found = setup.discover(str(self.home), environ={'CODEX_HOME': str(self.root / 'missing')}, root=self.package)
        self.assertEqual(found['status'], 'located')

    def test_conflicting_installation_needs_confirmation(self):
        other = self.root / 'other-home'
        other.mkdir()
        (other / 'config.toml').write_text('', encoding='utf-8')
        package = other / 'skills' / 'skill-update-notifier'
        package.mkdir(parents=True)
        found = setup.discover(environ={'CODEX_HOME': str(self.home)}, root=package)
        self.assertIsNone(found['home'])
        self.assertEqual(len(found['locations']), 2)
        found = setup.discover(environ={'CODEX_HOME': str(other)}, root=package)
        self.assertEqual(len(found['locations']), 1)
        self.assertEqual(len(found['locations'][0]['evidence']), 2)

    def test_missing_config_or_relative_home_never_ready(self):
        (self.home / 'config.toml').unlink()
        self.assertIsNone(setup.discover(str(self.home), root=self.package)['home'])
        with self.assertRaises(ValueError):
            setup.discover('relative-home', root=self.package)

    def test_portable_setup_preserves_hooks_and_has_no_preset_sources(self):
        old = {'description': 'Keep me', 'extra': {'retain': True},
               'hooks': {'Stop': [{'matcher': 'x', 'hooks': [{'type': 'command', 'command': 'echo retained'}]}]}}
        old_bytes = setup.encoded(old)
        (self.home / 'hooks.json').write_bytes(old_bytes)
        config_before = (self.home / 'config.toml').read_bytes()
        plan = self.plan()
        self.assertFalse((self.home / 'skill-update-notifier').exists())
        self.assertEqual(plan['registered_sources'], [])
        result = setup.apply(plan, self.package)
        self.assertEqual(result['status'], 'configuration_verified')
        self.assertEqual(result['trust'], 'not_verified')
        self.assertEqual(result['host_execution'], 'not_verified')
        after = json.loads((self.home / 'hooks.json').read_bytes())
        self.assertEqual(after['hooks']['Stop'][0], old['hooks']['Stop'][0])
        self.assertEqual(after['extra'], old['extra'])
        self.assertEqual((self.home / 'config.toml').read_bytes(), config_before)
        self.assertEqual((self.home / 'skill-update-notifier/hooks.before.json').read_bytes(), old_bytes)
        proc = subprocess.run([*result['runtime_command'], 'status'], capture_output=True,
                              text=True, encoding='utf-8', timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout), [])
        self.assertEqual(setup.verify(self.home, self.package)['runtime_command'], result['runtime_command'])
        with self.assertRaises(ValueError):
            setup.apply(plan, self.package)

    def test_stale_preview_and_forged_payload_are_rejected_before_writes(self):
        plan = self.plan()
        forged = copy.deepcopy(plan)
        forged['hooks_after']['hooks']['Stop'][0]['hooks'][0]['command'] = 'echo unwanted'
        with self.assertRaises(ValueError):
            setup.apply(forged, self.package)
        (self.home / 'config.toml').write_text('model = "different"', encoding='utf-8')
        with self.assertRaises(ValueError):
            setup.apply(plan, self.package)
        self.assertFalse((self.home / 'skill-update-notifier').exists())
        self.assertFalse((self.home / 'hooks.json').exists())

    def test_existing_state_inline_policy_or_updater_hooks_refused(self):
        config = self.home / 'config.toml'
        for text in ('[hooks]\nSessionStart = []', '[features]\nhooks = false', 'allow_managed_hooks_only = true'):
            config.write_text(text, encoding='utf-8')
            with self.assertRaises(ValueError):
                self.plan()
        config.write_text('', encoding='utf-8')
        hooks = self.home / 'hooks.json'
        hooks.write_bytes(setup.encoded({'hooks': {'Stop': [{'hooks': [{'command': 'python codex_hook.py'}]}]}}))
        with self.assertRaises(ValueError):
            self.plan()
        hooks.unlink()
        state = self.home / 'skill-update-notifier'
        state.mkdir()
        (state / 'state.sqlite3').write_bytes(b'private existing state')
        with self.assertRaises(ValueError):
            self.plan()
        self.assertEqual((state / 'state.sqlite3').read_bytes(), b'private existing state')

    def test_apply_failure_retains_backup_and_incomplete_receipt(self):
        old = setup.encoded({'hooks': {}})
        (self.home / 'hooks.json').write_bytes(old)
        plan = self.plan()
        with patch.object(setup.os, 'replace', side_effect=OSError('simulated failure')):
            with self.assertRaises(ValueError):
                setup.apply(plan, self.package)
        self.assertEqual((self.home / 'hooks.json').read_bytes(), old)
        state = self.home / 'skill-update-notifier'
        self.assertEqual((state / 'hooks.before.json').read_bytes(), old)
        self.assertEqual(json.loads((state / 'setup-receipt.json').read_bytes())['status'], 'incomplete')
        with self.assertRaises(ValueError):
            setup.verify(self.home, self.package)

    def test_invalid_existing_hook_shapes_refused_before_writing(self):
        path = self.home / 'hooks.json'
        for groups in ([None], [{'hooks': [None]}], [{'hooks': None}],
                       [{'matcher': 1, 'hooks': []}], [{'hooks': [{'type': 'command', 'command': None}]}]):
            original = setup.encoded({'hooks': {'SessionStart': groups}})
            path.write_bytes(original)
            with self.assertRaises(ValueError):
                self.plan()
            self.assertFalse((self.home / 'skill-update-notifier').exists())
            self.assertEqual(path.read_bytes(), original)

    def test_post_write_failure_never_retains_success_receipt(self):
        plan = self.plan()
        with patch.object(setup, 'verify', side_effect=ValueError('synthetic final verification failure')):
            with self.assertRaises(ValueError):
                setup.apply(plan, self.package)
        receipt = self.home / 'skill-update-notifier/setup-receipt.json'
        self.assertEqual(json.loads(receipt.read_bytes())['status'], 'incomplete')

    def test_safe_error_codes_do_not_echo_private_parser_input(self):
        for error, expected in ((ValueError('Git is required for the pinned reminder runtime'), 'git_missing'),
                                (ValueError('Invalid existing hook matcher group'), 'invalid_hooks_structure'),
                                (json.JSONDecodeError('PRIVATE_FIXTURE_TEXT', 'PRIVATE_FIXTURE_TEXT', 0), 'setup_requires_review')):
            output = io.StringIO()
            with patch.object(setup, 'discover', side_effect=error), contextlib.redirect_stdout(output):
                self.assertEqual(setup.main(['inspect']), 2)
            self.assertNotIn('PRIVATE_FIXTURE_TEXT', output.getvalue())
            self.assertEqual(json.loads(output.getvalue())['error_code'], expected)

    def test_verify_detects_package_change_and_does_not_reseal(self):
        setup.apply(self.plan(), self.package)
        manifest = self.home / 'skill-update-notifier/runtime-manifest.json'
        before = manifest.read_bytes()
        (self.package / 'SKILL.md').write_text('changed', encoding='utf-8')
        with self.assertRaises(ValueError):
            setup.verify(self.home, self.package)
        self.assertEqual(manifest.read_bytes(), before)

    def test_standalone_cli_from_copied_package_without_project_history(self):
        script = self.package / 'scripts/setup_codex.py'
        base = [sys.executable, '-I', '-S', '-B', '-X', 'utf8', str(script)]
        plan_path = self.root / 'local-plan.json'
        commands = [
            ['inspect', '--codex-home', str(self.home)],
            ['plan', '--codex-home', str(self.home), '--output', str(plan_path)],
            ['apply', '--plan', str(plan_path)],
            ['verify', '--codex-home', str(self.home)],
        ]
        for args in commands:
            proc = subprocess.run([*base, *args], cwd=self.root, capture_output=True,
                                  text=True, encoding='utf-8', timeout=15)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        output = json.loads(proc.stdout)
        self.assertEqual(output['package'], str(self.package.resolve()))
        self.assertEqual(output['host_execution'], 'not_verified')

    def test_verify_never_executes_changed_launcher(self):
        setup.apply(self.plan(), self.package)
        marker = self.root / 'unexpected-execution'
        (self.package / 'scripts/secure_launch.py').write_text(
            'from pathlib import Path\nPath(' + repr(str(marker)) + ').write_text("bad")\n', encoding='utf-8')
        with self.assertRaises(ValueError):
            setup.verify(self.home, self.package)
        self.assertFalse(marker.exists())

    def test_verify_rejects_changed_matcher(self):
        setup.apply(self.plan(), self.package)
        path = self.home / 'hooks.json'
        hooks = json.loads(path.read_bytes())
        hooks['hooks']['SessionStart'][0]['matcher'] = '^never$'
        path.write_bytes(setup.encoded(hooks))
        with self.assertRaises(ValueError):
            setup.verify(self.home, self.package)

    def test_rendered_new_hook_runs_in_real_windows_shell(self):
        if os.name != 'nt':
            self.skipTest('Windows shell validation')
        plan = self.plan()
        setup.apply(plan, self.package)
        # No source is registered: a valid hook returns no context, not a fake monitoring claim.
        proc = subprocess.run(plan['hook_command'], shell=True,
                              input=json.dumps({'hook_event_name': 'SessionStart', 'session_id': 'synthetic'}),
                              capture_output=True, text=True, encoding='utf-8', timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout), {})


if __name__ == '__main__':
    unittest.main()
