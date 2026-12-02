"""Disjoint wall-time accounting and slice/state attribution for one startup."""
from collections import defaultdict


def number(value):
    return None if value in (None, '', '[NULL]') else int(value)


def phase(name):
    if name == 'app.onCreate':
        return 'application_on_create'
    if name == 'bindApplication':
        return 'bind_application'
    if name.startswith('activityStart') or name.startswith('activityResume'):
        return 'activity_lifecycle'
    if name.startswith(('Choreographer#doFrame', 'draw-VRI', 'performTraversals')):
        return 'ui_frame'
    return None


def analyze(query, upid, start, end, dependencies=True):
    total = end-start
    main = query(f'SELECT utid,tid,start_ts FROM thread WHERE upid={upid} AND is_main_thread=1;')
    if len(main) != 1:
        return {'status': 'unknown', 'reason': 'main_thread_missing_or_ambiguous'}
    utid = int(main[0]['utid'])
    states = query(f'''SELECT s.id,s.ts,s.dur,s.state,s.blocked_function,s.io_wait,
        s.waker_utid,w.name AS waker_name,w.upid AS waker_upid
      FROM thread_state s LEFT JOIN thread w ON w.utid=s.waker_utid
      WHERE s.utid={utid} AND s.ts<{end}
        AND (s.dur=-1 OR s.ts+s.dur>{start}) ORDER BY s.ts;''')
    slices = query(f'''SELECT s.id,s.name,s.ts,s.dur,s.depth FROM slice s
      JOIN thread_track tt ON tt.id=s.track_id WHERE tt.utid={utid}
        AND s.ts<{end} AND (s.dur=-1 OR s.ts+s.dur>{start}) ORDER BY s.ts;''')
    cpu = query(f'''SELECT t.utid,t.tid,t.name,t.is_main_thread,
        SUM(MIN(s.ts+s.dur,{end})-MAX(s.ts,{start})) AS cpu_ns
      FROM sched s JOIN thread t USING(utid)
      WHERE t.upid={upid} AND s.dur>0 AND s.ts<{end} AND s.ts+s.dur>{start}
      GROUP BY t.utid ORDER BY cpu_ns DESC;''')

    # Split at every state/slice boundary. Each segment has exactly one state,
    # one semantic phase and one deepest instrumented owner: no nested double count.
    events = defaultdict(list)
    events[start]; events[end]
    for kind, rows in [('state', states), ('slice', slices)]:
        for row in rows:
            lo = max(start, int(row['ts']))
            dur = int(row['dur'])
            hi = min(end, end if dur == -1 else int(row['ts'])+dur)
            if hi > lo:
                events[lo].append((kind, row['id'], row))
                events[hi].append((kind, row['id'], None))
    active = {'state': {}, 'slice': {}}
    composition = defaultdict(int)
    phases = defaultdict(lambda: defaultdict(int))
    owners = defaultdict(lambda: defaultdict(int))
    timeline = []
    points = sorted(events)
    for index, lo in enumerate(points[:-1]):
        for kind, key, row in events[lo]:
            if row is None:
                active[kind].pop(key, None)
            else:
                active[kind][key] = row
        duration = points[index+1]-lo
        ss = list(active['state'].values())
        state = ss[0]['state'] if len(ss) == 1 else ('Unknown' if not ss else 'Conflicting states')
        stack = sorted(active['slice'].values(), key=lambda s: (int(s['depth']), int(s['ts'])), reverse=True)
        stage = next((phase(s['name']) for s in stack if phase(s['name'])), 'other_or_uninstrumented')
        owner = stack[0]['name'] if stack else '[uninstrumented]'
        composition[state] += duration
        phases[stage][state] += duration
        owners[owner][state] += duration
        if timeline and timeline[-1]['state'] == state and timeline[-1]['phase'] == stage:
            timeline[-1]['end_ns'] = points[index+1]
        else:
            timeline.append({'start_ns': lo, 'end_ns': points[index+1],
                             'state': state, 'phase': stage})

    def ms(ns):
        return round(ns/1e6, 3)

    def state_rows(values):
        return [{'state': key, 'ms': ms(ns), 'pct_of_startup': round(ns*100/total, 2)}
                for key, ns in sorted(values.items(), key=lambda x: -x[1])]

    waits, runnable = [], []
    for s in states:
        if s['state'] == 'Running':
            continue
        lo = max(start, int(s['ts']))
        hi = min(end, end if int(s['dur']) == -1 else int(s['ts'])+int(s['dur']))
        if hi <= lo:
            continue
        covering = [r for r in slices if int(r['ts']) <= lo and
                    (int(r['dur']) == -1 or int(r['ts'])+int(r['dur']) >= hi)]
        owner = max(covering, key=lambda r: int(r['depth']))['name'] if covering else None
        entry = {'state': s['state'], 'duration_ms': ms(hi-lo), 'start_ts_ns': lo,
                      'state_id': int(s['id']), 'enclosing_slice': owner,
                      'end_ts_ns': hi, 'duration_ns': hi-lo,
                      'blocked_function': None if s['blocked_function']=='[NULL]' else s['blocked_function'],
                      'io_wait': number(s['io_wait']), 'waker_utid': number(s['waker_utid']),
                      'waker_name': None if s['waker_name']=='[NULL]' else s['waker_name']}
        (runnable if s['state'] in ('R', 'R+') else waits).append(entry)
    process_cpu = sum(int(r['cpu_ns']) for r in cpu)
    main_cpu = sum(int(r['cpu_ns']) for r in cpu if r['is_main_thread']=='1')
    thread_start = number(main[0]['start_ts'])
    thread_rows = [{'utid': int(r['utid']), 'tid': int(r['tid']), 'name': r['name'],
                    'is_main_thread': r['is_main_thread'] == '1',
                    'cpu_ns': int(r['cpu_ns']), 'cpu_ms': ms(int(r['cpu_ns'])),
                    'pct_of_startup': round(int(r['cpu_ns'])*100/total, 2)} for r in cpu]
    result = {
        'measurement_contract': {
            'version': 1, 'unit': 'nanoseconds; display milliseconds rounded to 3 decimals',
            'state_percentage_denominator': 'startup wall interval',
            'operation_percentage_denominator': 'main-thread Running',
            'state_context_percentage_denominator': 'that main-thread state total',
            'other_thread_percentage_denominator': 'startup wall interval',
            'context_policy': 'deepest slice fully containing the state segment; context is not cause',
            'cpu_policy': 'deepest active slice exclusive Running; cumulative across threads',
            'source_tables': ['thread_state','sched','slice','thread_track','thread','process']},
        'status': 'analyzed', 'main_utid': utid, 'window_ms': ms(total),
        'window_start_ns': start, 'window_end_ns': end,
        'timeline': timeline, 'raw_main_states': states, 'raw_main_slices': slices,
        'all_running_threads': thread_rows,
        'main_composition': state_rows(composition),
        'coverage': {'unknown_ms': ms(composition.get('Unknown', 0)),
                     'conflicting_ms': ms(composition.get('Conflicting states', 0)),
                     'accounting_error_ns': sum(composition.values())-total,
                     'pre_thread_creation_ms': ms(max(0, min(end, thread_start)-start)) if thread_start is not None else None},
        'process_cpu_ms': ms(process_cpu), 'average_cpu_parallelism': round(process_cpu/total, 3),
        'main_sched_cpu_ms': ms(main_cpu),
        'main_running_minus_sched_ms': ms(composition.get('Running', 0)-main_cpu),
        'other_threads_cpu': [{'utid': int(r['utid']), 'name': r['name'],
                               'cpu_ms': ms(int(r['cpu_ns'])),
                               'pct_of_startup': round(int(r['cpu_ns'])*100/total, 2)}
                              for r in cpu if r['is_main_thread'] != '1'],
        'phases': [{'phase': name, 'wall_ms': ms(sum(values.values())),
                    'states': state_rows(values)} for name, values in
                   sorted(phases.items(), key=lambda x: -sum(x[1].values()))],
        'top_running_operations': [{'name': name, 'exclusive_cpu_ms': ms(values.get('Running', 0))}
                                   for name, values in sorted(owners.items(), key=lambda x: -x[1].get('Running', 0))[:10]
                                   if values.get('Running', 0)],
        'running_operations_total_ns': composition.get('Running', 0),
        'running_operations_top10_ns': sum(values.get('Running', 0) for name, values in
                                          sorted(owners.items(), key=lambda x: -x[1].get('Running', 0))[:10]),
        'top_wait_intervals': sorted(waits, key=lambda r: -r['duration_ms'])[:10],
        'top_scheduler_wait_intervals': sorted(runnable, key=lambda r: -r['duration_ms'])[:10],
        'wait_intervals': sorted(waits, key=lambda r: -r['duration_ns']),
        'scheduler_wait_intervals': sorted(runnable, key=lambda r: -r['duration_ns']),
        'investigation_candidates': [dict(r, investigation_status='unresolved')
                                    for r in sorted(waits+runnable, key=lambda r: -r['duration_ns'])
                                    if r['duration_ns'] >= 100_000_000 or r['duration_ns'] >= total*.1],
        'cause_evidence': {
            'blocked_function_available': any(s['blocked_function'] not in ('[NULL]', '') for s in states),
            'waker_available': any(number(s['waker_utid']) is not None for s in states),
            'root_cause': 'not_established_by_composition_alone'},
        'interpretation': [
            'Phase attribution uses non-overlapping main-thread instrumentation, not a complete causal startup model.',
            'S is sleeping; D is uninterruptible sleep; R/R+ is scheduler wait. State alone does not establish cause.',
            'Enclosing slices and wakers are evidence leads, not proof of the blocking dependency.',
            'Process CPU is cumulative across concurrent threads; it must not be added to wall time.',
            'Unknown includes missing history and potentially time before thread creation; only known creation timestamps separate them.'
        ]}
    if dependencies:
        from startup_dependencies import collect
        result['dependencies'] = collect(query, upid, utid, start, end, waits+runnable)
        life = {int(r['utid']):r for r in result['dependencies']['thread_lifetimes']}
        runs = {int(r['utid']):r for r in result['dependencies']['thread_run_ranges']}
        for row in thread_rows:
            row['lifetime'] = life.get(row['utid'])
            row['run_range'] = runs.get(row['utid'])
    return result
