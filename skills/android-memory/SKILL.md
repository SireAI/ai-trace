---
name: android-memory
description: >-
  Analyze Perfetto ART Heap Graphs, AI Trace heap bundles, or HPROFs explicitly
  assigned to Perfetto/AI Trace: memory composition, Activity counts, retention,
  leaks and two-heap/version differences. Capture heaps on request; continue
  generated reports. Plain HPROF uses an HPROF specialist; RSS-only/native
  profiles use base Perfetto.
---

# Android Heap Memory

Use **measurements → targeted queries → evidence-backed explanation**. Scripts measure/render; the Agent investigates. Reports and explanations are Chinese.

## Route and prepare

Verify `heap_graph_object`; extensions and explicit invocation do not prove heap data exists. Accept artifacts identified in this or earlier turns.

| Goal | Read |
| --- | --- |
| Single-heap overview, types, Activity counts | [tools.md](references/tools.md): selection, commands, temporary workspace |
| Retention or leak explanation | Above + [analysis.md](references/analysis.md); [queries.md](references/queries.md) for targeted SQL |
| Two-heap/version comparison | [diff.md](references/diff.md) |
| Capture explicitly requested | [tools.md — capture](references/tools.md#capture) |
| Multica assignment or machine-readable result | [delivery.md](references/delivery.md) |

Use the sibling `perfetto` skill for query sessions/schema discovery. For explicitly assigned HPROF leakage use the bundled official Shark engine; RSS-only/native profiles belong to base Perfetto; startup timing belongs to `android-startup`. Do not run unrelated workflows just because files share a bundle.

## Measurement invariants

- Select one `(upid, graph_sample_ts)` per side; keep process restarts/subprocesses separate. HPROF may lack process names.
- Check parser errors/data loss, graph completeness and accounting. Unresolved Perfetto integrity errors limit composition conclusions; official Shark independently validates the original HPROF and owns leak verdicts; no reported errors alone does not prove completeness.
- Rank live memory using **reachable** objects; report unreachable separately. `classes.java_bytes` includes both. Sum Java self and recorded associated native bytes separately; neither represents RSS/PSS, all native or GPU memory. Missing native data is unknown.
- Retained subtrees overlap: never add nested retained sizes or use them as additive composition. Shortest-path branch aggregates are not dominator retention; dominator parents are not necessarily actual reference edges.
- Verify selected objects actually have primitive values before reading lifecycle flags. Missing values or empty rule results do not establish healthy lifecycles or absence of leaks.

## Investigate

Match depth to the request. For a full analysis, investigate the largest independent 1–3 issues using size/count distributions, strong incoming references, payload owners and lifecycle evidence across the relevant population. A large array, Bitmap, cache or JNI root is a lead, not a cause.

Distinguish **measurement**, **verified holder**, and **lifecycle/cause judgment**. Explain what occupies the bytes, who retains it and why release is expected. If evidence is missing, name the missing fact and the specific next query, source check or controlled capture. Do not require APK changes or instrumentation by default.

Route by actual input: **HPROF → official Shark 2.14 Android CLI defaults** ([contract](references/shark.md)); **Perfetto Heap Graph → adapted graph detector** ([contract](references/heap-graph.md)). The graph backend checks recorded lifecycle evidence/versioned explicit-null cleanup rules and uses Shark-inspired two-queue priority traversal. Its coverage is limited to supported graph evidence, not equivalent to Shark. Missing data is unassessed, never a fabricated flag or AI verdict. Preserve backend/version and limitations in JSON.

## Deliver and finish

- Default deliverable: one standalone/offline **`memory.html`**. Single heap uses `render_memory.py` with the title **内存组成与泄漏分析**; diff uses the diff renderer. Do not generate duplicate Explorer/diagnostic reports (`build_explorer.py` is a compatibility entrypoint).
- Preserve composition, reachable/unreachable totals, Activity counts, reachable Top 10, class details and major retainers. Single-heap HTML omits an AI cause-analysis chapter and generic reference explorer. For detected leaks, use [LeakTrace presentation](references/analysis.md#leak-path-presentation): preserve official Shark text/groups for HPROF; graph results display actual fields/object IDs from the selected priority path and the graph rule basis. Do not promote unresolved candidates to detected leaks.
- Display the target object’s retained size beside every leak/retention path: Heap Graph Java, associated native and total; Shark retained bytes/count. Missing values remain unavailable; overlapping subtrees are not additive.
- Give a concise conclusion with limitations. Multica/structured mode adds `result.json` per [delivery.md](references/delivery.md); otherwise attach only HTML. Extra evidence is delivered only on explicit request.
- Keep unmodified measurements, findings, SQL/results and downloaded inputs in a unique task-owned temporary workspace. Validate final report contents, coverage and offline operation; verify remote delivery when applicable; then close owned sessions and remove temporary copies. Preserve original inputs, capture bundles, shared caches, pre-existing reports and explicitly requested outputs. See [cleanup rules](references/tools.md#temporary-workspace-and-cleanup).
- On failure, report the incomplete state, retain validated final outputs needed for recovery, and disclose any temporary state retained. Never present unvalidated output as complete.
