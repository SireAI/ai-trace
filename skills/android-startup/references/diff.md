# Compare startup runs

Answer: **What accounts for the duration change, and which dependency or operation explains the major increases?** Use one selected startup per side. Scripts measure and render; the Agent queries both traces to investigate causes. Preserve the single-run boundary and causality rules.

## Run

```bash
python3 scripts/diff_startup.py before.pftrace after.pftrace \
  --package com.example.app --before-label v1 --after-label v2 \
  --scenario "同设备；相同页面与启动操作" \
  --output analysis/startup_diff.json
```

Inputs can independently be traces or existing detailed measurement JSONs, including fused JSON. Raw trace collection reuses the established collector and fully-drawn helper in warm Perfetto sessions. Existing JSON is read offline without silently reopening/recollecting its trace; insufficient raw data requires remeasurement, not subtraction of rounded Top 10. Legacy JSON without full parser error stats remains quality-unverified.

Use `--list` to enumerate detected startup IDs, then `--before-id N --after-id M` to select. IDs are local to each trace. More than one candidate requires explicit selection, even if only one is confirmed. `--package` is shared; side-specific `--before-package/--after-package` override it. No hardcoded package. Both sides must have confirmed Start proc → first app-content SF Actual DisplayFrame boundaries and detailed raw main states/slices. Unknown boundaries cannot be turned into zero-duration measurements.

Each side independently preserves framework cold/warm classification, initialization, prestart and presentation evidence. The custom interval differs from framework TTID and may capture OEM preinitialization before a warm launch. Check first-latched Activity/page and process identity; do not compare different pages as equivalent launches just because packages match.

## Compare three intervals

| Key | Interval |
| --- | --- |
| `first_frame` | Start proc request → first content SF Actual DisplayFrame end |
| `after_first_frame` | First presentation → target Activity reportFullyDrawn start |
| `fulldrawn` | Start proc request → reportFullyDrawn start |

Fully-drawn requires both sides to have confirmed matching-Activity reports. If absent or ambiguous, compare first frame and mark the other intervals unavailable. Endpoint semantics do not change between single and paired analysis. The helper's bounded report discovery is a heuristic; a missing report is not proof the app never calls it.

Raw nanosecond accounting clips states/slices to each interval and assigns exclusive Running to the deepest active slice. Full raw operations are preserved, not just Top 10. First-frame/fully-drawn redundant raw measurements must agree in the shared interval. Other-thread CPU for the later interval subtracts same-trace UTIDs before cross-trace name aggregation.

- Main states partition the interval, including Unknown/conflicting states. Sum of state deltas must equal wall-duration delta exactly. Unknown is coverage, not a cause.
- Running operations use exact full names and exclusive CPU. `count` is distinct slices receiving exclusive Running, not all calls or method invocations. Uninstrumented CPU has no reliable invocation count. Parent+child wall times must not be added.
- Non-Running context uses `(state, full slice name)`. Cumulative durations are disjoint, but one state record can span several operation contexts. `count` is distinct state records per group, not Binder/lock/task counts; longest means continuous state+context segment. Enclosing operation and waker are clues, not proven dependencies.
- Other threads aggregate exact names, preserving IDs in measurements. No cross-trace TID/UTID matching, guessed thread-pool renaming or automatic mapping of dynamic slice names. Counts mean threads that received CPU in the interval, not all created threads. Unmatched names are added/removed observations, not proof of added/removed code.
- Percentage bases: states/wall; Running operations/main Running; non-Running context/that state; other-thread CPU/wall. Show absolute time changes and distinguish percent change from percentage-point share changes. Parallel thread CPU can exceed wall time and is not additive startup delay.

## Investigate both sides

First establish comparability: device/OS/build, target Activity/page, launch method, process/cache state, prelaunch, temperature/power policy and capture configuration. Scenario labels are user-provided context, not verification. Different or unknown conditions allow qualified observations; do not label a version regression from one uncontrolled pair.

Prioritize the largest independent 1–3 increases, emphasizing main-thread non-Running, while checking costly Running changes. Rank reductions too: improvements can mask a larger regression elsewhere.

1. Locate changed operations in each trace and inspect exact intervals, children and arguments. Distinguish changed call population from changed per-operation CPU/wall cost. CPU-attributed slice counts alone are insufficient to establish invocation frequency.
2. For S/D growth, establish awaited object/transaction/task, owner/server, its work or dependencies, and completion. Query actual Binder/lock/I/O event counts when available; do not copy state-record counts into those claims.
3. For R/R+ growth, inspect scheduler placement, priority/affinity, competing same-core work and wakeup-to-run timing. More threads/CPU do not alone prove scheduling contention.
4. Check whether each change gates first presentation or reportFullyDrawn. Normal post-first-frame idle is not automatically an optimizable wait. Dependency costs can describe the same main-thread interval; do not add them again to state contributions.
5. Relate verified app/system behavior to supplied code/version differences when available. Quantified state differences explain accounting; only dependency evidence explains mechanisms. Potential savings require separate evidence and cannot be inferred by summing all increases.

If available evidence runs out, record the missing causal link and useful targeted validation. Do not copy single-run findings into the pair without revalidation. Creating the comparison alone is complete for a data-preview request, not for a requested cause investigation.

## Deliver

`startup_diff.json` preserves both measurements/provenance, selected identities, complete interval/component rows, exact deltas, counts, coverage and accounting. Treat `status=partial` as a data limitation; zero accounting error is internal consistency, not trace completeness. Full parser errors are file-wide and may require scope investigation.

Save Agent investigation separately:

```json
{
  "findings": [{
    "title": "Concrete Chinese change explanation",
    "interval": "first_frame",
    "status": "hypothesis",
    "summary": "Before/after wait or CPU; verified dependency; app/system explanation or exact missing link.",
    "attribution": "app",
    "observed_delta_ms": 0,
    "recommendation": "Evidence-based action or targeted validation",
    "before_evidence": [{"sql": "Executed query", "result_file": "analysis/before.csv"}],
    "after_evidence": [{"sql": "Executed query", "result_file": "analysis/after.csv"}],
    "comparability_basis": "Verified scenario facts and limitations"
  }]
}
```

Use actual values, omit unavailable measurements. `interval` is `first_frame`, `after_first_frame`, `fulldrawn` or `cross_milestone`; status is `supported`, `hypothesis` or `unresolved`. Attribution is `app`, `system`, `mixed` or `unknown`. A supported measurement does not make its hypothesized mechanism supported.

```bash
python3 scripts/render_startup_diff.py analysis/startup_diff.json \
  --findings analysis/startup_diff_findings.json --output analysis/startup_diff.html
```

HTML is offline Chinese with five sections: overall main states/timelines, Running, other main states grouped by state, other-thread CPU and concise AI causes. All three interval selectors are supported; unavailable intervals are explicit. Timelines share a true millisecond scale; no percentage stretching. Absolute delta below 1 ms is hidden by default for operation/thread rows with an option to reveal; states/totals/timeline and JSON remain complete. Tables cap display at 500 rows; search narrows the view. A display filter is not the Agent's significance threshold. Findings are concise; full SQL/evidence stays in JSON and the reproducible Markdown report.
