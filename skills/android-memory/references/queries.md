# Scoped investigation queries

Run through the bundled official Trace Processor in a warm session. Read its `SKILL.md` and relevant memory workflow for setup/schema discovery. Substitute `__UPID__`, `__TS__` and `__CLASS__` from the selected dump; these are not SQL bind parameters. Quote class literals safely (inner-class `$` must not expand in the shell). Use `--query-file` or a quoted heredoc. Run each side independently for comparisons; keep SQL and results in the task-owned temporary workspace until final HTML validation, then remove them under the cleanup policy in tools.md.

Examples target the bundled runtime. Check `pragma_table_info(...)` before using optional columns; if native bytes or field values are missing, preserve “unavailable” in conclusions instead of treating fallback zero as physical usage. With `perfetto_client.Client`, execute one result-producing SELECT per query call: multiple CSV result sets have separate headers and must not be parsed as one table. INCLUDE statements can precede that SELECT.

## Integrity and identity

```sql
SELECT o.upid, o.graph_sample_ts, p.pid, p.name, COUNT(*) AS objects
FROM heap_graph_object o LEFT JOIN process p ON p.id=o.upid
GROUP BY o.upid,o.graph_sample_ts;
```

```sql
SELECT name,idx,severity,value FROM stats
WHERE value>0 AND severity IN ('error','data_loss');
```

Stats may be file-wide; inspect their meaning/scope before assigning every error to one dump. Heap-only filtered stats can miss capture configuration errors. Missing packets or unresolved errors make sizes/path evidence partial. A zero accounting error only verifies internal consistency, not collection completeness.

## Reachable class composition

```sql
SELECT COALESCE(c.deobfuscated_name,c.name) AS name,
       COUNT(*) AS instances, SUM(o.self_size) AS java_bytes,
       SUM(COALESCE(o.native_size,0)) AS native_bytes,
       SUM(o.self_size+COALESCE(o.native_size,0)) AS total_bytes
FROM heap_graph_object o JOIN heap_graph_class c ON c.id=o.type_id
WHERE o.upid=__UPID__ AND o.graph_sample_ts=__TS__ AND o.reachable=1
GROUP BY COALESCE(c.deobfuscated_name,c.name)
ORDER BY total_bytes DESC;
```

This is additive self-byte accounting, not summed dominator sizes. Same-name ClassLoaders are aggregated here; group by `type_id` when investigating identity. Run totals with and without `reachable=1` to keep unreachable objects separate. Do not sum Java/native registered bytes with RSS or sampled native totals.

## Size distribution of a target type

```sql
SELECT o.self_size,COALESCE(o.native_size,0) AS native_bytes,
       COUNT(*) AS instances
FROM heap_graph_object o JOIN heap_graph_class c ON c.id=o.type_id
WHERE o.upid=__UPID__ AND o.graph_sample_ts=__TS__ AND o.reachable=1
  AND COALESCE(c.deobfuscated_name,c.name)='__CLASS__'
GROUP BY o.self_size,COALESCE(o.native_size,0)
ORDER BY o.self_size+COALESCE(o.native_size,0) DESC;
```

Inspect outliers and populations on both sides. Equal bytes do not establish equal image content, request identity or duplicated payload.

## Actual incoming strong fields

```sql
INCLUDE PERFETTO MODULE android.memory.heap_graph.excluded_refs;
SELECT COALESCE(holder.deobfuscated_name,holder.name) AS holder_class,
       COALESCE(r.deobfuscated_field_name,r.field_name) AS field,
       COUNT(DISTINCT owner.id) AS holders,
       COUNT(DISTINCT o.id) AS targets,COUNT(*) AS edges
FROM heap_graph_reference r
JOIN heap_graph_object o ON o.id=r.owned_id
JOIN heap_graph_class c ON c.id=o.type_id
JOIN heap_graph_object owner ON owner.id=r.owner_id
JOIN heap_graph_class holder ON holder.id=owner.type_id
WHERE o.upid=__UPID__ AND o.graph_sample_ts=__TS__ AND o.reachable=1
  AND owner.upid=o.upid AND owner.graph_sample_ts=o.graph_sample_ts
  AND owner.reachable=1 AND r.id NOT IN (SELECT id FROM _excluded_refs)
  AND COALESCE(c.deobfuscated_name,c.name)='__CLASS__'
GROUP BY holder_class,field ORDER BY targets DESC;
```

An object may appear under several fields/owners. This is not a partition and totals must not be added. Removing weak referent edges does not remove cleanup manager list links; interpret the field's purpose. Follow important owners toward roots using actual edges and official graph modules. Never convert a dominator parent into an invented direct field edge.

## Activity coverage

```sql
WITH RECURSIVE types(id) AS (
  SELECT id FROM heap_graph_class WHERE name='android.app.Activity'
  UNION SELECT c.id FROM heap_graph_class c JOIN types t ON c.superclass_id=t.id
)
SELECT COALESCE(c.deobfuscated_name,c.name) AS name,
       COUNT(*) AS instances,
       SUM(CASE WHEN o.reachable THEN 1 ELSE 0 END) AS reachable,
       SUM(CASE WHEN NOT o.reachable THEN 1 ELSE 0 END) AS unreachable
FROM heap_graph_object o JOIN heap_graph_class c ON c.id=o.type_id
WHERE o.upid=__UPID__ AND o.graph_sample_ts=__TS__
  AND o.type_id IN (SELECT id FROM types)
GROUP BY o.type_id ORDER BY reachable DESC,instances DESC;
```

Count required field coverage on the **selected objects**, not all primitive rows in the file. If supported, `heap_graph_object.object_data_id → heap_graph_object_data.field_set_id → heap_graph_primitive.field_set_id` joins lifecycle values. Query the exact `android.app.Activity.mDestroyed` field, record tested/total reachable Activity instances, and inspect true values plus strong paths. Missing field rows mean unknown. Zero matches cannot exclude other leak patterns.

For string/primitive grouping and deeper ownership queries, use the official heap dump/diff workflows with the same UPID/timestamp scope. Do not assume graph references encode primitive contents or that a lifecycle trace event identifies one heap object.
