# Perfetto Android 内存分析能力调研

调研日期：2026-12-02。对照 Perfetto 官网、Google 官方源码、项目内置官方 v59.1 skill；使用本机 Trace Processor v59.1 验证基础内存/GC/LMK 模块。官网 main 分支能力可能晚于设备内置 Perfetto 或本项目版本，不能仅按官网判断设备支持。

## 结论与推荐范围

建议新建 `android-memory`：输入 trace、目标包名和可选业务区间，回答“占用多少、哪部分增长、什么时候增长、是否影响用户、现有证据能否解释增长原因”。

默认先做低开销 trace 的趋势/组成诊断；有 GC、堆采样、对象图、smaps 时逐级深入。缺少高级数据时仍交付基础分析，同时准确列出无法回答的问题。不要把它设计成只接收 heap dump 的泄漏检测器，也不要由普通 RSS 趋势宣判泄漏。

保留现有工程模式：Python/SQL 做确定性查询，Python 渲染中文 HTML，Agent 主动使用官方 Perfetto skill 做原因调查；JSON 保留完整数值、数据源、证据与局限。此文是调研和范围建议，尚未实现新 skill，也未更改录制配置。

## 能力矩阵

| 能力 | 所需数据 | 能回答的问题 | 不能据此断言 |
| --- | --- | --- | --- |
| 进程占用与趋势 | process_stats 或 rss_stat | RSS、anon/file/shmem、Swap、观察峰值、增量、时间加权均值、增长区间 | Java/native 堆的精确组成、对象泄漏、真实瞬时峰值 |
| 系统内存压力 | meminfo、vmstat、PSI、reclaim/compaction/page-fault 等可用事件 | 可用内存、换页、回收、内存压力与应用停顿的关系 | 全部压力由目标应用导致；没有事件就没有压力 |
| GC 成本与分配压力 | ART GC slices、heap counters、sched/thread_state | GC 次数/类型/墙钟与 CPU、可观测回收量、主线程等待和关键区间交集 | GC 墙钟就是主线程暂停；GC 频繁就是泄漏 |
| Native 分配归因 | android.heapprofd，libc.malloc | 分配量、释放量、净未释放量、调用栈/库、连续 dump 的增长路径 | 全进程 RSS、采集前全部存量、任意 mmap/GPU/custom allocator 的分配 |
| Java/Kotlin 分配抖动 | heapprofd 的 com.android.art heap | 分配热点、分配次数/字节估计、阶段 churn、GC 压力来源 | 存活对象、释放量、Java retained size、Java 泄漏 |
| Java 对象保留 | android.java_hprof 对象图 | 类/实例大小、GC roots、引用字段、dominator、保留链、疑似生命周期错配 | 对象的分配调用栈/精确创建时间；只有大对象就判泄漏 |
| HPROF 内容诊断 | 可被当前解析器导入的 Android HPROF | 字段值、字符串、数组、支持时的 Bitmap 内容/重复内容 | 普通 Perfetto 对象图也有字段内容；所有 Android 版本都有扩展字段 |
| smaps/映射组成 | smaps snapshots 或有权限的 smaps_rollup | 匿名/文件/共享映射、PSS/private dirty 等实际录入字段、映射路径 | 所有普通 user 设备都能采；PSS 等于 RSS |
| 图形相关内存 | HWUI/Bitmap counter、dma-buf/ION/GPU 等实际可用数据 | 已记录图形计数趋势、资源数量与增长、可用归属线索 | Bitmap counter 等于全部图片内存；各图形数据可直接相加 |
| mmap 深挖 | syscall 参数 + 触发式调用栈等专项数据 | malloc 之外的地址映射、调用方、flags/size/成功与否 | mmap size 等于已驻留物理内存 |
| LMK/OOM | lmkd/legacy LMK、oom_score_adj；OOM 专项记录 | 何时被杀、目标进程重要性、附近系统压力；支持时的 Java OOM 分配失败信息 | 进程消失就是 LMK；Android LMK、Java OOME、Linux OOM killer 是同一件事 |
| 快照/版本比较 | 匹配的区间或多份 heap/profile | 哪些类/栈/组件增长、重复场景是否归还、修复效果 | 任意不同阶段、不同采样/GC 状态的数值可直接比较 |

## 1. 进程趋势：最适合当前常驻方案

主视图建议展示 `anon RSS + Swap`，同时保留 RSS、anon、file、shmem、Swap。官方 cookbook 也推荐 anon+swap 作为常见应用内存问题的主要观察指标，但不涵盖 file/shmem，应同时检查后两者。

- RSS 是驻留物理页；共享页会在多个进程重复计入。包内多个进程 RSS 相加只是口径明确的进程合计，不是包的唯一物理占用。
- PSS 按共享比例分摊，普通 `/proc/pid/status` 轮询没有 PSS，不能换个名字输出。
- anon 包含 Java、native、栈和其他匿名映射，不能改标为“Java 堆”或“Native Heap”。
- Swap 是换出页的逻辑大小，不是 ZRAM 的压缩后物理大小。RSS+Swap 也不是实际物理 RAM 消耗。
- VmHWM / mem.rss.watermark 是进程生命周期 RSS 高水位，可能早于 trace；不能把它的值或更新时间当作 trace 内峰值发生时间。
- 无数据是 unknown，不是 0。计数器可能缓存相同值，实际输出间距与配置轮询周期不一定一致；要结合配置、counter validity interval、采集丢包检查。
- 对齐异步计数器后才做组成和包内汇总；均值应按持续时间加权，不能对变化事件简单 AVG。组件各自的最大值不能拼成同一时刻的“峰值组成”。

推荐确定性输出：目标进程实例、有效覆盖区间、观察峰值及时间、起止/净增量、时间加权平均、最大增长区间、增长速率、前后台/业务阶段变化。有可重复业务标记时计算进入→退出→静置的回落量；没有业务标记只能定位时间区间，不能自动命名用户操作。

## 2. GC：重点是用户线程受到什么影响

官方 `android.garbage_collection` 模块可输出 `android_garbage_collection_events`：类型、GC wall duration、GC 线程 Running/Runnable/S/D 时间以及根据 heap counter 推导的回收量等。

这类派生表依赖匹配的 ART slices/heap counters，缺任何一项可能没有完整事件。应先检查原始 slices 和 counters，不能只看派生表为空就断言“无 GC”。GC duration 并非 STW pause；并发 GC 的后台工作不能全部算作主线程卡顿。

深入问题：

1. 哪次 GC 与启动/慢帧/交互重叠？是否有 Pause、SuspendAll、WaitForGcToComplete 等实际记录？
2. 主线程实际暂停/等待了多久，是否存在可验证依赖？
3. GC 线程 CPU 是否显著，何时运行？同一时间有后台 GC 不等于已经证明 CPU 竞争。
4. 分配来源能否由 ART allocation profile 进一步确定？只有 heap counter 时，正向增量只能作为粗估，可能漏掉采样间分配与释放。

当前 lean 配置未启用 dalvik。GC 分析作为有数据时启用的分支，专项配置再考虑 dalvik，不建议为了统一报表就加入所有常驻事件。

## 3. Native：分清分配、未释放和驻留

heapprofd 默认拦截 malloc/free/new/delete，Android 10+；生产 user ROM 通常要求目标应用 debuggable 或 profileable。支持按进程名从启动开始跟踪，或附加到运行中进程。

需要报告：

- allocated bytes/count：观测期分配总量，包含后来释放的内存。
- freed bytes/count：观测到的释放，记录使用有符号增量。
- net unreleased bytes/count：对应观测分配的净未释放量，需说明采集开始及结束边界。
- Top application/library caller、独占量与包含子栈的累计量，保留完整调用链。
- 多次 dump 的持续增长和归还情况；不是把每次 dump 的累计存量相加。

采集不是追溯性的：附加时已存在的分配通常不可归因，运行时附加本身也有延迟；从 zygote specialization 前继承或更早分配的内存也可能不在覆盖范围。普通 heapprofd 不覆盖直接 mmap、未注册的自定义分配器及所有图形资源。

采样默认 4096 B，为统计估计而非逐对象清单。增大 interval 可以降低频率，也损失小分配精度；接近单个 interval 的细小差异不应作为稳定回归。性能开销跟分配速率、栈展开及设备有关，不给未经测量的固定百分比。

RSS 未下降而 outstanding malloc 已下降，可能涉及 allocator 保留、碎片、其他匿名映射等；只能列为后续调查方向，不能直接宣布“碎片化已证实”。需要 smaps、allocator 信息或专项 mmap/munmap/madvise 证据。

符号解析需要与 APK/.so 匹配的 build ID 和未剥离符号；Java 混淆需要对应 mapping.txt。无符号时仍可定位库与地址，但不能虚构函数或源码行。

## 4. Java：分配抖动和对象保留是两条独立证据链

### ART 分配采样

Android 12+，在 heapprofd 选择 `com.android.art`。它只记录分配，不追踪 GC frees。某些表把该类记录显示成 unreleased，但这不代表对象仍存活。用于定位高频方法分配、临时对象、序列化/字符串/界面等 churn；没有主线程或 GC 关联时，不进一步宣称已经造成卡顿。

### ART 对象图

Android 11+，数据源 `android.java_hprof`。包含对象、类型、大小、引用字段和 GC roots；没有普通对象字段值和分配调用栈。Android 13+ 可获得某些 NativeAllocationRegistry 关联的 native_size，不能把它视为所有 native 内存，且不要和 Java self_size 重复记账。

分析次序：找大保留组件→实例→实际引用字段→GC root→生命周期与业务语义。例：静态集合→listener→已销毁 Activity。若没有“已销毁/预期释放”的证据，只能表述为保留关系或泄漏候选。

必须区分：

- shallow/self：对象自身大小。
- dominator retained：去掉支配对象后，所支配对象集合的大小。
- shortest-path class summary：按所选最短路径将对象归入一棵展示树，不等同于真实独占所有权。

dominator 父子不是原始引用字段边；找字段仍需 `heap_graph_reference`。累计 retained 不可逐行相加；多个候选若共享/嵌套对象，潜在节省量应按对象集合去重。不要把所有 GC-root 可达对象都叫泄漏。

### HPROF 与内容重复

当前官方工作流和新的 Heap Dump Explorer 支持 Android HPROF 的进一步内容分析：primitive fields、strings、arrays、Bitmap 内容等，以具体文件和解析器实际保留字段为准。

普通 Perfetto heap graph 没有字符串/数组内容，无法证明“相同类/大小的对象就是重复数据”。内容去重需要真实值/内容 hash 等证据。同尺寸 Bitmap 也可能内容完全不同。Bitmap 像素采集、新的 dump flags、OOM-triggered stack 等有设备版本限制，不提供为全平台默认命令。

HPROF 与对象图只展示快照，不提供通常的对象创建时间；新系统 OOM-triggered dump 可能另有失败分配栈，这是特例。HPROF 捕获可能显著暂停应用；Perfetto ART dump 使用 fork 等机制降低直接暂停，但仍有遍历、COW、CPU/RAM 和输出开销，不应当称为零开销。

## 5. 系统压力、回收和图形/映射

系统层建议按需采集 MemAvailable、anon/file/cache、Swap/ZRAM、vmstat、PSI。累计计数器先求区间 delta/rate，处理重置；PSI 的 total/avg 等口径按实际录入字段计算。

Linux reclaim/compaction、major/minor faults、swap faults、mm_event 等可帮助解释 D-state 或延迟。mm_event 仅部分内核支持。minor fault 不必然涉及磁盘，major fault 与具体 I/O/线程依赖仍需关联。无法从“系统回收正好重叠”直接证明应用被阻塞。

现代 Android LMK 多由 lmkd 用户态发生，不能只开 legacy `lowmemorykiller/lowmemory_kill`；还需 lmkd 标记及进程重要性相关数据。被杀原因、被杀进程与施压进程是不同角色。Java OOME、Linux kernel OOM kill 与 Android LMK 分开识别。

图形内存分散于 Bitmap、HWUI、GPU、dma-buf/ION、共享映射。要先识别 counter 的语义与设备实现，再关联进程/资源；很多指标互相包含或共享，不做无依据汇总。

`scan_smaps_rollup` 可补充更细内存指标，但 Android 常规系统采集守护进程通常没有读取权限，往往需要 root/特定权限，且轮询成本高于 status。新的 smaps snapshots 与 Memscope 官方文档要求较新 Android 构建，不作为现有设备的默认能力。

对 malloc 未覆盖的 mmap，可专项采 syscall 参数及触发式调用栈。官方案例：ftrace `syscall_events` 解码 Android 14+；linux.perf syscall-triggered callstack Android 12+，还需内核/权限支持。syscall ID 跟架构有关。mmap 虚拟大小不能视为物理占用。

## 6. 现有工具与可复用部分

官方 v59.1 skill 已内置：Java heap 单快照、before/after diff、重复对象候选、批量路径聚类；native heap、ART allocation churn、allocation profile diff。可复用查询/脚本，不应修改 vendored 官方文件来改变其校验哈希。

注意两处会影响我们自己的 skill 设计：

1. 官方 native/ART quick triage 有全 trace 聚合假设。`android_heap_profile_summary_tree` 会合并进程/heap，不适合作为多进程或指定阶段的最终结果。我们需要按 `upid + heap_name + profile/时间窗口` 限定原始记录后构树。官方 `diff_heap_profiles.py` 已有按 upid/heap 过滤的参考。
2. 部分 quick triage 文案会从最大 retained/unreleased 候选引导到“likely leak”。新 skill 需明确：候选不等于泄漏；先查保留合理性/生命周期、归还趋势，再归因。官方流程对深入查询有阶段门槛，不能把其 quick triage 直接当作我们完整的自动调查策略；应在自有 skill 中明确用户要求的调查范围，并组合对应官方查询能力。

官方新 UI 值得借鉴：Memscope 负责实时发现，Memory Overview 负责组成与增长归因，Heap Dump Explorer 负责实例/引用/内容。它们不替代 Agent 的证据验证，也不保证本机 v59.1 或旧 Android 能采集新数据。

## 7. 当前项目验证

没有重新录制或改变设备。用现有 `snapshots/snap_20261201_213024_3615328e.pftrace` 做数据能力探测，并验证本机 v59.1 模块能加载。

执行：

```bash
python3 skills/perfetto/bin/trace_processor query \
  snapshots/snap_20261201_213024_3615328e.pftrace \
  -f docs/memory-capability-probe.sql
```

观测结果：

- 全 trace 的 `memory_rss_and_swap_per_process` 有 39,486 行，这是全进程区间行数，不是采样数或目标进程行数。
- `heap_profile_allocation` / `heap_graph_object` 均 0 行，没有可用于栈归因或对象保留分析的数据。
- 派生 GC/LMK 表均 0 行。这不证明运行中没有 GC/LMK，也不能排除事件未采/相关 counter 缺失。
- 目标 `com.mi.car.mobile` 有 RSS/anon/file/shmem/Swap/VmHWM/locked/virt/oom_score_adj，各 312 条 counter 记录；另有 Bitmap Count/Memory、HWUI CPU/Misc/All Memory 等。
- 探针检查的 heap/ftrace overrun stats 未返回正值；这不是对所有丢包和覆盖条件的完整验证。

因此现有 trace 足以开始趋势、匿名/文件/共享/换页组成、图形计数、增长时段分析；不够回答具体 Java/native 分配栈、对象是谁持有、是否泄漏。

当前仓库 `app-performance.pbtxt` 为 process_stats 和有限 meminfo 的 5 秒轮询，无 heapprofd/java_hprof/dalvik/PSI/vmstat/LMK 专项事件。这是当前模板静态配置，不能反推历史 trace 一定使用同一配置或同一采样周期。

## 8. 推荐的采集档位

| 档位 | 建议 | 定位 |
| --- | --- | --- |
| 常驻观察 | 保留 5s status/meminfo，预算允许再按需加低频 vmstat/PSI；精确评估 before/after 开销 | 趋势、长期增长、系统背景 |
| 短时趋势/压力 | 约 1s 轮询 + 支持的 rss_stat、OOM adj/lmkd；必要时 ART GC、reclaim | 突发增长、回收、慢帧/启动关联 |
| 分配归因 | 单个目标进程 native 或 ART 采样，按问题选择 4–16 KiB 等起始 interval，再实测调整；周期 dump | 大权重调用栈、分配抖动/未释放 |
| 对象保留 | 问题复现后单次对象图，必要时业务前后各一份；需要内容再选 HPROF | 保留链、生命周期、重复内容 |

这里的频率/interval 是实验起点，不是性能开销保证。常驻不默认打开 all_heaps、全量 syscall、持续对象 dump 或 block_client。后者会在 profiler 跟不上时阻塞目标进程，不适合性能观测默认值。堆采样共享缓冲/符号展开自身也消耗额外内存与 CPU。

环形 trace 的 clone snapshot 只是现有缓冲的快照，不会自动触发 heapprofd dump 或 Java heap dump。高级数据需要事先启用生产者并执行对应 dump 流程。克隆前没有采到的堆信息不能事后恢复；环形覆盖还可能使增量记录失去基线。堆专项建议受控有限时长、保证最终 dump 与元数据完整，或采用明确验证过的流式落盘方案。

## 9. 新 skill 的交付建议

第一版聚焦单份 trace，允许同一 trace 内多阶段/多个 dump；跨版本比较先保留为后续扩展，不必同时实现。

1. 数据能力与质量：进程实例、数据源、覆盖、采样、符号与错误。
2. 占用与增长：主指标时间轴、anon/file/shmem/Swap 组成；业务区间与增长峰值。
3. 用户影响：GC/主线程等待、系统压力、LMK；按数据存在情况渲染。
4. 有数据时的归因：native/ART 调用栈，或 Java 类/对象/引用链。无数据不渲染空图。
5. AI 原因：调查最大的 1–3 个增长/保留因素，给出实际字节/速率、发生区间、调用栈或对象字段、应用/库/系统责任边界与可验证下一步。

Agent 应主动追查：增长来自哪类页→对应阶段→分配者/保留者→为何不回落→是否影响当前用户。不能只复述“涨了 100 MB”，也不能凭 RSS 增长给出类名。

图表建议：时间轴上的 stacked area/step chart、阶段增量条形图、GC 与主线程等待事件轨、分配火焰图、可展开对象保留链。不同内存口径分组显示，不把 RSS、Java heap、native outstanding 混成一张可加总饼图。保留完整 JSON 和 SQL，HTML 只展示有决策价值的证据。

## 官方依据

- [内存采集总览](https://perfetto.dev/docs/getting-started/memory-profiling)
- [Memory counters and events](https://perfetto.dev/docs/data-sources/memory-counters)
- [Native / ART allocation profiling](https://perfetto.dev/docs/data-sources/native-heap-profiler)
- [ART heap dumps](https://perfetto.dev/docs/data-sources/java-heap-profiler)
- [Android 内存调试案例，含 mmap 专项](https://perfetto.dev/docs/case-studies/memory)
- [Android trace analysis：内存主指标与标准库](https://perfetto.dev/docs/getting-started/android-trace-analysis#memory-metrics)
- [Memscope / Memory Overview](https://perfetto.dev/docs/visualization/memscope)
- [Heap Dump Explorer](https://perfetto.dev/docs/visualization/heap-dump-explorer)
- [Symbolization / deobfuscation](https://perfetto.dev/docs/learning-more/symbolization)
- [ProcessStatsConfig：smaps_rollup 权限、轮询与 dmabuf](https://github.com/google/perfetto/blob/main/protos/perfetto/config/process_stats/process_stats_config.proto)
- [HeapprofdConfig：采样、缓冲、block_client、最大值 dump](https://github.com/google/perfetto/blob/main/protos/perfetto/config/profiling/heapprofd_config.proto)
- [JavaHprofConfig：周期 dump、smaps、OOM 栈等版本化字段](https://github.com/google/perfetto/blob/main/protos/perfetto/config/profiling/java_hprof_config.proto)
- [SysStatsConfig：vmstat 与 PSI](https://github.com/google/perfetto/blob/main/protos/perfetto/config/sys_stats/sys_stats_config.proto)
- [GC 标准库实现与派生口径](https://github.com/google/perfetto/blob/main/src/trace_processor/perfetto_sql/stdlib/android/garbage_collection.sql)
- [Heap summary tree：全进程聚合行为](https://github.com/google/perfetto/blob/main/src/trace_processor/perfetto_sql/stdlib/android/memory/heap_profile/summary_tree.sql)

上述部分官网页面的新 UI、HPROF 扩展和新配置来自持续更新的 main 文档；第一版实现需要对设备与固定 Trace Processor v59.1 再做支持探测。当前实测只验证本节列出的基础模块和既有 trace 能力，没有声称已实测 native/Java 专项采集或高级 HPROF 分析。
