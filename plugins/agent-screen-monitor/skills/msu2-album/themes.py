"""List, verify and install the MSU2_MINI album themes bundled with this skill.

Each built-in theme is a complete 36-frame offline album (80x160 upright,
stored portrait-cw): `themes/<id>/manifest.json` + `album.rgb565`, the same
bundle format album.py reads and writes to Flash pages 0..3599.

    python themes.py list
    python themes.py info newyear-2027
    python themes.py verify newyear-2027
    python themes.py install newyear-2027 --write --port COM4

`install` submits the theme to the host upload queue (upload_jobs.py submit);
pass `--direct` to call album.py flash directly when the queue is unavailable.
Writing replaces the whole offline album and requires --write after the user
approves the concrete theme.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent
THEMES_DIR = SKILL_DIR / 'themes'
INDEX_PATH = THEMES_DIR / 'index.json'
PLUGIN_ROOT = SKILL_DIR.parents[1]

SPEC = {
    'format': 'msu2-mini-album-v1', 'profile': 'offline',
    'width': 160, 'height': 80, 'frames': 36, 'start_page': 0, 'pages': 3600,
    'frame_ms': 100, 'orientation': 'portrait-cw',
    'display_width': 80, 'display_height': 160,
    'payload': 'album.rgb565', 'bytes': 36 * 160 * 80 * 2,
}


def load_index(path=INDEX_PATH):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def get_theme(index, theme_id):
    for theme in index.get('themes', []):
        if theme.get('id') == theme_id:
            return theme
    known = ', '.join(t.get('id', '?') for t in index.get('themes', [])) or 'none'
    raise SystemExit(f'unknown theme {theme_id!r}; available: {known}')


def verify_theme(theme, themes_dir=THEMES_DIR):
    """Return (manifest, problems) for one index.json entry."""
    problems = []
    manifest_path = Path(themes_dir) / theme['manifest']
    try:
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        return None, [f'manifest unreadable: {exc}']
    for key, value in SPEC.items():
        if manifest.get(key) != value:
            problems.append(f'manifest {key}={manifest.get(key)!r}, expected {value!r}')
    payload_path = manifest_path.parent / manifest.get('payload', 'album.rgb565')
    try:
        payload = payload_path.read_bytes()
    except OSError as exc:
        return manifest, problems + [f'payload unreadable: {exc}']
    if len(payload) != SPEC['bytes']:
        problems.append(f'payload is {len(payload)} bytes, expected {SPEC["bytes"]}')
    digest = hashlib.sha256(payload).hexdigest()
    if digest != manifest.get('sha256'):
        problems.append('payload sha256 does not match manifest')
    if theme.get('sha256') and digest != theme['sha256']:
        problems.append('payload sha256 does not match themes/index.json')
    return manifest, problems


def cmd_list(args):
    index = load_index()
    themes = index.get('themes', [])
    print(f'MSU2_MINI built-in themes: {len(themes)} '
          f'({index.get("display")} upright, {index.get("frames")} x {index.get("frame_ms")} ms = '
          f'{index.get("loop_ms")} ms loop, orientation {index.get("orientation")})')
    for theme in themes:
        _, problems = verify_theme(theme)
        state = 'OK' if not problems else 'BROKEN: ' + '; '.join(problems)
        print(f'- {theme["id"]}: {theme["name"]} [{state}]')
        print(f'    {theme["summary"]}')
        print(f'    preview: {(THEMES_DIR / theme["preview"]).resolve()}')
    print('Install after the user approves (replaces offline album pages 0..3599):')
    print(f'  python "{Path(__file__).resolve()}" install <id> --write --port <PORT>')


def cmd_info(args):
    index = load_index()
    theme = get_theme(index, args.theme_id)
    _, problems = verify_theme(theme)
    info = dict(theme,
                preview_path=str((THEMES_DIR / theme['preview']).resolve()),
                manifest_path=str((THEMES_DIR / theme['manifest']).resolve()),
                verified=not problems, problems=problems)
    print(json.dumps(info, ensure_ascii=False, indent=2))


def cmd_verify(args):
    index = load_index()
    if args.theme_id in (None, 'all'):
        themes = index.get('themes', [])
    else:
        themes = [get_theme(index, args.theme_id)]
    failed = False
    for theme in themes:
        _, problems = verify_theme(theme)
        if problems:
            failed = True
            print(f'{theme["id"]}: FAIL')
            for problem in problems:
                print(f'    {problem}')
        else:
            print(f'{theme["id"]}: OK ({theme["sha256"][:12]}...)')
    return 1 if failed else 0


def cmd_install(args):
    index = load_index()
    theme = get_theme(index, args.theme_id)
    _, problems = verify_theme(theme)
    if problems:
        raise SystemExit('theme bundle is broken: ' + '; '.join(problems))
    if not args.write:
        raise SystemExit('install requires --write after the user approves replacing the offline album '
                         '(Flash pages 0..3599); re-run with --write')
    manifest_path = (THEMES_DIR / theme['manifest']).resolve()
    if args.direct:
        helper, command = PLUGIN_ROOT / 'album.py', ['flash']
    else:
        helper, command = PLUGIN_ROOT / 'upload_jobs.py', ['submit']
    if not helper.exists():
        raise SystemExit(f'{helper} not found; run themes.py from the installed plugin skill '
                         'or copy the theme manifest to the plugin root helpers')
    argv = [sys.executable, str(helper), *command, str(manifest_path),
            '--write', '--verify', args.verify]
    if args.port:
        argv += ['--port', args.port]
    print('command:', subprocess.list2cmdline(argv))
    if args.dry_run:
        return 0
    return subprocess.run(argv, cwd=str(PLUGIN_ROOT)).returncode


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('list', help='list bundled themes with preview paths').set_defaults(func=cmd_list)
    info = sub.add_parser('info', help='show one theme as JSON')
    info.add_argument('theme_id')
    info.set_defaults(func=cmd_info)
    verify = sub.add_parser('verify', help='check manifests and payload checksums (no device I/O)')
    verify.add_argument('theme_id', nargs='?', default='all')
    verify.set_defaults(func=cmd_verify)
    install = sub.add_parser('install', help='program a theme onto the device')
    install.add_argument('theme_id')
    install.add_argument('--write', action='store_true',
                         help='required after the user approves replacing the offline album')
    install.add_argument('--port', help='device port, e.g. COM4 or /dev/ttyACM0 (default: auto-detect)')
    install.add_argument('--verify', choices=('sample', 'full'), default='sample')
    install.add_argument('--direct', action='store_true',
                         help='call album.py flash directly instead of the upload queue')
    install.add_argument('--dry-run', action='store_true', help='print the helper command and exit')
    install.set_defaults(func=cmd_install)
    args = parser.parse_args(argv)
    return args.func(args) or 0


if __name__ == '__main__':
    sys.exit(main())
