"""First-use routing persists once and never guesses capabilities from branding."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skill-update-notifier/scripts'))
import configure_host as host


class HostProfileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / 'profile'
        self.cap = {'public_network': 'verified', 'web_tools': 'unknown', 'codex_reminders': 'unknown'}

    def tearDown(self):
        self.temp.cleanup()

    def create(self, product='codex', cap=None):
        return host.initialize(self.root, product, 'test-environment', cap or self.cap)

    def test_same_capabilities_same_route_for_all_brands(self):
        for product in host.HOSTS:
            cap = host.validate_capabilities(self.cap, product)
            self.assertEqual(host.choose(cap), 'public-script')

    def test_unknown_capabilities_do_not_become_product_features(self):
        cap = {k: 'unknown' for k in host.CAPABILITIES}
        self.assertEqual(self.create('doubao', cap)['mode'], 'manual-guidance')

    def test_verified_web_tools_can_be_used_without_script_network(self):
        cap = dict(self.cap, public_network='unavailable', web_tools='verified')
        self.assertEqual(self.create('yuanbao', cap)['mode'], 'public-tools')

    def test_reminder_route_requires_codex_and_verified_setup(self):
        cap = dict(self.cap, codex_reminders='verified')
        with self.assertRaises(ValueError):
            host.initialize(self.root, 'grok-bot', 'test-environment', cap)
        self.assertEqual(self.create('codex', cap)['mode'], 'codex-reminders')

    def test_read_reuses_profile_without_writes_or_capability_probe(self):
        self.create()
        before = {p.name: p.read_bytes() for p in self.root.iterdir()}
        with patch.object(host, 'initialize', side_effect=AssertionError('setup repeated')):
            result = host.read_profile(self.root, 'codex', 'test-environment')
        self.assertEqual(result['status'], 'ready')
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.root.iterdir()})
        self.assertEqual(result['instructions'], (self.root / 'HOST.md').read_text('utf-8'))

    def test_init_never_silently_overwrites(self):
        self.create()
        before = (self.root / host.PROFILE).read_bytes()
        with self.assertRaises(ValueError):
            self.create()
        self.assertEqual((self.root / host.PROFILE).read_bytes(), before)

    def test_environment_change_invalidates_cache(self):
        self.create()
        self.assertEqual(host.read_profile(self.root, 'grok-bot', 'test-environment')['status'], 'needs_recheck')
        self.assertEqual(host.read_profile(self.root, 'codex', 'another-environment')['status'], 'needs_recheck')
        with patch.object(host.platform, 'node', return_value='different-synthetic-device'):
            self.assertEqual(host.read_profile(self.root, 'codex', 'test-environment')['status'], 'needs_recheck')

    def test_rule_revision_invalidates_cache(self):
        self.create()
        with patch.object(host, 'ROUTING_REVISION', host.ROUTING_REVISION + 1):
            self.assertEqual(host.read_profile(self.root, 'codex', 'test-environment')['status'], 'needs_recheck')

    def test_user_edited_entry_is_not_overwritten_by_read(self):
        self.create()
        entry = self.root / host.ENTRY
        entry.write_text('user change', encoding='utf-8')
        self.assertEqual(host.read_profile(self.root, 'codex', 'test-environment')['status'], 'needs_recheck')
        self.assertEqual(entry.read_text('utf-8'), 'user change')

    def test_explicit_refresh_keeps_backups_and_new_route(self):
        self.create()
        before = (self.root / host.PROFILE).read_bytes()
        result = host.initialize(self.root, 'codex', 'test-environment',
                                 {k: 'unknown' for k in host.CAPABILITIES}, refresh=True)
        self.assertEqual(result['mode'], 'manual-guidance')
        copies = list(self.root.glob('host-profile.json.*.bak'))
        self.assertEqual(len(copies), 1)
        self.assertEqual(copies[0].read_bytes(), before)

    def test_does_not_write_authorization_or_raw_device_identity(self):
        self.create()
        data = json.loads((self.root / host.PROFILE).read_text('utf-8'))
        self.assertEqual(data['local_read_permission'], 'not_stored')
        self.assertEqual(len(data['binding']['device']), 64)
        self.assertNotIn(sys.executable, (self.root / host.PROFILE).read_text('utf-8'))

    def test_rejects_invalid_evidence_and_nonobject_profiles(self):
        with self.assertRaises(ValueError):
            self.create(cap=dict(self.cap, public_network=True))
        self.root.mkdir()
        (self.root / host.PROFILE).write_text('[]', encoding='utf-8')
        with self.assertRaises(ValueError):
            host.read_profile(self.root, 'codex', 'test-environment')


if __name__ == '__main__':
    unittest.main()
