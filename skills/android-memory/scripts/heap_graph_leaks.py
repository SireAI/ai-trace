"""Perfetto Heap Graph lifecycle + Shark-inspired prioritized reference traversal.

Not the official Shark engine: ART root/field metadata differs from HPROF.
"""
from collections import deque
import csv
from functools import cmp_to_key
import io

ENGINE_VERSION = '1.0'


def root_sort(roots):
    def compare(a, b):
        at = a['root_type'] == 'ROOT_THREAD_OBJECT'
        bt = b['root_type'] == 'ROOT_THREAD_OBJECT'
        if at != bt: return -1 if at else 1
        # Same root-kind/class ordering principle as Shark, with ART enum names.
        if a['root_type'] != b['root_type']:
            return -1 if a['root_type'] > b['root_type'] else 1
        ka=(a.get('class_name',''), a['id']); kb=(b.get('class_name',''), b['id'])
        return (ka > kb) - (ka < kb)
    return sorted(roots, key=cmp_to_key(compare))


def prioritized_paths(roots, adjacency, targets, node, edge):
    """Shark-style two queues, promotion and low-priority propagation.

    adjacency: owner -> iterable of (owned_id, edge_id, is_low_priority).
    Production currently marks only standalone ART JAVA_FRAME roots low priority.
    Missing Java-local thread associations / library matches are never invented.
    """
    high, low = deque(), deque()
    queued, visited, parents, root_of = {}, set(), {}, {}
    selected = {}
    def enqueue(owned, owner, edge_id, deferred, root):
        if owned in visited: return
        previous = queued.get(owned)
        if previous == 0 or (previous == 1 and deferred): return
        tier = int(deferred)
        queued[owned] = tier
        parents[owned] = (owner, edge_id)
        root_of[owned] = root
        (low if deferred else high).append(owned)
    for root in root_sort(roots):
        enqueue(root['id'], None, None, root.get('low_priority', False), root)
    visiting_last = False
    remaining = set(targets)
    while (high or low) and remaining:
        if not visiting_last and high:
            current=high.popleft();tier=0
        else:
            visiting_last=True
            current=low.popleft();tier=1
        if current in visited or queued.get(current) != tier: continue
        visited.add(current); queued.pop(current, None)
        if current in remaining:
            remaining.remove(current)
            chain=[];cur=current
            while parents[cur][0] is not None:
                owner, eid=parents[cur]
                relation=dict(edge(eid),owner_class=node(owner)['class_name'],owned_class=node(cur)['class_name'])
                chain.append(relation);cur=owner
            root=root_of[current]
            selected[current]={'status':'found','root_type':root['root_type'],'root_id':root['id'],
                'root_class':root.get('class_name'),'edges':list(reversed(chain)),
                'edge_count':len(chain),'priority':'deferred' if visiting_last else 'normal',
                'method':'heap_graph_shark_inspired_two_queue_v1',
                'global_shortest_guaranteed':False}
        for owned, eid, lower in adjacency.get(current, ()):
            enqueue(owned, current, eid, visiting_last or lower, root_of[current])
    for target in remaining: selected[target]={'status':'no_recorded_strong_path','edges':[]}
    return selected


def load_adjacency(client):
    # CSV iteration avoids a list of ~1M Python dictionaries for a real heap.
    sql='SELECT id,owner_id,owned_id FROM leak_valid_edges ORDER BY owner_id,id'
    log={'sql':sql};client.log.append(log)
    raw=client.run(['query','--remote',client.name,'--format','csv',sql])
    adjacency={};count=0
    for row in csv.DictReader(io.StringIO(raw)):
        owner=int(row['owner_id'])
        adjacency.setdefault(owner,[]).append((int(row['owned_id']),int(row['id']),False))
        count+=1
    log['rows']=count
    return adjacency



def destroyed_rule(facts):
    """No scoring: matched, not_matched or unassessed, with explicit prerequisites."""
    value = facts.get('destroyed_value')
    if value is not None:
        return ('matched' if value else 'not_matched', 'activity_mDestroyed')
    if facts.get('sdk') not in range(29, 37) or not facts.get('initialized') or not facts.get('registry_known') or not facts.get('cleanup_fields_recorded'):
        return 'unassessed', 'aosp_activity_destroy_cleanup'
    matched = (not facts['registered'] and not facts['activity_decor'] and
               not facts['fragment_host'] and not facts['fragment_container'] and
               not facts['decor_parent'] and not facts['decor_attach_info'])
    if matched:
        return 'matched', 'aosp_activity_destroy_cleanup'
    if facts['registered'] and facts['fragment_host'] and facts['fragment_container']:
        return 'not_matched', 'aosp_activity_destroy_cleanup'
    return 'unassessed', 'aosp_activity_destroy_cleanup'


def detect(client, upid, ts, activity_types, primitive_rows, errors):
    """Complete reachable Activity census; independent of retainer/path display budgets."""
    scope = 'o.upid=%d AND o.graph_sample_ts=%d' % (upid, ts)
    activities = client.query('''SELECT o.id,c.name AS class_name,o.reachable
      FROM heap_graph_object o JOIN heap_graph_class c ON c.id=o.type_id
      WHERE %s AND o.type_id IN (%s) ORDER BY o.id''' % (scope, ','.join(map(str, activity_types)) or '-1'))
    sdk_rows = client.query("SELECT int_value FROM metadata WHERE name='android_sdk_version'")
    sdk = int(sdk_rows[0]['int_value']) if sdk_rows and sdk_rows[0]['int_value'] else None
    if not primitive_rows and activity_types and 'object_data_id' in client.columns('heap_graph_object') and {'bool_value','field_set_id'} <= client.columns('heap_graph_primitive'):
        primitive_rows = client.query('''SELECT o.id,p.bool_value FROM heap_graph_object o
          JOIN heap_graph_object_data data ON data.id=o.object_data_id
          JOIN heap_graph_primitive p ON p.field_set_id=data.field_set_id
          WHERE %s AND p.field_name='android.app.Activity.mDestroyed'
          AND o.type_id IN (%s)''' % (scope,','.join(map(str,activity_types))))
    primitive = {int(r['id']): bool(int(r['bool_value'])) for r in primitive_rows if r['bool_value'] is not None}
    merged_expr = 'c.potentially_merged' if 'potentially_merged' in client.columns('heap_graph_class') else '0'
    nodes, refs = {}, {}
    def node(i):
        if i not in nodes:
            rows = client.query('''SELECT o.id,c.name AS class_name,o.root_type,o.reachable,
              o.self_size,%s AS potentially_merged,d.dominated_size_bytes AS retained_java_bytes,
              d.dominated_native_size_bytes AS retained_native_bytes
              FROM heap_graph_object o JOIN heap_graph_class c ON c.id=o.type_id
              LEFT JOIN heap_graph_dominator_tree d ON d.id=o.id WHERE %s AND o.id=%d''' % (merged_expr, scope, i))
            nodes[i] = rows[0] if rows else {}
        return nodes[i]
    def fields(i):
        if i not in refs:
            rows = client.query('''SELECT r.field_name,r.owned_id FROM heap_graph_reference r
              JOIN heap_graph_object o ON o.id=r.owner_id WHERE %s AND o.id=%d''' % (scope, i))
            refs[i] = {r['field_name']: int(r['owned_id']) if r['owned_id'] is not None else None for r in rows}
        return refs[i]
    def follow(i, field):
        return fields(i).get(field) if i is not None else None
    threads = client.query("SELECT o.id FROM heap_graph_object o JOIN heap_graph_class c ON c.id=o.type_id WHERE %s AND o.reachable=1 AND c.name='android.app.ActivityThread'" % scope)
    registry_known, members = False, set()
    if len(threads) == 1:
        reg = follow(int(threads[0]['id']), 'android.app.ActivityThread.mActivities')
        if reg and node(reg).get('class_name') == 'android.util.ArrayMap':
            array = follow(reg, 'android.util.ArrayMap.mArray')
            if array and node(array).get('class_name') == 'java.lang.Object[]':
                # Do not map by field name: array elements all have NULL field_name.
                rows = client.query('SELECT owned_id FROM heap_graph_reference WHERE owner_id=%d AND owned_id IS NOT NULL' % array)
                registry_known = node(reg).get('potentially_merged') != '1' and node(array).get('potentially_merged') != '1'
                for r in rows:
                    record = int(r['owned_id'])
                    if node(record).get('class_name') == 'android.app.ActivityThread$ActivityClientRecord':
                        activity = follow(record, 'android.app.ActivityThread$ActivityClientRecord.activity')
                        if node(record).get('potentially_merged') == '1' or 'android.app.ActivityThread$ActivityClientRecord.activity' not in fields(record):
                            registry_known=False
                        if activity: members.add(activity)
    checks = []
    for a in activities:
        if a['reachable'] != '1': continue
        i = int(a['id']); window = follow(i, 'android.app.Activity.mWindow')
        decor = follow(window, 'com.android.internal.policy.PhoneWindow.mDecor')
        controller = follow(i, 'android.app.Activity.mFragments')
        host = follow(controller, 'android.app.FragmentController.mHost')
        manager = follow(host, 'android.app.FragmentHostCallback.mFragmentManager')
        initialized = bool(window and decor and controller and host and manager and
                           node(window).get('class_name') == 'com.android.internal.policy.PhoneWindow' and
                           node(manager).get('class_name') == 'android.app.FragmentManagerImpl' and
                           follow(host, 'android.app.FragmentHostCallback.mActivity') == i and
                           all(node(n).get('potentially_merged') != '1' for n in (i,window,decor,controller,host,manager)))
        facts = {'sdk': sdk, 'destroyed_value': primitive.get(i), 'initialized': initialized,
                 'cleanup_fields_recorded': all(field in fields(owner) for owner,field in [
                     (i,'android.app.Activity.mDecor'),
                     (manager,'android.app.FragmentManagerImpl.mHost'),
                     (manager,'android.app.FragmentManagerImpl.mContainer'),
                     (decor,'android.view.View.mParent'),
                     (decor,'android.view.View.mAttachInfo')]) if initialized else False,
                 'registry_known': registry_known, 'registered': i in members,
                 'activity_decor': follow(i, 'android.app.Activity.mDecor'),
                 'window_id': window, 'decor_id': decor, 'fragment_manager_id': manager,
                 'fragment_host': follow(manager, 'android.app.FragmentManagerImpl.mHost'),
                 'fragment_container': follow(manager, 'android.app.FragmentManagerImpl.mContainer'),
                 'decor_parent': follow(decor, 'android.view.View.mParent'),
                 'decor_attach_info': follow(decor, 'android.view.View.mAttachInfo')}
        status, rule = destroyed_rule(facts)
        if errors: status = 'unassessed'
        checks.append({'object_id': i, 'class_name': a['class_name'], 'rule': rule,
                       'lifecycle_status': status, 'facts': facts})
    matches = [r for r in checks if r['lifecycle_status'] == 'matched']
    if matches:
        # Exclude referents of Reference subclasses too, including soft-reference caches.
        # Exclusions are based on recorded reference strength, not guessed library leaks.
        client.query('''CREATE PERFETTO TABLE leak_valid_edges AS
          WITH RECURSIVE refs(id) AS (
            SELECT id FROM heap_graph_class WHERE name='java.lang.ref.Reference'
            UNION SELECT c.id FROM heap_graph_class c JOIN refs ON c.superclass_id=refs.id)
          SELECT r.id,r.owner_id,r.owned_id,COALESCE(r.deobfuscated_field_name,r.field_name,'[array element]') AS field_name
          FROM heap_graph_reference r JOIN heap_graph_object o ON o.id=r.owner_id
          JOIN heap_graph_object dest ON dest.id=r.owned_id
          WHERE %s AND o.reachable=1 AND dest.upid=o.upid AND dest.graph_sample_ts=o.graph_sample_ts
          AND r.id NOT IN (SELECT id FROM _excluded_refs)
          AND NOT (o.type_id IN (SELECT id FROM refs) AND r.field_name='java.lang.ref.Reference.referent');
          SELECT COUNT(*) AS n FROM leak_valid_edges''' % scope)
        roots=client.query("SELECT o.id,o.root_type,c.name AS class_name FROM heap_graph_object o JOIN heap_graph_class c ON c.id=o.type_id WHERE %s AND o.root_type IS NOT NULL ORDER BY o.id" % scope)
        for root in roots:
            root['id']=int(root['id'])
            root['low_priority']=root['root_type']=='ROOT_JAVA_FRAME'
        def relation(eid):
            rows=client.query('SELECT * FROM leak_valid_edges WHERE id=%d' % eid)
            return {k:int(v) if k in ('id','owner_id','owned_id') else v for k,v in rows[0].items()}
        paths=prioritized_paths(roots,load_adjacency(client),[r['object_id'] for r in matches],node,relation)
        for row in matches:
            row['path']=paths[row['object_id']]
            row['object']=node(row['object_id'])
    leaks = [r for r in matches if r.get('path', {}).get('status') == 'found']
    assessed = sum(r['lifecycle_status'] != 'unassessed' and
                   (r['lifecycle_status'] != 'matched' or r.get('path', {}).get('status') == 'found') for r in checks)
    return {'schema_version': 2, 'engine':'perfetto_heap_graph', 'engine_version':ENGINE_VERSION,
            'status':'partial' if errors or assessed != len(checks) else 'ok',
            'limitations':['No official Shark engine on this format',
                'No Java-frame to thread/stack association; JAVA_FRAME roots deferred as standalone roots',
                'Android library leak matchers not evaluated; no app/library classification inferred',
                'ART root kind/class ordering is deterministic but not identical to HPROF roots',
                'Lifecycle structural inference may differ on OEM forks; retention duration not measured'], 'scope': 'reachable Activity subclasses only',
            'rule_version': 3, 'sdk': sdk, 'studied_count': len(checks), 'assessed_count': assessed,
            'unassessed_count': len(checks)-assessed, 'leak_count': len(leaks),
            'non_match_count': sum(r['lifecycle_status'] == 'not_matched' for r in checks),
            'type_count': len({r['class_name'] for r in leaks}), 'checks': checks, 'leaks': leaks,
            'policy': 'versioned lifecycle match plus recorded strong path selected by two priority queues; not official Shark or measured persistence',
            'structural_rule_basis': 'AOSP Android 10–16 release tags, SDK29–36; explicit recorded cleanup fields required; OEM may differ',
            'complete': not errors and assessed == len(checks)}
