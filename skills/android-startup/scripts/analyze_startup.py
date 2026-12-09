#!/usr/bin/env python3
"""Measure Start proc request to first SurfaceFlinger DisplayFrame end."""
import argparse
import csv
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from startup_breakdown import analyze as analyze_breakdown
from render_startup import render as render_html


def literal(value):
    return "'" + value.replace("'", "''") + "'"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace', type=Path)
    parser.add_argument('--package')
    parser.add_argument('--list', action='store_true', help='list startup package candidates')
    sibling_tp = Path(__file__).resolve().parents[2] / 'perfetto/bin/trace_processor'
    parser.add_argument('--tp', default=shutil.which('trace_processor') or str(sibling_tp if sibling_tp.is_file() else Path.home() / '.codex/skills/perfetto/bin/trace_processor'), help='official Trace Processor executable or Python wrapper')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--details', action='store_true', help='include full evidence and secondary metrics')
    parser.add_argument('--breakdown', action='store_true', help='analyze main-thread states, phases, operations and other-thread CPU')
    parser.add_argument('--html', type=Path, help='HTML report path (implies --breakdown); default: JSON path with .html suffix')
    parser.add_argument('--findings', type=Path, help='AI findings JSON to include in the HTML report')
    parser.add_argument('--remote', help='reuse an existing official Trace Processor session')
    args = parser.parse_args()
    if args.html or args.findings:
        args.breakdown = True
    if args.breakdown:
        args.output = args.output or Path('analysis') / (args.trace.stem + '_startup.json')
        args.html = args.html or args.output.with_suffix('.html')
        if args.html.resolve() == args.output.resolve():
            parser.error('JSON and HTML output paths must differ')
    if args.package and not re.fullmatch(r'[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+', args.package):
        parser.error('Invalid package name')
    if not args.trace.is_file():
        parser.error('Trace does not exist')

    query_log = []

    def query(sql):
        query_log.append(sql)
        tp_path = shutil.which(args.tp) or args.tp
        with Path(tp_path).open('rb') as executable:
            is_python = executable.read(100).startswith(b'#!/usr/bin/env python')
        prefix = [sys.executable, tp_path] if is_python else [tp_path]
        target = ['--remote', args.remote] if args.remote else [str(args.trace)]
        result = subprocess.run(prefix + ['query', '--format', 'csv'] + target + [sql],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        return list(csv.DictReader(io.StringIO(result.stdout.decode('utf-8'))))

    starts = query('INCLUDE PERFETTO MODULE android.startup.startups; SELECT * FROM android_startups ORDER BY ts;')
    candidates = sorted({s['package'] for s in starts})
    package = args.package
    if args.list:
        result = {'candidates': candidates}
    elif not package and len(candidates) != 1:
        result = {'status': 'selection_required' if candidates else 'no_startup_candidates',
                  'candidates': candidates}
    else:
        package = package or candidates[0]
        selected = [s for s in starts if s['package'] == package]
        results = []
        previous_end = 0
        for launch in selected:
            ts, end = int(launch['ts']), int(launch['ts_end'])
            # Explicit bounded heuristic. Never silently claim causal association.
            lo = max(previous_end, ts - 2_000_000_000)
            q = literal(package)
            init = query(f'''SELECT p.upid,p.pid,s.id,s.name,s.ts,s.dur,p.start_ts
              FROM slice s JOIN thread_track tt ON tt.id=s.track_id
              JOIN thread t USING(utid) JOIN process p USING(upid)
              WHERE p.name={q} AND s.name IN ('bindApplication','app.onCreate')
              AND s.ts BETWEEN {lo} AND {end} ORDER BY s.ts;''')
            process_events = query(f'''SELECT id,name,ts,dur FROM slice
              WHERE name IN ({literal('Start proc: '+package)}, {literal('preStartProcess:'+package)})
              AND ts BETWEEN {lo} AND {end} ORDER BY ts;''')
            item = {'startup_id': int(launch['startup_id']), 'system_type': launch['startup_type'],
                    'framework_start_ns': ts, 'framework_end_ns': end,
                    'framework_duration_ms': (end-ts)/1e6,
                    'initialization_evidence': init, 'system_process_events': process_events,
                    'status': 'partial', 'duration_ms': None,
                    'association_policy': 'same process instance for init/frame; process request within bounded 2s window is a candidate only'}
            upids = {r['upid'] for r in init}
            if len(upids) == 1:
                upid = int(next(iter(upids)))
                first_init = min(int(r['ts']) for r in init)
                frames = query(f'''SELECT id,upid,ts,dur,layer_name,present_type,surface_frame_token
                  FROM actual_frame_timeline_slice
                  WHERE upid={upid} AND dur>=0 AND surface_frame_token>0
                    AND ts BETWEEN {first_init} AND {end+5_000_000_000}
                    AND instr(layer_name,{q})>0
                    AND instr(lower(layer_name),'splash')=0
                    AND instr(lower(layer_name),'background')=0
                    AND present_type NOT GLOB '*Dropped*'
                  ORDER BY ts LIMIT 5;''')
                item['first_app_frame_candidates'] = frames
                # Actual app frame completion includes GPU/post, not physical display.
                # Preserve the distinction: it is not a verified presentation endpoint.
                item['reason'] = 'physical_presentation_not_verified' if frames else 'first_app_frame_missing'
                requests = [r for r in process_events if r['name'].startswith('Start proc:') and int(r['ts'])<=first_init]
                if len(requests)==1:
                    start = int(requests[0]['ts'])
                    item['process_request_to_framework_end_ms'] = (end-start)/1e6
                pre = [r for r in process_events if r['name'].startswith('preStartProcess:')]
                if len(pre)==1:
                    item['prestart_to_framework_end_ms'] = (end-int(pre[0]['ts']))/1e6
                item['prestarted'] = bool(pre)
                mapped = query(f"""INCLUDE PERFETTO MODULE android.startup.time_to_display;
                  SELECT a.id AS app_slice_id,a.layer_name,a.surface_frame_token,
                    a.display_frame_token,d.id AS display_slice_id,
                    d.ts+d.dur AS presentation_ts,d.present_type,
                    t.time_to_initial_display AS official_ttid_ns
                  FROM android_startup_time_to_display t
                  JOIN actual_frame_timeline_slice a
                    ON a.surface_frame_token=t.ttid_frame_id AND a.upid=t.upid
                  JOIN actual_frame_timeline_slice d
                    ON d.display_frame_token=a.display_frame_token
                    AND d.surface_frame_token IS NULL
                  JOIN process dp ON dp.upid=d.upid
                  WHERE t.startup_id={int(launch['startup_id'])} AND t.upid={upid}
                    AND instr(a.layer_name,{q})>0
                    AND instr(a.layer_name,'/')>0
                    AND instr(lower(a.layer_name),'splash')=0
                    AND instr(lower(a.layer_name),'background')=0
                    AND a.dur>=0 AND d.dur>=0
                    AND a.display_frame_token>0
                    AND dp.name GLOB '*surfaceflinger'
                    AND a.present_type IN ('On-time Present','Late Present','Early Present')
                    AND d.present_type IN ('On-time Present','Late Present','Early Present');""")
                # First buffers can carry vsyncId=-1 and be absent from app
                # FrameTimeline. Follow their SF latch -> enclosing commit token.
                latched = query(f"""SELECT l.id AS latch_slice_id,l.name AS latch_name,
                    c.name AS commit_name,d.id AS display_slice_id,
                    d.display_frame_token,d.ts+d.dur AS presentation_ts,d.present_type
                  FROM slice l JOIN thread_track lt ON lt.id=l.track_id
                  JOIN thread th USING(utid) JOIN process p USING(upid)
                  JOIN ancestor_slice(l.id) c ON c.name GLOB 'commit [0-9]*'
                  JOIN actual_frame_timeline_slice d
                    ON d.display_frame_token=CAST(substr(c.name,8) AS INT)
                    AND d.upid=p.upid AND d.surface_frame_token IS NULL
                  WHERE p.name GLOB '*surfaceflinger'
                    AND instr(l.name,{literal('latchBuffer '+package+'/')})=1
                    AND l.ts BETWEEN {first_init} AND {end+5_000_000_000}
                    AND d.dur>=0
                    AND d.present_type IN ('On-time Present','Late Present','Early Present')
                  ORDER BY l.ts LIMIT 1;""")
                if mapped:
                    item['official_ttid_ms'] = int(mapped[0]['official_ttid_ns'])/1e6
                if latched:
                    mapped = latched
                    item['presentation_method'] = 'first_app_buffer_latch_to_sf_commit_display_frame'
                else:
                    invalid = query(f"""SELECT s.id FROM slice s
                      JOIN thread_track tt ON tt.id=s.track_id
                      JOIN thread t USING(utid)
                      WHERE t.upid={upid} AND s.ts BETWEEN {first_init} AND {end}
                      AND s.name GLOB '*frameNumber: 1 vsyncId: -1*' LIMIT 1;""")
                    if invalid:
                        mapped = []
                        item['reason'] = 'first_frame_has_invalid_vsync_id_and_no_latch_mapping'
                endpoints = {int(r['presentation_ts']) for r in mapped}
                item['presentation_evidence'] = mapped
                if len(endpoints)==1:
                    presented = next(iter(endpoints))
                    item['presentation_ts_ns'] = presented
                    item['presentation_status'] = 'confirmed_frame_timeline'
                    item['framework_start_to_presentation_ms'] = (presented-ts)/1e6
                    item['reason'] = 'process_start_missing_or_ambiguous'
                    if len(requests)==1:
                        item['status'] = 'confirmed'
                        item['reason'] = 'framework_process_request_to_frame_timeline_presentation'
                        item['start_boundary'] = 'framework_process_start_request'
                        item['start_ts_ns'] = int(requests[0]['ts'])
                        item['end_boundary'] = 'surfaceflinger_frame_timeline_presentation'
                        item['duration_ms'] = (presented-int(requests[0]['ts']))/1e6
                        if args.breakdown:
                            item['breakdown'] = analyze_breakdown(query, upid, item['start_ts_ns'], presented)
                    if len(pre)==1:
                        item['prestart_to_presentation_ms'] = (presented-int(pre[0]['ts']))/1e6
                elif mapped:
                    item['reason'] = 'ambiguous_presentation_endpoint'
            else:
                item['reason'] = 'initialization_missing' if not upids else 'ambiguous_process_instances'
            results.append(item)
            previous_end = end
        result = {'trace': str(args.trace.resolve()), 'package': package,
                  'status': 'analyzed' if selected else 'no_startup_records_for_package',
                  'candidates': candidates, 'startups': results,
                  'note': 'Missing records do not prove absence of cold start. Presentation uses the SurfaceFlinger DisplayFrame end linked by frame tokens, not the app slice end. Start proc is a framework request, not verified process birth; its association uses a bounded time window. Presentation does not establish business readiness.'}
    if not args.details and 'startups' in result:
        trace_start = int(query('SELECT trace_start() AS ts;')[0]['ts'])
        compact = []
        for item in result['startups']:
            row = {'startup_id': item['startup_id'], 'status': item['status'],
                   'cold_start': 'detected' if item['status']=='confirmed' else 'unknown'}
            if item['status'] == 'confirmed':
                row.update(
                    start_ms=round((item['start_ts_ns']-trace_start)/1e6, 3),
                    end_ms=round((item['presentation_ts_ns']-trace_start)/1e6, 3),
                    duration_ms=round(item['duration_ms'], 3))
            else:
                row['reason'] = item['reason']
            if 'breakdown' in item:
                row['breakdown'] = item['breakdown']
                row['boundary_evidence'] = {key:item.get(key) for key in
                    ('start_ts_ns','presentation_ts_ns','system_type','system_process_events',
                     'initialization_evidence','presentation_evidence','association_policy')}
            compact.append(row)
        result = {'package': package, 'status': result['status'],
                  'interval': 'Start proc: → SurfaceFlinger DisplayFrame end',
                  'time_reference': 'ms from trace start', 'startups': compact}
    if args.breakdown:
        result['trace'] = str(args.trace.resolve())
        result['provenance'] = {'trace_size_bytes': args.trace.stat().st_size,
                                'trace_mtime_ns': args.trace.stat().st_mtime_ns,
                                'trace_processor': args.tp, 'queries': query_log}
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text+'\n', encoding='utf-8')
    if args.html:
        findings = json.loads(args.findings.read_text(encoding='utf-8')) if args.findings else None
        args.html.parent.mkdir(parents=True, exist_ok=True)
        args.html.write_text(render_html(result, findings), encoding='utf-8')
    print(text)


if __name__ == '__main__':
    try:
        main()
    except (OSError, subprocess.CalledProcessError) as error:
        print(str(error), file=sys.stderr)
        if isinstance(error, subprocess.CalledProcessError):
            print(error.stderr.decode('utf-8', errors='replace'), file=sys.stderr)
        sys.exit(1)
