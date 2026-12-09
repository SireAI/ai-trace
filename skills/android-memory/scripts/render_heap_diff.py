#!/usr/bin/env python3
"""Render complete heap diff JSON into a standalone interactive Chinese report."""
import argparse
import json
from pathlib import Path


def render(data):
    template = Path(__file__).with_name('heap_diff.html').read_text(encoding='utf-8')
    payload = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')
    return template.replace('__DIFF_DATA__', payload)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('json', type=Path)
    p.add_argument('--findings', type=Path)
    p.add_argument('--output', type=Path)
    args = p.parse_args()
    out = args.output or args.json.with_suffix('.html')
    if out.resolve() in {args.json.resolve(), args.findings.resolve() if args.findings else None}:
        p.error('Do not overwrite input files')
    data = json.loads(args.json.read_text(encoding='utf-8'))
    if args.findings:
        data['findings'] = json.loads(args.findings.read_text(encoding='utf-8'))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(data), encoding='utf-8')
    print(out)


if __name__ == '__main__': main()
