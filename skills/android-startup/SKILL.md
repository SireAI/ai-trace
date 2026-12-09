---
name: android-startup
description: >-
  Analyze Android startup performance from an identified Perfetto system trace
  (.pftrace, .perfetto-trace, or a confirmed Perfetto .pb), or continue its
  generated startup JSON/HTML report. Select when the request combines that
  artifact context with cold/warm startup, first frame, TTID, reportFullyDrawn,
  TTFD, 启动耗时, 首帧, 启动对比, 版本启动变化, or startup main-thread CPU/waits.
  Supports single runs and paired trace/measurement comparisons. A trace already supplied
  in the conversation qualifies. Generic startup advice or source-only work
  without a Perfetto artifact does not select this skill automatically.
---

# Android Startup Performance

## Selection and artifact routing

- Automatic selection requires both a known Perfetto artifact/workflow and a startup-analysis goal. Explicit `$android-startup` invocation also selects this skill; if evidence is missing, identify what is needed before measurement.
- Accept an attached/local/linked system trace, an identified trace from prior conversation, or follow-up on this skill's startup measurement/findings JSON and HTML. A package name, log, screenshot, generic `.pb`/JSON/HTML file, or the word "trace" alone does not establish a Perfetto artifact.
- "Analyze startup in this Perfetto trace" selects this skill. "Optimize app startup" with only source code uses the relevant code workflow. "Analyze this Perfetto trace" without a startup goal starts with the base `perfetto` skill to identify the question/data.
- Heap composition, retained objects and GC-root paths belong to `android-memory` when its artifact requirements match. Standalone frame-jank, general CPU, power and native allocation questions use base `perfetto` workflows. GC/allocations encountered while explaining a startup remain supporting startup evidence.
- If both startup and heap analysis are requested, use each specialist for its own artifact and question; share only verified context. Do not infer heap contents from a `.pftrace` suffix.

Answer: **Why is the main thread not Running, what are the top three contributing dependencies, and what app/system behavior explains them?** Explain the observed run; without a baseline, do not label total duration abnormal.

Use the official `perfetto` skill for trace queries. Bundled scripts collect measurements and render reports; the agent performs causal investigation. Generating tables is not a completed performance analysis. Scope is trace analysis, including a selected pair of startups; no recording or device changes.

For two traces or detailed measurement JSONs, use [diff.md](references/diff.md). Run `scripts/diff_startup.py` to compare one explicitly selected startup per side, then investigate the major changes in both traces. Keep the existing milestone definitions. Single-pair differences are observations, not proof of a version regression. Follow the single-run evidence rules below on each side.

## 1. Establish the interval

Read [tools.md](references/tools.md), then collect detailed startup measurements for the requested package. Search for fully-drawn reports with the bundled helper; include confirmed first-frame and fully-drawn milestones in one report when available. Auto-select only a unique candidate; never hardcode a package.

The project defines cold initialization as **Start proc request → first app content buffer's SF Actual DisplayFrame end**. Require a unique process request, target-process initialization and first-buffer presentation evidence. Preserve framework warm/cold classification independently: OEM prelaunch can initialize a process before a framework warm launch. Missing evidence means unknown, not absent.

Check boundary evidence and coverage before attribution. If ambiguous, use Perfetto raw queries to resolve it; if unresolved, explain the boundary limitation instead of reporting a definitive startup cause.

## 2. Choose investigation questions

Prioritize the **top three main-thread non-Running factors** across S, D and R/R+. Rank by cumulative, non-overlapping main-thread time; inspect longest single stalls too. Group repeated waits by verified dependency or operation, not merely state or thread name. Exclude Unknown from cause ranking and distinguish normal Looper idle from waits that gate a startup milestone.

For each factor ask: **What is awaited, who completes it, why does completion take time, and what belongs to the app or system?** Use [performance.md](references/performance.md) for ranking and attribution. Top three is an investigation priority, not a quota of proven causes; preserve precise unresolved questions when evidence runs out.

When fully-drawn data exists, analyze one continuous Start proc → reportFullyDrawn interval with first presentation as an intermediate milestone. Label factors before first frame, after first frame, or crossing it; retain each milestone's timing. CPU execution and other threads remain supporting evidence, particularly work that explains an awaited dependency.

## 3. Investigate with Perfetto

Read the official skill's querying workflow. Load a warm session, discover relevant schemas/modules, and execute targeted SQL. Use [performance.md](references/performance.md) for component-specific evidence checks.

- **Running:** expand costly operations; intersect child slices with Running; distinguish exclusive CPU, inclusive CPU and wall duration. Trace initialization, loading, layout or rendering work to the most specific recorded operation.
- **R/R+:** inspect exact ready intervals, scheduler placement, competing work and available affinity/priority evidence. Concurrent CPU alone does not establish contention.
- **S/D:** establish the wait primitive and dependency. Follow Binder servers/replies, recorded lock owners, worker completion or I/O events; inspect why the dependency takes time.
- **Other threads:** investigate their work when it explains a main-thread dependency or demonstrated scheduling delay. Their cumulative CPU is not additive startup latency.

For a material wait, continue beyond “waiting for a lock/Binder”: determine the object or transaction, owner/server, its work or blocking dependency, and completion/release when the trace records them. Use nested dependencies to explain the same wait, not to count its latency again. A one-second lock wait demands owner investigation, not a state label.

Continue until evidence supports an explanation or concrete trace limitations prevent further resolution. Do not defer queries that can be answered now. Missing data, failed queries and unsupported hypotheses must remain distinct.

## 4. Validate the explanation

For each candidate cause:

- Tie it to a thread/process instance, exact interval and source evidence.
- Check whether it gates first presentation or reportFullyDrawn; distinguish observed cost from proven startup delay and potential savings.
- Check alternative explanations and contradictory earlier events.
- Separate supported facts, hypotheses and unresolved dependencies. No invented lock identity, owner or call stack.

Keep source measurements unchanged. Save executed SQL/results and investigation records in findings JSON as described in [tools.md](references/tools.md). A supported observation such as “CPU is largest” is not by itself a root-cause finding.

## 5. Deliver a concise report

Render the existing measurement JSON with the completed findings. HTML stays in Chinese with five sections: main states; main Running operations; other main states grouped by state; all other running-thread CPU; concise AI conclusions. The renderer owns formatting; do not rebuild tables or add investigation logs to HTML.

Section 5 presents the top non-Running factors: **factor and milestone interval; cumulative wait, longest stall and interval share; dependency chain; app/system contribution and evidence-backed investigation or improvement direction**. Keep the summary concise and Chinese. Rank observed time separately from proven critical-path impact or potential savings. Do not repeat composition statistics as causes or fill three slots with speculation. For unresolved factors name the specific missing causal link after exhausting available queries. Detailed hypotheses, queries and limitations stay in findings JSON.

Deliver measurement JSON, findings JSON and HTML. Verify accounting and rendered output. Do not display internal startup IDs, investigation badges, JSON download controls or generic uncertainty narratives in HTML; retain detailed evidence in JSON.
