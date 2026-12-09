#!/usr/bin/env python3
"""Render complete startup diff JSON and optional Agent findings as offline Chinese HTML."""
import argparse
import json
from pathlib import Path


def render(data, findings=None):
    payload = dict(data)
    if findings is not None: payload['findings'] = findings
    encoded = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')
    return Path(__file__).with_name('startup_diff.html').read_text(encoding='utf-8').replace('__DATA__', encoded)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('json', type=Path); p.add_argument('--findings', type=Path)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    if args.output.resolve() in {args.json.resolve(), args.findings.resolve() if args.findings else None}:
        p.error('HTML must not overwrite inputs')
    data = json.loads(args.json.read_text(encoding='utf-8'))
    protected = set()
    for side in ('before', 'after'):
        source = data.get(side, {})
        for path in (source.get('input'), source.get('trace'),
                     source.get('measurement', {}).get('trace')):
            if path:
                protected.add(Path(path).resolve())
    if args.output.resolve() in protected:
        p.error('HTML must not overwrite source measurements or traces')
    findings = json.loads(args.findings.read_text(encoding='utf-8')) if args.findings else None
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(render(data, findings), encoding='utf-8')
    print(args.output)


if __name__ == '__main__': main()
