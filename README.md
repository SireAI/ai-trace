# AI Trace

Android Perfetto 性能分析 skills，包含 Google 官方 Perfetto v59.1、启动分析与 Diff、Java 堆内存分析与 Heap Diff，以及离线中文 HTML 报告。

`0.2.0` 新增 `android-memory`：支持 Java Heap Graph / 可解析的 Android HPROF、Activity 泄漏规则检测、单条最短强引用根路径与 Heap Diff。Node/Python 安装器统一部署 `perfetto`、`android-startup`、`android-memory` 三份 Skill。

```bash
# 在当前源码目录安装/更新，部署第三份 skill
python3 install.py --update
# 独立堆文件或一次 snapshot 调查目录
python3 skills/android-memory/scripts/analyze_heap.py /path/to/heap.pftrace --output analysis/memory.json
# 多进程或多快照先列举，再用 --upid / --snapshot-ts 明确选择
python3 skills/android-memory/scripts/analyze_heap.py /path/to/heap.pftrace --list
```

单堆默认只输出一份“内存组成与泄漏分析”HTML，包含组成、Activity、可达 Top 10、主要保留对象和泄漏路径；不展示泛化引用分支或 AI 原因章节。分析期间的完整测量、Agent 调查、SQL 和截图放入本次专属临时目录；结论及报告验证后删除，包括本次通过 URL 下载的 trace/heap 副本。默认仅交付 `memory.html`，本机已有原始文件、上传附件与采集原件保留。

自动检测覆盖可达 Activity：优先读取 `mDestroyed`；字段不可用时，仅 SDK 35 启用 AOSP Android 15 组合销毁清理规则。命中规则后必须存在有效强引用根路径，才计入规则定义的泄漏。HTML 每个对象只显示一条最短路径，判定依据收于问号；未完成的判定保留在 JSON。结构规则是源码推断，可能受 OEM 修改影响；单快照不能测得持续未释放时长，也不是 Shark 全量生命周期规则覆盖。

两份 Heap 对比（同时输出完整 JSON 和离线中文 HTML）：

```bash
python3 skills/android-memory/scripts/diff_heap.py before.pftrace after.pftrace \
  --before-label v1.0 --after-label v1.1 \
  --scenario "同设备；进入首页后静置30秒" \
  --output analysis/memory_diff.json
```

默认比较可达对象，展示类型内存/数量增减 Top 10、Activity 变化和 Agent 分析；不可达对象单独查看。代表引用路径保留在 JSON 中供调查。跨混淆版本可传 `--before-mapping` / `--after-mapping` 对齐类名。对象 ID 不跨文件匹配，代表路径不等于全量路径差分。Agent 再按 [Heap Diff 调查流程](skills/android-memory/references/diff.md) 查询两侧数据，解释主要变化；仅凭增长不判定泄漏。

采集接口（需要 Android/profileable 支持）：

```bash
# heapprofd 为持续采样选项，默认关闭；启用后额外增加 16 MiB 专用 ring
python3 perfetto_ring.py start com.example.app --heapprofd --sampling-interval-bytes 16384
# 先保存环形现场，再单独采集 Heap Graph
python3 perfetto_ring.py snapshot snapshots --heap-graph --package com.example.app
# 也可只采堆，不需要常驻 trace
python3 skills/android-memory/scripts/capture_heap.py --package com.example.app --output snapshots/heap.pftrace
```

`--heap-graph` 输出一个目录，包含 `trace.pftrace`、`heap.pftrace`、`manifest.json`；两份数据不合并，时间不同。记录前后 PID/start ticks/设备/boot ID 并验证图完整性；Heap 失败保留成功的 trace 和错误信息。当前 Android 实机采集需在目标设备上进一步验证，不因非空文件即报告成功。heapprofd 长时 ring 可能覆盖历史增量与基线，native 数值需单独核实覆盖完整性。

`0.2.1` 更新内存 Skill 的产物清理策略：默认仅交付 `memory.html`，验证完成后清理本次临时文件及通过 URL 下载的 trace/heap 副本，保留原始本地与采集文件。

## 安装到 Codex

推荐使用 npm，一条命令安装三份 skill，无需克隆仓库：

### 首次安装

```bash
npx @sireai/ai-trace@latest install
npx @sireai/ai-trace@latest check
```

默认安装到 `~/.codex/skills/`；设置了 `CODEX_HOME` 时安装到 `$CODEX_HOME/skills/`。安装后下一轮 Codex 对话即可使用：

```text
使用 $android-startup 分析 /绝对路径/example.pftrace，目标包名 com.example.app。
使用 $android-memory 分析 /绝对路径/heap.pftrace，输出内存组成与泄漏分析报告。
```

安装需要 Node.js 18+；trace 分析需要 Python 3.7+。默认不下载原生 Trace Processor；首次分析会由官方 wrapper 下载。npm 安装本身不执行自动安装钩子，只有显式执行 `install` 才会写入 Codex skill 目录。

### 更新已有安装

如果之前通过本项目 npm/Python 安装器安装：

```bash
npx @sireai/ai-trace@latest update
npx @sireai/ai-trace@latest check
```

`update` 会安装缺少的 Skill，并更新由安装器管理且未被本地修改的 Skill。若提示 `Unmanaged skill already exists`，或目录来自 skill-installer、手动复制，请按下节处理；仅重复 `update` 不会接管这些目录。

### 处理外部安装或本地修改

保留旧版本后重新安装。以下命令仅备份启动和内存 Skill；已有外部官方 Perfetto 会由安装器保留：

```bash
ai_trace_codex_root="${CODEX_HOME:-$HOME/.codex}"
ai_trace_backup_root="$ai_trace_codex_root/skill-backups/ai-trace-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$ai_trace_backup_root"
for ai_trace_skill in android-startup android-memory; do
  if [ -e "$ai_trace_codex_root/skills/$ai_trace_skill" ] || [ -L "$ai_trace_codex_root/skills/$ai_trace_skill" ]; then
    mv "$ai_trace_codex_root/skills/$ai_trace_skill" "$ai_trace_backup_root/"
  fi
done
npx @sireai/ai-trace@latest install
npx @sireai/ai-trace@latest check
```

备份放在 `skills/` 之外，避免 Codex 把备份也识别为 Skill。旧版本若有自定义内容，可从上述备份中取回。由安装器管理但修改过的 `perfetto` 也会拒绝更新；如需替换它，同样先备份到 `skills/` 目录外，再安装。

### 其他安装选项

```bash
npx @sireai/ai-trace@latest update        # 用最新 npm 包更新受管理的 skills
npx @sireai/ai-trace@latest uninstall     # 只移除受管理且未修改的 skills
npx @sireai/ai-trace@latest check --runtime # 可选：验证分析运行时，可能联网下载
# 固定版本
npx @sireai/ai-trace@0.2.1 install
# 自定义目录
npx @sireai/ai-trace@latest install --dest /path/to/skills
```

也可 `npm install -g @sireai/ai-trace`，然后使用 `ai-trace install`。`update` 使用当前 CLI 随包内容；全局安装后应先运行 `npm install -g @sireai/ai-trace@latest` 更新 CLI。Node/Python 安装器共用安装标记，可以交替使用；已有外部 Perfetto 会保留，外部同名启动 skill 或本地修改会阻止覆盖。普通 `check` 验证安装完整性，`check --runtime` 才验证 Trace Processor；可用 `AI_TRACE_PYTHON` 指定 Python 可执行文件。

### 从源码或发布包安装

需要 Python 3.7+。解压发布包或克隆仓库后执行：

```bash
python3 install.py
python3 install.py --check
# 可选：验证 Trace Processor；首次运行可能联网下载官方二进制。
python3 install.py --check --runtime
```

默认安装到 `$CODEX_HOME/skills`（未设置时为 `~/.codex/skills`）。也可用 `--dest /path/to/skills` 指定目录。
安装器同时部署 `perfetto`、`android-startup`、`android-memory`；保留已有外部 Perfetto，不保证其版本兼容，建议运行 runtime 检查。不会修改 Codex 的权限、模型或全局配置。安装后下一轮对话使用：

> 使用 $android-startup 分析 /绝对路径/example.pftrace，目标包名 com.example.app，调查主线程非 Running 的 Top 3 因素，输出 JSON 和中文 HTML。

```bash
python3 install.py --update       # 更新本安装器管理且未被修改的 skills
python3 install.py --uninstall    # 仅移除本安装器管理且未被修改的 skills
```

不覆盖用户修改或其他来源的同名启动 skill。默认安装不下载原生 Trace Processor；首次查询由官方 wrapper 下载并校验，完全离线环境需预置其缓存。

## Multica 工作区安装 / 更新

本机 Codex 安装与 Multica 工作区技能库相互独立。执行 npm 安装不会让 Skill 自动出现在 Multica 的“添加 skill”弹窗中；需要另外导入，再在页面分配给 Agent。

首次导入固定版本：

```bash
multica skill import --url https://github.com/SireAI/ai-trace/tree/v0.2.1/skills/perfetto
multica skill import --url https://github.com/SireAI/ai-trace/tree/v0.2.1/skills/android-startup
multica skill import --url https://github.com/SireAI/ai-trace/tree/v0.2.1/skills/android-memory
multica skill list
```

工作区已有同名 Skill 时，导入命令增加 `--on-conflict overwrite`，用指定版本覆盖对应内容。若 GitHub 服务端下载失败，可将单份 Skill 的完整目录打成 ZIP（保留脚本和参考文件，根目录包含 `SKILL.md`），使用 `multica skill import --file /path/to/skill.zip` 导入；更新同样增加 `--on-conflict overwrite`。

## GitHub / Codex 分发

GitHub 仓库：[SireAI/ai-trace](https://github.com/SireAI/ai-trace)。参考同组织 [PerfSight](https://github.com/SireAI/perfsight) 的版本化发布及包内容清单。

从 GitHub 安装固定版本：

```bash
git clone --branch v0.2.1 https://github.com/SireAI/ai-trace.git
cd ai-trace
python3 install.py
python3 install.py --check
```

也可直接对 Codex 说：

> 使用 skill-installer，从 SireAI/ai-trace 安装 skills/perfetto、skills/android-startup 和 skills/android-memory，指定 ref v0.2.1。若同名 skill 已存在，保留并报告。

官方安装器不会执行本项目 install.py，目录已存在时会拒绝覆盖；本项目安装器只更新由其管理的安装。建议固定 release tag；使用 main 会获取开发中的内容。

仓库提供 `.codex-plugin/plugin.json` 和 `.agents/plugins/marketplace.json`，结构参考 Google 官方 Perfetto 插件。支持 Plugin 的 Codex 版本可添加 marketplace，再从插件列表安装 AI Trace：

```bash
codex plugin marketplace add SireAI/ai-trace --ref v0.2.1
```

标准 skills 目录是核心交付格式，Python 安装器不依赖 Plugin 支持。避免同时通过两种方式安装同一套 skills。Plugin 元数据已做结构检查，桌面端实际安装须在发布后验证。

## 构建与验证

```bash
python3 -m unittest discover -s tests
python3 -m unittest discover -s skills/android-startup/scripts/tests
python3 scripts/build_release.py
npm test
npm pack --dry-run
```

输出 `dist/ai-trace-0.2.1.zip` 和 SHA-256 文件。发布包按白名单收集源码、skills、许可和元数据，不包含 snapshots、analysis、trace 或本机缓存。包内安装器可独立运行。版本来自 VERSION，须与 Plugin 版本一致。

Google 官方 skill 来自 v59.1 release，原始文件保持不变，额外附上 Apache-2.0 LICENSE；版本、上游链接、归档与文件校验值见 upstream-lock.json。项目自有代码为 MIT；第三方声明见 THIRD_PARTY_NOTICES。

### 发布 npm

`package.json`、`VERSION`、Plugin 版本应保持一致。npm 包使用文件白名单，仅包含 CLI、skills、校验清单与许可；不含 trace、分析报告、缓存或 Node 依赖。打包前自动运行 Node 安装器测试（开发验证需要 Python 3.7+）。

```bash
npm test
npm pack --pack-destination dist
npm login --registry=https://registry.npmjs.org/
npm publish ./dist/sireai-ai-trace-0.2.1.tgz --access public --registry=https://registry.npmjs.org/
```

发布账号须拥有 `@sireai` scope 的发布权限；如 npm 要求双因素认证，在本地交互完成。新包可能先显示暂存占位版本；发布后应确认版本、latest 标签及实际 npx 安装均正常。

## Android 应用性能环形录制

```bash
# 先停止旧版本录制（使用旧会话启动时输出的 PID），再启动新配置。
python3 perfetto_ring.py start com.example.app
python3 perfetto_ring.py snapshot ./snapshots

# 查看实际生成的配置，不连接设备。
python3 perfetto_ring.py config com.example.app > /tmp/app-performance.pbtxt

# 可选：额外采集单个业务 Logcat tag，INFO 及以上。
python3 perfetto_ring.py start com.example.app --log-tag AppPerf
```

需要 Python 3.7+ 和 adb，无第三方 Python 依赖。支持 macOS/Linux/Windows；Windows 可用 `python` 替代 `python3`。

多设备使用 `python3 perfetto_ring.py --serial <序列号> start com.example.app`，snapshot/stop 同样选择设备；也支持 `ANDROID_SERIAL`。不要同时启动多个相同名称的会话。
后台录制无时间上限、无周期落盘；设备重启后需重新启动。停止用
`python3 perfetto_ring.py stop <启动输出的PID>`。停止后若要取主输出文件，应等待它完成写入并关闭；
通常直接使用已成功完成的 snapshot 命令取得独立快照更方便。

## 默认取舍

| 目标 | 采集 | 限制 |
| --- | --- | --- |
| 冷启动 | am、进程线程生命周期、调度、应用 Trace 埋点 | 先启动 trace 再启动应用，启动完成后尽快 snapshot；不会自动 force-stop 或清缓存 |
| 帧率/卡顿 | FrameTimeline、gfx/view、调度 | FrameTimeline 需要 Android 12+ 和平台支持；按目标应用/Surface 分析，不能将所有 Surface 帧数混加 |
| CPU | sched_switch/sched_waking、频率和 idle | 能看运行时间和调度等待，没有函数调用栈；调度事件是全系统的 |
| 电量/功耗趋势 | 电量、电荷、电流、电压，每 5 秒 | 设备支持决定可用性；整机数据，不能直接归因到单应用；默认不采 power rails |
| 内存 | 每 5 秒进程 RSS/Swap 等与系统可用内存 | 全系统进程轮询；不是 PSS/堆分配分析，会遗漏短暂峰值 |
| 业务统计 | 指定包名的 Android Trace section/async section/counter | 应用需要已有埋点，并满足系统对 atrace 的权限/构建要求；配置不能自动把普通日志变成耗时切片 |

当前 lean-v2 配置总服务缓冲 64 MiB：调度/atrace 56 MiB，FrameTimeline 4 MiB，进程/系统/电量/可选日志 4 MiB。
还有内核缓冲与共享内存等额外占用。各缓冲独立覆盖，能回看的时间不完全一致；
增量状态每 5 秒清理使后续包重新携带状态，不能恢复已被覆盖的历史，也不保证所有数据源都会重发历史元数据。

保留 am/gfx/view 支撑启动和 UI 渲染，常驻移除 wm/dalvik；需要窗口或 GC 细节时再做短时专项录制。
减少 dalvik 不保证过滤 Dart 编译、代码缓存等应用自定义事件；这类高频事件需要应用/Flutter 侧控制。
`atrace_apps` 只选择应用埋点，不会把框架 atrace、ftrace、FrameTimeline 或进程轮询限制到该包。
不默认启用全量 logcat、Binder 事务、syscall、堆分配、堆转储、CPU 调用栈采样、rss_stat 或持续文件压缩。
需要 Binder/磁盘 I/O/函数热点等细节时另做短时专项录制。

## 业务统计

推荐低频、固定名称的 `android.os.Trace.beginSection/endSection`、
`beginAsyncSection/endAsyncSection` 与 `setCounter`，例如 `biz:home_load`、`biz:cache_hit`。
同步 section 必须在同线程闭合；跨线程用 async。不要在名称里拼接每次请求的唯一 ID，避免基数和开销增长。

可选 `LOG_TAG` 仅选 main buffer 的单个 tag、INFO 及以上；过滤的是 tag，不是包名。
官方文档注明 android.log 仅支持 userdebug，量产 user ROM 不保证可用。
Logcat 本身也有写入、格式化开销，tag 过滤不能消除应用已经发生的日志生成开销。

在 Perfetto UI 的 SQL 页面按 section 统计已完整结束的业务耗时：

```sql
SELECT s.name, COUNT(*) AS samples,
       AVG(s.dur) / 1e6 AS avg_ms, MAX(s.dur) / 1e6 AS max_ms
FROM slice s
JOIN thread_track tt ON s.track_id = tt.id
JOIN thread t USING (utid)
JOIN process p USING (upid)
WHERE (p.name = 'com.example.app' OR p.name GLOB 'com.example.app:*')
  AND s.name GLOB 'biz:*' AND s.dur >= 0
GROUP BY s.name;
```

以上查询针对线程同步 section；async/counter 需要按对应 track/table 查询。
snapshot 只用于窗口统计，重叠快照不可直接累加为全程统计。

## 使用与验证

抓冷启动：trace 启动就绪 → 在受控测试中 force-stop 目标应用 → 启动 → 首帧/业务完成后取 snapshot。
进程冷启动不等于清空 OS 文件缓存，脚本不修改设备缓存。

功耗实验尽量在电池放电、断 USB 后进行，重连后再取 snapshot；充电会改变电池电流，USB 本身也可能影响休眠。
5 秒采样适合趋势，不能精确测出几百毫秒冷启动的能耗。默认没有启用 power rails；设备支持且需要短时能耗时可单独开启专项实验。

常驻仍有观察开销，主要来自全系统调度和图形事件。相同负载/温度下重复比较不开 trace、常驻 trace、常驻加 snapshot 三组的
CPU、帧延迟、功耗、内存与丢包，才可评价是否满足设备预算；本仓库未给出实机开销百分比。

`--clone-by-name` 需客户端和服务支持，脚本只检查客户端参数；启动失败或缺数据时查看设备输出和 `adb shell perfetto --query`。
新配置必须停止旧会话后重启才能生效。

官方参考：
- https://perfetto.dev/docs/data-sources/memory-counters
- https://perfetto.dev/docs/data-sources/frametimeline
- https://perfetto.dev/docs/data-sources/battery-counters
- https://perfetto.dev/docs/data-sources/android-log
- https://perfetto.dev/docs/getting-started/periodic-trace-snapshots

## 启动耗时分析

统一口径：`Start proc:` 开始 → 首个应用内容帧对应的 SurfaceFlinger DisplayFrame 结束。
默认输出起止时间（相对 trace 起点，毫秒）和耗时；证据缺失或关联不唯一时输出原因。

```bash
python3 analyze_startup.py snapshots/example.pftrace --package com.mi.car.mobile
```

加 `--details` 查看完整证据，`--output result.json` 保存当前输出。包名可替换。

启动分析 skill 位于 `skills/android-startup/SKILL.md`，工具位于其 `scripts/` 目录。
根目录 `analyze_startup.py` 保留为兼容入口。该 skill 依赖官方 `perfetto` skill；
可通过 PATH、同级 `skills/perfetto/bin/trace_processor` 或 `--tp` 使用其工具。

单份 trace 启动性能分析：

```bash
python3 analyze_startup.py snapshots/example.pftrace --package com.mi.car.mobile \
  --breakdown --output analysis/startup.json
```

输出主线程状态与覆盖率、其他应用线程 CPU、互斥阶段成分、主要 CPU 操作及等待证据。
累计多线程 CPU 不等于启动墙钟时间；缺少依赖证据时不推断等待原因。

`--breakdown` 同时保存原始 JSON 和同名离线 HTML（可用 `--html` 改路径）。
HTML 展示线程 CPU、主线程状态/埋点成分及实际时间轴；小于 1 ms 的累计项省略。存在 fulldrawn 时，在同一时间轴上标记首帧与上报节点，并展示前后贡献。
AI 原因调查保存为独立 findings JSON，再通过 `--findings` 加入报告；
也可用 skill 中的 `render_startup.py` 从已有 JSON 更新 HTML，无需重解析 trace。

启动单次对比：

```bash
python3 skills/android-startup/scripts/diff_startup.py before.pftrace after.pftrace \
  --package com.example.app --before-label v1 --after-label v2 \
  --output analysis/startup_diff.json
```

支持 trace 或详细启动 JSON，自动生成完整差异 JSON 与离线中文 HTML；比较首帧、首帧后与 fulldrawn 全程，包含主线程状态、全部 Running 操作、其他状态上下文与其他线程 CPU。多个启动实例用 `--list` 查看后，传 `--before-id/--after-id` 选择。缺少 fulldrawn 时保留首帧对比。Agent 按 [启动 Diff 流程](skills/android-startup/references/diff.md) 继续查询两侧依赖与原因；单次差异不直接判定版本回归。
