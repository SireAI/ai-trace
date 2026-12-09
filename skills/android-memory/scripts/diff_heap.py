#!/usr/bin/env python3
"""Compare two explicitly selected Android heaps; no cross-dump object identity."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys

from analyze_heap import resolve_input
from perfetto_client import Client, default_tp

METRICS = ('instances', 'java_bytes', 'native_bytes', 'total_bytes')


def load_mapping(path):
    result = {}
    if path:
        for line in Path(path).read_text(encoding='utf-8').splitlines():
            match = re.fullmatch(r'(\S+) -> (\S+):', line)
            if match:
                result[match.group(2)] = match.group(1)
        if not result:
            raise ValueError('No class mappings found: ' + str(path))
    return result


def normalize(name, mapping):
    if name.startswith('java.lang.Class<') and name.endswith('>'):
        return 'java.lang.Class<' + normalize(name[16:-1], mapping) + '>'
    suffix = ''
    while name.endswith('[]'):
        name, suffix = name[:-2], suffix + '[]'
    return mapping.get(name, name) + suffix


def empty():
    return {k: 0 for k in METRICS}


def compare_classes(before, after):
    def keyed(rows):
        return {r['name']: r for r in rows}
    a, b = keyed(before), keyed(after)
    rows = []
    for name in sorted(set(a) | set(b)):
        left, right = a.get(name, empty()), b.get(name, empty())
        delta = {m: right[m] - left[m] for m in METRICS}
        rows.append({'name': name, 'before': left, 'after': right, 'delta': delta,
          'change': 'added' if name not in a else 'removed' if name not in b else 'matched',
          'total_percent': delta['total_bytes'] / left['total_bytes'] * 100 if left['total_bytes'] else None,
          'average_before': left['total_bytes'] / left['instances'] if left['instances'] else None,
          'average_after': right['total_bytes'] / right['instances'] if right['instances'] else None})
    return sorted(rows, key=lambda r: (-abs(r['delta']['total_bytes']), r['name']))


def collect(client, package=None, upid=None, ts=None, mapping=None, label=None):
    mapping = mapping or {}
    snapshots = client.query('''SELECT o.upid,o.graph_sample_ts,p.pid,p.name AS process_name,
      COUNT(*) AS objects FROM heap_graph_object o LEFT JOIN process p ON p.id=o.upid
      GROUP BY o.upid,o.graph_sample_ts ORDER BY o.upid,o.graph_sample_ts''')
    choices = [s for s in snapshots if (upid is None or int(s['upid']) == upid) and
               (ts is None or int(s['graph_sample_ts']) == ts) and
               (package is None or s['process_name'] == package)]
    if len(choices) != 1:
        raise ValueError('Select one snapshot with side-specific --upid / --ts; available: ' + json.dumps(snapshots))
    chosen = choices[0]
    u, t = int(chosen['upid']), int(chosen['graph_sample_ts'])
    scope = 'o.upid=%d AND o.graph_sample_ts=%d' % (u, t)
    columns = client.columns('heap_graph_object')
    native = 'COALESCE(o.native_size,0)' if 'native_size' in columns else '0'
    class_columns = client.columns('heap_graph_class')
    classname = 'COALESCE(c.deobfuscated_name,c.name)' if 'deobfuscated_name' in class_columns else 'c.name'
    rows = client.query('''SELECT o.type_id,c.name AS original_name,%s AS name,
      o.reachable,COUNT(*) AS instances,SUM(o.self_size) AS java_bytes,SUM(%s) AS native_bytes
      FROM heap_graph_object o JOIN heap_graph_class c ON c.id=o.type_id WHERE %s
      GROUP BY o.type_id,o.reachable''' % (classname, native, scope))
    pools = {True: {}, False: {}}
    type_names = {}
    for row in rows:
        name = normalize(row['name'], mapping)
        type_names[int(row['type_id'])] = name
        reachable = row['reachable'] == '1'
        group = pools[reachable].setdefault(name, dict(name=name, **empty(), original_names=[], type_ids=[]))
        for metric in ('instances', 'java_bytes', 'native_bytes'):
            group[metric] += int(row[metric] or 0)
        group['total_bytes'] = group['java_bytes'] + group['native_bytes']
        if row['original_name'] not in group['original_names']:
            group['original_names'].append(row['original_name'])
        group['type_ids'].append(int(row['type_id']))
    activity_rows = client.query('''WITH RECURSIVE types(id) AS (
      SELECT id FROM heap_graph_class WHERE name='android.app.Activity'
      UNION SELECT c.id FROM heap_graph_class c JOIN types t ON c.superclass_id=t.id)
      SELECT %s AS name,o.reachable,COUNT(*) AS instances FROM heap_graph_object o
      JOIN heap_graph_class c ON c.id=o.type_id WHERE %s AND c.id IN (SELECT id FROM types)
      GROUP BY c.id,o.reachable''' % (classname, scope))
    activities = {}
    for row in activity_rows:
        name = normalize(row['name'], mapping)
        entry = activities.setdefault(name, {'name': name, 'reachable': 0, 'unreachable': 0})
        entry['reachable' if row['reachable'] == '1' else 'unreachable'] += int(row['instances'])
    stats = client.query("SELECT name,idx,severity,value FROM stats WHERE value>0 AND severity IN ('error','data_loss')")
    totals = {}
    for reachable, title in ((True, 'reachable'), (False, 'unreachable')):
        totals[title] = {m: sum(r[m] for r in pools[reachable].values()) for m in METRICS}
    result = {'source': client.trace, 'label': label, 'snapshot': chosen, 'totals': totals,
              'classes': list(pools[True].values()), 'unreachable_classes': list(pools[False].values()),
              'activities': list(activities.values()), 'native_size_available': 'native_size' in columns,
              'quality': {'errors': stats, 'status': 'partial' if stats else 'no_reported_errors'},
              'mapping_applied': bool(mapping), 'queries': client.log}
    return result, {'scope': scope, 'type_names': type_names, 'native': native, 'u': u, 'ts': t,
                    'mapping': mapping, 'class_expr': classname}


def retention_context(client, context, names, sample=2, max_depth=64):
    """Independent per-side samples; paths do not measure total class retention."""
    scope = context['scope']
    client.query('''INCLUDE PERFETTO MODULE android.memory.heap_graph.dominator_tree;
      INCLUDE PERFETTO MODULE android.memory.heap_graph.excluded_refs;
      INCLUDE PERFETTO MODULE graphs.search;
      CREATE PERFETTO TABLE diff_strong_bfs AS SELECT * FROM graph_reachable_bfs!((
        SELECT r.owner_id AS source_node_id,r.owned_id AS dest_node_id
        FROM heap_graph_reference r JOIN heap_graph_object o ON o.id=r.owner_id
        WHERE %s AND o.reachable=1 AND r.owned_id IS NOT NULL
        AND r.id NOT IN (SELECT id FROM _excluded_refs)),
        (SELECT o.id AS node_id FROM heap_graph_object o WHERE %s AND o.root_type IS NOT NULL));
      SELECT COUNT(*) AS nodes FROM diff_strong_bfs''' % (scope, scope))
    cache = {}
    def node(i):
        if i not in cache:
            row = client.query('''SELECT o.id,%s AS name,o.root_type,o.self_size,%s AS native_size,
              d.dominated_size_bytes AS retained_java,d.dominated_native_size_bytes AS retained_native
              FROM heap_graph_object o JOIN heap_graph_class c ON c.id=o.type_id
              LEFT JOIN heap_graph_dominator_tree d ON d.id=o.id WHERE %s AND o.id=%d''' %
              (context['class_expr'], context['native'], scope, i))[0]
            row['name'] = normalize(row['name'], context['mapping'])
            cache[i] = row
        return cache[i]
    output = {}
    for name in names:
        ids = [str(i) for i, n in context['type_names'].items() if n == name]
        if not ids:
            output[name] = {'instances': [], 'note': 'type_absent_on_this_side'}
            continue
        selected = client.query('''SELECT o.id FROM heap_graph_object o
          LEFT JOIN heap_graph_dominator_tree d ON d.id=o.id WHERE %s AND o.reachable=1
          AND o.type_id IN (%s) ORDER BY COALESCE(d.dominated_size_bytes,0)+
          COALESCE(d.dominated_native_size_bytes,0) DESC,o.id LIMIT %d''' % (scope, ','.join(ids), sample))
        instances = []
        for row in selected:
            target = int(row['id'])
            current, edges, visited = target, [], set()
            status, root_type = 'depth_limit', None
            while len(edges) <= max_depth:
                if current in visited:
                    status = 'unexpected_cycle'; break
                visited.add(current)
                info = node(current)
                if info['root_type']:
                    status, root_type = 'found', info['root_type']; break
                if len(edges) == max_depth:
                    break
                links = client.query('''SELECT r.owner_id,r.owned_id,r.field_name,
                  COALESCE(r.deobfuscated_field_name,r.field_name,'[unnamed]') AS display_field
                  FROM heap_graph_reference r JOIN diff_strong_bfs b
                  ON b.node_id=r.owned_id AND b.parent_node_id=r.owner_id
                  WHERE r.owned_id=%d AND r.id NOT IN (SELECT id FROM _excluded_refs)
                  ORDER BY r.id LIMIT 1''' % current)
                if not links:
                    status = 'no_recorded_path'; break
                edge = links[0]
                edge['owner_id'], edge['owned_id'] = int(edge['owner_id']), int(edge['owned_id'])
                edge['owner_class'] = node(edge['owner_id'])['name']
                edge['owned_class'] = info['name']
                edges.append(edge)
                current = edge['owner_id']
            edges.reverse()
            signature_text = str(root_type) + '|' + '|'.join(e['owner_class'] + '.' + e['display_field'] + '->' + e['owned_class'] for e in edges)
            instances.append({'object': node(target), 'path': {'status': status, 'root_type': root_type,
                'edges': edges, 'signature': hashlib.sha256(signature_text.encode()).hexdigest()},
                'size_policy': 'individual dominator subtree; samples overlap; do not sum'})
        output[name] = {'instances': instances, 'sampling': 'largest recorded retained size, not a population-wide path diff'}
    return output


def make_diff(before, after):
    rows = compare_classes(before['classes'], after['classes'])
    activities = []
    a = {r['name']: r for r in before['activities']}
    b = {r['name']: r for r in after['activities']}
    for name in sorted(set(a) | set(b)):
        left, right = a.get(name, {'reachable': 0, 'unreachable': 0}), b.get(name, {'reachable': 0, 'unreachable': 0})
        activities.append({'name': name, 'before': left, 'after': right,
                           'delta': {k: right[k] - left[k] for k in ('reachable', 'unreachable')}})
    delta = {r: {m: after['totals'][r][m] - before['totals'][r][m] for m in METRICS}
             for r in ('reachable', 'unreachable')}
    accounting = {m: sum(r['delta'][m] for r in rows) - delta['reachable'][m] for m in METRICS}
    return {'classes': rows, 'activities': activities, 'delta': delta,
            'unreachable_classes': compare_classes(before['unreachable_classes'], after['unreachable_classes']),
            'accounting_error': accounting}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('before', type=Path)
    parser.add_argument('after', type=Path)
    for side in ('before', 'after'):
        parser.add_argument('--' + side + '-label', default=side)
        parser.add_argument('--' + side + '-upid', type=int)
        parser.add_argument('--' + side + '-ts', type=int)
        parser.add_argument('--' + side + '-package')
        parser.add_argument('--' + side + '-mapping', type=Path)
    parser.add_argument('--tp', default=default_tp())
    parser.add_argument('--output', type=Path, default=Path('analysis/memory_diff.json'))
    parser.add_argument('--html', type=Path)
    parser.add_argument('--findings', type=Path)
    parser.add_argument('--context-top', type=int, default=3, help='top increases and top decreases to inspect per side')
    parser.add_argument('--instances-per-type', type=int, default=2)
    parser.add_argument('--scenario', default='未记录；需核对相同页面、操作与清理阶段')
    args = parser.parse_args()
    if args.context_top < 0 or args.instances_per_type < 1:
        parser.error('Invalid context budgets')
    paths = [resolve_input(getattr(args, side))[0] for side in ('before', 'after')]
    html = args.html or args.output.with_suffix('.html')
    outputs = {args.output.resolve(), html.resolve()}
    protected = {p.resolve() for p in paths}
    for p in (args.findings, args.before_mapping, args.after_mapping):
        if p: protected.add(p.resolve())
    if len(outputs) != 2 or outputs & protected:
        parser.error('Output paths must differ from each other and all input files')
    if not all(p.is_file() for p in paths):
        parser.error('Both heaps must exist')
    with Client(paths[0], args.tp) as a, Client(paths[1], args.tp) as b:
        sides, contexts = [], []
        for side, client in (('before', a), ('after', b)):
            measurements, ctx = collect(client, getattr(args, side+'_package'), getattr(args, side+'_upid'),
                getattr(args, side+'_ts'), load_mapping(getattr(args, side+'_mapping')), getattr(args, side+'_label'))
            measurements['capture_manifest'] = resolve_input(getattr(args, side))[1]
            sides.append(measurements); contexts.append(ctx)
        result = make_diff(*sides)
        increases = sorted((r for r in result['classes'] if r['delta']['total_bytes'] > 0), key=lambda r: -r['delta']['total_bytes'])
        decreases = sorted((r for r in result['classes'] if r['delta']['total_bytes'] < 0), key=lambda r: r['delta']['total_bytes'])
        names = [r['name'] for r in increases[:args.context_top] + decreases[:args.context_top]]
        result['retention_context'] = {side: retention_context(client, ctx, names, args.instances_per_type)
            if names else {} for side, client, ctx in (('before', a, contexts[0]), ('after', b, contexts[1]))}
        result.update(schema_version=1, mode='heap_diff', before=sides[0], after=sides[1],
                      scenario=args.scenario, generated_at=datetime.now(timezone.utc).isoformat())
        result['comparability'] = {'verdict': 'snapshot_difference_only',
            'notes': ['默认可达对象；不可达对象独立统计，避免 GC 时机混入主要差值。',
              '类名匹配不等于对象身份匹配；同名 ClassLoader 类型按名称汇总。',
              '类名 mapping 只用于类型归一；引用字段仍采用解析器记录，未额外反混淆。',
              '不同快照的代表实例与路径不是同一对象，不能将样本差异当作全部持有路径变化。',
              '设备、系统、页面状态、操作、静置时间及版本差异需人工核对后才能归因版本回归。'],
            'both_mappings_supplied': bool(args.before_mapping and args.after_mapping),
            'native_coverage_equal': sides[0]['native_size_available'] == sides[1]['native_size_available']}
        if not args.before_mapping or not args.after_mapping:
            result['comparability']['notes'].append('未提供双侧 mapping：混淆类可能错误匹配或显示为新增/消失，需谨慎解释。')
        result['status'] = 'partial' if any(s['quality']['errors'] for s in sides) else 'ok'
        result['findings'] = json.loads(args.findings.read_text(encoding='utf-8')) if args.findings else None
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    from render_heap_diff import render
    html.parent.mkdir(parents=True, exist_ok=True)
    html.write_text(render(result), encoding='utf-8')
    print(json.dumps({'status': result['status'], 'json': str(args.output), 'html': str(html)}, ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError) as error:
        print('ERROR: ' + str(error), file=sys.stderr);sys.exit(1)
