# Compare two heaps

Compare Perfetto Heap Graphs, AI Trace bundle directories, or HPROFs explicitly assigned to this workflow. Goal: **what changed, how much, which population/owner accounts for it, and what supports the explanation?** A snapshot difference is not automatically a version regression or leak.

## Measure

Use the task-owned temporary workspace and cleanup policy in [tools.md](tools.md#temporary-workspace-and-cleanup). Download both URL inputs there; never retain downloaded payloads after successful completion. Local originals remain untouched.

```bash
python3 scripts/diff_heap.py before/heap.pftrace after/heap.pftrace \
  --before-label v1.0 --after-label v1.1 \
  --scenario "同设备；进入首页后静置30秒" \
  --output "$ai_trace_work/memory_diff.json" --html "$ai_trace_work/preview.html"
```

Choose each snapshot using `--before-upid/--before-ts` and `--after-upid/--after-ts`; exact process selectors are `--before-package/--after-package`. HPROF often lacks a process name. No zero/multiple matches, cross-file object-ID matching or merging of dumps.

Before version attribution, establish device/OS, app/build/mapping, page/business state, operation history, time since startup/action, and GC/cleanup conditions. Labels and `--scenario` record claims, not verified equivalence. Missing context permits a qualified snapshot comparison, not a causal version conclusion. Do not silently force GC to manufacture comparability.

`--before-mapping/--after-mapping` accept corresponding R8/ProGuard text files. They normalize class names (arrays and class objects included), not reference fields. Different obfuscated names without matching maps can produce false added/removed identities. Class merging/splitting and same-name ClassLoaders remain limitations; originals/type IDs are preserved. Compare reliably named types when the rest cannot be aligned.

Default metrics use reachable objects, summing per-class Java self and associated native bytes once, with counts and average instance sizes. Unreachable deltas are separate because GC timing can dominate them. Check `status`, both quality records and `accounting_error`; nonzero accounting or unresolved errors prevent a complete result. Native column availability alone does not prove comparable native coverage across formats/OS versions.

## Find and investigate the major changes

Rank growth and reduction separately. Report gross growth, gross reduction and net delta; reductions elsewhere can conceal a regression. For the main independent 1–3 changes, actively query **both** heaps using official Perfetto and [queries.md](queries.md):

1. **Count or size?** Compare counts, Java/native contributions and size distributions, not just averages. Separate new/disappeared classes from matched types. Zero baseline means “new”, not infinite growth.
2. **Which population/owner?** Compare actual strong incoming fields and distinct targets by holder. Investigate important owning caches, screens or tasks. Counts overlap across holders and must not be summed as a partition. Net-flat classes can hide offsetting population changes.
3. **Is it one cause?** Separate payload from owner and management nodes. Inspect shared/nested objects before aggregating savings. Cleaner/Destructor growth may describe cleanup bookkeeping, not equivalent growth in native payload.
4. **Why retained?** Check complete root paths, alternate holders and lifecycle evidence. Without expected-release evidence, call it increased retention rather than a leak. Activity count growth does not establish destroyed state.
5. **What changed in the version?** When matching source is available, connect the measured population and ownership to actual code/lifetime changes. Otherwise state what is measured and which code/lifecycle fact is missing. Do not blame a commit from heap deltas alone.

Measurements → holder association → version/lifecycle mechanism are separate claims. One can be supported while the others remain hypotheses. Follow [analysis.md](analysis.md) for lifetime, native and retention semantics.

## Representative path evidence

The script samples the top three byte increases and decreases, up to two largest-retained instances per type/side. `--context-top` and `--instances-per-type` tune this; `--context-top 0` skips automatic paths when they are unnecessary. Paths remain JSON evidence for investigation, not a separate HTML section.

Samples use official strong-reference BFS and actual reference fields. A depth-limited path is incomplete; absent type differs from missing path. Samples are independent per side, not corresponding objects or all-population path diffs. Identical signatures do not prove owners/populations unchanged; different signatures do not establish the cause of growth. Individual retained subtrees can overlap and must not be summed as class retention.

## Deliver

Only `/path/to/output/memory.html` is a persistent deliverable. The JSON, findings, SQL/results and Markdown below are working artifacts in `$ai_trace_work`; do not attach them. Finish both-side investigation and validate the standalone report, then close sessions and delete that entire owned workspace, including both downloaded heap copies.

- `memory_diff.json`: both complete class measurements, reachable/unreachable deltas, Activity counts, quality, accounting, SQL logs and representative paths.
- `memory_diff_findings.json`: Agent conclusions after investigation, with `findings[]` entries: `title`, `status` (`supported`, `hypothesis`, `unresolved`), `explanation`, `recommendation`, `types`, `before_evidence`, `after_evidence`, `comparability_basis`. Evidence includes executed SQL/results or source locations. Preserve measurements unchanged.
- Chinese standalone HTML: before/after/delta/percent, gross growth/reduction/net, searchable type ranks with shared scale and contribution shares, Activity counts and Agent findings. No standalone holder-path section or JSON download control.
- Reproducible Chinese Markdown for a full investigation: dominant causes, supporting numbers/queries, caveats and useful validation. If only measuring/previewing, say so rather than inventing causes.

```bash
python3 scripts/render_heap_diff.py "$ai_trace_work/memory_diff.json" \
  --findings "$ai_trace_work/memory_diff_findings.json" --output /path/to/output/memory.html
```

Default HTML filtering hides absolute changes below 1 KiB (or five instances in count mode); users can reveal them. All totals, contribution denominators and JSON use complete data. Search narrows the displayed population and its contribution denominator. HTML filtering is not an analysis significance threshold: a small lifecycle violation may still matter.
