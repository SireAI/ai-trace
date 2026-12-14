#!/usr/bin/env python3
"""Heap composition and evidence-based retention candidates; Python 3.7+."""
import argparse
from collections import deque
import json
from pathlib import Path
import sys

from perfetto_client import Client, default_tp, literal


def number(value):
    return int(value) if value is not None else 0


def category(name, package=None):
    if name.endswith('[]') or name.startswith('['):
        return 'arrays'
    if name == 'java.lang.String':
        return 'strings'
    if name.startswith(('java.util.', 'android.util.')):
        return 'collections'
    if package and (name == package or name.startswith(package + '.')):
        return 'application'
    if name.startswith(('android.', 'com.android.', 'androidx.')):
        return 'android'
    if name.startswith(('java.', 'javax.', 'kotlin.', 'dalvik.', 'libcore.')):
        return 'runtime'
    return 'other'


def is_subclass(type_id, target, classes):
    seen = set()
    while type_id in classes and type_id not in seen:
        seen.add(type_id)
        row = classes[type_id]
        if row['name'] == target:
            return True
        type_id = row.get('superclass_id')
    return False


def reference_path(target, incoming, root, max_nodes=5000, max_depth=64):
    """Reverse BFS over actual strong reference edges, never dominator edges."""
    queue = deque([(target, 0)])
    visited = {target}
    next_edge = {}
    truncated = False
    while queue:
        current, depth = queue.popleft()
        root_type = root(current)
        if root_type:
            edges = []
            while current != target:
                edge = next_edge[current]
                edges.append(edge)
                current = edge['owned_id']
            return {'status': 'found', 'root_type': root_type, 'edges': edges,
                    'visited_nodes': len(visited)}
        if depth >= max_depth:
            truncated = True
            continue
        edges, incomplete = incoming(current, max_nodes + 1)
        truncated = truncated or incomplete
        for edge in edges:
            owner = edge['owner_id']
            if owner in visited:
                continue
            if len(visited) >= max_nodes:
                truncated = True
                continue
            visited.add(owner)
            next_edge[owner] = edge
            queue.append((owner, depth + 1))
    return {'status': 'budget_exhausted' if truncated else 'no_recorded_strong_path',
            'edges': [], 'visited_nodes': len(visited)}


def select_snapshot(snapshots, package=None, upid=None, ts=None):
    matches = [s for s in snapshots if
               (package is None or s.get('process_name') == package) and
               (upid is None or number(s['upid']) == upid) and
               (ts is None or number(s['graph_sample_ts']) == ts)]
    if len(matches) != 1:
        return None
    return matches[0]


def analyze(client, package=None, upid=None, ts=None, top=12, max_nodes=5000,
            max_depth=64, object_ids=()):
    snapshots = client.query('''SELECT o.upid,p.pid,p.name AS process_name,
      o.graph_sample_ts,COUNT(*) AS object_count,SUM(o.self_size) AS java_bytes
      FROM heap_graph_object o LEFT JOIN process p ON p.id=o.upid
      GROUP BY o.upid,o.graph_sample_ts ORDER BY o.upid,o.graph_sample_ts''')
    selected = select_snapshot(snapshots, package, upid, ts)
    result = {'schema_version': 1, 'source': client.trace, 'snapshots': snapshots,
              'status': 'no_heap_graph' if not snapshots else 'selection_required',
              'measurement_policy': {'composition': 'exclusive shallow bytes by class',
                'retained': 'dominator subtree; nested rows must not be summed',
                'leaks': 'reachable does not imply leaking; only tested rules are evaluated',
                'category_version': 1}, 'queries': client.log}
    if selected is None:
        return result
    result['snapshot'] = selected
    u, t = number(selected['upid']), number(selected['graph_sample_ts'])
    scope = 'o.upid=%d AND o.graph_sample_ts=%d' % (u, t)
    objects_columns = client.columns('heap_graph_object')
    classes_columns = client.columns('heap_graph_class')
    native = 'COALESCE(o.native_size,0)' if 'native_size' in objects_columns else '0'
    name = 'COALESCE(c.deobfuscated_name,c.name)' if 'deobfuscated_name' in classes_columns else 'c.name'
    stats = client.query("SELECT name,idx,severity,value FROM stats WHERE value>0 AND (name GLOB 'heap_graph*' OR name GLOB 'hprof*')")
    errors = [s for s in stats if s.get('severity') in ('error', 'data_loss')]
    all_errors = client.query("SELECT name,idx,severity,value FROM stats WHERE value>0 AND severity IN ('error','data_loss')")
    for row in all_errors:
        if row not in errors: errors.append(row)
    result['quality'] = {'stats': stats, 'graph_integrity': 'errors_recorded' if errors else 'no_reported_graph_errors',
                         'all_errors': all_errors, 'scope': 'stats may cover other dumps in the same file'}
    result['capabilities'] = {'native_size': 'native_size' in objects_columns,
                               'primitive_fields': False, 'allocation_stacks': False}
    totals = client.query('''SELECT COUNT(*) AS objects,SUM(o.self_size) AS java_bytes,
      SUM(%s) AS associated_native_bytes,SUM(CASE WHEN o.reachable THEN o.self_size ELSE 0 END) AS reachable_java_bytes,
      SUM(CASE WHEN o.reachable THEN %s ELSE 0 END) AS reachable_native_bytes,
      SUM(CASE WHEN o.reachable THEN 1 ELSE 0 END) AS reachable_objects
      FROM heap_graph_object o WHERE %s''' % (native, native, scope))[0]
    result['totals'] = {k: number(v) for k, v in totals.items()}
    class_rows = client.query('''SELECT o.type_id,%s AS name,c.name AS original_name,c.location,c.classloader_id,
      COUNT(*) AS instances,SUM(o.self_size) AS java_bytes,SUM(%s) AS associated_native_bytes,
      SUM(CASE WHEN o.reachable THEN o.self_size ELSE 0 END) AS reachable_java_bytes,
      SUM(CASE WHEN o.reachable THEN %s ELSE 0 END) AS reachable_native_bytes,
      SUM(CASE WHEN o.reachable THEN 1 ELSE 0 END) AS reachable_instances
      FROM heap_graph_object o JOIN heap_graph_class c ON c.id=o.type_id WHERE %s
      GROUP BY o.type_id ORDER BY java_bytes DESC,o.type_id''' % (name, native, native, scope))
    groups = {}
    for row in class_rows:
        for key in ('type_id', 'instances', 'java_bytes', 'associated_native_bytes', 'reachable_java_bytes', 'reachable_native_bytes', 'reachable_instances'):
            row[key] = number(row[key])
        row['category'] = category(row['name'], package)
        row['java_share'] = row['java_bytes'] / max(result['totals']['java_bytes'], 1)
        group = groups.setdefault(row['category'], {'name': row['category'], 'java_bytes': 0,
                                                   'associated_native_bytes': 0, 'instances': 0})
        for key in ('java_bytes', 'associated_native_bytes', 'instances'):
            group[key] += row[key]
    result['classes'] = class_rows
    result['composition'] = sorted(groups.values(), key=lambda x: -x['java_bytes'])
    result['accounting'] = {'java_error_bytes': sum(r['java_bytes'] for r in class_rows) - result['totals']['java_bytes'],
                            'objects_error': sum(r['instances'] for r in class_rows) - result['totals']['objects']}
    if any(result['accounting'].values()):
        errors.append({'name': 'composition_accounting_mismatch'})
        result['quality']['graph_integrity'] = 'accounting_mismatch'
    client.query('INCLUDE PERFETTO MODULE android.memory.heap_graph.dominator_tree; INCLUDE PERFETTO MODULE android.memory.heap_graph.excluded_refs; SELECT 1 AS loaded')
    retained = client.query('''SELECT o.id,o.type_id,%s AS class_name,o.root_type,
      o.self_size,d.idom_id,d.dominated_size_bytes AS retained_java_bytes,
      d.dominated_native_size_bytes AS retained_native_bytes,d.dominated_obj_count AS retained_objects
      FROM heap_graph_object o JOIN heap_graph_class c ON c.id=o.type_id
      JOIN heap_graph_dominator_tree d ON d.id=o.id WHERE %s
      ORDER BY d.dominated_size_bytes+COALESCE(d.dominated_native_size_bytes,0) DESC,o.id LIMIT %d''' % (name, scope, top))
    result['retainers'] = retained
    for row in retained:
        for key in ('id', 'type_id', 'self_size', 'idom_id', 'retained_java_bytes', 'retained_native_bytes', 'retained_objects'):
            row[key] = number(row[key]) if row[key] is not None else None
        row['retained_recorded_bytes'] = row['retained_java_bytes'] + number(row['retained_native_bytes'])
    classes = {number(r['id']): {'name': r['name'], 'superclass_id': number(r['superclass_id']) if r['superclass_id'] is not None else None}
               for r in client.query('SELECT id,name,superclass_id FROM heap_graph_class')}
    activity_types = [i for i in classes if is_subclass(i, 'android.app.Activity', classes)]
    result['activities'] = client.query('''SELECT %s AS name,COUNT(*) AS instances,
      SUM(CASE WHEN o.reachable THEN 1 ELSE 0 END) AS reachable,
      SUM(CASE WHEN NOT o.reachable THEN 1 ELSE 0 END) AS unreachable
      FROM heap_graph_object o JOIN heap_graph_class c ON c.id=o.type_id
      WHERE %s AND o.type_id IN (%s) GROUP BY %s ORDER BY reachable DESC,name''' %
      (name, scope, ','.join(map(str, activity_types)) or '-1', name))
    primitive_columns = client.columns('heap_graph_primitive')
    data_columns = client.columns('heap_graph_object_data')
    lifecycle = []
    if activity_types and 'object_data_id' in objects_columns and {'bool_value', 'field_set_id'} <= primitive_columns and 'field_set_id' in data_columns:
        lifecycle = client.query('''SELECT o.id,o.type_id,%s AS class_name,p.field_name,p.bool_value
          FROM heap_graph_object o JOIN heap_graph_class c ON c.id=o.type_id
          JOIN heap_graph_dominator_tree d ON d.id=o.id
          JOIN heap_graph_object_data data ON data.id=o.object_data_id
          JOIN heap_graph_primitive p ON p.field_set_id=data.field_set_id
          WHERE %s AND o.reachable=1 AND o.type_id IN (%s)
          AND p.field_name='android.app.Activity.mDestroyed'
          ORDER BY d.dominated_size_bytes+COALESCE(d.dominated_native_size_bytes,0) DESC,o.id''' % (name, scope, ','.join(map(str, activity_types))))
    primitive_lifecycle = list(lifecycle)
    tested_activities = len(lifecycle)
    lifecycle = [row for row in lifecycle if number(row['bool_value']) == 1]
    primitive_count = client.query('SELECT COUNT(*) AS n FROM heap_graph_primitive')[0]
    result['capabilities']['primitive_fields'] = number(primitive_count['n']) > 0
    result['rules'] = [{'id': 'destroyed_activity', 'status': 'evaluated' if tested_activities else 'unavailable_field_values',
                         'tested_instances': tested_activities, 'matches': len(lifecycle),
                         'requirement': 'Activity subclass, reachable, android.app.Activity.mDestroyed=true'}]
    candidates = {i: {'object_id': i, 'reason': 'user_selected', 'status': 'retention_only'} for i in object_ids}
    for row in lifecycle:
        candidates[number(row['id'])] = {'object_id': number(row['id']), 'class_name': row['class_name'],
             'reason': 'destroyed_activity', 'lifecycle_evidence': {'field': row['field_name'], 'value': True},
             'status': 'lifecycle_violation_candidate'}
    for row in retained:
        i = number(row['id'])
        candidates.setdefault(i, {'object_id': i, 'class_name': row['class_name'],
                                  'reason': 'large_retainer', 'status': 'retention_only'})
    # Bound expensive path analysis independently of complete lifecycle candidate counts.
    result['candidate_count'] = len(candidates)
    result['lifecycle_match_count'] = len(lifecycle)
    result['lifecycle_matches'] = lifecycle
    result['path_budget'] = {'max_candidates': top, 'max_nodes_per_candidate': max_nodes, 'max_depth': max_depth}
    client.query('''INCLUDE PERFETTO MODULE graphs.search;
      CREATE PERFETTO TABLE memory_strong_bfs AS
      SELECT * FROM graph_reachable_bfs!((
        SELECT r.owner_id AS source_node_id,r.owned_id AS dest_node_id
        FROM heap_graph_reference r JOIN heap_graph_object o ON o.id=r.owner_id
        WHERE %s AND o.reachable=1 AND r.owned_id IS NOT NULL
        AND r.id NOT IN (SELECT id FROM _excluded_refs)
      ),(SELECT o.id AS node_id FROM heap_graph_object o WHERE %s AND o.root_type IS NOT NULL));
      SELECT COUNT(*) AS reachable_nodes FROM memory_strong_bfs''' % (scope, scope))
    cache, incoming_cache = {}, {}
    def node(i):
        if i not in cache:
            rows = client.query('''SELECT o.id,%s AS class_name,o.root_type,o.reachable,
              o.self_size,d.dominated_size_bytes AS retained_java_bytes,
              d.dominated_native_size_bytes AS retained_native_bytes
              FROM heap_graph_object o JOIN heap_graph_class c ON c.id=o.type_id
              LEFT JOIN heap_graph_dominator_tree d ON d.id=o.id
              WHERE %s AND o.id=%d''' % (name, scope, i))
            cache[i] = rows[0] if rows else None
        return cache[i]
    def root(i):
        row = node(i)
        return row.get('root_type') if row else None
    def incoming(i, limit):
        if i not in incoming_cache:
            rows = client.query('''SELECT r.id,r.owner_id,r.owned_id,
              COALESCE(r.deobfuscated_field_name,r.field_name,'[unnamed]') AS field_name
              FROM heap_graph_reference r JOIN heap_graph_object o ON o.id=r.owner_id
              WHERE %s AND o.reachable=1 AND r.owned_id=%d
              AND r.id NOT IN (SELECT id FROM _excluded_refs)
              ORDER BY r.owner_id,r.id LIMIT %d''' % (scope, i, limit))
            incoming_cache[i] = [{k: number(v) if k in ('id', 'owner_id', 'owned_id') else v
                                  for k, v in r.items()} for r in rows]
        rows = incoming_cache[i]
        return rows[:max_nodes], len(rows) > max_nodes
    def shortest_recorded_path(target):
        # Build one scoped strong-reference BFS tree; importer root_distance
        # can be unset (-1) in real Heap Graphs.
        current, reverse = target, []
        for unused in range(max_depth + 1):
            root_type = root(current)
            if root_type:
                return {'status': 'found', 'root_type': root_type,
                        'edges': list(reversed(reverse)), 'visited_nodes': len(reverse) + 1,
                        'method': 'scoped_strong_reference_bfs_tree'}
            rows = client.query('''SELECT r.id,r.owner_id,r.owned_id,
              COALESCE(r.deobfuscated_field_name,r.field_name,'[unnamed]') AS field_name
              FROM heap_graph_reference r JOIN heap_graph_object o ON o.id=r.owner_id
              JOIN memory_strong_bfs b ON b.node_id=r.owned_id AND b.parent_node_id=r.owner_id
              WHERE %s AND o.reachable=1 AND r.owned_id=%d
              AND r.id NOT IN (SELECT id FROM _excluded_refs)
              ORDER BY r.owner_id,r.id LIMIT 1''' % (scope, current))
            if not rows:
                return None
            edge = {k: number(v) if k in ('id', 'owner_id', 'owned_id') else v for k, v in rows[0].items()}
            reverse.append(edge)
            current = edge['owner_id']
        return None
    reports = []
    for candidate in list(candidates.values())[:top]:
        target = node(candidate['object_id'])
        if target is None:
            candidate['status'] = 'object_not_in_selected_snapshot'
            reports.append(candidate)
            continue
        candidate['object'] = target
        candidate['class_name'] = target['class_name']
        candidate['path'] = shortest_recorded_path(candidate['object_id']) or reference_path(candidate['object_id'], incoming, root, max_nodes, max_depth)
        if candidate['path']['status'] == 'found':
            for edge in candidate['path']['edges']:
                edge['owner_class'] = node(edge['owner_id'])['class_name']
                edge['owned_class'] = node(edge['owned_id'])['class_name']
            if candidate['reason'] == 'destroyed_activity' and not errors:
                candidate['status'] = 'suspected_leak'
        if errors:
            candidate['status'] = 'graph_incomplete_candidate'
        reports.append(candidate)
    result['candidates'] = reports
    groups = {}
    for candidate in reports:
        if candidate['reason'] != 'destroyed_activity' or candidate.get('path', {}).get('status') != 'found':
            continue
        signature = candidate['path']['root_type'] + '|' + '|'.join(
            edge['owner_class'] + '.' + edge['field_name'] + '->' + edge['owned_class']
            for edge in candidate['path']['edges'])
        group = groups.setdefault(signature, {'signature': signature, 'object_ids': [],
                                               'retained_sum_bytes': None,
                                               'size_policy': 'not summed: nested/shared sets require deduplication'})
        group['object_ids'].append(candidate['object_id'])
    result['leak_groups'] = list(groups.values())
    result['status'] = 'partial' if errors else 'ok'
    result['leak_summary'] = {'suspected_leaks': sum(c['status'] == 'suspected_leak' for c in reports),
                               'conclusion': 'rule_based_candidates_require_lifecycle_review',
                               'coverage': 'bounded candidate paths; no universal leak-free verdict'}
    from leak_detection import detect
    result['leak_detection'] = detect(client, u, t, activity_types, primitive_lifecycle, errors)
    # Keep legacy bounded triage results explicitly separate from the full census.
    result['legacy_leak_summary'] = result['leak_summary']
    result['legacy_leak_groups'] = result['leak_groups']
    detection = result['leak_detection']
    result['leak_summary'] = {k: detection[k] for k in
        ('studied_count', 'assessed_count', 'leak_count', 'non_match_count', 'unassessed_count', 'type_count', 'complete')}
    result['leak_summary']['scope'] = detection['scope']
    all_groups = {}
    for leak in detection['leaks']:
        path = leak['path']
        signature = path['root_type']+'|'+leak['class_name']+'|'+ '|'.join(
            e['owner_class']+'.'+e['field_name']+'->'+e['owned_class'] for e in path['edges'])
        group = all_groups.setdefault(signature, {'signature': signature, 'class_name': leak['class_name'],
            'object_ids': [], 'size_policy': 'not summed: nested/shared sets require deduplication'})
        group['object_ids'].append(leak['object_id'])
    result['leak_groups'] = list(all_groups.values())
    result['queries'] = client.log
    return result


def resolve_input(source):
    source = Path(source).expanduser().resolve()
    if source.is_dir():
        manifest = source / 'manifest.json'
        data = json.loads(manifest.read_text(encoding='utf-8')) if manifest.is_file() else None
        return source / 'heap.pftrace', data, source / 'trace.pftrace'
    return source, None, None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('heap', type=Path)
    parser.add_argument('--package')
    parser.add_argument('--upid', type=int)
    parser.add_argument('--snapshot-ts', type=int)
    parser.add_argument('--list', action='store_true')
    parser.add_argument('--object-id', type=int, action='append', default=[])
    parser.add_argument('--top', type=int, default=12)
    parser.add_argument('--max-path-nodes', type=int, default=5000)
    parser.add_argument('--max-path-depth', type=int, default=64)
    parser.add_argument('--tp', default=default_tp())
    parser.add_argument('--output', type=Path, default=Path('analysis/memory.json'))
    parser.add_argument('--html', type=Path)
    parser.add_argument('--findings', type=Path)
    args = parser.parse_args()
    if min(args.top, args.max_path_nodes, args.max_path_depth) < 1:
        parser.error('Budgets must be positive')
    source, manifest, context = resolve_input(args.heap)
    if not source.is_file():
        parser.error('Heap file does not exist: ' + str(source))
    with Client(source, args.tp) as client:
        if args.list:
            rows = client.query('SELECT upid,graph_sample_ts,COUNT(*) AS objects FROM heap_graph_object GROUP BY upid,graph_sample_ts')
            print(json.dumps(rows, indent=2));return
        data = analyze(client, args.package, args.upid, args.snapshot_ts, args.top,
                       args.max_path_nodes, args.max_path_depth, args.object_id)
    data['capture_manifest'] = manifest
    data['context_trace'] = str(context) if context and context.is_file() else None
    data['context_association'] = ('identity_checked_sequential_capture' if manifest and
        manifest.get('heap', {}).get('status') == 'ok' and manifest.get('heap', {}).get('same_process') is True and
        manifest.get('trace', {}).get('status') == 'ok' else 'not_verified')
    data['findings'] = json.loads(args.findings.read_text(encoding='utf-8')) if args.findings else None
    html_path = args.html or args.output.with_suffix('.html')
    protected = {source}
    if args.findings:
        protected.add(args.findings.resolve())
    if args.output.resolve() == html_path.resolve() or protected.intersection({args.output.resolve(), html_path.resolve()}):
        parser.error('Input, JSON and HTML paths must differ')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    from render_memory import render
    html_path.parent.mkdir(parents=True, exist_ok=True)
    html_path.write_text(render(data), encoding='utf-8')
    print(json.dumps({'status': data['status'], 'json': str(args.output), 'html': str(html_path)}, ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError) as error:
        print('ERROR: ' + str(error), file=sys.stderr)
        sys.exit(1)
