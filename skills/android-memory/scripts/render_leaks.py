"""Shared Shark-style, single-shortest-path leak chapter; all trace text escaped."""
from collections import Counter
from html import escape


def trace_text(leak):
    path = leak['path']
    lines = ['┬───', '│ GC Root: '+path['root_type'], '│']
    for e in path['edges']:
        name = e['owner_class']
        label = name[16:-1]+' class' if name.startswith('java.lang.Class<') and name.endswith('>') else name+' instance'
        lines += ['├─ '+label, '│    ↓ '+e['field_name'], '│']
    lines += ['╰→ '+leak['class_name']+' instance', '     对象 #'+str(leak['object_id'])]
    return '\n'.join(lines)


def chapter(detection):
    if not detection or not detection.get('leak_count'):
        return ''
    esc = lambda v: escape(str(v))
    count = detection['leak_count']
    counts = Counter(l['class_name'] for l in detection['leaks'])
    root_counts = Counter(l['path']['root_type'] for l in detection['leaks'])
    body = ['<section id="memory-leaks"><h2>内存泄漏</h2>',
            '<div class="leak-metrics"><span>泄漏对象 <b>%d</b> 个</span>%s</div>' %
            (count, ''.join('<span>%s <b>%d</b> 个</span>' % (esc(root), n)
                            for root, n in sorted(root_counts.items())))]
    for name, number in sorted(counts.items()):
        body.append('<h3>%s · %d 个泄漏对象</h3>' % (esc(name), number))
        for leak in (l for l in detection['leaks'] if l['class_name'] == name):
            obj = leak['object']
            def amount(key):
                if obj.get(key) is None: return '未提供'
                n = int(obj[key])
                if n >= 1048576: return '%.2f MiB' % (n/1048576)
                if n >= 1024: return '%.2f KiB' % (n/1024)
                return str(n)+' B'
            reason = ('Activity.mDestroyed = true' if leak['rule'] == 'activity_mDestroyed' else
                      'Android 15 销毁清理规则：平台 Fragment 宿主已清空，已退出活动注册表，窗口已脱离')
            body.append('<article class="leak-object"><div class="leak-memory">保留内存：Java %s ＋ 关联原生 %s '
                        '<details class="leak-proof"><summary aria-label="查看判定依据">?</summary>'
                        '<div class="leak-proof-text">判定依据：%s</div></details></div><pre class="leak-trace">%s</pre></article>' %
                        (amount('retained_java_bytes'), amount('retained_native_bytes'), esc(reason), esc(trace_text(leak))))
    body.append('</section>')
    return ''.join(body)


CSS = '''.leak-metrics{padding:16px;background:#fff4ed;border-radius:9px;font-size:15px}.leak-metrics b{color:#b64b32;font-size:23px}.leak-trace{background:#f7f9fc;border:1px solid #e2e8f0;border-left:3px solid #c97952;border-radius:8px;padding:20px;overflow:auto;white-space:pre;font:13px/1.8 ui-monospace,SFMono-Regular,Menlo,monospace;color:#253952}.leak-note{font-size:12px;color:#69798e}.leak-object{margin:20px 0}.leak-object p{margin:8px 0}'''
CSS += '''.leak-memory{margin:8px 0}.leak-proof{display:inline-block;position:relative;margin:0 0 0 6px;vertical-align:middle}.leak-proof summary{display:inline-flex;align-items:center;justify-content:center;width:18px;height:18px;border:1px solid #a4b2c5;border-radius:50%;font-size:12px;line-height:1;color:#6c7e95;cursor:pointer;list-style:none}.leak-proof summary::-webkit-details-marker{display:none}.leak-proof summary:focus-visible{outline:2px solid #5786ca;outline-offset:3px}.leak-proof-text{position:absolute;z-index:10;left:0;top:26px;width:min(310px,65vw);padding:12px 14px;background:#253952;color:#fff;border-radius:8px;box-shadow:0 5px 18px #23364c30;font-size:12px;line-height:1.7}'''
CSS += '.leak-metrics{display:flex;flex-wrap:wrap;align-items:center;gap:12px 28px}.leak-metrics span{white-space:nowrap}'
