#!/usr/bin/env python3
"""Android Perfetto ring recording, Python 3.7+ standard library only."""
import argparse
from datetime import datetime
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid

SESSION = 'ai_trace_ring'
REMOTE = '/data/misc/perfetto-traces'


def render_config(package, log_tag=None):
    if not re.fullmatch(r'[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+', package):
        raise ValueError('Provide an application package, e.g. com.example.app')
    if log_tag and not re.fullmatch(r'[A-Za-z0-9_.:-]+', log_tag):
        raise ValueError('Invalid log tag; use letters, digits, _, ., :, or -')
    text = Path(__file__).with_name('app-performance.pbtxt').read_text(encoding='utf-8')
    text = text.replace('__APP_PACKAGE__', package)
    if log_tag:
        text += '''
data_sources {
  config {
    name: "android.log"
    target_buffer: 2
    android_log_config {
      log_ids: LID_DEFAULT
      min_prio: PRIO_INFO
      filter_tags: "%s"
    }
  }
}
''' % log_tag
    return text


def adb(args, command, **kwargs):
    argv = [args.adb]
    if args.serial:
        argv += ['-s', args.serial]
    return subprocess.run(argv + command, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--adb', default='adb', help='adb executable path')
    parser.add_argument('--serial', help='device serial (or set ANDROID_SERIAL)')
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('start', 'config'):
        cmd = commands.add_parser(name)
        cmd.add_argument('package', help='target application package')
        cmd.add_argument('--log-tag', default=os.environ.get('LOG_TAG'),
                         help='optional single Logcat tag, INFO+; requires ROM support')
    snap = commands.add_parser('snapshot')
    snap.add_argument('output_dir', nargs='?', default='./snapshots')
    stop = commands.add_parser('stop', help='stop only the specified recorder PID')
    stop.add_argument('pid', type=int)
    args = parser.parse_args()

    if args.command in ('start', 'config'):
        config = render_config(args.package, args.log_tag)
        if args.command == 'config':
            print(config, end='')
            return
        adb(args, ['get-state'], check=True, stdout=subprocess.DEVNULL)
        result = adb(args, ['shell', 'perfetto', '--help'],
                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        # Valid help can exit 1 on Android: inspect content, not exit status.
        if b'--clone-by-name' not in result.stdout:
            raise RuntimeError('Device does not advertise --clone-by-name:\n' +
                               result.stdout.decode('utf-8', errors='replace'))
        adb(args, ['shell', 'perfetto', '--txt', '-c', '-', '--background-wait',
                   '-o', REMOTE + '/' + SESSION + '.pftrace'],
            input=config.encode('utf-8'), check=True)
        print('Started. Save the PID above; stop with: python3 perfetto_ring.py stop <PID>')
    elif args.command == 'snapshot':
        directory = Path(args.output_dir).expanduser().resolve()
        directory.mkdir(parents=True, exist_ok=True)
        filename = 'snap_{}_{}.pftrace'.format(
            datetime.now().strftime('%Y%m%d_%H%M%S'), uuid.uuid4().hex[:8])
        remote = REMOTE + '/' + filename
        local = directory / filename
        adb(args, ['shell', 'perfetto', '--clone-by-name', SESSION, '-o', remote], check=True)
        adb(args, ['pull', remote, str(local)], check=True)
        if not local.is_file() or local.stat().st_size == 0:
            raise RuntimeError('Downloaded snapshot missing/empty; device copy retained')
        print('Snapshot: {}'.format(local), flush=True)
        if adb(args, ['shell', 'rm', remote]).returncode:
            print('Downloaded; could not remove device copy: ' + remote, file=sys.stderr)
    elif args.command == 'stop':
        if args.pid <= 1:
            raise ValueError('PID must be greater than 1')
        adb(args, ['shell', 'kill', '-TERM', str(args.pid)], check=True)
        print('Stop signal sent; main output may still be flushing. Analyze a completed snapshot.')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print('Error: {}'.format(exc), file=sys.stderr)
        sys.exit(1)
