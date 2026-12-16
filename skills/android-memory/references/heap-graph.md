# Perfetto Heap Graph backend

Select by actual contents, not filename. Original HPROF uses [official Shark](shark.md). ART Heap Graph uses `scripts/heap_graph_leaks.py`, identified as `engine=perfetto_heap_graph`, `engine_version=1.0`, `rule_version=3`. This backend is deterministic and graph-specific; it is not an official Shark execution or a claim of equivalent detector coverage.

## Lifecycle evidence

Check every reachable Activity subtype independently of display `--top`:

1. Prefer an actually recorded `android.app.Activity.mDestroyed` boolean.
2. Without that primitive, support the audited AOSP SDK29–36 cleanup combination only. Require the Activity-owned, initialized PhoneWindow/DecorView + platform FragmentController/host/FragmentManager chain, a completely readable ActivityThread.mActivities ArrayMap, absence of this object from the actual registry, and explicit nulls in Activity.mDecor, FragmentManager.mHost/mContainer, DecorView parent/attach-info.
3. Required reference fields must be present in recorded rows. Missing rows are unknown, not null. Potentially merged class layouts disable structural inference. Unknown SDK/layout, incomplete registry, inconsistent state or parser errors remain unassessed.
4. A positive lifecycle rule still requires a complete recorded strong GC-root path. If none is recorded, leave the object unassessed; do not invent a holder or count it as healthy.

The source audit is in [lifecycle-compatibility.md](lifecycle-compatibility.md). The structural rule is an AOSP inference, not a direct mDestroyed read, and OEM modifications can differ. It establishes rule-defined destroyed-state retention in one snapshot, not measured persistence or a proven cleanup cause. Several reachable Activities, a detached window, or a large retained subtree alone do not imply a leak.

## Prioritized reference traversal

The traversal adapts [Shark 2.14 PathFinder](https://github.com/square/leakcanary/blob/v2.14/shark/src/main/java/shark/internal/PathFinder.kt):

- Two FIFO queues: normal references first, deferred references after normal traversal completes.
- When a node queued for later is reached through a normal path, promote it and replace its predecessor. Stale queue entries are skipped.
- After entering the deferred phase, descendants also remain deferred.
- Deterministic root-kind/class and edge-ID ordering; retain actual intermediate fields. One selected path per matched Activity.

Supported input adaptation:

- ART `ROOT_JAVA_FRAME` roots are deferred as standalone roots. Normal roots can win even if their path is longer. JNI roots are **not** generically deprioritized.
- Exclude official Perfetto weak-reference edges and Reference-subclass referent edges, including soft-reference cache referents, when constructing strong retention paths.
- Preserve ART roots recorded in the graph. They do not have exactly the HPROF root set or ordering semantics.
- Thread/frame association and Java-local variable metadata are unavailable; do not reconstruct them or apply thread-name exclusions by guessing.
- Official Android library-leak matchers are not evaluated in this adapter. Missing primitive/device details prevent full matching; do not label a path as an official library leak or guess which fields should be deferred.

JSON preserves these limitations. `method=heap_graph_shark_inspired_two_queue_v1`, `priority=normal|deferred`, `global_shortest_guaranteed=false`. It is a prioritized path, not a globally fewest-edge guarantee. The generic traversal supports explicit deferred edges, but the production reader currently supplies normal strong edges and only the supported JAVA_FRAME root priority.

## Results and presentation

`studied_count`, `assessed_count`, `unassessed_count`, `non_match_count`, `leak_count` and per-object facts make coverage explicit. `complete` means every selected Activity was assessed under these limited rules; it is not universal leak detection. Partial results retain verified leaks and separately count unassessed objects. Zero matches with incomplete coverage must not be described as no leaks.

HTML uses the same report and GC-root overview, but renders actual graph edges and object IDs rather than fabricating a Shark LeakTrace object. Rule basis remains in the small `?` control. HPROF HTML continues to render original Shark text. AI may explain holders and cleanup responsibilities; it does not choose paths or replace either backend's verdicts.
