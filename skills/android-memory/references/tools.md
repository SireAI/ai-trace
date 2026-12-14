# Tools and artifacts

Commands are relative to this skill directory. Python 3.7+ standard library is sufficient. Scripts use the sibling official `perfetto/bin/trace_processor`; `--tp PATH` overrides it. Its first execution may download the native runtime. Use warm sessions for additional SQL and close them when finished.

## One heap

```bash
# Enumerate dumps; choose exactly one process instance and timestamp.
python3 scripts/analyze_heap.py /path/to/heap.pftrace --list
python3 scripts/analyze_heap.py /path/to/heap.pftrace \
  --upid 2 --snapshot-ts 123456 --output analysis/memory.json
# Snapshot directories resolve heap.pftrace and read manifest/context metadata.
python3 scripts/analyze_heap.py /path/to/snapshot-directory \
  --package com.example.app --output analysis/memory.json
```

`--package` matches one exact process name, not colon-suffixed subprocesses. HPROF may have no process name; use UPID/time. Read JSON `status`: `no_heap_graph` or `selection_required` is not success even if a file was written. Ambiguous inputs require a choice, not merging or silently picking the largest dump.

The analyzer writes complete measurement JSON and exactly one same-basename offline Chinese HTML titled **内存组成与泄漏分析**. This is the default and only single-heap report; do not generate an additional Explorer or diagnostic report.

It combines the original composition/retainer report with Activity counts, a reachable Java + associated-native Top 10 and the automatic leak chapter. Separate reachable/unreachable accounting from full-object composition. Keep full-class details expandable; retained subtrees can overlap and must not be added. The generic object/reference explorer remains removed.

Re-render measurements without reloading the heap (Agent findings stay in separate JSON/Markdown and are not displayed in this HTML):

```bash
python3 scripts/render_memory.py analysis/memory.json \
  --output analysis/memory.html
```

`build_explorer.py` remains a compatibility entrypoint to the same renderer. Without `--analysis`, it runs complete heap analysis and saves JSON plus one HTML (default `analysis/memory.html`). With `--analysis`, it validates file/snapshot identity and reuses the full measurements, writing only the requested HTML. It accepts `--findings` too. Legacy Explorer-only JSON is not a complete measurement input. Do not invoke both entrypoints to produce separate reports.

## Measurement and findings contracts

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
