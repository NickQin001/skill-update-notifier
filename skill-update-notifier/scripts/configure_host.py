"""Persist a first-use routing decision; no network, installation, or Hook edits.

Host labels do not imply capabilities. Evidence is supplied by the setup agent;
Python execution and profile persistence are verified by this helper itself.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import platform
import sys
import uuid

ROUTING_REVISION = 1
PACKAGE_VERSION = '0.3.0-beta.1'
HOSTS = ('codex', 'grok-bot', 'yuanbao', 'doubao', 'other')
CAPABILITIES = {'public_network', 'web_tools', 'codex_reminders'}
EVIDENCE = {'verified', 'unavailable', 'unknown'}
PROFILE = 'host-profile.json'
ENTRY = 'HOST.md'


def binding(host, environment_key):
    if host not in HOSTS or not environment_key or len(environment_key) > 80:
        raise ValueError('invalid_environment')
    if any(c not in 'abcdefghijklmnopqrstuvwxyz0123456789-_' for c in environment_key):
        raise ValueError('environment_key_must_be_nonsecret_slug')
    # Do not persist raw machine names, account names, or executable paths.
    device = hashlib.sha256((platform.node() + '\0' + sys.executable + '\0' + platform.system()).encode()).hexdigest()
    return {'host': host, 'environment_key': environment_key, 'device': device}


def validate_capabilities(capabilities, host):
    if not isinstance(capabilities, dict) or set(capabilities) != CAPABILITIES:
        raise ValueError('capability_schema_invalid')
    if any(not isinstance(v, str) or v not in EVIDENCE for v in capabilities.values()):
        raise ValueError('capabilities_need_verified_unavailable_or_unknown')
    if host != 'codex' and capabilities['codex_reminders'] == 'verified':
        raise ValueError('codex_extension_cannot_be_assumed_for_other_hosts')
    return dict(capabilities)


def choose(capabilities):
    if capabilities['codex_reminders'] == 'verified':
        return 'codex-reminders'
    if capabilities['public_network'] == 'verified':
        return 'public-script'
    if capabilities['web_tools'] == 'verified':
        return 'public-tools'
    return 'manual-guidance'


def instructions(mode):
    common = '只检查用户点名且来源已确认的 Skill；不默认读取其本机目录。先完成主任务，再简短报告变化；来源未变不打扰。'
    routes = {
        'codex-reminders': '使用本机已核验的安全提醒入口；按用户点名与实际使用登记，沿用同一任务，完成后处理提醒。不再重复普通检查；启动校验或信任失败时停止扩展。',
        'public-script': '运行检查器 --public-only；本机比较须本次授权并单独明确目录。没有有效基线只记录公开快照，不推断落后。',
        'public-tools': '使用当前可用的联网工具核对公开来源，注明版本或固定提交；没有本机比较，不声称本机一致。',
        'manual-guidance': '当前没有已验证的联网检查能力；提供已确认来源和手动核对步骤，不声称已检查或更新。',
    }
    return common + '\n' + routes[mode] + '\n环境/能力变化或用户要求重配时才重新适配；本配置不保存本机读取授权，也不授予 Hook 信任。\n'


def safe_directory(directory):
    path = Path(directory).absolute()
    for item in (path, *path.parents):
        if item.is_symlink() or (item.exists() and getattr(item.lstat(), 'st_file_attributes', 0) & 1024):
            raise ValueError('linked_profile_directory_refused')
    package = Path(__file__).resolve().parents[1]
    if path.is_relative_to(package):
        raise ValueError('profile_must_be_outside_skill_package')
    return path


def read_profile(directory, host, environment_key):
    directory = safe_directory(directory)
    path = directory / PROFILE
    if not path.exists():
        return {'status': 'not_configured'}
    if path.is_symlink() or path.stat().st_size > 16384:
        raise ValueError('profile_invalid')
    data = json.loads(path.read_text('utf-8'))
    if not isinstance(data, dict):
        raise ValueError('profile_invalid')
    if data.get('schema') != 1 or data.get('routing_revision') != ROUTING_REVISION:
        return {'status': 'needs_recheck', 'reason': 'routing_rules_changed'}
    if data.get('binding') != binding(host, environment_key):
        return {'status': 'needs_recheck', 'reason': 'environment_changed'}
    cap = validate_capabilities(data.get('capabilities'), host)
    mode = choose(cap)
    if data.get('mode') != mode:
        raise ValueError('profile_mode_mismatch')
    entry = directory / ENTRY
    expected = instructions(mode)
    if entry.is_symlink() or not entry.is_file() or entry.stat().st_size > 16384 or entry.read_text('utf-8') != expected:
        return {'status': 'needs_recheck', 'reason': 'entry_missing_or_changed'}
    return {'status': 'ready', 'mode': mode, 'instructions': expected,
            'capability_evidence': 'first_use_observation_not_live_probe'}


def initialize(directory, host, environment_key, capabilities, *, refresh=False):
    directory = safe_directory(directory)
    identity = binding(host, environment_key)
    cap = validate_capabilities(capabilities, host)
    mode = choose(cap)
    if directory.exists() and any((directory / name).exists() for name in (PROFILE, ENTRY)):
        if not refresh:
            raise ValueError('profile_exists_use_read_or_explicit_refresh')
        for name in (PROFILE, ENTRY):
            file = directory / name
            if file.exists():
                if file.is_symlink() or file.stat().st_size > 16384:
                    raise ValueError('profile_invalid')
                with (directory / (name + '.' + uuid.uuid4().hex + '.bak')).open('xb') as backup:
                    backup.write(file.read_bytes())
    directory.mkdir(parents=True, exist_ok=True)
    data = {'schema': 1, 'routing_revision': ROUTING_REVISION, 'package_version': PACKAGE_VERSION,
            'observed_at': dt.datetime.now(dt.timezone.utc).isoformat(), 'binding': identity,
            'capabilities': cap, 'mode': mode, 'python_execution': 'verified',
            'profile_persistence': 'verified_on_write', 'local_read_permission': 'not_stored'}
    # Stage both files; incomplete pairs fail read validation. Retain backups on failure.
    for name, body in ((ENTRY, instructions(mode)), (PROFILE, json.dumps(data, ensure_ascii=False, indent=2) + '\n')):
        destination = directory / name
        if destination.is_symlink():
            raise ValueError('linked_profile_refused')
        if not refresh:
            with destination.open('x', encoding='utf-8', newline='\n') as stream:
                stream.write(body)
            continue
        stage = directory / (name + '.' + uuid.uuid4().hex + '.stage')
        with stage.open('x', encoding='utf-8', newline='\n') as stream:
            stream.write(body)
        os.replace(stage, destination)
    return read_profile(directory, host, environment_key)


def main(argv=None):
    p = argparse.ArgumentParser(description='首次宿主适配缓存；不联网、不修改 Hook', allow_abbrev=False)
    p.add_argument('action', choices=('init', 'read'))
    p.add_argument('--profile-dir', required=True)
    p.add_argument('--host', choices=HOSTS, required=True)
    p.add_argument('--environment-key', required=True, help='当前运行环境的非敏感稳定短名，不使用账号或会话标识')
    p.add_argument('--capabilities', help='首次观察证据 JSON；字段见 references/host-setup.md')
    p.add_argument('--refresh', action='store_true', help='用户要求重新适配后备份旧配置再写入')
    args = p.parse_args(argv)
    try:
        if args.action == 'read':
            if args.capabilities or args.refresh:
                raise ValueError('read_does_not_accept_setup_options')
            result = read_profile(args.profile_dir, args.host, args.environment_key)
        else:
            if not args.capabilities:
                raise ValueError('first_use_capability_evidence_required')
            source = Path(args.capabilities)
            if source.stat().st_size > 16384:
                raise ValueError('capability_file_too_large')
            result = initialize(args.profile_dir, args.host, args.environment_key,
                                json.loads(source.read_text('utf-8-sig')), refresh=args.refresh)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result['status'] == 'ready' else 1
    except (ValueError, OSError, TypeError, KeyError):
        print(json.dumps({'status': 'setup_requires_review', 'message': '配置无效或已有配置；未验证适配完成。读取现有配置或明确重配，不自动覆盖。'}, ensure_ascii=False))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
