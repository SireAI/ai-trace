#!/usr/bin/env python3
"""Capture one ART Heap Graph in a separate Perfetto session; Python 3.7+."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import sys
import uuid

from perfetto_client import Client, default_tp


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def validate_process(name):
    if not re.fullmatch(r'[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+(?:\:[A-Za-z0-9_.]+)?', name):
        raise ValueError('Invalid application process name')


def device(args, command, **kwargs):
    return subprocess.run([args.adb] + (['-s', args.serial] if args.serial else []) + command, **kwargs)


def shell_text(args, command):
    return device(args, ['shell'] + command, check=True, stdout=subprocess.PIPE,
                  stderr=subprocess.PIPE, encoding='utf-8', timeout=15).stdout.strip()


def identity(args, package):
    validate_process(package)
    pids = shell_text(args, ['pidof', package]).split()
    if len(pids) != 1 or not pids[0].isdigit():
        raise RuntimeError('Expected exactly one running target process: ' + package)
    pid = int(pids[0])
    stat = shell_text(args, ['cat', '/proc/%d/stat' % pid])
    fields = stat[stat.rfind(')') + 2:].split()
    return {'pid': pid, 'process_name': package, 'start_ticks': fields[19],
            'boot_id': shell_text(args, ['cat', '/proc/sys/kernel/random/boot_id']),
            'device_serial': device(args, ['get-serialno'], check=True, stdout=subprocess.PIPE,
                                    encoding='utf-8', timeout=15).stdout.strip()}


def heap_config(pid, sdk, buffer_kb=65536):
    if sdk < 30:
        raise ValueError('ART Heap Graph requires Android 11+')
    if buffer_kb < 1024:
        raise ValueError('Heap buffer must be at least 1024 KiB')
    # Match official java_heap_dump: S+ stops when the producer finishes;
    # R uses a longer session and completeness must be checked afterwards.
    return '''buffers { size_kb: %d fill_policy: RING_BUFFER }
data_sources { config { name: "android.java_hprof"
  java_hprof_config { pid: %d }
} }
duration_ms: %d
data_source_stop_timeout_ms: %d
write_into_file: true
file_write_period_ms: 500
flush_period_ms: 500
''' % (buffer_kb, pid, 1000 if sdk >= 31 else 20000, 100000 if sdk >= 31 else 0)


def inspect_heap(path, pid, tp=None):
    with Client(path, tp) as client:
        snapshots = client.query('''SELECT o.upid,p.pid,o.graph_sample_ts,COUNT(*) AS objects
          FROM heap_graph_object o JOIN process p ON p.id=o.upid
          GROUP BY o.upid,o.graph_sample_ts''')
        stats = client.query("SELECT name,value,severity FROM stats WHERE value>0 AND (name GLOB 'heap_graph*' OR name GLOB 'hprof*' OR name GLOB 'traced_buf*' OR name GLOB 'config_write_into_file*')")
    matches = [s for s in snapshots if int(s['pid']) == pid and int(s['objects']) > 0]
    errors = [s for s in stats if s.get('severity') in ('error', 'data_loss')]
    return {'status': 'validated' if len(matches) == 1 and not errors else 'invalid_or_incomplete',
            'snapshots': snapshots, 'stats': stats}


def capture(args, package, output, tp=None, buffer_kb=65536, expected=None):
    output = Path(output).resolve()
    if output.exists():
        raise ValueError('Refusing to overwrite heap: ' + str(output))
    record = {'status': 'capturing', 'requested_at': timestamp(), 'file': str(output)}
    remote = '/data/misc/perfetto-traces/ai_heap_%s.pftrace' % uuid.uuid4().hex
    record['device_file'] = remote
    try:
        before = identity(args, package)
        record['before'] = before
        if expected is not None and before != expected:
            raise RuntimeError('Target process changed after the trace snapshot')
        sdk = int(shell_text(args, ['getprop', 'ro.build.version.sdk']))
        config = heap_config(before['pid'], sdk, buffer_kb)
        output.parent.mkdir(parents=True, exist_ok=True)
        device(args, ['shell', 'perfetto', '--txt', '-c', '-', '-o', remote],
               input=config.encode('utf-8'), check=True, stdout=subprocess.PIPE,
               stderr=subprocess.PIPE, timeout=130)
        record['recording_completed_at'] = timestamp()
        device(args, ['pull', remote, str(output)], check=True, stdout=subprocess.PIPE,
               stderr=subprocess.PIPE, timeout=120)
        if not output.is_file() or not output.stat().st_size:
            raise RuntimeError('Heap file missing or empty')
        record['after'] = identity(args, package)
        record['same_process'] = before == record['after']
        record['validation'] = inspect_heap(output, before['pid'], tp)
        if not record['same_process']:
            raise RuntimeError('Target process changed during heap capture')
        if record['validation']['status'] != 'validated':
            raise RuntimeError('Heap graph is missing, ambiguous or incomplete; raw file retained')
        record['status'] = 'ok'
        # Only this uniquely named, validated capture is eligible for cleanup.
        record['device_copy_removed'] = device(args, ['shell', 'rm', remote],
                                               stdout=subprocess.PIPE, stderr=subprocess.PIPE).returncode == 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        record['status'] = 'failed'
        record['error'] = str(error)
    record['completed_at'] = timestamp()
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--package', required=True)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--adb', default='adb')
    parser.add_argument('--serial')
    parser.add_argument('--tp', default=default_tp())
    parser.add_argument('--buffer-kb', type=int, default=65536)
    args = parser.parse_args()
    metadata = args.output.with_suffix(args.output.suffix + '.capture.json')
    if metadata.exists():
        parser.error('Capture metadata already exists')
    result = capture(args, args.package, args.output, args.tp, args.buffer_kb)
    metadata.parent.mkdir(parents=True, exist_ok=True)
    metadata.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['status'] == 'ok' else 1


if __name__ == '__main__':
    sys.exit(main())
