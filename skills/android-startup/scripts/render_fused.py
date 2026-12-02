"""Render a continuous startup interval with first-frame and fully-drawn milestones."""
from collections import defaultdict
from render_startup import esc, STATES, state_overview


def components(b, start, end):
    states=defaultdict(int);ops=defaultdict(int);waits=defaultdict(int)
    for r in b['timeline']:
        states[r['state']]+=max(0,min(end,r['end_ns'])-max(start,r['start_ns']))
    # Split at every slice boundary and attribute CPU to the deepest active slice.
    slices=b['raw_main_slices']
    for r in b['raw_main_states']:
        lo=max(start,int(r['ts']));hi=min(end,end if int(r['dur'])==-1 else int(r['ts'])+int(r['dur']))
        if hi<=lo or r['state']!='Running': continue
        overlapping=[s for s in slices if int(s['ts'])<hi and (int(s['dur'])==-1 or int(s['ts'])+int(s['dur'])>lo)]
        points={lo,hi}
        for s in overlapping:
            points.add(max(lo,int(s['ts'])));points.add(min(hi,hi if int(s['dur'])==-1 else int(s['ts'])+int(s['dur'])))
        points=sorted(points)
        for a,z in zip(points,points[1:]):
            active=[s for s in overlapping if int(s['ts'])<=a and (int(s['dur'])==-1 or int(s['ts'])+int(s['dur'])>=z)]
            owner=max(active,key=lambda s:(int(s['depth']),int(s['ts'])))['name'] if active else '未埋点'
            ops[owner]+=z-a
    for w in b['wait_intervals']+b['scheduler_wait_intervals']:
        ns=max(0,min(end,w['end_ts_ns'])-max(start,w['start_ts_ns']))
        if ns: waits[(w['state'],w.get('enclosing_slice') or '无埋点上下文')]+=ns
    return states,ops,waits


def chart(a,b,denominator,labels=None,limit=None):
    keys=sorted((k for k in set(a)|set(b) if a.get(k,0)+b.get(k,0)>=1_000_000),key=lambda k:-(a.get(k,0)+b.get(k,0)))
    pre_total,post_total=sum(a.values()),sum(b.values())
    def cell(value,base,kind):
        pct=f'{value*100/base:.2f}%' if base else '—'
        return '<span class="fused-value '+kind+'">'+f'{value/1e6:.3f} ms'+'<small>'+pct+'</small></span>'
    def rows(keys):
        out=[]
        for k in keys:
            pre,post=a.get(k,0),b.get(k,0);total=pre+post
            hint=f'首帧前 {pre/1e6:.3f} ms · 首帧后 {post/1e6:.3f} ms'
            out.append('<div class="fused-row" tabindex="0" title="'+esc(hint)+'"><span class="fused-label">'+esc(labels.get(k,k) if labels else k)+'</span><div class="fused-track"><i style="width:'+str(pre*100/denominator if denominator else 0)+'%"></i><i class="post" style="width:'+str(post*100/denominator if denominator else 0)+'%"></i></div>'+cell(pre,pre_total,'pre-value')+cell(post,post_total,'post-value')+cell(total,denominator,'total-value')+'</div>')
        return ''.join(out)
    out='<div class="scroll"><div class="fused-grid"><div class="fused-head"><span>操作 / 状态</span><span>累计耗时分布</span><span class="pre-value">首帧前</span><span class="post-value">首帧后 → fulldrawn</span><span>fulldrawn 全程</span></div>'+rows(keys[:limit] if limit else keys)
    if limit and len(keys)>limit:out+='<details><summary>展开其余 '+str(len(keys)-limit)+' 项</summary>'+rows(keys[limit:])+'</details>'
    return out+'</div></div>'


def unified_timeline(b, mid):
    start,end=b['window_start_ns'],b['window_end_ns']
    pct=(mid-start)*100/(end-start)
    timeline=state_overview(b)
    timeline=timeline[timeline.index('<div class="timeline-chart">'):]
    timeline=timeline.rsplit('</details>',1)[0]
    timeline=timeline.replace('<div class="timeline-chart">','<div class="timeline-chart unified-timeline">',1)
    nodes='<div class="shared-nodes"><span class="start-node">Start proc · 0 ms<b class="node-arrow" aria-hidden="true">↓</b></span><span class="frame-node" style="left:'+str(pct)+'%">首帧 · '+f'{(mid-start)/1e6:.3f} ms'+'<b class="node-arrow" aria-hidden="true">↓</b></span><span class="end-node">fulldrawn · '+f'{(end-start)/1e6:.3f} ms'+'<b class="node-arrow" aria-hidden="true">↓</b></span></div>'
    # Nodes, ticks, interval band and state lanes share the same 70px label gutter.
    timeline=timeline.replace('<div class="time-axis">',nodes+'<div class="time-axis">',1)
    band='<div class="shared-band"><div class="milestone-band"><i style="width:'+str(pct)+'%"></i><i class="post" style="width:'+str(100-pct)+'%"></i></div></div>'
    timeline=timeline.replace('<div class="timeline-row">',band+'<div class="timeline-row">',1)
    reference='<div class="frame-reference-area" aria-hidden="true"><span class="frame-reference" style="left:'+str(pct)+'%"></span></div>'
    timeline=timeline.replace('<div class="timeline-chart unified-timeline">','<div class="timeline-chart unified-timeline">'+reference,1)
    return '<div class="shared-timeline"><h3>启动与主线程状态时间轴</h3><div class="scroll">'+timeline+'</div>'


def sections(s):
    b=s['fulldrawn']['breakdown'];start=b['window_start_ns'];end=b['window_end_ns'];mid=s['presentation_ts_ns'];span=end-start
    pre=components(b,start,mid);post=components(b,mid,end)
    pct=(mid-start)*100/span
    legend='<div class="fused-legend"><span><i></i>首帧前</span><span><i class="post"></i>首帧后 → fulldrawn</span></div>'
    out='<section><h2>1. 主线程状态总览</h2><div class="milestones"><div><small>启动首帧耗时</small><strong>'+f'{(mid-start)/1e6:.3f} ms'+'</strong></div><div><small>启动 fulldrawn</small><strong>'+f'{span/1e6:.3f} ms'+'</strong></div><div><small>首帧后增量</small><strong>'+f'+{(end-mid)/1e6:.3f} ms'+'</strong></div></div>'
    out+=unified_timeline(b,mid)+'<hr class="overview-divider">'+legend
    out+=chart(pre[0],post[0],span,STATES)+'</section>'
    out+='<section><h2>2. 主线程 Running</h2>'+legend+''+chart(pre[1],post[1],sum(pre[1].values())+sum(post[1].values()),limit=12)+'</section>'
    out+='<section><h2>3. 主线程其他状态</h2>'+legend
    for st in sorted({k[0] for k in set(pre[2])|set(post[2])},key=lambda x:({'R':0,'R+':1,'S':2,'D':3}.get(x,4),x)):
        a={k[1]:v for k,v in pre[2].items() if k[0]==st};z={k[1]:v for k,v in post[2].items() if k[0]==st};total=sum(a.values())+sum(z.values())
        out+='<h3>'+esc(STATES.get(st,st))+f' · {total/1e6:.3f} ms'+'</h3>'+chart(a,z,total,limit=8)
    out+='</section><section><h2>4. 其他线程 CPU 统计</h2>'+legend
    threads=b['all_running_threads'];first={t['utid']:t['cpu_ns'] for t in s['breakdown']['all_running_threads'] if not t['is_main_thread']};allcpu={t['utid']:t['cpu_ns'] for t in threads if not t['is_main_thread']};later={k:v-first.get(k,0) for k,v in allcpu.items()};labels={t['utid']:t['name'] for t in threads}
    out+='<p>共 '+str(len(allcpu))+' 个其他运行线程 · 累计 CPU '+f'{sum(allcpu.values())/1e6:.3f} ms'+'</p>'+chart(first,later,sum(allcpu.values()),labels,limit=12)+'</section>'
    return out


CSS='''.fused-head,.fused-row{display:grid;grid-template-columns:minmax(170px,25%) minmax(90px,1fr) 115px 145px 125px;gap:14px;align-items:center}.fused-head{font-size:12px;color:#64748b;border-bottom:1px solid #e5eaf1;padding:12px 0}.fused-row{margin:17px 0;font-variant-numeric:tabular-nums}.fused-label{overflow-wrap:anywhere}.fused-track,.milestone-band{display:flex;height:18px;background:#edf1f7;border-radius:4px;overflow:hidden}.fused-track i,.fused-legend i,.milestone-band i{display:block;background:#2563eb}.fused-track .post,.fused-legend .post,.milestone-band .post{background:#ea8a23}.fused-grid{min-width:880px}.fused-value{text-align:right;white-space:nowrap}.fused-value small{display:block;color:#64748b;font-size:12px;margin-top:3px}.pre-value{color:#2563eb}.post-value{color:#b85b08}.fused-head>span:nth-child(n+3){text-align:right}.fused-legend{display:flex;gap:22px;font-size:12px;margin:20px 0}.fused-legend span{display:flex;align-items:center;gap:7px}.fused-legend i{width:12px;height:12px;border-radius:3px}.milestones{display:flex;gap:50px;flex-wrap:wrap}.milestones small{display:block;color:#64748b}.milestones strong{font-size:27px;font-variant-numeric:tabular-nums}.milestone-line{position:relative;margin:30px 0 20px;padding-top:58px}.milestone-line>span{position:absolute;top:0;font-size:13px;font-weight:600;white-space:nowrap}.node-arrow{display:block;font-size:28px;line-height:30px;font-weight:700}.start-node{left:0}.start-node .node-arrow{text-align:left}.frame-node{transform:translateX(-50%);color:#2563eb}.end-node{right:0;color:#b85b08}.end-node .node-arrow{text-align:right}.frame-node .node-arrow{text-align:center}.frame-marker{position:absolute;height:100%;border-left:2px dashed #17263c;z-index:3;pointer-events:none}@media(max-width:850px){.milestones{gap:20px}.milestones strong{font-size:22px}}'''

CSS += '.shared-timeline{margin-top:28px}.shared-nodes{position:relative;height:65px;margin-left:70px}.shared-nodes>span{position:absolute;top:0;font-size:12px;font-weight:600;white-space:nowrap}.shared-band{margin:0 0 16px 70px}.unified-timeline .time-axis{height:30px}.unified-timeline .timeline-lane{overflow:visible}.unified-timeline .frame-marker{height:calc(100% + 7px);top:0}.unified-timeline .timeline-row:last-of-type .frame-marker{height:100%}'

CSS += '.unified-timeline{position:relative}.frame-reference-area{position:absolute;left:70px;right:18px;top:61px;bottom:32px;pointer-events:none;z-index:4}.frame-reference{position:absolute;top:0;bottom:0;border-left:2px dashed #173f91;box-shadow:-1px 0 0 #fff,1px 0 0 #fff;transform:translateX(-1px)}'

CSS += '.milestones>div:first-child small,.milestones>div:first-child strong{color:#2563eb}.milestones>div:nth-child(2) small,.milestones>div:nth-child(2) strong{color:#17263c}.milestones>div:nth-child(3) small,.milestones>div:nth-child(3) strong{color:#b85b08}.overview-divider{border:0;border-top:1px solid #dce4ef;margin:28px 0}'
