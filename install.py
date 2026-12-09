#!/usr/bin/env python3
"""Install, check, update or uninstall AI Trace skills (Python standard library only)."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
SKILLS = ('perfetto', 'android-startup', 'android-memory')
MARKER = '.ai-trace-install.json'


def files(folder):
    result = {}
    for p in sorted(folder.rglob('*')):
        if p.is_symlink():
            raise ValueError('Symlink is not supported: '+str(p))
        if p.is_file() and p.name != MARKER and '__pycache__' not in p.parts and p.suffix != '.pyc':
            result[p.relative_to(folder).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return result


def verify_bundle():
    lock = json.loads((ROOT/'upstream-lock.json').read_text())['perfetto']
    if files(ROOT/'skills/perfetto') != lock['files']:
        raise ValueError('Bundled Perfetto differs from upstream-lock.json')
    for name in SKILLS:
        if not (ROOT/'skills'/name/'SKILL.md').is_file():
            raise ValueError('Missing skill: '+name)


def managed(folder):
    marker = folder/MARKER
    if not marker.is_file():
        return False
    info = json.loads(marker.read_text())
    if info.get('project') != 'ai-trace':
        return False
    if files(folder) != info['files']:
        raise ValueError('Local changes detected; preserve them before updating/removing '+str(folder))
    return True


def check(dest, runtime=False):
    verify_bundle()
    ok = True
    for name in SKILLS:
        folder = dest/name
        if not (folder/'SKILL.md').is_file():
            print('MISSING '+str(folder));ok = False;continue
        own = managed(folder)
        print(('MANAGED ' if own else 'EXTERNAL (preserved) ')+str(folder))
    wrapper = dest/'perfetto/bin/trace_processor'
    if not wrapper.is_file():
        print('MISSING '+str(wrapper));ok = False
    if runtime and wrapper.is_file():
        # Explicit opt-in: official wrapper may download/cache the native binary.
        subprocess.run([sys.executable, str(wrapper), '--version'], check=True)
    return ok


def install(dest, update=False):
    verify_bundle()
    plan = []
    for name in SKILLS:
        folder = dest/name
        if folder.is_symlink():
            raise ValueError('Refusing to replace symlink: '+str(folder))
        if folder.exists():
            own = managed(folder)
            if not own:
                if name == 'perfetto' and (folder/'SKILL.md').is_file() and (folder/'bin/trace_processor').is_file():
                    print('PRESERVED existing Perfetto; run --check --runtime to verify the tool.');continue
                raise ValueError('Unmanaged skill already exists: '+str(folder))
            if not update:
                print('ALREADY INSTALLED '+name+' (use --update)');continue
        plan.append(name)
    if not plan:
        return
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.ai-trace-', dir=str(dest)) as temporary:
        stage = Path(temporary)
        for name in plan:
            new = stage/name
            shutil.copytree(str(ROOT/'skills'/name), str(new), ignore=shutil.ignore_patterns('__pycache__', '*.pyc', MARKER))
            version = (ROOT/'VERSION').read_text().strip()
            (new/MARKER).write_text(json.dumps({'project':'ai-trace','version':version,'files':files(new)}, indent=2))
        applied = []
        try:
            for name in plan:
                folder = dest/name
                backup = stage/(name+'.backup')
                if folder.exists():
                    folder.rename(backup)
                applied.append(name)
                (stage/name).rename(folder)
        except Exception:
            for name in reversed(applied):
                folder = dest/name
                if folder.exists():shutil.rmtree(str(folder))
                backup = stage/(name+'.backup')
                if backup.exists():backup.rename(folder)
            raise
    for name in plan:print('INSTALLED '+str(dest/name))
    print('Skills will be available to Codex on the next turn. For runtime verification: python3 install.py --check --runtime')


def uninstall(dest):
    plan = []
    for name in SKILLS:
        folder = dest/name
        if not folder.exists():continue
        if folder.is_symlink():raise ValueError('Refusing symlink: '+str(folder))
        if managed(folder):plan.append(folder)
        else:print('PRESERVED external skill '+str(folder))
    # Validate every skill before removing any directory.
    for folder in plan:
        shutil.rmtree(str(folder));print('REMOVED '+str(folder))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dest', type=Path, default=Path(os.environ.get('CODEX_HOME', str(Path.home()/'.codex')))/'skills')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--check', action='store_true')
    group.add_argument('--update', action='store_true')
    group.add_argument('--uninstall', action='store_true')
    parser.add_argument('--runtime', action='store_true', help='with --check, run official wrapper --version (may download native binary)')
    args = parser.parse_args()
    if args.runtime and not args.check:parser.error('--runtime requires --check')
    try:
        if args.check:return 0 if check(args.dest, args.runtime) else 1
        if args.uninstall:uninstall(args.dest)
        else:install(args.dest,args.update)
    except (OSError, ValueError, subprocess.CalledProcessError) as e:
        print('ERROR: '+str(e), file=sys.stderr);return 1
    return 0

if __name__ == '__main__':
    sys.exit(main())
