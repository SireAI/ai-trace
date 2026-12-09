"""Exact interval accounting for startup comparisons, including legacy detailed JSON."""
from collections import defaultdict


def boundary(s, key):
    return s.get(key, s.get('boundary_evidence', {}).get(key))


def select(data, startup_id=None, package=None):
    if package and data.get('package') != package:
        raise ValueError('Measurement package does not match selector')
    rows = data.get('startups', [])
    if startup_id is not None:
        rows = [s for s in rows if s.get('startup_id') == startup_id]
    if len(rows) != 1:
        raise ValueError('Select one startup per side with --before-id / --after-id; available: ' +
                         str([s.get('startup_id') for s in data.get('startups', [])]))
    s = rows[0]
    if s.get('status') != 'confirmed':
        raise ValueError('Selected startup boundaries are not confirmed: ' + str(s.get('reason')))
    start, first = boundary(s, 'start_ts_ns'), boundary(s, 'presentation_ts_ns')
    if start is None or first is None or first <= start:
        raise ValueError('Detailed nanosecond startup boundaries are required')
    expected = {'start_boundary': 'framework_process_start_request',
                'end_boundary': 'surfaceflinger_frame_timeline_presentation'}
    for key, value in expected.items():
        if s.get(key) is not None and s[key] != value:
            raise ValueError('Incompatible startup boundary definition: '+key)
    b = s.get('breakdown', {})
    if b.get('status') != 'analyzed' or not {'raw_main_states', 'raw_main_slices', 'all_running_threads'} <= set(b):
        raise ValueError('Detailed raw states/slices required; rerun --breakdown --details')
    if b.get('window_start_ns') != start or b.get('window_end_ns') != first:
        raise ValueError('First-frame breakdown does not match boundary interval')
    return s


def account(b, start, end):
    """Partition using raw states and deepest active slice; never diff rounded Top 10."""
    if end < start or start < b['window_start_ns'] or end > b['window_end_ns']:
        raise ValueError('Requested interval is outside measured raw coverage')
    events = defaultdict(list)
    events[start]; events[end]
    for kind, rows in (('state', b['raw_main_states']), ('slice', b['raw_main_slices'])):
        for r in rows:
            ts, dur = int(r['ts']), int(r['dur'])
            lo, hi = max(start, ts), min(end, end if dur == -1 else ts + dur)
            if hi > lo:
                events[lo].append((kind, str(r['id']), r))
                events[hi].append((kind, str(r['id']), None))
    active = {'state': {}, 'slice': {}}
    states, ops, waits = defaultdict(int), {}, {}
    timeline, points = [], sorted(events)
    for i, lo in enumerate(points[:-1]):
        for kind, key, row in events[lo]:
            if row is None:
                active[kind].pop(key, None)
            else:
                active[kind][key] = row
        hi = points[i+1]; ns = hi-lo
        ss = list(active['state'].values())
        state = ss[0]['state'] if len(ss) == 1 else 'Unknown' if not ss else 'Conflicting states'
        stack = list(active['slice'].values())
        owner = max(stack, key=lambda r: (int(r['depth']), int(r['ts']), int(r['id']))) if stack else None
        name = owner['name'] if owner else '[uninstrumented]'
        states[state] += ns
        if timeline and timeline[-1]['state'] == state:
            timeline[-1]['end_ns'] = hi
        else:
            timeline.append({'state': state, 'start_ns': lo, 'end_ns': hi})
        if state == 'Running':
            op = ops.setdefault(name, {'name': name, 'ns': 0, 'slice_ids': set()})
            op['ns'] += ns
            if owner: op['slice_ids'].add(int(owner['id']))
        else:
            key = (state, name)
            w = waits.setdefault(key, {'name': name, 'state': state, 'ns': 0, 'state_ids': set(),
                                       'longest_ns': 0, 'segments': []})
            w['ns'] += ns
            state_id = int(ss[0]['id']) if len(ss) == 1 else None
            if state_id is not None: w['state_ids'].add(state_id)
            last = w['segments'][-1] if w['segments'] else None
            if last and last['end_ns'] == lo and last['state_id'] == state_id:
                last['end_ns'] = hi
            else:
                last = {'state_id': state_id, 'start_ns': lo, 'end_ns': hi}
                w['segments'].append(last)
            w['longest_ns'] = max(w['longest_ns'], last['end_ns']-last['start_ns'])
    for r in ops.values():
        r['count'] = len(r['slice_ids']); r['slice_ids'] = sorted(r['slice_ids'])
    for r in waits.values():
        r['count'] = len(r['state_ids']); r['state_ids'] = sorted(r['state_ids'])
    return {'start_ns': start, 'end_ns': end, 'duration_ns': end-start,
            'states': [{'name': k, 'ns': v} for k, v in states.items()],
            'running': list(ops.values()), 'waits': list(waits.values()), 'timeline': timeline,
            'accounting_error_ns': sum(states.values())-(end-start),
            'running_accounting_error_ns': sum(r['ns'] for r in ops.values())-states.get('Running', 0)}


def thread_rows(b, previous=None):
    """Subtract same-trace UTIDs only for first-frame→full interval; then aggregate by name."""
    prior = {r['utid']: r['cpu_ns'] for r in (previous or {}).get('all_running_threads', [])}
    current = {r['utid']: r['cpu_ns'] for r in b.get('all_running_threads', [])}
    if any(current.get(k, 0) < v for k, v in prior.items()):
        raise ValueError('Thread CPU coverage disagrees between first-frame and fully-drawn')
    grouped = {}
    for t in b.get('all_running_threads', []):
        if t['is_main_thread']: continue
        ns = t['cpu_ns']-prior.get(t['utid'], 0)
        if ns < 0: raise ValueError('Negative after-first-frame thread CPU; incompatible breakdowns')
        if ns == 0: continue
        name = t.get('name') or '[unnamed]'
        r = grouped.setdefault(name, {'name': name, 'ns': 0, 'count': 0, 'utids': []})
        r['ns'] += ns; r['count'] += 1; r['utids'].append(t['utid'])
    return list(grouped.values())


def intervals(s):
    start, first = boundary(s, 'start_ts_ns'), boundary(s, 'presentation_ts_ns')
    b = s['breakdown']
    out = {'first_frame': account(b, start, first)}
    out['first_frame']['threads'] = thread_rows(b)
    out['first_frame']['sched_main_cpu_ns'] = sum(t['cpu_ns'] for t in b['all_running_threads'] if t['is_main_thread'])
    f = s.get('fulldrawn', {})
    if f.get('status') == 'confirmed':
        end = f.get('end_ts_ns'); full = f.get('breakdown', {})
        if end is None or end < first or f.get('start_ts_ns') != start:
            raise ValueError('Invalid fully-drawn boundaries')
        if full.get('status') != 'analyzed' or full.get('window_start_ns') != start or full.get('window_end_ns') != end:
            raise ValueError('Fully-drawn breakdown does not match boundary interval')
        out['after_first_frame'] = account(full, first, end)
        out['fulldrawn'] = account(full, start, end)
        out['after_first_frame']['threads'] = thread_rows(full, b)
        out['fulldrawn']['threads'] = thread_rows(full)
        full_main = sum(t['cpu_ns'] for t in full['all_running_threads'] if t['is_main_thread'])
        out['fulldrawn']['sched_main_cpu_ns'] = full_main
        out['after_first_frame']['sched_main_cpu_ns'] = full_main-out['first_frame']['sched_main_cpu_ns']
        # Compare redundant raw measurements rather than silently mixing incompatible versions.
        check = account(full, start, first)
        for key in ('states', 'running'):
            a = {r['name']: r['ns'] for r in out['first_frame'][key]}
            c = {r['name']: r['ns'] for r in check[key]}
            if a != c: raise ValueError('First-frame and fully-drawn raw measurements disagree')
    return out


def compare(a, b, keys=('name',)):
    left = {tuple(r[k] for k in keys): r for r in a}
    right = {tuple(r[k] for k in keys): r for r in b}
    rows = []
    for key in sorted(set(left) | set(right)):
        x, y = left.get(key, {'ns': 0, 'count': 0}), right.get(key, {'ns': 0, 'count': 0})
        rows.append(dict(zip(keys, key), before=x, after=y, delta_ns=y['ns']-x['ns'],
                         delta_pct=100*(y['ns']-x['ns'])/x['ns'] if x['ns'] else None,
                         delta_count=y.get('count', 0)-x.get('count', 0),
                         change='added' if key not in left else 'removed' if key not in right else 'matched'))
    return sorted(rows, key=lambda r: -abs(r['delta_ns']))


def build(before, after):
    out = {}
    for key in ('first_frame', 'after_first_frame', 'fulldrawn'):
        if key not in before or key not in after:
            out[key] = {'status': 'unavailable', 'reason': 'missing_confirmed_fulldrawn_on_one_or_both_sides'}
            continue
        a, b = before[key], after[key]
        states = compare(a['states'], b['states'])
        delta = b['duration_ns']-a['duration_ns']
        out[key] = {'status': 'compared', 'before': a, 'after': b, 'delta_ns': delta,
                    'delta_pct': 100*delta/a['duration_ns'] if a['duration_ns'] else None,
                    'states': states, 'running': compare(a['running'], b['running']),
                    'waits': compare(a['waits'], b['waits'], ('state', 'name')),
                    'threads': compare(a['threads'], b['threads']),
                    'accounting_error_ns': sum(r['delta_ns'] for r in states)-delta}
    return out
