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

The analyzer writes measurement JSON and a diagnostic HTML. For the default user-facing preview, pass the **resolved heap file**, same UPID/time, to:

```bash
python3 scripts/build_explorer.py /path/to/heap.pftrace \
  --upid 2 --snapshot-ts 123456 --output analysis/heap_explorer.html
```

Explorer accepts a file, not a bundle directory; it has no `--package` or mapping option. It writes HTML plus sibling JSON. It currently assumes native-size/class metadata columns used by the bundled runtime. Inspect schema and adapt queries if unsupported; an export error is not an empty heap. Run the integrity checks in [queries.md](queries.md) first: Explorer itself does not perform quality validation. If integrity remains unresolved, label the preview partial in the report and user response.

Default presentation:

- Overview: reachable Java/associated native and object counts; unreachable separate.
- Activity: subclass names, total/reachable/unreachable counts.
- Top 10 memory types: reachable Java self + recorded associated native, actual Java instance count.
- Official `experimental_flamegraph('graph', ...)`: Object Size/Count, Java/native filtering, search/highlight, focus and node details. Its shortest-path branch sizes are not dominator retained sizes. Native synthetic nodes participate in official graph counts; they are not extra Java objects or malloc events.

Do not use cached `ui.perfetto.dev` URLs as portable artifacts. Generated HTML needs neither a CDN nor browser local-cache state.

## Measurement and findings contracts

| Artifact/field | Meaning |
| --- | --- |
| `memory.json:snapshot`, `snapshots` | Selected identity and available dumps |
| `classes`, `composition`, `totals` | Full class/self-byte accounting, often including unreachable; use explicit reachable fields or query for live rankings |
| `retainers` | Per-object dominator subtree metrics; nested rows overlap |
| `rules`, `lifecycle_matches`, `candidates` | Tested lifecycle coverage and bounded investigative candidates, not universal leak detection |
| `quality`, `accounting`, `capabilities`, `queries` | Data limitations and reproducibility; capabilities may be file-wide |
| `capture_manifest`, `context_trace` | Optional association metadata requiring verification before causal use |
| `heap_explorer.json` | Reachable overview, Activity counts, Top 10 and complete exported graph nodes; not a replacement for full class measurements |
| `memory_findings.json` | Agent conclusions from additional queries; schema in [analysis.md](analysis.md) |

For selected object investigation use `analyze_heap.py --object-id N`; `--top`, `--max-path-nodes`, `--max-path-depth` control effort. A budget-limited path is incomplete. Do not interpret empty rule results as a negative leak test.

Explorer does not embed Agent findings. Deliver its HTML alongside a concise findings Markdown and separate findings JSON. If a detailed candidate report is useful, optionally render:

```bash
python3 scripts/render_memory.py analysis/memory.json \
  --findings analysis/memory_findings.json --output analysis/memory_diagnostic.html
```

This optional renderer does not query data or determine causes. Do not replace the default Explorer with its older category-heavy overview.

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
