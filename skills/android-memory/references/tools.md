# Tools and artifacts

Commands are relative to this skill directory. Python 3.7+ standard library is sufficient. Scripts use the sibling official `perfetto/bin/trace_processor`; `--tp PATH` overrides it. Its first execution may download the native runtime. Use warm sessions for additional SQL and close them when finished.

## Temporary workspace and cleanup

The only persistent user deliverable is `memory.html`. Create a unique task-owned workspace with `tempfile.mkdtemp(prefix="ai-trace-memory-")` or `mktemp -d`, remember its exact path, and use it for all downloaded inputs, intermediate JSON, findings, SQL/results, investigation Markdown, preview HTML and screenshots. Never use a shared directory as the cleanup target.

For shell examples below, `ai_trace_work` is that unique directory. Keep it alive across query/investigation calls; do not remove it until analysis, final rendering and validation finish. Direct final HTML to the requested output directory, outside the workspace. Existing low-level scripts still write JSON/preview HTML by design; invoke them with temporary paths rather than changing their measurement contracts.

```bash
ai_trace_work="$(mktemp -d "${TMPDIR:-/tmp}/ai-trace-memory.XXXXXX")"
```

After investigation, render just the deliverable:

```bash
python3 scripts/render_memory.py "$ai_trace_work/memory.json" \
  --output /path/to/output/memory.html
```

Check that the output exists, opens offline, has the expected measurements/leak paths and preserves material data/coverage limitations without relying on deleted files. Finish required base-Perfetto investigation notes inside the temporary directory. Then close this task's query sessions and preview resources and delete precisely the owned workspace (for example `shutil.rmtree(task_work)` with the exact path returned by `mkdtemp`). Attach/link only `memory.html`.

Delete trace/heap copies downloaded from URLs for this run along with their archives/unpacked copies after the final conclusion and HTML are validated. Never keep a second permanent downloaded copy. Preserve pre-existing local inputs, uploaded originals, device capture originals/manifests and explicit user-requested retained outputs. On failure, clean known disposable intermediates safely; any recovery exception must be stated. Do not delete prior analysis folders or original inputs merely because they resemble temporary names.

## One heap

```bash
# Enumerate dumps; choose exactly one process instance and timestamp.
python3 scripts/analyze_heap.py /path/to/heap.pftrace --list
python3 scripts/analyze_heap.py /path/to/heap.pftrace \
  --upid 2 --snapshot-ts 123456 --output "$ai_trace_work/memory.json"
# Snapshot directories resolve heap.pftrace and read manifest/context metadata.
python3 scripts/analyze_heap.py /path/to/snapshot-directory \
  --package com.example.app --output "$ai_trace_work/memory.json"
```

`--package` matches one exact process name, not colon-suffixed subprocesses. HPROF may have no process name; use UPID/time. Read JSON `status`: `no_heap_graph` or `selection_required` is not success even if a file was written. Ambiguous inputs require a choice, not merging or silently picking the largest dump.

In the temporary workspace, the analyzer writes complete measurement JSON and one same-basename preview HTML titled **内存组成与泄漏分析**. Re-render the final deliverable outside that workspace as `memory.html`; delete the preview and JSON on completion. Do not deliver an additional Explorer or diagnostic report.

It combines the original composition/retainer report with Activity counts, a reachable Java + associated-native Top 10 and the automatic leak chapter. Separate reachable/unreachable accounting from full-object composition. Keep full-class details expandable; retained subtrees can overlap and must not be added. The generic object/reference explorer remains removed.

Re-render measurements without reloading the heap (Agent findings remain temporary JSON/Markdown and are not displayed in this HTML):

```bash
python3 scripts/render_memory.py "$ai_trace_work/memory.json" \
  --output /path/to/output/memory.html
```

`build_explorer.py` remains a compatibility entrypoint to the same renderer. Without `--analysis`, it runs complete heap analysis and saves JSON plus one HTML (default `analysis/memory.html`). With `--analysis`, it validates file/snapshot identity and reuses the full measurements, writing only the requested HTML. It accepts `--findings` too. Legacy Explorer-only JSON is not a complete measurement input. Do not invoke both entrypoints to produce separate reports.

## Working measurement and findings contracts

These JSON artifacts are complete while analysis is running, then deleted under the cleanup policy above; they are not extra user deliverables.

| Artifact/field | Meaning |
| --- | --- |
| `memory.json:snapshot`, `snapshots` | Selected identity and available dumps |
| `classes`, `composition`, `totals` | Full class/self-byte accounting, often including unreachable; use explicit reachable fields or query for live rankings |
| `retainers` | Per-object dominator subtree metrics; nested rows overlap |
| `rules`, `lifecycle_matches`, `candidates` | Tested lifecycle coverage and bounded investigative candidates, not universal leak detection |
| `leak_detection` | Full reachable Activity census; per-instance direct/versioned structural rule facts; matched objects with exactly one globally shortest valid root path; independent of legacy candidate budgets |
| `quality`, `accounting`, `capabilities`, `queries` | Data limitations and reproducibility; capabilities may be file-wide |
| `capture_manifest`, `context_trace` | Optional association metadata requiring verification before causal use |
| `memory_findings.json` | Agent conclusions from additional queries; schema in [analysis.md](analysis.md) |

For selected object investigation use `analyze_heap.py --object-id N`; `--top`, `--max-path-nodes`, `--max-path-depth` control effort. A budget-limited path is incomplete. Do not interpret empty rule results as a negative leak test.

The unified HTML retains composition, Activity, types and major retainers; it has no AI cause-analysis chapter. The legacy `--findings` option is accepted for compatibility but does not display findings. Omit the generic retained-object/reference-path chapter; preserve its evidence in measurement JSON. Its memory-leak chapter appears only when `leak_detection.leak_count > 0`; the summary shows only leaking-object count and GC-root counts from the single selected path per object. Per-object detection reasons are collapsed into question-mark controls. There are no confidence/suspicion labels or duplicate leak paths. Full coverage checks remain in JSON.

## Two heaps

Read [diff.md](diff.md). Use `diff_heap.py` for raw class deltas and `render_heap_diff.py` to attach Agent findings. Diff HTML deliberately omits a separate holder-path chapter. Path evidence remains available to the Agent in JSON.

## Capture

```bash
python3 scripts/capture_heap.py --package com.example.app --output snapshots/heap.pftrace
python3 scripts/capture_heap.py --serial DEVICE --package com.example.app --output snapshots/heap.pftrace
```

Requires a running app, supported Android (11+) and profiling access. Release APK support depends on device/OS and app profileable/debuggable policy, not the filename. The helper does not restart, force-stop, request GC or modify APKs. Heap capture can pause the app and perturb memory: do not call it a zero-overhead simultaneous snapshot. Parsed graph and error/data-loss checks determine capture success; nonempty output alone does not. Remote raw output is retained on failure.

From the **project checkout**, the recorder additionally supports:

```bash
python3 perfetto_ring.py start com.example.app
python3 perfetto_ring.py start com.example.app --heapprofd --sampling-interval-bytes 16384 --heap-dump-interval-ms 10000
python3 perfetto_ring.py snapshot snapshots --heap-graph --package com.example.app
```

The recorder is not an installed skill script. `--heapprofd` is an opt-in continuous native allocation sampler, default off, adding a dedicated 16 MiB ring plus profiler overhead. Native incremental history may be overwritten; validate sampling and baseline/free coverage before claiming outstanding lifetime memory. It does not collect Java object graphs.

`--heap-graph` clones historical `trace.pftrace` first, then separately captures `heap.pftrace`. `manifest.json` records ordering, device/boot/PID/start-time identity, validation and failures. A failed heap keeps a successful trace. Process changes invalidate joint attribution; an independently valid heap can still be analyzed on its own. These files are not merged or atomic.
