# Investigate heap memory

Use after validation and initial measurements. Prefer the actual question over a fixed checklist. For a full investigation, examine the largest independent 1–3 issues rather than describing every row.

## Explain the major occupied memory

1. Rank reachable types by Java self + recorded associated native bytes. Include instance count and distinguish count growth from large individual allocations. Inspect size distributions: the mean can hide a few oversized objects.
2. Identify payload owners using actual reference fields. For Bitmap inspect per-object Java/native sizes, image/view wrappers and cache or screen ownership. A pixel buffer estimate needs dimensions/format from evidence; equal allocation sizes do not prove duplicate images.
3. Query holders across the relevant population, not just one representative. Incoming-edge counts overlap across owners, so they are not additive object totals. A direct holder explains an association; a strong GC-root path explains retention.
4. Use dominators to find independently owned memory. Inspect shared/nested sets before estimating potential savings. A root retaining a large subtree is often normal infrastructure; walk to the actionable cache, task, listener or screen owner.

Large arrays/strings are usually payload, not an explanation. Many Cleaner, Destructor or finalizer nodes can reflect allocation and asynchronous cleanup; their Java self bytes do not reveal how much native memory is pending release. Compare registration/cleanup evidence and live payload rather than calling every management node a leak.

## Activity counts and leakage

List each Activity subclass with reachable and unreachable counts; distinguish framework `Activity` instances from app subclasses. Counts alone cannot identify destroyed instances. A reachable Activity is not necessarily dead, and several instances may be legitimate.

Leak investigation needs three separate facts:

| Fact | Evidence |
| --- | --- |
| The object should be released | Recorded instance lifecycle state, source-confirmed owner lifetime, or explicit user scenario evidence |
| It is still retained | Complete recorded strong GC-root path at the selected snapshot |
| The retention is abnormal/persistent | Cleanup contract, elapsed teardown grace period or repeat controlled evidence |

The helper checks reachable Activity subclasses with a recorded `android.app.Activity.mDestroyed=true`. This is a lifecycle candidate, not universal Shark coverage. Inspect `rules[].tested_instances` and status: even when some instances were tested, others may lack values. File-wide `capabilities.primitive_fields=true` does not establish selected Activity coverage. An unavailable field is unknown, not false. Without lifecycle evidence, report a retention candidate, not a confirmed leak or “no leaks”.

Identify the registration/cache/task, actual retaining fields and expected cleanup point. Inspect alternate strong paths before suggesting one field be cleared. Source is useful when available; absence of source does not invalidate measured counts or verified paths, but can leave the cleanup cause unresolved. A later Activity destroy trace event cannot identify an earlier heap instance by class name alone.

## Reference and size semantics

- Follow recorded `heap_graph_reference` edges, excluding official weak/phantom/finalizer referent edges. Preserve reference strength and inspect soft-reference cache semantics explicitly; do not silently equate soft retention with a hard leak.
- A dominator `idom_id` need not be a direct field reference. Use it for ownership/retained sizes, and query actual edges for the claimed chain.
- Analyzer candidate paths can use bounded reverse search or a full strong-reference BFS depending on data/budget. `budget_exhausted`, `depth_limit` and missing recorded paths are incomplete evidence, not absence of a holder.
- Shortest-path aggregation, dominator subtrees and exact object reference chains answer different questions. Class-level Explorer nodes are not individual identities. Objects can have alternative paths.
- Deduplicate nested/shared retained sets and related causes. An Activity, its View subtree and its Bitmap payload may describe one issue, not three independent savings.

## Optional context

Heap Graph has no allocation stacks. Use recorded ART allocation profiles for Java allocation origins and heapprofd for sampled native malloc origins. Those answer allocation questions, not Java lifetime by themselves. RSS/PSS, native sampled outstanding and heap self bytes overlap and must not be added into a physical-memory total.

For a companion system trace, verify device/boot/process identity, capture order and clock domains. Host timestamps cannot be subtracted from device graph timestamps. Even a valid sequential bundle is not atomic; use it for verified GC/business/system context, not to reconstruct an earlier object graph or assign object identities to events.

## Findings

Write findings only after executing relevant queries. Each entry should explain the measured impact, verified owner/lifetime evidence, remaining uncertainty and a specific action or validation. Keep SQL/results and source locations alongside the conclusion.

```json
{
  "findings": [{
    "title": "Concrete quantified finding in Chinese",
    "status": "hypothesis",
    "object_ids": [],
    "lifecycle_basis": "Observed state or the exact missing lifetime fact",
    "explanation": "Measured bytes/counts; verified holder; what remains unproven.",
    "recommendation": "Evidence-based ownership/cleanup action or targeted validation.",
    "evidence": [{"sql": "Executed SQL", "result": "Relevant result or evidence file"}]
  }]
}
```

Use `supported` only for the claim actually established; use `hypothesis` for a plausible mechanism and `unresolved` when required evidence is absent. Script labels such as `suspected_leak` are triage classifications requiring review. Do not turn a growth measurement or a normal JNI root into a confirmed leak title.
