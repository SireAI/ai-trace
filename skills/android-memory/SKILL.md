---
name: android-memory
description: >-
  Analyze identified Perfetto ART Heap Graphs (android.java_hprof), AI Trace
  heap snapshot bundles, and HPROFs explicitly assigned to Perfetto/AI Trace.
  Explain large memory types, Activity instances, retention/leak evidence, and
  two-heap or version memory differences; capture heaps on request and follow
  up on this skill's JSON/HTML.
  Use for those artifacts plus 堆分析, 内存泄漏, Activity数量, 内存对比 or
  版本内存变化. Plain HPROF without Perfetto intent belongs to an HPROF skill;
  RSS-only traces and native-only heapprofd profiles use the base perfetto skill.
---

# Android Heap Memory

Answer the requested question with **measurements → targeted queries → evidence-backed explanation**. Scripts measure and render; the Agent investigates. Heap data is primary, system trace and source are optional supporting evidence. Keep skill instructions concise and in English; reports and explanations in Chinese.

## Select the workflow

Artifact context may come from this request or the ongoing conversation. Explicit invocation selects this skill, but does not establish that the input contains a heap. Verify `heap_graph_object`; a filename/extension alone is insufficient.

| Request | Workflow |
| --- | --- |
| One heap: overview, large types, Activity counts | [tools.md](references/tools.md): validate, then generate the unified memory report |
| Why so much memory? What retains it? Is it leaking? | Above, then [analysis.md](references/analysis.md): investigate relevant objects and owners |
| Two heaps: what grew/shrank, why versions differ | [diff.md](references/diff.md): measure both sides, then investigate major changes |
| Capture a heap | [tools.md](references/tools.md#capture): capture only when requested |

Use the bundled official `perfetto` skill for warm sessions, schema discovery and graph queries. Preserve the vendored skill. Its triage output is an investigative lead: a large class, JNI root or array does not establish a leak, and generic triage is insufficient for the deeper analysis requested here.

Plain HPROF without established Perfetto/AI Trace intent routes to an available HPROF specialist. RSS/Swap counters, native allocation profiles and Java allocation churn route to the base Perfetto workflows; they cannot substitute for a Java retention graph. Startup timing belongs to `android-startup`. Do not run both specialists merely because a bundle includes both files.

## Establish valid measurements

- Select exactly one `(upid, graph_sample_ts)` per side. Package names are parameters, never fixed; process restarts and secondary processes are separate. HPROF may have no process name.
- Inspect parser `error`/`data_loss`, graph completeness and accounting. No reported errors is not proof of completeness. The analyzer checks both heap/hprof stats and all positive parser errors. Unresolved errors keep conclusions partial and disable automatic leak verdicts.
- Use **reachable objects** for live-heap rankings and comparisons; show unreachable separately. The analyzer's `classes.java_bytes` includes both, so do not reuse it as a reachable Top 10.
- Class composition sums each object's Java self bytes once, plus separately recorded associated native bytes. Neither is full RSS/PSS/native/GPU memory. Missing native data is unavailable, not zero physical usage.
- Dominated/retained bytes include descendants. Nested subtrees overlap; never sum per-instance retained sizes or use them for an additive composition chart. Explorer branch totals are shortest-path aggregates, not dominator retention.
- Detect actual field-value availability. Perfetto ART Heap Graph generally records reference edges, not primitive values such as `mDestroyed`; some parsed HPROFs expose them. A table/column existing does not mean the selected objects have values. Empty checks do not certify no leaks.

## Investigate the important question

For a full analysis, identify the largest independent 1–3 issues: dominant reachable memory, unexpected Activity retention, or major increases/decreases. For a narrowly requested count/preview, answer that question without inventing an exhaustive leak investigation.

Actively query object size/count distributions, strong incoming references, owners and lifecycle evidence. Use [analysis.md](references/analysis.md) and scoped examples in [queries.md](references/queries.md). Explain what accounts for the bytes, what keeps the relevant population alive, and what evidence supports expected release. Do not stop at “Bitmap is large”, “JNI holds it”, or one sampled path. Cleanup nodes, caches and arrays require owner-specific interpretation.

Separate **measured change**, **verified holder**, and **cause/lifecycle judgment**. A supported count does not make a leak hypothesis supported. If evidence is missing, state the exact unresolved question and the next useful query, source check or controlled capture. Do not introduce app-side instrumentation or require APK changes by default.

## Deliver

- Keep complete measurements, findings and executed SQL/results during analysis in a unique task-owned temporary directory. Never edit measurements to fit an explanation. These are working files, not deliverables.
- Single heap: deliver exactly one Chinese HTML titled **内存组成与泄漏分析**, rendered by `render_memory.py` from complete `analyze_heap.py` JSON. Preserve composition charts, reachable/unreachable totals, Activity counts, reachable memory Top 10, all-class details, major retainers, detected leak traces. Do not render an AI cause-analysis chapter; keep Agent findings in separate JSON/Markdown. Omit the generic retained-object/reference-path chapter; keep those details in JSON for investigation. Do not additionally generate an Explorer/diagnostic HTML; `build_explorer.py` is only a compatibility entrypoint to this same renderer.
- The analyzer automatically checks every reachable Activity independently of `--top`: direct `mDestroyed` values, or the version-gated Android 15 cleanup rule. The latter requires an initialized platform FragmentManager, cleared host/container, removed Activity registry membership and detached/cleared window references. It is source-based lifecycle inference, not a direct field read. See `leak_detection.checks` for per-object evidence and unassessed coverage. This is Activity-specific detection, not Shark's full inspector set.
- Diff: use the Chinese diff HTML with before/after values, gross increases/decreases, net change, searchable type ranks, Activity changes and Agent findings. No standalone holder-path section; paths remain investigation data in JSON.
- For rule-identified leak results, use Shark-style LeakTrace presentation: checked/leaking object counts and one shortest valid GC-root path per leaking object, without confidence scores or suspicion labels. Collapse per-object detection reasons into a small question-mark control; omit the generic object/reference explorer chapter. Read [analysis.md](references/analysis.md#leak-path-presentation) for path selection and coverage rules; this presentation contract does not turn unresolved lifecycle candidates into detected leaks.
- HTML is standalone/offline, with no JSON download control. Keep labels plain, avoid repeated section explanations and generic advice. Display filtering never changes totals or raw JSON.
- Deliver only one persistent artifact: **`memory.html`**, including for a heap comparison unless the user explicitly requests a different filename. Link/attach only that HTML; do not attach JSON, Markdown, SQL, logs, screenshots or temporary paths. A short chat conclusion may accompany it. A data-only preview is not a completed cause analysis.

## Temporary files and completion

Read [tools.md](references/tools.md#temporary-workspace-and-cleanup) before running scripts. Put intermediate JSON, findings, SQL/results, screenshots, downloaded working copies and any base-Perfetto investigation Markdown inside one unique temporary workspace. Direct the final standalone HTML outside that workspace. If a collector auto-generates a preview HTML, keep that preview inside the workspace too.

Finish all investigation and verify the final HTML's contents, counts, paths, quality/coverage indications and offline independence before cleanup. Keep sufficient evidence and rule explanations in the report itself (collapsed controls are suitable); do not add an AI-analysis chapter to the single-heap report. After successful validation, close task-owned Trace Processor/browser/server resources and delete the entire task-owned temporary workspace. Do not leave working JSON or duplicate HTML beside `memory.html`.

Download URL-provided traces/heaps into that task-owned temporary workspace; after the conclusion and final HTML are validated, delete these downloaded copies too, including large `.pftrace`/`.ptrace`, `.hprof`, archives and unpacked working copies. Record download provenance while investigating, but do not retain the payload after successful delivery or replace it with another persistent copy.

Never delete pre-existing local input heaps/traces, original uploaded attachments, capture bundles/manifests, user-requested outputs, pre-existing reports or shared caches. Cleanup permission covers only copies downloaded/created for this analysis, not the remote source. Do not recursively clean a shared analysis directory. On failure/interruption, remove only known disposable task-owned intermediates; do not present an unvalidated report as complete. If temporary state must remain for recovery, disclose that briefly without attaching it. Explicit user requests to retain evidence override this default.

Capture is separate from analysis. A bundle records trace first, heap later; verify identity and ordering before joint attribution. `heapprofd` is an optional continuous native profiler, default off, not a Java Heap Graph switch.
