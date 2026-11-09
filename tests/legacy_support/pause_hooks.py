"""Temporarily withdraw only the exact pilot Hook configuration; never grant trust."""
import json
import os
from pathlib import Path

PILOT = Path(__file__).resolve().parent / 'pilot/20261023'


def main():
    install = json.loads((PILOT / 'installation.json').read_text(encoding='utf-8'))
    target = Path(install['hooks_path'])
    raw = target.read_bytes()
    expected = json.loads((PILOT / 'hooks.preview.json').read_text(encoding='utf-8'))
    if json.loads(raw) != expected:
        raise ValueError('Hook configuration changed; no overwrite performed')
    out = PILOT / 'hardening'
    out.mkdir(exist_ok=True)
    backup = out / 'hooks.before-pause.json'
    if backup.exists():
        if backup.read_bytes() != raw:
            raise ValueError('Existing backup differs; no overwrite')
    else:
        with backup.open('xb') as stream:
            stream.write(raw)
    paused = {'description': 'Skill updater pilot temporarily withdrawn for authorized security hardening', 'hooks': {}}
    data = json.dumps(paused, ensure_ascii=False, indent=2).encode('utf-8')
    (out / 'hooks.paused.json').write_bytes(data)
    stage = target.with_name('hooks.json.skill-updater-pause-stage')
    with stage.open('xb') as stream:
        stream.write(data)
    if target.read_bytes() != raw:
        raise ValueError('Concurrent modification; original configuration retained')
    os.replace(stage, target)
    assert target.read_bytes() == data
    print(json.dumps({'pilot_hooks_withdrawn': True, 'trust_granted': False,
                      'existing_sessions_may_need_restart': True}))


if __name__ == '__main__':
    main()
