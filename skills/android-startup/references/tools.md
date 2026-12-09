# Tools and Measurement Contract

For paired startup analysis, use [diff.md](diff.md) and `scripts/diff_startup.py`.

## Collect

Python 3.7+, standard library only. Use the official perfetto skill's Trace Processor via PATH, a sibling `perfetto/bin/trace_processor`, or `--tp`.

```bash
python3 <skill-dir>/scripts/analyze_startup.py TRACE --package PACKAGE \
  --breakdown --details --output analysis/startup.json
```

This saves measurement JSON and same-basename offline HTML. Options: `--list` lists packages; `--html PATH` selects HTML output; `--tp PATH` selects Trace Processor. For boundary-only requests omit `--breakdown`. Reuse matching existing JSON rather than reparsing solely for presentation.

`--remote SESSION` reuses a caller-owned official Trace Processor session in both `analyze_startup.py` and `add_fulldrawn.py`. The Diff CLI manages and closes its own sessions; standalone callers manage their session lifetime.

Measurements include absolute nanoseconds, boundary evidence, UPID/UTID and slice/state IDs, main states/slices, exclusive CPU attribution, thread CPU, waits, optional dependency evidence, coverage checks, executed SQL and trace provenance. Keep original measurements separate from AI findings.

## Fully-drawn and fused report

After detailed first-frame measurement, search for fully-drawn in the same trace:

```bash
python3 <skill-dir>/scripts/add_fulldrawn.py analysis/startup.json \
  --tp <perfetto-skill-dir>/bin/trace_processor --output analysis/startup_fused.json
```

The helper requires one target-Activity report on the main thread in the same process instance; it matches the first-latched Activity and searches a bounded 10s window, ending at the next detected startup when available. Missing/ambiguous reports remain unknown. The endpoint is the report slice start, not its end or the next frame presentation. Reports before first presentation require investigation rather than forced fusion.

Render fused JSON with the same renderer and findings. It preserves the first-frame breakdown and adds `fulldrawn.breakdown`. Each graphic shows before-first-frame, after-first-frame and full-interval values; percentages use the corresponding interval totals (wall time, main Running, selected state or other-thread CPU). Rows under 1 ms combined time are hidden; raw JSON and timeline remain complete. First-frame-only reports remain supported.

## Boundary checks

Start is the beginning of `Start proc: PACKAGE`, a framework request rather than exact fork time. End is `ts + dur` of the first app content buffer's SF Actual DisplayFrame; not app slice completion, framework launch end, tap latency, standard TTID or business readiness.

Prefer app `latchBuffer` → enclosing `commit TOKEN` → SF Actual DisplayFrame. The fallback official TTID token → app frame → display frame can select a later frame if the true first buffer has `vsyncId=-1`; check earlier-buffer evidence. Exclude splash/background/animation layers. Contradictory evidence invalidates the selected endpoint.

The collector associates initialization/requests within two seconds before framework launch, requiring a unique initialized process instance. `confirmed` is evidence completeness under this heuristic, not universal OEM proof. Missing startup records, multiple instances, out-of-window initialization or ambiguous frames require raw investigation.

## Accounting checks

- Main states partition the startup interval. Check zero `accounting_error_ns`, conflicting-state time and Running minus independently summed sched CPU. Do not interpret a difference as a real performance cause before resolving data quality.
- Unknown may include pre-creation time or missing history. Unknown creation timestamps cannot identify the split.
- CPU operation attribution uses the deepest active slice; parent exclusive time excludes children. Unknown/unenclosed Running stays uninstrumented. Top ten + remainder = total.
- State-context attribution uses the deepest slice fully containing each state segment; it locates a wait, not its cause. State segments are not Binder/lock/task event counts.
- Percentages: states / startup wall; operations / main Running; state contexts / that state total; other-thread CPU / startup wall. Each displayed group has a total. Rounding affects display only.
- All other running threads in the selected UPID are retained. Process CPU sums parallel work and may exceed wall time. Secondary processes and SF/system CPU are outside that process total.

## Record investigations

Save validated SQL/result files alongside findings. Each finding records the question, answer, evidence and limitations; HTML renders `summary` and optional evidence-based `visual` nodes.

```json
{
  "findings": [{
    "startup_id": 1,
    "question": "What blocks the main thread in the dominant wait?",
    "status": "unresolved",
    "answer": "Specific evidence-based answer or precise missing evidence",
    "query_files": ["analysis/investigation.sql"],
    "result_files": ["analysis/investigation.csv"],
    "evidence": [{"state_id": 123, "start_ts_ns": 100, "end_ts_ns": 200}],
    "interval": "before_first_frame",
    "attribution": "unknown",
    "observed_wait_ms": 0,
    "longest_wait_ms": 0,
    "interval_share_pct": 0,
    "percentage_basis": "before-first-frame wall duration",
    "dependency_chain": [],
    "unknowns": [],
    "summary": "简明中文结论：主要操作或依赖、耗时、具体原因或证据缺口。"
  }]
}
```

Use actual trace IDs and results, not example values. For top non-Running factors, `interval` is `before_first_frame`, `after_first_frame` or `cross_milestone`; `attribution` is `app`, `system`, `mixed` or `unknown`. Store before/after costs for cross-milestone factors and state the denominator of each percentage. Include the app/system explanation and evidence-backed direction in `answer` and the concise Chinese `summary`. Optional fields with unavailable measurements should be omitted, not set to fabricated zero values. Status is `supported`, `hypothesis` or `unresolved`; distinguish an observation from a proven cause. Optional `impact_ms` quantifies observed cost; `critical_path_impact_ms` requires causal evidence. Do not copy prior findings to a new trace without revalidation.

## Render

```bash
python3 <skill-dir>/scripts/render_startup.py analysis/startup.json \
  --findings analysis/findings.json --output analysis/startup.html
```

No trace reload is needed. Preserve five sections and concise Chinese presentation; original thread/slice names remain unchanged. Measurement JSON and findings JSON are separate deliverables, even though HTML embeds measurements. Verify every CPU/state total and inspect the report before delivery.
