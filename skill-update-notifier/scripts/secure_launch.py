"""Digest-pinned launcher. Trust anchors are literal arguments in the Hook definition.

Python/stdlib, Git installation and the account remain trusted dependencies.
This guards accidental/package changes, not an attacker controlling the account.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import types

FILES = ('SKILL.md', 'README.md', 'LICENSE', 'references/usage.md',
         'references/codex-reminders.md', 'scripts/check_updates.py',
         'scripts/skillhub_source.py', 'scripts/reminders.py', 'scripts/codex_hook.py',
         'scripts/secure_launch.py', 'scripts/setup_codex.py', 'references/first-use.md',
         'scripts/configure_host.py', 'references/host-setup.md', 'references/workflow.md')
MODULES = ('skillhub_source', 'check_updates', 'reminders', 'codex_hook')
# Only stdlib imports run before verification. Execute the exact bytes that were hashed.
BOOTSTRAP = (
    "import sys,hashlib;from pathlib import Path;"
    "p=Path(sys.argv[1]);b=p.open('rb').read(1048577);h=sys.argv[2];"
    "ok=len(b) in range(1048577) and hashlib.sha256(b).hexdigest()==h;"
    "sys.exit('Skill updater launcher changed; review required') if not ok else None;"
    "sys.argv=sys.argv[3:];exec(compile(b,str(p),'exec'),{'__name__':'__main__','__file__':str(p)})"
)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def command(python, launcher, launcher_hash, manifest, manifest_hash, mode):
    return [str(python), '-I', '-S', '-B', '-X', 'utf8', '-c', BOOTSTRAP,
            str(launcher), launcher_hash, 'secure-launch', str(manifest), manifest_hash, mode]


def bounded_read(path):
    with Path(path).open('rb') as stream:
        data = stream.read(1024 * 1024 + 1)
    if len(data) > 1024 * 1024:
        raise ValueError('Package file too large')
    return data


def checked_package(manifest_path, expected):
    if not re.fullmatch('[a-f0-9]{64}', expected):
        raise ValueError('Invalid manifest hash')
    raw = bounded_read(manifest_path)
    if digest(raw) != expected:
        raise ValueError('Manifest changed')
    manifest = json.loads(raw)
    if manifest.get('schema') != 1 or set(manifest['files']) != set(FILES):
        raise ValueError('Invalid manifest')
    root = Path(manifest['root']).resolve(strict=True)
    if root != Path(__file__).resolve().parents[1]:
        raise ValueError('Manifest belongs to a different package')
    contents = {}
    for name in FILES:
        path = root / name
        for item in (path, *path.parents):
            if item == root:
                break
            info = item.lstat()
            if item.is_symlink() or getattr(info, 'st_file_attributes', 0) & 1024:
                raise ValueError('Package link refused')
        data = bounded_read(path)
        if digest(data) != manifest['files'][name]:
            raise ValueError('Package changed')
        contents[name] = data
    git = manifest['git']
    if not Path(git['path']).is_absolute() or not re.fullmatch('[a-f0-9]{64}', git['sha256']):
        raise ValueError('Invalid Git identity')
    db = Path(manifest['db'])
    if not db.is_absolute() or db.resolve().is_relative_to(root):
        raise ValueError('Invalid state path')
    return manifest, contents


def main(argv=None):
    p = argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument('manifest')
    p.add_argument('manifest_hash')
    p.add_argument('mode', choices=('hook', 'reminders', 'check'))
    p.add_argument('arguments', nargs=argparse.REMAINDER)
    args = p.parse_args(argv)
    try:
        if not (sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode):
            raise ValueError('Use the reviewed isolated launch command')
        manifest, contents = checked_package(args.manifest, args.manifest_hash)
        modules = {}
        # Load only verified bytes in memory; no package directory is added to sys.path.
        for name in MODULES:
            module = types.ModuleType(name)
            module.__file__ = str(Path(manifest['root']) / 'scripts' / (name + '.py'))
            sys.modules[name] = module
            exec(compile(contents['scripts/' + name + '.py'], module.__file__, 'exec'), module.__dict__)
            modules[name] = module
        modules['check_updates'].GIT_PATH = manifest['git']['path']
        modules['check_updates'].GIT_SHA256 = manifest['git']['sha256']
        base = command(sys.executable, __file__, manifest['files']['scripts/secure_launch.py'],
                       args.manifest, args.manifest_hash, 'reminders')
        modules['codex_hook'].BASE_COMMAND = base
        if args.mode != 'check' and any(x == '--db' or x.startswith('--db=') for x in args.arguments):
            raise ValueError('State path is pinned by the manifest')
        prefix = [] if args.mode == 'check' else ['--db', manifest['db']]
        sys.argv = [args.mode, *prefix, *args.arguments]
        module = modules[{'hook': 'codex_hook', 'reminders': 'reminders', 'check': 'check_updates'}[args.mode]]
        return module.main() or 0
    except (ValueError, OSError, KeyError, TypeError):
        message = 'Skill 更新提醒安全校验失败；未执行检查或更新，请重新审核安装与启动配置。'
        print(json.dumps({'systemMessage': message} if args.mode == 'hook' else
                         {'status': 'security_check_failed', 'message': message}, ensure_ascii=False))
        return 0 if args.mode == 'hook' else 2


if __name__ == '__main__':
    raise SystemExit(main())
