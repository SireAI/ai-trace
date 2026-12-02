# Startup Cause Investigation

Use only the branches relevant to the dominant startup costs. Start from exact intervals in measurement JSON and actively query the trace through the official perfetto skill. Discover schemas before selecting fields. Save queries and results for every material conclusion.

## Select the top three non-Running factors

Rank cumulative S/D/R/R+ time by evidence-linked dependency or operation; also inspect the longest individual intervals. Merge repeated waits only when identity is established; otherwise use a clearly labeled operation-context candidate. Assign each main-thread interval once. Downstream owner/server time explains the wait and is not added to it. CPU totals, thread counts and Unknown are not wait factors.

For first-frame and fully-drawn traces, retain one timeline and split factor costs at first presentation. Record total and before/after time; label the factor before first frame, after first frame or crossing the milestone. Its percentage denominator is the stated milestone interval (before, after or full), not cumulative process CPU. Timing overlap alone does not establish that work gates either milestone.

Check whether S represents ordinary Looper idle, a timer, missing dispatch or a synchronous dependency. Identify the event that resumes startup work and, for fully-drawn, the reporting condition. Do not count all post-frame idle as avoidable delay. Retain unresolved large intervals as investigation priorities without declaring a blocking cause. Three is a target for deep investigation, not a requirement to invent three findings.

## Attribute app and system contributions

Follow **main thread → object/transaction/task → owner/server → owner work or blocking → release/completion → main continuation**. Query each available link through Perfetto; a wake chain is evidence of scheduling wakeups, not automatically a lock or task ownership chain.

- **App:** identify the synchronous call, initialization policy, task dependency or lock hold that puts main on the path. Suggest deferral, asynchronous work or shorter lock holds only when the observed dependency and milestone requirements support it.
- **System:** establish service execution, filesystem completion, scheduling competition or other recorded system behavior. Inspect actual server/owner operations; D, a kernel-thread name or concurrent system load alone cannot identify the request or prove a system bottleneck.
- **Mixed:** describe both the app's synchronous dependency and the system's completion delay. Do not force a single category or assign blame from process names.
- **Unknown:** record the exact missing object, transaction, owner, stack or completion link. Distinguish absent instrumentation from a query failure or an unsupported hypothesis.

For each prioritized factor save cumulative blocked/ready time, longest interval, stated interval percentage, source IDs, causal chain, attribution and actionable direction. Report observed cost separately from critical-path impact; do not promise savings equal to wait duration. If a cause remains unresolved, give a concrete next evidence target rather than generic optimization advice.

## CPU execution

Question: what work accounts for the main thread's Running time?

Expand the largest operations and their children. Intersect each interval with Running; inclusive slice wall time includes waits and nested work. Rank exclusive CPU and inspect phase/context to locate initialization, class/library loading, preferences, resources, inflation or drawing. Follow recorded children until the explanation is more specific than a lifecycle name. Distinguish instrumentation gaps from actual function attribution; sampled stacks may be needed when available instrumentation ends.

Determine whether work is required before the first frame before suggesting deferral. No causal dependency evidence means no quantified latency saving. CPU time cannot measure code volume or prove inefficiency without workload context.

## Scheduler delay: R / R+

Question: why did a ready main thread not execute?

Inspect longest ready intervals and cumulative delay. Query preceding/following sched slices, CPU placement/migration and recorded priority/affinity information. Check competing sched activity over the exact interval. `cpu_during_main_runnable` lists concurrent work across CPUs, not necessarily same-core competition. App/system load bins average intervals and can smooth peaks; confirm local evidence before attributing delay to contention. Frequency or thermal explanations require recorded supporting counters and context.

## Sleep/blocking: S / D

Question: which event or dependency allows the main thread to continue, and why is it delayed?

Use enclosing/child slices, args, flows, blocked functions and wakers. Context is not cause; a waker is not automatically the resource owner. S may be a synchronous dependency, timer or normal Looper idle; D does not automatically mean disk I/O. Aggregate repeated small waits as well as long single waits.

| Evidence branch | Follow | Required distinction |
|---|---|---|
| Synchronous Binder | Client transaction → server handling → reply; expand server work and waits | Transaction count vs state segments; client wall vs actual blocked time |
| Recorded lock contention | Monitor/lock ID → owner → owner's work/waits → release/wakeup | Futex or Locked name alone cannot identify a lock or owner |
| Worker/result wait | Submission/task ID → worker execution/dependencies → completion | Similar names or temporal overlap do not prove task identity |
| I/O | Request/object → execution/completion → continuation | D or io_wait alone cannot identify a particular file/request |
| Timer/Looper | Requested deadline/message → wake/dispatch → next startup work | Intentional idle vs avoidable delay requires startup dependency context |

Trace owners/servers recursively when their own dependencies explain the dominant delay. Count main-thread blocked time once; downstream costs explain it, not additional wall time. Use explicit event IDs to count Binder/lock/task events rather than counting scheduler segments. Negative Binder/flow queries do not prove absence of IPC.

For long waits, do not stop at naming the primitive. Investigate object, owner, dependency and release. If the trace omits these links, record which field/event is missing and which additional instrumentation could resolve it. Exhaust available evidence before recommending another recording.

## Other threads

Question: does this thread gate the main thread/first frame or delay scheduling?

Inspect high-CPU threads when a causal link or exact ready interval makes them relevant. Follow their operations and states; thread names alone do not identify their business work. Many new threads or high cumulative CPU can motivate a question, not establish the cause. Known births, first scheduling and lifetimes are distinct; do not infer creation from first-run timestamps.

## Stop and conclude

An investigation is complete when the main questions have evidence-backed answers or documented trace limits, not merely when statistics are rendered. Prioritize dominant work and waits; thresholds such as ≥100 ms or ≥10% of startup wall time are triage aids, not proof of severity. Smaller stalls may still matter on the first-frame path.

Check alternative explanations, temporal ordering, dependency identity and contradictory earlier frames. Single-trace analysis explains this run; it cannot establish regression, abnormality or guaranteed improvement without additional evidence. Summaries state concrete findings; detailed SQL, evidence, hypotheses and gaps stay in findings JSON.
