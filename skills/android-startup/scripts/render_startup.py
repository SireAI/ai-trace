#!/usr/bin/env python3
"""Render startup measurements and AI findings as a concise Chinese HTML report."""
import argparse
import html
import json
from pathlib import Path

STATES={'Running':'CPU 执行（Running）','S':'睡眠（Sleeping）','D':'不可中断睡眠（D）',
        'R':'可运行，等待调度（Runnable）','R+':'被抢占，等待调度（Runnable Preempted）',
        'Unknown':'未覆盖','Conflicting states':'状态冲突'}
COLORS={'Running':'#2563eb','S':'#21a58e','D':'#dc6075','R':'#e99b21','R+':'#805ad5'}


def esc(value):
    return html.escape('—' if value is None else str(value))


def other_states(b):
    """One exclusive category per measured state segment; never infer a lock."""
    groups={}
    binder=b.get('dependencies',{}).get('binder_transactions',[])
    for w in b.get('wait_intervals',[])+b.get('scheduler_wait_intervals',[]):
        matches=[t for t in binder if str(t.get('is_sync'))=='1'
                 and int(t['client_ts'])<=w['start_ts_ns']
                 and int(t['client_ts'])+int(t['client_dur'])>=w['end_ts_ns']]
        if w['state'] in ('R','R+'):
            reason='被抢占后等待调度' if w['state']=='R+' else '等待 CPU 调度'
        elif len(matches)==1:
            reason='同步 Binder 等待'
        elif w.get('blocked_function'):
            reason='内核阻塞：'+w['blocked_function']
        else:
            reason='原因未知'
        op=w.get('enclosing_slice') or '无埋点上下文'
        key=(w['state'],reason,op)
        g=groups.setdefault(key,{'ns':0,'max_ns':0,'count':0})
        g['ns']+=w['duration_ns'];g['max_ns']=max(g['max_ns'],w['duration_ns']);g['count']+=1
    return sorted(groups.items(),key=lambda kv:-kv[1]['ns'])



def ranked_chart(items, denominator, color='#2563eb'):
    """Bars share the stated denominator; exact numbers remain readable for tiny costs."""
    out=['<div class="rank-chart">']
    for item in items:
        name,ns=item[:2]
        if ns < 1_000_000:
            continue
        hint=item[2] if len(item)>2 else name
        pct=ns*100/denominator if denominator else 0
        out.append('<div class="rank-row" tabindex="0" title="'+esc(hint)+'"><span class="rank-label" title="'+esc(name)+'">'+esc(name)+'</span><div class="rank-track"><div style="width:'+f'{min(100,pct):.6f}'+'%;background:'+color+'"></div></div><span class="rank-value">'+f'{ns/1e6:.3f} ms <small>{pct:.2f}%</small></span></div>')
    return ''.join(out)+'</div>'


def state_overview(b):
    start, end = b['window_start_ns'], b['window_end_ns']
    span = end-start
    out = ['<div class="state-chart" role="img" aria-label="主线程各状态累计耗时与占比">']
    for r in b['main_composition']:
        if r['ms'] < 1:
            continue
        color = COLORS.get(r['state'], '#a4adbc')
        out.append('<div class="state-row"><span class="state-label"><i style="background:'+color+'"></i>'+esc(STATES.get(r['state'],r['state']))+'</span>'
                   '<div class="state-track"><div style="width:'+str(r['pct_of_startup'])+'%;background:'+color+'"></div></div>'
                   '<span class="state-value">'+f'{r["ms"]:.3f} ms <small>{r["pct_of_startup"]:.2f}%</small></span></div>')
    out.append('</div><details class="timeline-detail" open><summary>主线程状态时间轴</summary><div class="scroll"><div class="timeline-chart"><div class="time-axis">')
    for n in range(6):
        pct=n*20
        out.append('<span style="left:'+str(pct)+'%">'+f'{span*n/5/1e6:.1f}'+'</span>')
    out.append('</div>')
    raw_states=b.get('raw_main_states', [])
    slices=b.get('raw_main_slices', [])
    # Raw state intervals retain exact segment boundaries; timeline is a fallback.
    segments = [(max(start,int(r['ts'])), min(end,end if int(r['dur']) == -1 else int(r['ts'])+int(r['dur'])),r['state']) for r in raw_states]
    if segments:
        segments += [(r['start_ns'],r['end_ns'],r['state']) for r in b.get('timeline',[]) if r['state'] in ('Unknown','Conflicting states')]
    if not segments:
        segments = [(r['start_ns'],r['end_ns'],r['state']) for r in b.get('timeline',[])]
    for state in [r['state'] for r in b['main_composition']]:
        out.append('<div class="timeline-row"><span>'+esc(state)+'</span><div class="timeline-lane">')
        for lo,hi,st in segments:
            if st != state or hi <= lo:
                continue
            covering=[r for r in slices if int(r['ts'])<=lo and (int(r['dur']) == -1 or int(r['ts'])+int(r['dur'])>=hi)]
            owner=max(covering,key=lambda r:int(r['depth']))['name'] if covering else '无埋点上下文'
            label=f'{STATES.get(st,st)} · {(lo-start)/1e6:.3f}–{(hi-start)/1e6:.3f} ms · {(hi-lo)/1e6:.3f} ms · {owner}'
            out.append('<span class="time-segment" tabindex="0" aria-label="'+esc(label)+'" title="'+esc(label)+'" style="left:'+f'{(lo-start)*100/span:.8f}'+'%;width:'+f'{(hi-lo)*100/span:.8f}'+'%;background:'+COLORS.get(st,'#a4adbc')+'"></span>')
        out.append('</div></div>')
    out.append('<div class="timeline-unit">时间（ms）</div></div></div></details>')
    return ''.join(out)


def render(data, findings=None):
    css='''body{margin:0;background:#f4f7fb;color:#17263c;font:14px/1.6 system-ui,sans-serif}main{max-width:1180px;margin:auto;padding:28px}h1{font-size:27px;margin:0}h2{font-size:19px;margin:0 0 16px}section{background:white;border:1px solid #e0e7ef;border-radius:12px;padding:24px;margin:20px 0}.muted{color:#64748b}table{border-collapse:collapse;width:100%}th,td{text-align:left;border-bottom:1px solid #e5eaf1;padding:9px;vertical-align:top}th{font-size:12px;color:#64748b}td:first-child{overflow-wrap:anywhere}.scroll{overflow:auto}.stack{display:flex;height:28px;border-radius:5px;overflow:hidden;margin:16px 0}.bar{height:9px;background:#2563eb;border-radius:3px}.finding{border-left:3px solid #805ad5;padding-left:14px;margin:18px 0}.badge{background:#edf3ff;padding:3px 8px;border-radius:10px}summary{cursor:pointer;color:#64748b}details{margin-top:14px}'''
    css += '''.state-chart{margin:24px 0}.state-row{display:grid;grid-template-columns:280px minmax(100px,1fr) 205px;gap:18px;align-items:center;margin:18px 0}.state-label{display:flex;align-items:center;gap:9px}.state-label i{width:10px;height:10px;border-radius:3px;flex-shrink:0}.state-track{background:#edf1f7;height:20px;border-radius:4px;overflow:hidden}.state-track>div{height:100%}.state-value{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}.state-value small{display:inline-block;width:68px;color:#64748b;font-size:12px}.timeline-detail{border-top:1px solid #e5eaf1;padding-top:16px}.timeline-chart{min-width:650px;padding:8px 18px 0 0}.time-axis{position:relative;height:28px;margin-left:70px;color:#64748b;font-size:12px}.time-axis span{position:absolute;transform:translateX(-50%)}.time-axis span:first-child{transform:none}.time-axis span:last-child{transform:translateX(-100%)}.timeline-row{display:grid;grid-template-columns:70px 1fr;align-items:center;margin:7px 0;font-size:12px}.timeline-lane{height:25px;position:relative;background:repeating-linear-gradient(to right,#edf1f7 0,#edf1f7 1px,transparent 1px,transparent 20%),#f8fafc}.time-segment{position:absolute;height:100%}.time-segment:hover,.time-segment:focus{z-index:2;outline:2px solid #17263c;min-width:3px}.timeline-unit{text-align:right;color:#64748b;font-size:12px}@media(max-width:850px){.state-row{grid-template-columns:minmax(0,1fr) 185px;gap:8px}.state-track{grid-row:2;grid-column:1/-1}.state-label{font-size:12px}main{padding:16px}section{padding:18px}}'''
    css += '''.rank-chart{margin:18px 0 24px}.rank-row{display:grid;grid-template-columns:minmax(180px,32%) minmax(100px,1fr) 200px;gap:14px;align-items:center;margin:14px 0}.rank-label{overflow-wrap:anywhere;line-height:1.4}.rank-track{height:16px;background:#edf1f7;border-radius:4px;overflow:hidden}.rank-track>div{height:100%}.rank-value{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}.rank-value small{display:inline-block;width:64px;color:#64748b;font-size:12px}.cause-card{border:1px solid #e0e7ef;border-radius:8px;padding:12px 18px;margin:16px 0}.cause-chain{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin:16px 0}.chain-node{background:#edf3ff;border:1px solid #ccdafa;border-radius:7px;padding:10px 14px;white-space:pre-line}.chain-arrow{color:#6376d9;font-size:22px}@media(max-width:750px){.rank-row{grid-template-columns:minmax(0,1fr) 185px;gap:8px}.rank-track{grid-row:2;grid-column:1/-1}.rank-label{font-size:12px}}'''
    out=['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>启动性能分析</title><style>'+css+'</style><main><h1>启动性能分析</h1><p class="muted">'+esc(data.get('package','未知包名'))+' · Start proc → 首个应用内容帧的 SF DisplayFrame 结束</p>']
    out.append('<p class="muted">累计耗时小于 1 ms 的项目已省略</p>')
    for s in data.get('startups',[]):
        b=s.get('breakdown',{})
        if b.get('status')!='analyzed':
            out.append('<section><p>启动无法确定：'+esc(s.get('reason',b.get('reason','无成分数据')))+'</p></section>')
            continue
        out.append('<section><h2>1. 主线程状态总览</h2><p>启动耗时：<strong>'+f'{b["window_ms"]:.3f} ms'+'</strong></p>')
        out.append(state_overview(b))
        out.append('</section>')

        out.append('<section><h2>2. 主线程 Running</h2>')
        total=b.get('running_operations_total_ns',sum(r['ms'] for r in b['main_composition'] if r['state']=='Running')*1e6)
        top=b.get('running_operations_top10_ns',sum(r['exclusive_cpu_ms'] for r in b['top_running_operations'])*1e6)
        items=[('未埋点' if r['name']=='[uninstrumented]' else r['name'],r['exclusive_cpu_ms']*1e6) for r in b['top_running_operations']]
        items.append(('其余埋点操作',total-top))
        out.append(''+ranked_chart(items,total))
        out.append('</section>')

        out.append('<section><h2>3. 主线程其他状态</h2>')
        groups=other_states(b)
        state_order = {'R':0, 'R+':1, 'S':2, 'D':3}
        states = sorted({k[0] for k,g in groups}, key=lambda st: (state_order.get(st,4),st))
        for state in states:
            out.append('<h3>'+esc(STATES.get(state,state))+'</h3>')
            # Removing reason labels also merges duplicate operation contexts.
            operations = {}
            for k,g in groups:
                if k[0] != state:
                    continue
                row = operations.setdefault(k[2], {'ns':0,'count':0,'max_ns':0})
                row['ns'] += g['ns']; row['count'] += g['count']
                row['max_ns'] = max(row['max_ns'],g['max_ns'])
            group_ns=sum(g['ns'] for g in operations.values())
            ranked=sorted(operations.items(),key=lambda item:-item[1]['ns'])
            out.append('<p class="muted">累计 '+f'{group_ns/1e6:.3f}'+' ms</p>')
            out.append(ranked_chart([(op,g['ns'],f"{op} · 状态段数 {g['count']} · 最长单段 {g['max_ns']/1e6:.3f} ms") for op,g in ranked[:8]],group_ns,COLORS.get(state,'#a4adbc')))
            if len(ranked)>8:
                out.append('<details><summary>展开其余 '+str(len(ranked)-8)+' 项</summary>'+ranked_chart([(op,g['ns'],f"{op} · 状态段数 {g['count']} · 最长单段 {g['max_ns']/1e6:.3f} ms") for op,g in ranked[8:]],group_ns,COLORS.get(state,'#a4adbc'))+'</details>')
        out.append('</section>')

        threads=[t for t in b['all_running_threads'] if not t['is_main_thread']]
        other_ns=sum(t['cpu_ns'] for t in threads)
        out.append('<section><h2>4. 其他线程 CPU 统计</h2><p>共 '+str(len(threads))+' 个其他运行线程 · 累计 CPU '+f'{other_ns/1e6:.3f}'+' ms</p>')
        out.append(ranked_chart([(t['name'],t['cpu_ns'],f"{t['name']} · 占启动时间 {t['pct_of_startup']:.2f}%") for t in threads[:10]],other_ns,'#6376d9'))
        if len(threads)>10:
            out.append('<details><summary>展开全部其余 '+str(len(threads)-10)+' 个线程</summary>'+ranked_chart([(t['name'],t['cpu_ns'],f"{t['name']} · 占启动时间 {t['pct_of_startup']:.2f}%") for t in threads[10:]],other_ns,'#6376d9')+'</details>')
        out.append('</section><section><h2>5. AI 主要原因分析</h2>')
        fs=[f for f in (findings or {}).get('findings',[]) if f.get('startup_id')==s['startup_id']]
        if not fs:
            out.append('<p class="muted">尚未补充 AI 原因分析。</p>')
        for f in fs:
            if not f.get('summary'):
                continue
            out.append('<article class="cause-card"><p>'+esc(f['summary'])+'</p>')
            visual=f.get('visual',{})
            nodes=visual.get('nodes',[])
            if nodes:
                out.append('<p class="muted">'+esc(visual.get('caption','已观测依赖关系'))+'</p><div class="cause-chain">')
                for index,node in enumerate(nodes):
                    if index:
                        out.append('<span class="chain-arrow" aria-hidden="true">→</span>')
                    out.append('<span class="chain-node">'+esc(node)+'</span>')
                out.append('</div>')
                if visual.get('limitation'):
                    out.append('<p class="muted">'+esc(visual['limitation'])+'</p>')
            out.append('</article>')
        if fs and not any(f.get('summary') for f in fs):
            out.append('<p class="muted">暂无明确的重要原因结论。</p>')
        out.append('</section>')
    if any(s.get('fulldrawn',{}).get('status')=='confirmed' for s in data.get('startups',[])):
        import re
        from render_fused import sections, CSS
        page=''.join(out)
        blocks=re.findall(r'<section>.*?</section>',page,flags=re.S)
        position=0
        for startup in data.get('startups',[]):
            if startup.get('breakdown',{}).get('status')!='analyzed':
                position+=1
                continue
            if startup.get('fulldrawn',{}).get('status')=='confirmed':
                old=''.join(blocks[position:position+4])
                page=page.replace(old,sections(startup),1)
            position+=5
        page=page.replace('</style>',CSS+'</style>',1)
        page=page.replace(' · Start proc → 首个应用内容帧的 SF DisplayFrame 结束',' · Start proc → fulldrawn · 首帧为中间节点')
        out=[page]
    payload=json.dumps(data,ensure_ascii=False).replace('<','\\u003c').replace('&','\\u0026')
    out.append('<script type="application/json" id="raw">'+payload+'</script></main></html>')
    return ''.join(out)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('json',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--findings',type=Path)
    args=parser.parse_args()
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(render(json.loads(args.json.read_text()),json.loads(args.findings.read_text()) if args.findings else None),encoding='utf-8')
