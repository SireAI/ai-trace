#!/usr/bin/env python3
"""Compatibility entrypoint for the single memory composition and leak report."""
import argparse
import json
from pathlib import Path
from perfetto_client import Client, default_tp
from render_memory import render


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('heap', type=Path)
    p.add_argument('--tp', default=default_tp())
    p.add_argument('--output', type=Path, default=Path('analysis/memory.html'))
    p.add_argument('--upid', type=int)
    p.add_argument('--snapshot-ts', type=int)
    p.add_argument('--analysis', type=Path, help='reuse complete analyze_heap.py measurement JSON')
    p.add_argument('--findings', type=Path)
    args = p.parse_args()
    output = args.output.resolve()
    protected = {args.heap.resolve()}
    if args.analysis: protected.add(args.analysis.resolve())
    if args.findings: protected.add(args.findings.resolve())
    if output in protected: p.error('HTML must not overwrite inputs')
    if args.analysis:
        data = json.loads(args.analysis.read_text(encoding='utf-8'))
        snapshot = data.get('snapshot', {})
        if (Path(data.get('source', '')).resolve() != args.heap.resolve() or
                (args.upid is not None and int(snapshot.get('upid', -1)) != args.upid) or
                (args.snapshot_ts is not None and int(snapshot.get('graph_sample_ts', -1)) != args.snapshot_ts)):
            p.error('Analysis JSON belongs to a different heap or snapshot')
        if 'totals' not in data or 'classes' not in data:
            p.error('Use complete analyze_heap.py JSON, not legacy Explorer JSON')
        json_path = args.analysis
    else:
        from analyze_heap import analyze
        json_path = args.output.with_suffix('.json')
        if json_path.resolve() in protected or json_path.resolve() == output:
            p.error('JSON and HTML must differ from inputs and each other')
        with Client(args.heap, args.tp) as client:
            data = analyze(client, upid=args.upid, ts=args.snapshot_ts)
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    if args.findings:
        data['findings'] = json.loads(args.findings.read_text(encoding='utf-8'))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(render(data), encoding='utf-8')
    print(json.dumps({'html': str(args.output), 'json': str(json_path)}, ensure_ascii=False))


if __name__ == '__main__': main()
