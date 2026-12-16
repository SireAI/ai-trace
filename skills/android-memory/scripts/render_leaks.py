"""Render official Shark LeakTrace text unchanged; escape HTML only."""
from collections import Counter
from html import escape


def retained_summary(values, shark=False):
    """Keep unavailable distinct from zero; never aggregate nested retainers."""
    def fmt(value):
        if value is None:
            return '未记录'
        n = int(value)
        return ('%.2f MiB' % (n / 1048576) if abs(n) >= 1048576 else
                '%.2f KiB' % (n / 1024) if abs(n) >= 1024 else '%d B' % n) + ' (%d B)' % n
    if shark:
        return '<p class="leak-memory">Shark retained：%s；对象数：%s</p>' % (
            fmt(values.get('retained_heap_bytes')), escape(str(values.get('retained_object_count') if values.get('retained_object_count') is not None else '未记录')))
    java, native = values.get('retained_java_bytes'), values.get('retained_native_bytes')
    total = int(java) + int(native) if java is not None and native is not None else None
    return '<p class="leak-memory">目标对象 retained：Java %s · 关联 native %s · 合计 %s</p>' % (fmt(java), fmt(native), fmt(total))


def graph_chapter(detection):
    """Graph-specific verdicts, actual ART reference edges and one selected path."""
    esc=lambda value:escape(str(value))
    leaks=detection.get('leaks',[])
    if not leaks:
        if not detection.get('complete'):
            return '<p class="note">Heap Graph 泄漏判定未覆盖全部研究对象；尚未判定不等于无泄漏。</p>'
        return ''
    roots=Counter(leak['path']['root_type'] for leak in leaks)
    body=['<section id="memory-leaks" data-engine="perfetto_heap_graph"><h2>内存泄漏</h2>',
          '<div class="leak-metrics"><span>泄漏对象 <b>%d</b> 个</span>%s</div>' %
          (len(leaks),''.join('<span>%s <b>%d</b> 个</span>'%(esc(root),n) for root,n in sorted(roots.items())))]
    for leak in leaks:
        path=leak['path']
        lines=['┬───','│ GC Root: '+path['root_type'],'│']
        for edge in path['edges']:
            lines+=['├─ '+edge['owner_class'],'│    ↓ '+edge['field_name'],'│']
        lines+=['╰→ '+leak['class_name']+' instance','     对象 #'+str(leak['object_id'])]
        reason=('已记录 Activity.mDestroyed=true' if leak['rule']=='activity_mDestroyed' else
                'AOSP SDK29–36 组合清理规则命中：已初始化、注册表中无此对象，相关字段显式为空；OEM 差异和持续滞留时长未验证。')
        body.append('<h3>%s</h3><article class="leak-object"><details class="leak-proof"><summary aria-label="查看判定依据">?</summary><div class="leak-proof-text">%s</div></details><pre class="leak-trace">%s</pre></article>'%
                    (esc(leak['class_name']),esc(reason),esc('\n'.join(lines))))
        body.append(retained_summary(leak.get('object', {})))
    if not detection.get('complete'):
        body.append('<p class="note">另有 %d 个研究对象未完成判定。</p>' % detection.get('unassessed_count',0))
    body.append('</section>')
    return ''.join(body)


def chapter(detection):
    if not detection:
        return ''
    esc = lambda v: escape(str(v))
    if detection.get('engine') == 'perfetto_heap_graph':
        return graph_chapter(detection)
    if detection.get('engine') != 'shark':
        return '<p class="note">旧版自定义泄漏结果未展示；请使用官方 Shark 重新分析 HPROF。</p>'
    if not detection.get('complete'):
        message = detection.get('message') or detection.get('error') or 'Shark 分析未完成'
        return '<p class="note">泄漏检测未完成：%s</p>' % esc(message)
    if not detection.get('leak_count'):
        return ''
    leaks = detection['leaks']
    roots = Counter(l['path']['root_type'] for l in leaks)
    body = ['<section id="memory-leaks"><h2>内存泄漏</h2>',
            '<div class="leak-metrics"><span>泄漏对象 <b>%d</b> 个</span>%s</div>' %
            (len(leaks), ''.join('<span>%s <b>%d</b> 个</span>' % (esc(r), n) for r,n in sorted(roots.items())))]
    for group in detection.get('application_leaks', []) + detection.get('library_leaks', []):
        kind = '已知库泄漏' if group['kind'] == 'library' else '应用泄漏'
        body.append('<h3>%s · %s · %d 个</h3>' % (esc(kind), esc(group['description']), len(group['traces'])))
        for trace in group['traces']:
            body.append(retained_summary(trace, shark=True))
            body.append('<article class="leak-object"><pre class="leak-trace">%s</pre></article>' % esc(trace['text']))
    body.append('</section>')
    return ''.join(body)


CSS = '''.leak-metrics{padding:16px;background:#fff4ed;border-radius:9px;font-size:15px}.leak-metrics b{color:#b64b32;font-size:23px}.leak-trace{background:#f7f9fc;border:1px solid #e2e8f0;border-left:3px solid #c97952;border-radius:8px;padding:20px;overflow:auto;white-space:pre;font:13px/1.8 ui-monospace,SFMono-Regular,Menlo,monospace;color:#253952}.leak-note{font-size:12px;color:#69798e}.leak-object{margin:20px 0}.leak-object p{margin:8px 0}'''
CSS += '''.leak-memory{margin:8px 0}.leak-proof{display:inline-block;position:relative;margin:0 0 0 6px;vertical-align:middle}.leak-proof summary{display:inline-flex;align-items:center;justify-content:center;width:18px;height:18px;border:1px solid #a4b2c5;border-radius:50%;font-size:12px;line-height:1;color:#6c7e95;cursor:pointer;list-style:none}.leak-proof summary::-webkit-details-marker{display:none}.leak-proof summary:focus-visible{outline:2px solid #5786ca;outline-offset:3px}.leak-proof-text{position:absolute;z-index:10;left:0;top:26px;width:min(310px,65vw);padding:12px 14px;background:#253952;color:#fff;border-radius:8px;box-shadow:0 5px 18px #23364c30;font-size:12px;line-height:1.7}'''
CSS += '.leak-metrics{display:flex;flex-wrap:wrap;align-items:center;gap:12px 28px}.leak-metrics span{white-space:nowrap}'
