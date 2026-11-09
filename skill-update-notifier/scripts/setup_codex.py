"""First-use setup: inspect, preview, apply, verify. No network or hook trust edits.

This is a setup helper, not the digest-pinned runtime or an upgrade executor.
Plans contain local paths and commands; keep them local, outside the Skill.
"""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
EVENTS = ('SessionStart', 'UserPromptSubmit', 'Stop')
LIMIT = 1024 * 1024
ERROR_CODES = {
    'Configured Codex home does not exist; no fallback': 'home_missing',
    'Relative Codex home needs explicit verification': 'home_not_absolute',
    'Verify an existing Codex configuration first': 'config_missing',
    'First-use setup requires Python 3.11+ (TOML inspection)': 'python_too_old',
    'Git is required for the pinned reminder runtime': 'git_missing',
    'Inline hooks exist; review configuration layers before setup': 'inline_hooks_need_review',
    'Configuration disables user hooks; do not override policy': 'user_hooks_disabled',
    'Existing reminder state: verify or review migration, never overwrite': 'existing_state',
    'Existing updater hooks require migration review': 'existing_updater_hooks',
    'Preview is stale or belongs to a different package; regenerate and review': 'stale_preview',
    'Incomplete setup or package moved; review before migration': 'incomplete_or_moved',
    'Package changed; do not regenerate trust anchors': 'package_changed',
    'Runtime manifest changed; do not regenerate trust anchors': 'manifest_changed',
    'Python path with spaces needs a reviewed Windows launcher': 'windows_python_path_unsupported',
    'Path needs a reviewed Windows quoting strategy': 'windows_quoting_unsupported',
    'Setup incomplete; retained receipt/backup in the selected state directory. Do not retry or delete blindly.': 'incomplete_setup',
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode('utf-8')


def no_link(path):
    if path.is_symlink() or (path.exists() and getattr(path.lstat(), 'st_file_attributes', 0) & 1024):
        raise ValueError('Refusing a linked configuration/package entry')


def read(path):
    no_link(path)
    if not path.exists():
        return None
    with path.open('rb') as stream:
        raw = stream.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError('File exceeds setup inspection limit')
    return raw


def json_file(path):
    raw = read(path)
    if raw is None:
        raise ValueError('Required setup file is missing')
    return json.loads(raw.decode('utf-8-sig'))


def package_files(root):
    # Only load this package's helper; no workspace modules or external dependencies.
    import importlib.util
    path = root / 'scripts/secure_launch.py'
    no_link(path.parent)
    raw = read(path)
    if raw is None:
        raise ValueError('Incomplete Skill package')
    spec = importlib.util.spec_from_loader('_setup_secure', loader=None)
    module = importlib.util.module_from_spec(spec)
    exec(compile(raw, str(path), 'exec'), module.__dict__)
    files = {}
    for name in module.FILES:
        path = root / name
        for parent in path.parents:
            if parent == root:
                break
            no_link(parent)
        data = read(path)
        if data is None:
            raise ValueError('Incomplete Skill package')
        files[name] = sha(data)
    return module, files


def discover(explicit=None, *, environ=None, user_home=None, root=ROOT):
    env = os.environ if environ is None else environ
    proposals = []
    if explicit:
        proposals.append(('explicit', Path(explicit)))
    else:
        if env.get('CODEX_HOME'):
            proposals.append(('CODEX_HOME', Path(env['CODEX_HOME'])))
        else:
            proposals.append(('default_location', Path(user_home or Path.home()) / '.codex'))
        if root.parent.name == 'skills' and (root.parent.parent / 'config.toml').is_file():
            proposals.append(('package_location', root.parent.parent))
    found = {}
    for evidence, path in proposals:
        if not path.is_absolute():
            raise ValueError('Relative Codex home needs explicit verification')
        if not path.is_dir():
            if evidence in ('explicit', 'CODEX_HOME'):
                raise ValueError('Configured Codex home does not exist; no fallback')
            continue
        resolved = path.resolve(strict=True)  # A compatibility Junction may alias the same home.
        item = found.setdefault(str(resolved), {'path': str(resolved), 'evidence': []})
        item['evidence'].append(evidence)
        item['config_exists'] = (resolved / 'config.toml').is_file()
        item['state_exists'] = (resolved / 'skill-update-notifier').exists()
    locations = list(found.values())
    ready = len(locations) == 1 and locations[0]['config_exists']
    return {'status': 'located' if ready else 'needs_location_confirmation',
            'locations': locations, 'package': str(root),
            'home': locations[0]['path'] if ready else None,
            'host_execution': 'not_verified'}


def render(argv):
    if os.name != 'nt':
        return shlex.join(argv)
    # Works in both cmd.exe and PowerShell for the audited subset. Never guess quoting.
    if any(c.isspace() for c in argv[0]):
        raise ValueError('Python path with spaces needs a reviewed Windows launcher')
    if any(any(c in arg for c in '\"`$%&|<>\n\r') for arg in argv):
        raise ValueError('Path needs a reviewed Windows quoting strategy')
    return argv[0] + ' ' + ' '.join('"' + arg + '"' for arg in argv[1:])


def configuration(home):
    if sys.version_info < (3, 11):
        raise ValueError('First-use setup requires Python 3.11+ (TOML inspection)')
    import tomllib
    raw = read(home / 'config.toml')
    if raw is None:
        raise ValueError('Verify an existing Codex configuration first')
    config = tomllib.loads(raw.decode('utf-8-sig'))
    # An existing inline layer needs explicit reconciliation, not duplicate execution.
    if config.get('hooks'):
        raise ValueError('Inline hooks exist; review configuration layers before setup')
    if config.get('features', {}).get('hooks') is False or config.get('allow_managed_hooks_only') is True:
        raise ValueError('Configuration disables user hooks; do not override policy')
    return raw


def validate_hooks(value):
    if not isinstance(value, dict) or not isinstance(value.get('hooks', {}), dict):
        raise ValueError('Invalid existing hooks structure')
    for event, groups in value.get('hooks', {}).items():
        if not isinstance(event, str) or not isinstance(groups, list):
            raise ValueError('Invalid existing hook event list')
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get('hooks'), list):
                raise ValueError('Invalid existing hook matcher group')
            if 'matcher' in group and not isinstance(group['matcher'], str):
                raise ValueError('Invalid existing hook matcher')
            for handler in group['hooks']:
                if not isinstance(handler, dict):
                    raise ValueError('Invalid existing hook handler')
                if 'type' in handler and not isinstance(handler['type'], str):
                    raise ValueError('Invalid existing hook handler type')
                if ('command' in handler or handler.get('type') == 'command') and not isinstance(handler.get('command'), str):
                    raise ValueError('Invalid existing hook command')
    return value


def build(home, root=ROOT):
    home = Path(home).resolve(strict=True)
    root = Path(root).resolve(strict=True)
    if not home.is_dir():
        raise ValueError('Codex home must be a directory')
    config = configuration(home)
    state = home / 'skill-update-notifier'
    no_link(state)
    if state.exists():
        raise ValueError('Existing reminder state: verify or review migration, never overwrite')
    if state.is_relative_to(root) or root.is_relative_to(state):
        raise ValueError('Skill and state directories must be separate')
    secure, files = package_files(root)
    python = Path(sys.executable).resolve(strict=True)
    git_name = shutil.which('git')
    if not git_name:
        raise ValueError('Git is required for the pinned reminder runtime')
    git = Path(git_name).resolve(strict=True)
    old = read(home / 'hooks.json')
    hooks = validate_hooks(json.loads(old.decode('utf-8-sig')) if old is not None else {})
    # Retain unrelated configuration; fail on unknown/updater remnants.
    serialized = json.dumps(hooks).lower()
    if any(word in serialized for word in ('skill-update-notifier', 'codex_hook.py', 'secure-launch')):
        raise ValueError('Existing updater hooks require migration review')
    manifest = {'schema': 1, 'root': str(root), 'db': str(state / 'state.sqlite3'),
                'git': {'path': str(git), 'sha256': sha(git.read_bytes())}, 'files': files}
    base = secure.command(python, root / 'scripts/secure_launch.py', files['scripts/secure_launch.py'],
                          state / 'runtime-manifest.json', sha(encoded(manifest)), 'hook')
    command = render(base)
    merged = copy.deepcopy(hooks)
    groups = merged.setdefault('hooks', {})
    for event in EVENTS:
        if not isinstance(groups.get(event, []), list):
            raise ValueError('Invalid existing hook event list')
        groups.setdefault(event, []).append({'hooks': [{'type': 'command', 'command': command, 'timeout': 5}]})
    return {'schema': 1, 'home': str(home), 'package': str(root), 'state': str(state),
            'config_hash': sha(config), 'hooks_before_hash': sha(old) if old is not None else None,
            'python_hash': sha(python.read_bytes()), 'manifest': manifest, 'hooks_after': merged,
            'runtime_command': [*base[:-1], 'reminders'], 'hook_command': command,
            'registered_sources': [], 'trust': 'requires_native_review', 'host_execution': 'not_verified'}


def write_new(path, data):
    with path.open('xb') as stream:
        stream.write(data)


def apply(plan, root=ROOT):
    # Recompute, including package/config/interpreter/Git identities, before any write.
    if plan != build(plan['home'], root):
        raise ValueError('Preview is stale or belongs to a different package; regenerate and review')
    home = Path(plan['home'])
    state = Path(plan['state'])
    hooks_path = home / 'hooks.json'
    old = read(hooks_path)
    expected = plan['hooks_before_hash']
    if (sha(old) if old is not None else None) != expected:
        raise ValueError('Hooks changed after preview')
    state.mkdir()  # Exclusive reservation; never merge/reset an existing state directory.
    stage = home / ('hooks.setup-' + uuid.uuid4().hex + '.tmp')
    receipt = {'schema': 1, 'status': 'preparing', 'plan': plan}
    try:
        write_new(state / 'setup-receipt.json', encoded(receipt))
        if old is not None:
            write_new(state / 'hooks.before.json', old)
        write_new(state / 'runtime-manifest.json', encoded(plan['manifest']))
        new = encoded(plan['hooks_after'])
        write_new(stage, new)
        current = read(hooks_path)
        if (sha(current) if current is not None else None) != expected:
            raise ValueError('Concurrent hook edit; retained setup evidence, no replacement')
        if sha(configuration(home)) != plan['config_hash']:
            raise ValueError('Concurrent configuration edit; no replacement')
        if old is None:
            write_new(hooks_path, new)
            stage.unlink()  # Only this invocation's exact, newly created staging file.
        else:
            os.replace(stage, hooks_path)
        if read(hooks_path) != new:
            raise ValueError('Post-write verification failed; review retained evidence')
        receipt['status'] = 'configured'
        (state / 'setup-receipt.json').write_bytes(encoded(receipt))
        result = verify(home, root)
    except Exception:
        receipt['status'] = 'incomplete'
        (state / 'setup-receipt.json').write_bytes(encoded(receipt))
        raise ValueError('Setup incomplete; retained receipt/backup in the selected state directory. Do not retry or delete blindly.') from None
    return result


def verify(home, root=ROOT):
    home = Path(home).resolve(strict=True)
    root = Path(root).resolve(strict=True)
    state = home / 'skill-update-notifier'
    no_link(state)
    receipt = json_file(state / 'setup-receipt.json')
    plan = receipt['plan']
    if receipt['status'] != 'configured' or plan['home'] != str(home) or plan['package'] != str(root):
        raise ValueError('Incomplete setup or package moved; review before migration')
    manifest_path = state / 'runtime-manifest.json'
    manifest = json_file(manifest_path)
    if manifest != plan['manifest'] or sha(read(manifest_path)) != sha(encoded(plan['manifest'])):
        raise ValueError('Runtime manifest changed; do not regenerate trust anchors')
    # Check the saved file set before executing even the setup helper from the package.
    for name, expected in manifest['files'].items():
        path = root / name
        if not path.resolve().is_relative_to(root):
            raise ValueError('Invalid package entry in receipt')
        for parent in path.parents:
            if parent == root:
                break
            no_link(parent)
        raw = read(path)
        if raw is None or sha(raw) != expected:
            raise ValueError('Package changed; do not regenerate trust anchors')
    _, files = package_files(root)
    if files != manifest['files']:
        raise ValueError('Package file set changed')
    git = Path(manifest['git']['path'])
    if sha(git.read_bytes()) != manifest['git']['sha256']:
        raise ValueError('Git changed; review dependencies')
    python = Path(plan['runtime_command'][0])
    if sha(python.read_bytes()) != plan['python_hash']:
        raise ValueError('Python changed; review dependencies')
    configuration(home)
    hooks = validate_hooks(json_file(home / 'hooks.json')).get('hooks', {})
    for event in EVENTS:
        expected_group = {'hooks': [{'type': 'command', 'command': plan['hook_command'], 'timeout': 5}]}
        count = sum(hook.get('command') == plan['hook_command']
                    for group in hooks.get(event, []) for hook in group.get('hooks', []))
        if count != 1 or expected_group not in hooks.get(event, []):
            raise ValueError('Updater hooks missing, changed, or duplicated')
    return {'status': 'configuration_verified', 'home': str(home), 'package': str(root),
            'runtime_command': plan['runtime_command'], 'trust': 'not_verified',
            'host_execution': 'not_verified', 'source_registration': 'check_runtime_status',
            'next': 'Register confirmed sources, review native /hooks, then verify a real session.'}


def main(argv=None):
    p = argparse.ArgumentParser(allow_abbrev=False)
    sub = p.add_subparsers(dest='action', required=True)
    for action in ('inspect', 'plan', 'verify'):
        cmd = sub.add_parser(action, allow_abbrev=False)
        cmd.add_argument('--codex-home')
        if action == 'plan':
            cmd.add_argument('--output', required=True)
    cmd = sub.add_parser('apply', allow_abbrev=False)
    cmd.add_argument('--plan', required=True)
    args = p.parse_args(argv)
    try:
        if args.action == 'apply':
            result = apply(json_file(Path(args.plan)))
        else:
            discovery = discover(args.codex_home)
            if args.action == 'inspect' or not discovery['home']:
                result = discovery
            elif args.action == 'verify':
                result = verify(discovery['home'])
            else:
                plan = build(discovery['home'])
                output = Path(args.output).resolve()
                if output.is_relative_to(ROOT) or output.is_relative_to(Path(plan['home'])):
                    raise ValueError('Save preview in a separate work directory, outside Skill and Codex state')
                write_new(output, encoded(plan))
                result = {'status': 'preview_ready', 'plan_file': str(output),
                          'home': plan['home'], 'package': plan['package'],
                          'events': list(EVENTS), 'registered_sources': [],
                          'trust': 'requires_native_review', 'host_execution': 'not_verified'}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2 if result.get('status') == 'needs_location_confirmation' else 0
    except (ValueError, OSError, KeyError, TypeError) as error:
        # Do not echo parser errors/config contents, which can contain credentials.
        code = ERROR_CODES.get(str(error), 'setup_requires_review')
        if type(error) is ValueError and str(error).startswith('Invalid existing hook'):
            code = 'invalid_hooks_structure'
        print(json.dumps({'status': 'setup_requires_review',
                          'error_code': code,
                          'message': '接入未完成：请核对路径、依赖、已有配置及本地收据；不得覆盖状态、绕过信任或宣称已启用。'}, ensure_ascii=False))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
