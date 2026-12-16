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

Select the backend by actual file content. Original HPROF uses [official Shark](shark.md), including its detectors, matching, traversal and grouping. Perfetto Heap Graph uses the [adapted graph backend](heap-graph.md), including supported lifecycle evidence and prioritized recorded-reference paths. Do not apply graph inference to HPROF or call graph results official Shark findings.

The graph backend may infer Activity teardown only with all audited structural prerequisites and explicit null field rows; missing primitive/field/registry data stays unassessed. Parser errors disable graph verdicts, while Shark independently validates original HPROF. Source/context can explain a finding but cannot replace the selected backend's verdict with an AI guess.

## Reference and size semantics

Perfetto dominators describe composition/ownership, not necessarily actual field edges; retained subtrees overlap. Preserve Shark retained-size labels separately from Perfetto Java/native metrics. Neither backend's selected path proves that clearing one field releases the object when other holders may exist.

## Leak-path presentation

Every displayed leak or investigated retention path must include the **target object's retained size**, not merely its self size or an intermediate owner's subtree. Heap Graph: show retained Java, recorded associated native and their total in readable units plus exact bytes. Unknown values stay unavailable, never zero; omit a complete total if either component is unknown. Shark: show its native retained-heap bytes and retained-object count without relabeling them as Perfetto Java/native. Preserve official trace text unchanged. Nested/shared retained sizes must not be summed or promised as reclaimable savings. For path groups, retain per-object sizes unless a disjoint aggregate is actually established.


For HPROF, render original Shark `LeakTrace.toString()` text with HTML escaping only, preserving groups/signatures, application/library labels, annotations and ordering. For Heap Graph, display actual ART root/reference edges and object IDs returned by the adapted priority search, with the lifecycle basis in a `?` control. Do not describe graph output as globally shortest or invent library matching/thread-local identities. No wrapper removal, AI re-ranking or fabricated HPROF/Perfetto object ID joins. See the backend contracts for limitations.

## Optional context

Heap Graph has no allocation stacks. Use recorded ART allocation profiles for Java allocation origins and heapprofd for sampled native malloc origins. Those answer allocation questions, not Java lifetime by themselves. RSS/PSS, native sampled outstanding and heap self bytes overlap and must not be added into a physical-memory total.

For a companion system trace, verify device/boot/process identity, capture order and clock domains. Host timestamps cannot be subtracted from device graph timestamps. Even a valid sequential bundle is not atomic; use it for verified GC/business/system context, not to reconstruct an earlier object graph or assign object identities to events.

## Findings

Keep findings, executed SQL/results and any investigation Markdown in the task-owned temporary workspace. They support the investigation, not additional attachments. After validating the conclusion and standalone `memory.html`, delete them and all URL-downloaded heap/trace copies per [tools.md](tools.md#temporary-workspace-and-cleanup). Preserve original local/uploaded/captured inputs.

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
