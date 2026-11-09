"""Migrate the reviewed 2026-10-23 pilot without changing trust or reminder state.

Refuses unknown modifications. Backups and staged files precede replacement.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import uuid

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'skill-update-notifier'
PILOT = ROOT / 'pilot/20261023'
sys.path.insert(0, str(SOURCE / 'scripts'))
import secure_launch


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def render_command(argv):
    # This local installer supports this audited Windows setup only.
    if os.name != 'nt':
        raise ValueError('Use a platform-reviewed installer')
    if any(c.isspace() for c in argv[0]):
        raise ValueError('Python executable path with whitespace needs a platform-specific shell review')
    for arg in argv:
        if any(c in arg for c in '\"`$%&|<>\n\r'):
            raise ValueError('Command requires a separately reviewed quoting strategy')
    return argv[0] + ' ' + ' '.join('"' + arg + '"' for arg in argv[1:])


def commit_files(writes, previous):
    staged, changed = {}, []
    for target, data in writes.items():
        stage = target.with_name(target.name + '.stage-' + uuid.uuid4().hex)
        stage.write_bytes(data)
        if stage.read_bytes() != data:
            raise ValueError('Staging verification failed')
        staged[target] = stage
    for target, old in previous.items():
        if (target.read_bytes() if target.exists() else None) != old:
            raise ValueError('Concurrent modification; staged files retained for review')
    try:
        for target, stage in staged.items():
            # Repeat immediately before each write, including the final Hook configuration.
            if (target.read_bytes() if target.exists() else None) != previous[target]:
                raise ValueError('Concurrent modification during migration')
            os.replace(stage, target)
            changed.append(target)
        if not all(target.read_bytes() == data for target, data in writes.items()):
            raise ValueError('Migration verification failed')
    except Exception as error:
        failed = []
        for target in reversed(changed):
            try:
                # Do not overwrite edits made after this installer wrote a file.
                if target.read_bytes() != writes[target]:
                    failed.append(target.name)
                    continue
                old = previous[target]
                if old is None:
                    target.unlink()  # Only the exact new file created by this transaction.
                else:
                    restore = target.with_name(target.name + '.restore-' + uuid.uuid4().hex)
                    restore.write_bytes(old)
                    os.replace(restore, target)
            except OSError:
                failed.append(target.name)
        if failed:
            raise RuntimeError('Migration stopped; concurrent edits retained; restore from the recorded backup after review') from error
        raise RuntimeError('Migration stopped; replaced files restored; inspect retained staging files and retry') from error


def prepare(home, git):
    original = json.loads((PILOT / 'installation.json').read_text(encoding='utf-8'))
    dest = home / 'skills/skill-update-notifier'
    state = home / 'skill-update-notifier'
    hooks_path = home / 'hooks.json'
    if dest.resolve() != Path(original['code_path']).resolve():
        raise ValueError('Not the original authorized pilot')
    for name, expected in original['files'].items():
        if digest(dest / name) != expected:
            raise ValueError('Installed file changed; preserve and review before migration')
    extra = dest / 'scripts/secure_launch.py'
    if extra.exists() or (state / 'runtime-manifest.json').exists():
        raise ValueError('A secure installation already exists; do not overwrite')
    hooks = json.loads(hooks_path.read_text(encoding='utf-8'))
    expected_hooks = json.loads((PILOT / 'hooks.preview.json').read_text(encoding='utf-8'))
    if hooks != expected_hooks:
        paused = PILOT / 'hardening/hooks.paused.json'
        before_pause = PILOT / 'hardening/hooks.before-pause.json'
        if (not paused.is_file() or not before_pause.is_file() or
                hooks != json.loads(paused.read_text(encoding='utf-8')) or
                expected_hooks != json.loads(before_pause.read_text(encoding='utf-8'))):
            raise ValueError('Hooks changed; inspect and merge explicitly')
        hooks = expected_hooks
    manifest = {'schema': 1, 'root': str(dest), 'db': str(state / 'state.sqlite3'),
                'git': {'path': str(git), 'sha256': digest(git)},
                'files': {name: digest(SOURCE / name) for name in secure_launch.FILES}}
    raw = json.dumps(manifest, ensure_ascii=False, indent=2).encode('utf-8')
    manifest_path = state / 'runtime-manifest.json'
    argv = secure_launch.command(Path(sys.executable).resolve(), dest / 'scripts/secure_launch.py',
                                 manifest['files']['scripts/secure_launch.py'], manifest_path,
                                 hashlib.sha256(raw).hexdigest(), 'hook')
    command = render_command(argv)
    if len(command) > 7500:
        raise ValueError('Hook command exceeds the reviewed Windows budget')
    for event in ('SessionStart', 'UserPromptSubmit', 'Stop'):
        entries = hooks['hooks'][event]
        if len(entries) != 1 or len(entries[0]['hooks']) != 1:
            raise ValueError('Unexpected Hook structure')
        entries[0]['hooks'][0].update(command=command, timeout=5)
    return original, dest, state, hooks_path, manifest_path, raw, hooks, argv


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--codex-home', required=True)
    p.add_argument('--git', required=True)
    p.add_argument('--apply', action='store_true')
    args = p.parse_args()
    home = Path(args.codex_home).resolve(strict=True)
    git = Path(args.git).resolve(strict=True)
    original, dest, state, hooks_path, manifest_path, raw, hooks, argv = prepare(home, git)
    out = PILOT / 'hardening'
    out.mkdir(exist_ok=True)
    (out / 'hooks.preview.json').write_text(json.dumps(hooks, ensure_ascii=False, indent=2), encoding='utf-8')
    (out / 'runtime-manifest.preview.json').write_bytes(raw)
    commands = {'hook': argv, 'reminders': [*argv[:-1], 'reminders'], 'check': [*argv[:-1], 'check']}
    (out / 'commands.json').write_text(json.dumps(commands, ensure_ascii=False, indent=2), encoding='utf-8')
    summary = {'applied': False, 'trust_modified': False, 'reminder_state_modified': False,
               'package_files': len(secure_launch.FILES), 'manifest_sha256': hashlib.sha256(raw).hexdigest(),
               'hook_command_length': len(hooks['hooks']['SessionStart'][0]['hooks'][0]['command'])}
    if args.apply:
        # This file is produced by the read-only protocol probe just before migration.
        discovery = json.loads((PILOT / 'codex-installed-hooks.json').read_text(encoding='utf-8'))
        entries = discovery.get('skill_reminder_hooks', [])
        import time
        paused_now = json.loads(hooks_path.read_text(encoding='utf-8')).get('hooks') == {}
        safe_discovery = (not entries and paused_now) or (len(entries) == 3 and
                           all(e.get('trustStatus') == 'untrusted' for e in entries))
        if (not discovery.get('hooks_list_succeeded') or not safe_discovery or
                time.time() - (PILOT / 'codex-installed-hooks.json').stat().st_mtime > 300):
            raise ValueError('Need fresh discovery confirming the pilot Hooks are withdrawn or untrusted')
        backup = out / ('backup-' + uuid.uuid4().hex)
        backup.mkdir()
        db_before = digest(state / 'state.sqlite3')
        config_before = digest(home / 'config.toml')
        protected_skills = {}
        for sid in original['selected_skills']:
            for file in (home / 'skills' / sid).rglob('*'):
                if file.is_file() and '__pycache__' not in file.parts and '.git' not in file.parts:
                    protected_skills[str(file)] = digest(file)
        writes = {dest / name: (SOURCE / name).read_bytes() for name in secure_launch.FILES}
        writes[manifest_path] = raw
        writes[hooks_path] = json.dumps(hooks, ensure_ascii=False, indent=2).encode('utf-8')
        previous = {}
        for target in writes:
            old = target.read_bytes() if target.exists() else None
            previous[target] = old
            if old is not None:
                rel = target.relative_to(home)
                saved = backup / rel
                saved.parent.mkdir(parents=True, exist_ok=True)
                saved.write_bytes(old)
        (out / 'migration-backup.json').write_text(json.dumps({'backup': str(backup), 'trust_modified': False}), encoding='utf-8')
        try:
            commit_files(writes, previous)
        except Exception:
            (out / 'migration-failure.json').write_text(json.dumps({'backup': str(backup),
                'trust_modified': False, 'status': 'stopped_check_backup_before_retry'}), encoding='utf-8')
            raise
        assert all(target.read_bytes() == data for target, data in writes.items())
        assert digest(state / 'state.sqlite3') == db_before
        assert digest(home / 'config.toml') == config_before
        assert all(digest(Path(path)) == value for path, value in protected_skills.items())
        summary.update(applied=True, backup=str(backup), installed_hashes={name: digest(dest / name) for name in secure_launch.FILES},
                       original_skills_unchanged=True, reminder_database_unchanged=True, config_toml_unchanged=True)
    (out / ('installation.json' if args.apply else 'plan.json')).write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
