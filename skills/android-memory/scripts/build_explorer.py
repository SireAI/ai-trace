#!/usr/bin/env python3
"""Export official Perfetto heap flamegraph into a standalone Chinese explorer."""
import argparse
import json
from pathlib import Path
from perfetto_client import Client, default_tp


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('heap', type=Path)
    p.add_argument('--tp', default=default_tp())
    p.add_argument('--output', type=Path, default=Path('analysis/heap_explorer.html'))
    p.add_argument('--upid', type=int)
    p.add_argument('--snapshot-ts', type=int)
    args = p.parse_args()
    with Client(args.heap, args.tp) as c:
        dumps = c.query('SELECT upid,graph_sample_ts FROM heap_graph_object GROUP BY upid,graph_sample_ts')
        dumps = [d for d in dumps if (args.upid is None or int(d['upid']) == args.upid) and
                 (args.snapshot_ts is None or int(d['graph_sample_ts']) == args.snapshot_ts)]
        if len(dumps) != 1:
            p.error('Select a unique --upid / --snapshot-ts: ' + str(dumps))
        u, ts = int(dumps[0]['upid']), int(dumps[0]['graph_sample_ts'])
        scope = 'upid=%d AND graph_sample_ts=%d' % (u, ts)
        info = c.query('''SELECT COUNT(DISTINCT type_id) AS classes,COUNT(*) AS objects,
          SUM(CASE WHEN reachable THEN 1 ELSE 0 END) AS reachable,
          SUM(CASE WHEN NOT reachable THEN 1 ELSE 0 END) AS unreachable
          FROM heap_graph_object WHERE %s''' % scope)[0]
        proc = c.query('SELECT pid,name FROM process WHERE id=%d' % u)[0]
        heaps = c.query('''SELECT heap_type,SUM(self_size) AS java_bytes,SUM(native_size) AS native_bytes
          FROM heap_graph_object WHERE %s AND reachable=1 GROUP BY heap_type''' % scope)
        activities = c.query('''WITH RECURSIVE types(id) AS (
          SELECT id FROM heap_graph_class WHERE name='android.app.Activity'
          UNION SELECT c.id FROM heap_graph_class c JOIN types t ON c.superclass_id=t.id)
          SELECT COALESCE(c.deobfuscated_name,c.name) AS name,COUNT(*) AS instances,
          SUM(CASE WHEN o.reachable THEN 1 ELSE 0 END) AS reachable,
          SUM(CASE WHEN NOT o.reachable THEN 1 ELSE 0 END) AS unreachable
          FROM heap_graph_object o JOIN heap_graph_class c ON c.id=o.type_id
          WHERE o.upid=%d AND o.graph_sample_ts=%d AND o.type_id IN (SELECT id FROM types)
          GROUP BY c.id ORDER BY reachable DESC,instances DESC,name''' % (u, ts))
        top_types = c.query('''SELECT COALESCE(c.deobfuscated_name,c.name) AS name,
          COUNT(*) AS instances,SUM(o.self_size) AS java_bytes,
          SUM(COALESCE(o.native_size,0)) AS native_bytes,
          SUM(o.self_size+COALESCE(o.native_size,0)) AS total_bytes
          FROM heap_graph_object o JOIN heap_graph_class c ON c.id=o.type_id
          WHERE o.upid=%d AND o.graph_sample_ts=%d AND o.reachable=1
          GROUP BY COALESCE(c.deobfuscated_name,c.name)
          ORDER BY total_bytes DESC,name LIMIT 10''' % (u, ts))
        nodes = c.query('''SELECT id,parent_id,name,map_name,count,cumulative_count,size,cumulative_size
          FROM experimental_flamegraph('graph',%d,NULL,%d,NULL,NULL)''' % (ts, u))
        data = {'source': str(args.heap.resolve()), 'process': proc, 'snapshot': dumps[0],
                'info': info, 'heaps': heaps, 'activities': activities,
                'top_types': top_types, 'nodes': nodes, 'queries': c.log}
    for row in nodes:
        for key in ('id','parent_id','count','cumulative_count','size','cumulative_size'):
            row[key] = int(row[key]) if row[key] is not None else None
    for row in heaps:
        for key in ('java_bytes','native_bytes'):
            row[key] = int(row[key] or 0)
    template = Path(__file__).with_name('heap_explorer.html').read_text(encoding='utf-8')
    encoded = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('<','\\u003c')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(template.replace('__HEAP_DATA__', encoded), encoding='utf-8')
    args.output.with_suffix('.json').write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    print(json.dumps({'html':str(args.output),'nodes':len(nodes)},ensure_ascii=False))


if __name__ == '__main__':
    main()
