"""Versioned Activity lifecycle rules and one exact shortest strong root path per object."""


def destroyed_rule(facts):
    """No scoring: matched, not_matched or unassessed, with explicit prerequisites."""
    value = facts.get('destroyed_value')
    if value is not None:
        return ('matched' if value else 'not_matched', 'activity_mDestroyed')
    if facts.get('sdk') != 35 or not facts.get('initialized') or not facts.get('registry_known'):
        return 'unassessed', 'aosp15_destroy_cleanup'
    matched = (not facts['registered'] and not facts['activity_decor'] and
               not facts['fragment_host'] and not facts['fragment_container'] and
               not facts['decor_parent'] and not facts['decor_attach_info'])
    if matched:
        return 'matched', 'aosp15_destroy_cleanup'
    if facts['registered'] and facts['fragment_host'] and facts['fragment_container']:
        return 'not_matched', 'aosp15_destroy_cleanup'
    return 'unassessed', 'aosp15_destroy_cleanup'


def shortest_path(target, depths, incoming, node):
    """BFS distances prove minimal edge count; stable predecessor IDs break ties."""
    if target not in depths:
        return {'status': 'no_strong_path', 'edges': []}
    current, reverse = target, []
    while depths[current]:
        choices = [r for r in incoming(current) if depths.get(r['owner_id']) == depths[current]-1]
        if not choices:
            return {'status': 'incomplete', 'edges': []}
        edge = min(choices, key=lambda r: (r['owner_id'], r['id']))
        reverse.append(dict(edge, owner_class=node(edge['owner_id'])['class_name'],
                            owned_class=node(current)['class_name']))
        current = edge['owner_id']
    root = node(current)
    if not root.get('root_type'):
        return {'status': 'incomplete', 'edges': []}
    return {'status': 'found', 'root_type': root['root_type'], 'root_id': current,
            'root_class': root['class_name'], 'edges': list(reversed(reverse)),
            'edge_count': depths[target], 'shortest_guaranteed': True,
            'method': 'multi_source_bfs_distance_stable_predecessor'}


def bfs_depths(rows):
    parents = {int(r['node_id']): int(r['parent_node_id']) if r['parent_node_id'] is not None else None for r in rows}
    depths = {}
    for target in parents:
        cur, chain = target, []
        while cur is not None and cur not in depths:
            chain.append(cur)
            cur = parents[cur]
        depth = depths[cur] if cur is not None else -1
        for n in reversed(chain):
            depth += 1; depths[n] = depth
    return depths


def detect(client, upid, ts, activity_types, primitive_rows, errors):
    """Complete reachable Activity census; independent of retainer/path display budgets."""
    scope = 'o.upid=%d AND o.graph_sample_ts=%d' % (upid, ts)
    activities = client.query('''SELECT o.id,c.name AS class_name,o.reachable
      FROM heap_graph_object o JOIN heap_graph_class c ON c.id=o.type_id
      WHERE %s AND o.type_id IN (%s) ORDER BY o.id''' % (scope, ','.join(map(str, activity_types)) or '-1'))
    sdk_rows = client.query("SELECT int_value FROM metadata WHERE name='android_sdk_version'")
    sdk = int(sdk_rows[0]['int_value']) if sdk_rows and sdk_rows[0]['int_value'] else None
    primitive = {int(r['id']): bool(int(r['bool_value'])) for r in primitive_rows if r['bool_value'] is not None}
    nodes, refs = {}, {}
    def node(i):
        if i not in nodes:
            rows = client.query('''SELECT o.id,c.name AS class_name,o.root_type,o.reachable,
              o.self_size,d.dominated_size_bytes AS retained_java_bytes,
              d.dominated_native_size_bytes AS retained_native_bytes
              FROM heap_graph_object o JOIN heap_graph_class c ON c.id=o.type_id
              LEFT JOIN heap_graph_dominator_tree d ON d.id=o.id WHERE %s AND o.id=%d''' % (scope, i))
            nodes[i] = rows[0] if rows else {}
        return nodes[i]
    def fields(i):
        if i not in refs:
            rows = client.query('''SELECT r.field_name,r.owned_id FROM heap_graph_reference r
              JOIN heap_graph_object o ON o.id=r.owner_id WHERE %s AND o.id=%d AND r.owned_id IS NOT NULL''' % (scope, i))
            refs[i] = {r['field_name']: int(r['owned_id']) for r in rows}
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
                for r in rows:
                    record = int(r['owned_id'])
                    if node(record).get('class_name') == 'android.app.ActivityThread$ActivityClientRecord':
                        activity = follow(record, 'android.app.ActivityThread$ActivityClientRecord.activity')
                        if activity: members.add(activity)
                registry_known = True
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
                           follow(host, 'android.app.FragmentHostCallback.mActivity') == i)
        facts = {'sdk': sdk, 'destroyed_value': primitive.get(i), 'initialized': initialized,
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
        # Validity is defined for strong retention; no implicit Shark path priorities.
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
        rows = client.query('''SELECT * FROM graph_reachable_bfs!((
          SELECT owner_id AS source_node_id,owned_id AS dest_node_id FROM leak_valid_edges),
          (SELECT o.id AS node_id FROM heap_graph_object o WHERE %s AND o.root_type IS NOT NULL))''' % scope)
        depths = bfs_depths(rows)
        def incoming(i):
            return [{k: int(v) if k in ('id', 'owner_id', 'owned_id') else v for k, v in r.items()}
                    for r in client.query('SELECT * FROM leak_valid_edges WHERE owned_id=%d' % i)]
        for row in matches:
            row['path'] = shortest_path(row['object_id'], depths, incoming, node)
            row['object'] = node(row['object_id'])
    leaks = [r for r in matches if r.get('path', {}).get('status') == 'found']
    assessed = sum(r['lifecycle_status'] != 'unassessed' and
                   (r['lifecycle_status'] != 'matched' or r.get('path', {}).get('status') == 'found') for r in checks)
    return {'schema_version': 1, 'scope': 'reachable Activity subclasses only',
            'rule_version': 1, 'sdk': sdk, 'studied_count': len(checks), 'assessed_count': assessed,
            'unassessed_count': len(checks)-assessed, 'leak_count': len(leaks),
            'non_match_count': sum(r['lifecycle_status'] == 'not_matched' for r in checks),
            'type_count': len({r['class_name'] for r in leaks}), 'checks': checks, 'leaks': leaks,
            'policy': 'rule-matched destroyed Activity plus shortest recorded strong root path; not a persistence measurement',
            'structural_rule_basis': 'AOSP android-15.0.0_r1; SDK35 object-layout inference, not direct primitive read; OEM may differ',
            'complete': not errors and assessed == len(checks)}
