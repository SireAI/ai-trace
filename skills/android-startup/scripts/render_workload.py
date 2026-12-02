"""Chinese workload and dependency views; all text is escaped by caller."""


def workload(b, esc, table):
    d=b.get('dependencies',{})
    if not d:
        return ''
    rows=d['load_timeline']; start=b['window_start_ns']; span=b['window_end_ns']-start
    charts=[]
    specs=[('CPU 负载 · 平均同时运行数', [('system_cpu_parallelism','全系统','#8b96a9'),('app_cpu_parallelism','目标进程','#2563eb')]),
           ('调度压力 · 平均 Runnable 线程数',[('system_runnable_threads','全系统','#d38b22'),('app_runnable_threads','目标进程','#805ad5')]),
           ('线程创建 · 每个时间桶新建数',[('new_threads','目标进程','#21a58e')])]
    for title, series in specs:
        maximum=max(1,max((r[key] for r in rows for key,_,_ in series),default=1))
        svg=['<svg viewBox="0 0 1120 150" role="img" aria-label="'+esc(title)+'">']
        for i in range(6):
            x=240+i*170
            svg.append(f'<line x1="{x}" x2="{x}" y1="10" y2="115" stroke="#e2e8f0"/><text x="{x}" y="140" text-anchor="middle">{span*i/5e6:.1f} ms</text>')
        svg.append(f'<text x="0" y="25">{esc(title)}</text><text x="210" y="20" text-anchor="end">{maximum:.1f}</text><text x="210" y="115" text-anchor="end">0</text>')
        for key,label,color in series:
            # Step chart: each value is an interval average, not an instant sample.
            pts=[]
            for r in rows:
                y=115-r[key]*100/maximum
                x=240+(r['start_ns']-start)*850/span
                right=240+(r['end_ns']-start)*850/span
                pts += [f'{x:.3f},{y:.3f}',f'{right:.3f},{y:.3f}']
                tip=f"{label}：{(r['start_ns']-start)/1e6:.3f}–{(r['end_ns']-start)/1e6:.3f} ms，{r[key]:.3f}"
                svg.append(f'<rect x="{x:.3f}" y="{max(10,y-4):.3f}" width="{right-x:.3f}" height="8" fill="{color}" opacity="0.25"><title>{esc(tip)}</title></rect>')
            svg.append(f'<polyline points="{" ".join(pts)}" fill="none" stroke="{color}" stroke-width="2"/>')
        svg.append('</svg>')
        charts.append('<h3>'+esc(title)+'</h3><div class="timeline">'+''.join(svg)+'</div><p>'+ ' · '.join('<span style="color:'+c+'">'+esc(label)+'</span>' for _,label,c in series)+'</p>')
    counts=d['thread_creation_counts']
    return '<h3>线程创建与负载</h3><p>区间内已知新建 '+str(counts.get('new',0))+' 个，启动前已存在 '+str(counts.get('existing',0))+' 个，创建时间未知 '+str(counts.get('unknown',0))+' 个。统计范围为启动期间生命周期重叠的进程线程；不以首次运行时间冒充创建时间。</p>'+''.join(charts)+'<p class="muted">上述曲线与阶段轴共用 0 ms 起点及横轴比例。负载为最多 80 个时间桶的区间平均值，可能平滑短峰值；平均同时运行数不是 CPU 使用率。系统曲线来自 trace 中观测到的非 idle 调度，数据缺失会低估负载。曲线相关性不能证明抢占或锁依赖。</p>'


def wait_summary(b, esc, table):
    d=b.get('dependencies',{})
    groups=d.get('wait_groups',[])
    output = '<h3>累计等待归属</h3><p class="muted">按状态、所属操作和阻塞函数聚合；所属操作仅提供上下文，不代表已确认等待原因。单次区间详见下方明细。</p>'+table(['状态','所属操作','次数','累计 ms','最长 ms','占启动 %','阻塞函数'],[(g['state'],g['operation'],g['count'],g['total_ms'],g['max_ms'],g['pct_of_startup'],g['blocked_function']) for g in groups])
    output += '<details><summary>主线程等待调度时，其他线程正在做什么</summary><p class="muted">列出主线程 R/R+ 区间内其他线程的累计 CPU 时间；可能跨 CPU 并发，不证明抢占主线程，不能直接计作可优化延迟。</p>'+table(['进程','线程','UTID','重叠 CPU ms'],[(r['process_name'],r['name'],r['utid'],round(int(r['overlap_cpu_ns'])/1e6,3)) for r in d.get('cpu_during_main_runnable',[])])+'</details>'
    output += '<details><summary>已记录的主线程 Binder 依赖</summary>'+table(['事务 ID','同步','服务进程','服务线程','服务 UTID','客户端耗时 ms'],[(r['binder_txn_id'],r['is_sync'],r['server_process'],r['server_thread'],r['server_utid'],round(int(r['client_dur'])/1e6,3)) for r in d.get('binder_transactions',[])])+'</details>'
    return output
