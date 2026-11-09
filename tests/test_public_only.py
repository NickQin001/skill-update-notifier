"""Behavioral regressions for public-only checks and optional reminder state."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skill-update-notifier/scripts'))
import check_updates as c
import skillhub_source as hub
import reminders as r
import codex_hook as h

OLD = {'SKILL.md': b'---\nname: demo\nmetadata:\n  version: "1.0"\n---\nold\n'}
NEW = {'SKILL.md': OLD['SKILL.md'].replace(b'old', b'new')}


class PublicChecks(unittest.TestCase):
    def args(self, *extra):
        return c.parser().parse_args(['--public-only', '--repo', 'https://github.com/example/skills',
                                     '--subdir', 'demo', '--source-confirmed', *extra])

    def snapshot(self, before=OLD, after=NEW, forward=True):
        return {'files': after, 'baseline_files': before, 'commit': 'b' * 40,
                'baseline_is_ancestor': forward}

    def checked(self, snapshot, *extra):
        with patch.object(c, 'read_local', side_effect=AssertionError('local access forbidden')):
            return c.check(self.args(*extra), fetcher=lambda *a: snapshot)

    def test_public_change_has_no_local_claim(self):
        report = self.checked(self.snapshot(), '--baseline', 'a' * 40)
        self.assertEqual(report['status'], 'upstream_changed')
        self.assertIsNone(report['local_vs_target'])
        self.assertIsNone(report['local_declared_version'])
        self.assertFalse(report['local_compared'])
        self.assertEqual(report['upstream_changes']['modified'], ['SKILL.md'])

    def test_first_observation_is_not_update(self):
        report = self.checked(self.snapshot(before=None))
        self.assertEqual(report['status'], 'baseline_unknown')
        self.assertIsNone(report['upstream_changes'])

    def test_same_source_is_not_local_match(self):
        report = self.checked(self.snapshot(after=OLD), '--baseline', 'a' * 40)
        self.assertEqual(report['status'], 'upstream_unchanged')
        self.assertNotEqual(report['status'], 'matches_target')

    def test_diverged_source_is_not_newer(self):
        report = self.checked(self.snapshot(forward=False), '--baseline', 'a' * 40)
        self.assertEqual(report['status'], 'history_diverged')

    def test_unknown_source_performs_no_io(self):
        args = c.parser().parse_args(['--public-only', '--repo', 'https://github.com/example/skills', '--subdir', 'demo'])
        with patch.object(c, 'read_local', side_effect=AssertionError('local read')):
            report = c.check(args, fetcher=lambda *a: self.fail('unexpected network'))
        self.assertEqual(report['status'], 'source_unknown')

    def test_public_mode_rejects_local_argument(self):
        with self.assertRaises(c.CheckError):
            c.check(self.args('explicit-local-directory'), fetcher=lambda *a: self.fail('network'))

    def test_skillhub_public_without_local_reads(self):
        files = lambda values: {k: {'sha256': hashlib.sha256(v).hexdigest(), 'size': len(v)} for k, v in values.items()}
        snap = {'files': files(NEW), 'baseline_files': files(OLD), 'forward': True,
                'source': 'https://api.skillhub.cn/api/v1/skills/demo', 'version': '1.1',
                'changelog': 'Public change', 'warnings': []}
        args = c.parser().parse_args(['--public-only', '--skillhub-slug', 'demo', '--source-confirmed', '--baseline-version', '1.0'])
        with patch.object(c, 'read_local', side_effect=AssertionError('local read')), patch.object(hub, 'fetch_source', return_value=snap):
            report = c.check(args)
        self.assertEqual(report['status'], 'upstream_changed')
        self.assertEqual(report['target_version'], '1.1')
        self.assertFalse(report['local_compared'])
        self.assertIn('SkillHub', report['version_evidence_scope'])
        self.assertEqual(report['ignored_target_files'], [])


class PublicReminderState(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / 'state.sqlite3'
        self.store = r.Store(self.db)
        self.config = {'id': 'demo', 'kind': 'github', 'repo': 'https://github.com/example/skills',
                       'subdir': 'demo', 'source_confirmed': True}
        self.session = hashlib.sha256(b'public-synthetic-session').hexdigest()
        self.calls = 0

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def fetch(self, config):
        self.calls += 1
        return {'status': 'upstream_changed', 'mode': 'public_only', 'local_compared': False,
                'local_vs_target': None, 'target_content_id': 'b' * 64, 'target_commit': 'c' * 40,
                'upstream_changes': {'added': [], 'removed': [], 'modified': ['SKILL.md']}}

    def test_register_use_finish_and_stop_without_local_reads(self):
        with patch.object(c, 'read_local', side_effect=AssertionError('local read forbidden')):
            self.store.register(self.config, 1)
            task = self.store.start(self.session)
            self.store.used(task, 'demo', 10, actual_use=True, named_by_user=True, fetcher=self.fetch)
            offers = self.store.finish(task, 11, completed=True)
            with patch.object(h.time, 'time', return_value=12):
                result = h.handle({'hook_event_name': 'Stop', 'session_id': 'public-synthetic-session'}, self.db)
        self.assertEqual(len(offers), 1)
        self.assertEqual(result['decision'], 'block')

    def test_implicit_use_does_not_count_or_check(self):
        self.store.register(self.config, 1)
        task = self.store.start(self.session)
        with self.assertRaises(r.Refused):
            self.store.used(task, 'demo', 10, actual_use=True, fetcher=self.fetch)
        self.assertEqual(self.calls, 0)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM uses').fetchone()[0], 0)

    def test_old_cache_is_refetched_and_source_metadata_preserved(self):
        config = dict(self.config, path=str(Path(self.temp.name) / 'absent-install'))
        self.store.register(config, 1)
        old = dict(self.fetch(config), mode='manual_read_only', local_compared=True)
        self.store.db.execute('INSERT INTO checks VALUES(?,?,?,?)', ('demo', 9, 'old-local-digest', json.dumps(old)))
        result = self.store.check('demo', 10, fetcher=self.fetch)
        self.assertEqual(self.calls, 2)
        self.assertFalse(result.get('cached', False))
        saved = json.loads(self.store.db.execute('SELECT config FROM skills').fetchone()[0])
        self.assertEqual(saved['path'], config['path'])
        self.assertEqual(saved['repo'], config['repo'])

    def test_public_cache_reused_without_local_reads(self):
        self.store.register(self.config, 1)
        self.store.check('demo', 10, fetcher=self.fetch)
        with patch.object(c, 'read_local', side_effect=AssertionError('local read')):
            report = self.store.check('demo', 11, fetcher=self.fetch)
        self.assertTrue(report['cached'])
        self.assertEqual(self.calls, 1)
        self.store.check('demo', 12, manual=True, fetcher=self.fetch)
        self.assertEqual(self.calls, 2)

    def test_status_labels_legacy_result_as_history(self):
        self.store.register(self.config, 1)
        self.store.db.execute('INSERT INTO checks VALUES(?,?,?,?)', ('demo', 9, 'legacy', json.dumps(self.fetch(self.config))))
        report = self.store.status(10)[0]['result']
        self.assertEqual(report['status'], 'legacy_result_requires_refresh')
        self.assertIn('historic_result', report)

    def test_local_report_cannot_enter_public_reminder(self):
        self.store.register(self.config, 1)
        def wrong(config):
            return dict(self.fetch(config), local_vs_target={'modified': ['private.txt']})
        result = self.store.check('demo', 10, fetcher=wrong)
        self.assertEqual(result['status'], 'check_failed')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM pending').fetchone()[0], 0)

    def test_baseline_observation_does_not_generate_offer(self):
        self.store.register(self.config, 1)
        task = self.store.start(self.session)
        self.store.used(task, 'demo', 10, actual_use=True, named_by_user=True,
                        fetcher=lambda config: dict(self.fetch(config), status='baseline_unknown'))
        self.assertEqual(self.store.finish(task, 11, completed=True), [])


if __name__ == '__main__':
    unittest.main()
