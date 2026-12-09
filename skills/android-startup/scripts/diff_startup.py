#!/usr/bin/env python3
"""Compare one confirmed startup per side from Perfetto traces or detailed JSON."""
import argparse
import csv
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import uuid

from startup_diff_data import boundary, build, intervals, select
from render_startup_diff import render

ROOT = Path(__file__).resolve().parent


def command(tp):
    tool = shutil.which(tp) or tp
    header = Path(tool).read_bytes()[:150]
    return [sys.executable, tool] if header.startswith(b'#!') and b'python' in header else [tool]


def load(path, package, tp, folder):
    if path.suffix.lower() == '.json':
        return json.loads(path.read_text(encoding='utf-8'))
    name = 'startup_diff_' + uuid.uuid4().hex[:12]
    prefix = command(tp)
    def run(args):
        return subprocess.run(prefix+args, check=True, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, encoding='utf-8').stdout
    run(['server', 'unix', '--name', name, '--daemonize', str(path)])
    try:
        out = Path(folder)/'startup.json'
        cmd = [sys.executable, str(ROOT/'analyze_startup.py'), str(path), '--breakdown', '--details',
               '--tp', tp, '--remote', name, '--output', str(out)]
        if package: cmd += ['--package', package]
        subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding='utf-8')
        data = json.loads(out.read_text(encoding='utf-8'))
        # Discovery needs detailed initialization/presentation evidence; skip non-startup responses.
        if data.get('startups'):
            fused = Path(folder)/'fused.json'
            subprocess.run([sys.executable, str(ROOT/'add_fulldrawn.py'), str(out), '--tp', tp,
                            '--remote', name, '--output', str(fused)], check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding='utf-8')
            data = json.loads(fused.read_text(encoding='utf-8'))
        sql = "SELECT name,idx,severity,value FROM stats WHERE value>0 AND severity IN ('error','data_loss')"
        data['diff_quality'] = {'checked': True, 'query': sql,
            'errors': list(csv.DictReader(io.StringIO(run(['query', '--remote', name, '--format', 'csv', sql]))))}
        return data
    finally:
        try: run(['server', 'kill', name])
        except subprocess.CalledProcessError: pass


def describe(data, selected, source, label, measured):
    return {'label': label, 'input': str(source), 'package': data.get('package'),
            'trace': data.get('trace'), 'startup_id': selected['startup_id'],
            'system_type': boundary(selected, 'system_type'), 'prestarted': selected.get('prestarted'),
            'intervals': measured, 'measurement': data,
            'quality': data.get('diff_quality', {'checked': False, 'errors': [],
                      'note': 'Existing JSON does not contain a full parser error check'})}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('before', type=Path); p.add_argument('after', type=Path)
    p.add_argument('--package'); p.add_argument('--scenario', default='未记录；需核对设备、版本、页面、缓存及启动方式')
    p.add_argument('--list', action='store_true', help='list startup candidates without comparing')
    for side in ('before', 'after'):
        p.add_argument('--'+side+'-id', type=int)
        p.add_argument('--'+side+'-package')
        p.add_argument('--'+side+'-label', default=side)
    p.add_argument('--tp', default=shutil.which('trace_processor') or str(ROOT.parents[1]/'perfetto/bin/trace_processor'))
    p.add_argument('--output', type=Path, default=Path('analysis/startup_diff.json'))
    p.add_argument('--html', type=Path); p.add_argument('--findings', type=Path)
    args = p.parse_args()
    html = args.html or args.output.with_suffix('.html')
    inputs = {args.before.resolve(), args.after.resolve()}
    if args.findings: inputs.add(args.findings.resolve())
    outputs = {args.output.resolve(), html.resolve()}
    if len(outputs) != 2 or inputs & outputs: p.error('Output paths must differ from each other and all inputs')
    for path in (args.before, args.after):
        if not path.is_file(): p.error('Missing input: '+str(path))
    with tempfile.TemporaryDirectory(prefix='startup-diff-') as tmp:
        data = []
        for side in ('before', 'after'):
            folder = Path(tmp)/side; folder.mkdir()
            source = getattr(args, side).resolve()
            item = load(source, getattr(args, side+'_package') or args.package, args.tp, folder)
            trace = item.get('trace')
            if trace and Path(trace).resolve() in outputs: p.error('Output would overwrite source trace')
            data.append(item)
        if args.list:
            print(json.dumps({side: {'status': d.get('status'),
                'package': d.get('package'), 'candidates': d.get('candidates', []),
                'selection_hint': ('Choose --package or --'+side+'-package, then rerun --list'
                                   if d.get('status') == 'selection_required' else
                                   'Choose --'+side+'-id when multiple startups are listed'),
                'startups': [
                {k: s.get(k) for k in ('startup_id', 'status', 'duration_ms', 'system_type')}
                for s in d.get('startups', [])]} for side, d in zip(('before', 'after'), data)}, ensure_ascii=False))
            return
        sides = []
        for side, d in zip(('before', 'after'), data):
            selected = select(d, getattr(args, side+'_id'), getattr(args, side+'_package') or args.package)
            measured = intervals(selected)
            sides.append(describe(d, selected, getattr(args, side).resolve(), getattr(args, side+'_label'), measured))
    compared = build(sides[0]['intervals'], sides[1]['intervals'])
    notes = ['单次启动观测差异，不代表多次实验的版本稳定性。',
             '起点为 Start proc 请求；首帧终点为应用内容对应的 SF Actual DisplayFrame 结束。',
             'fulldrawn 为目标 Activity 的 reportFullyDrawn 开始，不等于下一帧上屏。',
             '非 Running 操作是埋点上下文；状态记录数不等于 Binder/锁事务次数。',
             '同名其他线程按名称聚合，不跨 trace 匹配 TID/UTID；未自动合并线程池编号。']
    if sides[0]['package'] != sides[1]['package']: notes.append('两侧包名不同，需确认是否为对应构建。')
    if sides[0]['system_type'] != sides[1]['system_type'] or sides[0]['prestarted'] != sides[1]['prestarted']:
        notes.append('两侧框架启动分类或预启动信息不同，不能直接归因版本。')
    partial = False
    for side in sides:
        if not side['quality']['checked'] or side['quality']['errors']:
            partial = True; notes.append(side['label']+'：解析完整性未核实或存在错误，请查询原 trace。')
        for k, interval in side['intervals'].items():
            bad = [r for r in interval['states'] if r['name'] in ('Unknown', 'Conflicting states') and r['ns']]
            if bad:
                partial = True; notes.append(side['label']+' / '+k+'：含未知或冲突状态，保留计量但原因归因受限。')
            running = sum(r['ns'] for r in interval['states'] if r['name'] == 'Running')
            interval['running_minus_sched_ns'] = running-interval['sched_main_cpu_ns']
            if interval['running_minus_sched_ns']:
                partial = True; notes.append(side['label']+' / '+k+'：Running 与 sched CPU 有差异，需核对。')
    result = {'schema_version': 1, 'mode': 'startup_diff', 'status': 'partial' if partial else 'ok',
              'scenario': args.scenario, 'before': sides[0], 'after': sides[1], 'intervals': compared,
              'comparability': {'verdict': 'observed_pair_only', 'notes': notes},
              'findings': json.loads(args.findings.read_text(encoding='utf-8')) if args.findings else None}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    html.parent.mkdir(parents=True, exist_ok=True)
    html.write_text(render(result), encoding='utf-8')
    print(json.dumps({'status': result['status'], 'json': str(args.output), 'html': str(html)}, ensure_ascii=False))


if __name__ == '__main__':
    try: main()
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as e:
        print('ERROR: '+str(e), file=sys.stderr)
        if isinstance(e, subprocess.CalledProcessError): print(e.stderr, file=sys.stderr)
        sys.exit(1)
