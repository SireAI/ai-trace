"""Main-thread-first report sections built from measured state intervals."""

def main_view(b, esc, table):
    d=b.get('dependencies',{})
    composition={r['state']:r for r in b['main_composition']}
    cpu=composition.get('Running',{}).get('ms',0)
    ready=sum(composition.get(s,{}).get('ms',0) for s in ('R','R+'))
    sleep=composition.get('S',{}).get('ms',0)
    blocked=sum(r['ms'] for r in b['main_composition'] if r['state'] not in ('Running','R','R+','S','Unknown','Conflicting states'))
    out=['<section><h2>主线程 · 启动时间如何消耗</h2><div class="cards">']
    for title,value in [('启动区间',b['window_ms']),('CPU 执行',cpu),('等待调度',ready),('可中断睡眠',sleep),('D / 其他状态',blocked),('未覆盖',b['coverage']['unknown_ms'])]:
        out.append('<div class="card">'+esc(title)+'<strong>'+f'{value:.3f} ms'+'</strong><span>'+f'{value/b["window_ms"]*100:.2f}% 启动区间'+'</span></div>')
    out.append('</div><p class="muted">CPU 执行代表实际占用 CPU 的时间，不代表代码量。S / D 是状态，Binder、锁和任务是可能的等待原因，两者不可重复相加。主线程创建时间未知时，初始缺口保留为未覆盖。</p>')
    colors={'Running':'#2563eb','S':'#21a58e','D':'#dc6075','R':'#e99b21','R+':'#c47713'}
    out.append('<div class="stack">'+''.join('<div style="width:'+str(r['pct_of_startup'])+'%;background:'+colors.get(r['state'],'#a4adbc')+'" title="'+esc(r['state'])+': '+str(r['ms'])+' ms"></div>' for r in b['main_composition'])+'</div>')
    out.append('<h3>各成分发生在哪些阶段</h3>')
    rows=[]
    for p in sorted(b['phases'],key=lambda p:-p['wall_ms']):
        st={r['state']:r['ms'] for r in p['states']}
        rows.append((p['phase'],p['wall_ms'],st.get('Running',0),round(st.get('R',0)+st.get('R+',0),3),st.get('S',0),st.get('D',0),round(sum(v for k,v in st.items() if k not in ('Running','R','R+','S','D')),3)))
    out.append(table(['阶段','区间 ms','CPU 执行 ms','等待调度 ms','S 睡眠 ms','D 等待 ms','其他 / 未覆盖 ms'],rows))
    out.append('<p class="muted">阶段采用互斥归属，扣除嵌套阶段，不能解释为各生命周期的完整包含耗时。</p></section>')

    out.append('<section><h2>主线程 · 睡眠与阻塞在等待什么</h2><p>先区分已确认原因与未知区间，再按累计阻塞时间排名。以下次数口径独立，不能用状态段数代替事务或锁竞争次数。</p>')
    binder=d.get('binder_transactions',[])
    sleep_rows=b.get('wait_intervals',[])
    # Assign a state segment once to one synchronous Binder transaction, retaining
    # ambiguity as unknown. Only full containment allows definite attribution.
    attributed={}; unknown=[]
    for w in sleep_rows:
        matches=[t for t in binder if str(t.get('is_sync'))=='1' and
                 int(t['client_ts'])<=w['start_ts_ns'] and
                 int(t['client_ts'])+int(t['client_dur'])>=w['end_ts_ns']]
        if len(matches)==1:
            t=matches[0];key=str(t['binder_txn_id'])
            g=attributed.setdefault(key,{'txn':t,'ns':0,'segments':0,'max_ns':0})
            g['ns']+=w['duration_ns'];g['segments']+=1;g['max_ns']=max(g['max_ns'],w['duration_ns'])
        else:
            unknown.append(w)
    total_ns=sum(w['duration_ns'] for w in sleep_rows)
    binder_ns=sum(g['ns'] for g in attributed.values())
    out.append(table(['原因分类','事件次数','状态段数','累计阻塞 ms','证据'],[
        ('同步 Binder（已关联）',len(attributed) if binder else '未确定',sum(g['segments'] for g in attributed.values()),round(binder_ns/1e6,3),'仅为已关联记录；没有事务证据不能推断实际调用次数为零'),
        ('锁 / 任务 / I/O 等未细分原因','未确定',len(unknown),round(sum(w['duration_ns'] for w in unknown)/1e6,3),'未建立可确认的依赖对象关系；未知不等于没有锁或 I/O'),
        ('阻塞总计','不合并不同事件口径',len(sleep_rows),round(total_ns/1e6,3),'每个状态段只计入一次')]))
    out.append('<h3>已关联同步 Binder · 按阻塞时间排名</h3>')
    out.append(table(['事务 ID','接口 / 方法','服务端 / 线程','调用墙钟 ms','阻塞 ms','阻塞状态段数'],[
        (g['txn']['binder_txn_id'],str(g['txn']['interface'])+' / '+str(g['txn']['method_name']),str(g['txn']['server_process'])+' / '+str(g['txn']['server_thread']),round(int(g['txn']['client_dur'])/1e6,3),round(g['ns']/1e6,3),g['segments'])
        for g in sorted(attributed.values(),key=lambda g:-g['ns'])]))
    if not attributed:
        out.append('<p class="muted">未提取出可确认的同步 Binder 阻塞；不能据此排除 IPC。</p>')
    # Unknown grouping avoids labeling awaitLoadedLocked as proven lock contention.
    groups={}
    for w in unknown:
        k=(w['state'],w['enclosing_slice'],w['blocked_function'])
        g=groups.setdefault(k,{'ns':0,'count':0,'max_ns':0,'ids':[]})
        g['ns']+=w['duration_ns'];g['count']+=1;g['max_ns']=max(g['max_ns'],w['duration_ns']);g['ids'].append(w['state_id'])
    out.append('<h3>原因尚未确定 · 按所属操作累计时间排名</h3><p class="muted">操作提供发生位置，不代表具体锁或资源。含 Locked、wait 等名称也不自动确认为锁竞争。状态段可能跨越内部操作，当前归属采用完整包含该段的最深 slice。</p>')
    out.append(table(['状态','操作上下文','状态段数','累计 ms','最长单段 ms','占阻塞总计','阻塞函数'],[
        (k[0],k[1],g['count'],round(g['ns']/1e6,3),round(g['max_ns']/1e6,3),f'{g["ns"]*100/total_ns:.2f}%' if total_ns else '0%',k[2])
        for k,g in sorted(groups.items(),key=lambda kv:-kv[1]['ns'])]))
    out.append('<details><summary>最长单次睡眠 / 阻塞区间</summary>'+table(['状态 ID','起点 ms','终点 ms','耗时 ms','状态','操作'],[
        (w['state_id'],round((w['start_ts_ns']-b['window_start_ns'])/1e6,3),round((w['end_ts_ns']-b['window_start_ns'])/1e6,3),w['duration_ms'],w['state'],w['enclosing_slice'])
        for w in sorted(sleep_rows,key=lambda w:-w['duration_ns'])[:20]])+'</details></section>')

    out.append('<section><h2>主线程 · 等待 CPU 调度</h2><p>R / R+ 总计 '+f'{ready:.3f}'+' ms；先按操作汇总，再查看单次区间。系统或其他线程同时运行不等于已经证明抢占。</p>')
    out.append(table(['操作','状态','等待段数','累计 ms','最长单段 ms'],[(g['operation'],g['state'],g['count'],g['total_ms'],g['max_ms']) for g in d.get('wait_groups',[]) if g['state'] in ('R','R+')]))
    out.append('<details><summary>最长单次调度等待</summary>'+table(['状态 ID','起点 ms','终点 ms','耗时 ms','操作'],[
        (w['state_id'],round((w['start_ts_ns']-b['window_start_ns'])/1e6,3),round((w['end_ts_ns']-b['window_start_ns'])/1e6,3),w['duration_ms'],w['enclosing_slice'])
        for w in b.get('scheduler_wait_intervals',[])[:20]])+'</details><p class="muted">原因调查需结合 CPU 放置、迁移、亲和性与优先级。并发线程与全系统负载放在辅助视图，不能直接算作主线程延迟。</p></section>')
    return ''.join(out)
