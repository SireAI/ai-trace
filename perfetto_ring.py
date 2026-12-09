#!/usr/bin/env python3
"""Android Perfetto ring recording, Python 3.7+ standard library only."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid

SESSION = 'ai_trace_ring'
REMOTE = '/data/misc/perfetto-traces'
MEMORY_SCRIPTS = Path(__file__).resolve().parent / 'skills/android-memory/scripts'


def render_config(package, log_tag=None, heapprofd=False, sampling_interval_bytes=16384,
                  heap_dump_interval_ms=10000):
    if not re.fullmatch(r'[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+', package):
        raise ValueError('Provide an application package, e.g. com.example.app')
    if log_tag and not re.fullmatch(r'[A-Za-z0-9_.:-]+', log_tag):
        raise ValueError('Invalid log tag; use letters, digits, _, ., :, or -')
    text = Path(__file__).with_name('app-performance.pbtxt').read_text(encoding='utf-8')
    text = text.replace('__APP_PACKAGE__', package)
    if sampling_interval_bytes < 1 or heap_dump_interval_ms < 1000:
        raise ValueError('Heap sampling must be positive and dump interval at least 1000 ms')
    if heapprofd:
        # Dedicated ring so profile records do not evict scheduler history.
        text += '''
buffers { size_kb: 16384 fill_policy: RING_BUFFER }
data_sources { config {
  name: "android.heapprofd"
  target_buffer: 3
  heapprofd_config {
    process_cmdline: "%s"
    sampling_interval_bytes: %d
    block_client: false
    continuous_dump_config { dump_interval_ms: %d }
  }
} }
''' % (package, sampling_interval_bytes, heap_dump_interval_ms)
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


def take_snapshot(args, local):
    remote = REMOTE + '/snapshot_' + uuid.uuid4().hex + '.pftrace'
    adb(args, ['shell', 'perfetto', '--clone-by-name', SESSION, '-o', remote], check=True)
    adb(args, ['pull', remote, str(local)], check=True)
    if not local.is_file() or local.stat().st_size == 0:
        raise RuntimeError('Downloaded snapshot missing/empty; device copy retained')
    if adb(args, ['shell', 'rm', remote]).returncode:
        print('Downloaded; could not remove device copy: ' + remote, file=sys.stderr)


def snapshot_with_heap(args, directory, stem):
    sys.path.insert(0, str(MEMORY_SCRIPTS))
    from capture_heap import capture, identity, timestamp
    folder = directory / stem
    folder.mkdir(exist_ok=False)
    record = {'schema_version': 1, 'package': args.package, 'requested_at': timestamp(),
              'trace': {'file': 'trace.pftrace', 'status': 'pending'},
              'heap': {'file': 'heap.pftrace', 'status': 'pending'},
              'timing_policy': 'trace cloned before separate heap capture; not simultaneous'}
    try:
        before = None
        try:
            before = identity(args, args.package)
            record['target_before_snapshot'] = before
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            record['heap'] = {'file': 'heap.pftrace', 'status': 'failed', 'error': str(error)}
        record['trace']['requested_at'] = timestamp()
        take_snapshot(args, folder / 'trace.pftrace')
        record['trace'].update(status='ok', completed_at=timestamp())
        if before is not None:
            result = capture(args, args.package, folder / 'heap.pftrace', args.tp,
                             args.heap_buffer_kb, expected=before)
            result['file'] = 'heap.pftrace'
            record['heap'] = result
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        record['error'] = str(error)
    finally:
        record['completed_at'] = timestamp()
        (folder / 'manifest.json').write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')
    print('Snapshot bundle: ' + str(folder))
    if record['trace']['status'] != 'ok' or record['heap']['status'] != 'ok':
        raise RuntimeError('Snapshot bundle incomplete; successful files retained. See manifest.json')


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
        cmd.add_argument('--heapprofd', action='store_true', help='opt-in continuous native heap sampling')
        cmd.add_argument('--sampling-interval-bytes', type=int, default=16384)
        cmd.add_argument('--heap-dump-interval-ms', type=int, default=10000)
    snap = commands.add_parser('snapshot')
    snap.add_argument('output_dir', nargs='?', default='./snapshots')
    snap.add_argument('--heap-graph', action='store_true', help='clone trace first, then capture separate Java Heap Graph')
    snap.add_argument('--package', help='exact target process; required with --heap-graph')
    snap.add_argument('--tp', help='Trace Processor for heap completeness validation')
    snap.add_argument('--heap-buffer-kb', type=int, default=65536)
    stop = commands.add_parser('stop', help='stop only the specified recorder PID')
    stop.add_argument('pid', type=int)
    args = parser.parse_args()

    if args.command in ('start', 'config'):
        config = render_config(args.package, args.log_tag, args.heapprofd,
                               args.sampling_interval_bytes, args.heap_dump_interval_ms)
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
        if args.heap_graph and not args.package:
            parser.error('--heap-graph requires --package')
        stem = 'snap_{}_{}'.format(
            datetime.now().strftime('%Y%m%d_%H%M%S'), uuid.uuid4().hex[:8])
        if args.heap_graph:
            snapshot_with_heap(args, directory, stem)
            return
        filename = stem + '.pftrace'
        local = directory / filename
        take_snapshot(args, local)
        print('Snapshot: {}'.format(local), flush=True)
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
