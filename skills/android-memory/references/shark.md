# Official Shark contract

HPROF leak analysis directly executes **Shark 2.14**, not a port or an AI-selected path. The adapter in `scripts/shark/AiTraceShark.java` calls `HeapAnalyzer.analyze` with the same settings as [official shark-cli v2.14 AnalyzeCommand](https://github.com/square/leakcanary/blob/v2.14/shark-cli/src/main/java/shark/AnalyzeCommand.kt):

- `FilteringLeakingObjectFinder(AndroidObjectInspectors.appLeakingObjectFilters)`
- `AndroidReferenceMatchers.appDefaults`
- `AndroidObjectInspectors.appDefaults`
- `AndroidMetadataExtractor`
- `computeRetainedHeapSize = true`, no ProGuard mapping

No additional lifecycle rules, root priority, reference exclusions, object filters, path truncation or AI path selection. Reference matching, prioritized traversal, application/library grouping, unreachable candidates, suspected reference annotations and LeakTrace text all come from Shark. Preserve all official traces and ordering, including nested-object behavior; do not enforce a separate globally-shortest-path or one-path-per-original-candidate policy. The adapter captures candidate count without modifying the official candidate set.

## Inputs and limits

- Requires an **original Android HPROF** with the Android metadata and fields needed by the official defaults. A file extension is insufficient; verify its header and official parser result. Prefer the original dump over transformed MAT dumps.
- Perfetto Heap Graph cannot be passed to Shark. Do not convert incomplete graph data into a fabricated HPROF or infer missing primitive flags. Route it to the separate [Heap Graph backend](heap-graph.md), not to this engine; disclose its different rule coverage and missing metadata.
- Missing JDK, dependency download failure or official engine failure is incomplete analysis, never zero leaks; no heuristic fallback.
- Zero official findings is limited to this version's default detectors and this snapshot; it is not universal absence of leaks or measured persistence.
- Shark IDs and Perfetto object IDs are different namespaces. Official public LeakTrace omits object IDs; do not invent IDs or join traces to Perfetto objects by class name.
- Shark retained bytes and Perfetto Java/native retained metrics have different contracts. Do not relabel one as the other or add overlapping subtree sizes.

## Runtime and commands

Requires **JDK 11+** including Java source-file execution. Python uses only the standard library. On first HPROF analysis, `scripts/shark_analysis.py` downloads nine pinned JARs from Maven Central and verifies SHA-256 against `scripts/shark/dependencies.json`. Cache defaults to `~/.cache/ai-trace/shark/2.14`; `AI_TRACE_SHARK_CACHE` overrides it. Shared verified runtime cache is not a task artifact and must not be deleted at cleanup.

Composition + official leakage in one report:

```bash
python3 scripts/analyze_heap.py /path/to/original.hprof \
  --output "$ai_trace_work/memory.json" --html /path/to/output/memory.html
```

Official leakage data only (temporary intermediate, no extra deliverable):

```bash
python3 scripts/shark_analysis.py /path/to/original.hprof \
  --output "$ai_trace_work/shark.json"
```

The standalone command exits nonzero on an official analysis failure. Unified composition can remain valid even when `leak_detection.status != ok`; always inspect that status and `complete`, not only top-level `status`.

## Output

`leak_detection` includes `engine=shark`, `engine_version=2.14`, `configuration`, `status`, `candidate_count`, `application_leaks`, `library_leaks`, `unreachable_objects`, `metadata`, `analysis_text`. `leak_count` counts official output traces, not the original candidates; Shark may collapse nested paths. It is null when unsupported/failed. Groups preserve official signatures and library classifications. Each trace preserves `text`, `gc_root_type`, reference descriptions/suspect flags, leaking-object labels/reasons, and retained counts/bytes. `complete` means the engine completed its configured analysis, not that every possible leak was tested.

HTML escapes and renders **the original `LeakTrace.toString()` text**. No hand-built LeakTrace or re-ranked path. No AI rewriting of official verdicts. Unsupported/failed analysis is disclosed rather than rendered as a clean leak result.

AI may explain official findings using source/context, but must not add its own leak verdicts, library classification or replacement reference paths.
