#!/usr/bin/env python3
"""Official Shark 2.14 Android CLI defaults; no custom leak/path heuristics."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request

VERSION = '2.14'
ROOT = Path(__file__).resolve().parent / 'shark'
MAVEN = 'https://repo.maven.apache.org/maven2/'


def is_hprof(source):
    with Path(source).open('rb') as stream:
        return stream.read(32).startswith(b'JAVA PROFILE ')


def runtime(cache=None):
    cache = Path(cache or os.environ.get('AI_TRACE_SHARK_CACHE') or
                 Path.home() / '.cache' / 'ai-trace' / 'shark' / VERSION)
    cache.mkdir(parents=True, exist_ok=True)
    jars = []
    for item in json.loads((ROOT / 'dependencies.json').read_text()):
        target = cache / Path(item['path']).name
        def valid(path):
            return path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == item['sha256']
        if not valid(target):
            temp = None
            try:
                with urllib.request.urlopen(MAVEN + item['path'], timeout=60) as response, \
                     tempfile.NamedTemporaryFile(dir=str(cache), delete=False) as stream:
                    temp = Path(stream.name)
                    shutil.copyfileobj(response, stream, 1024 * 1024)
                if not valid(temp):
                    raise RuntimeError('Shark dependency checksum mismatch: ' + target.name)
                os.replace(str(temp), str(target))
            finally:
                if temp and temp.exists(): temp.unlink()
        jars.append(str(target.resolve()))
    return os.pathsep.join(jars)


def analyze_hprof(source, cache=None):
    source = Path(source).resolve()
    if not is_hprof(source):
        raise ValueError('Official Shark requires an original HPROF; Perfetto Heap Graph is not supported')
    java = shutil.which('java')
    if not java:
        raise RuntimeError('Shark requires JDK 11+ (java source launcher); install a JDK and retry')
    classpath = runtime(cache)
    with tempfile.TemporaryDirectory(prefix='ai-trace-shark-') as work:
        output = Path(work) / 'result.json'
        run = subprocess.run([java, '-Dfile.encoding=UTF-8', '-cp', classpath,
                              str(ROOT / 'AiTraceShark.java'), str(source), str(output)],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding='utf-8', errors='replace')
        # Analysis failures are data, not zero leaks. Never substitute custom logic.
        if not output.is_file():
            raise RuntimeError('Shark runtime failed: ' + run.stderr[-3000:])
        result = json.loads(output.read_text(encoding='utf-8'))
        result['source'] = str(source)
        if run.returncode and result.get('status') != 'failed':
            raise RuntimeError('Shark exited before successful completion')
        return result


def summarize(result):
    if result.get('status') != 'ok':
        return dict(result, complete=False, leak_count=None, leaks=[], scope='official Shark Android defaults')
    leaks = []
    for key in ('application_leaks', 'library_leaks'):
        for group in result.get(key, []):
            for trace in group['traces']:
                # Preserve every official trace, ordering and grouping. No re-ranking,
                # path shortening or invented object identity (Shark omits object IDs).
                leaks.append({'class_name': trace['leaking_object']['class_name'],
                              'kind': group['kind'], 'signature': group['signature'],
                              'path': {'root_type': trace['gc_root_type']},
                              'shark_trace': trace, 'shark_text': trace['text']})
    return dict(result, leaks=leaks, leak_count=len(leaks), complete=True,
                type_count=len({l['class_name'] for l in leaks}),
                application_leak_count=sum(l['kind'] == 'application' for l in leaks),
                library_leak_count=sum(l['kind'] == 'library' for l in leaks),
                scope='official Shark Android app defaults; not a universal leak-free guarantee')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('hprof', type=Path)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    if args.output.resolve() == args.hprof.resolve(): p.error('Output must not overwrite the input')
    result = summarize(analyze_hprof(args.hprof))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'status': result['status'], 'json': str(args.output)}))
    return 0 if result['status'] == 'ok' else 1


if __name__ == '__main__':
    try: sys.exit(main())
    except (OSError, RuntimeError, ValueError) as error:
        print('ERROR: ' + str(error), file=sys.stderr); sys.exit(1)
