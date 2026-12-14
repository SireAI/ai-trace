#!/usr/bin/env python3
"""Render heap measurement/findings JSON as a standalone Chinese HTML report."""
import argparse
from html import escape
import json
from pathlib import Path
from render_leaks import chapter, CSS as LEAK_CSS

LABELS = {'arrays': '数组', 'strings': '字符串', 'collections': '集合',
          'application': '应用包内类型', 'android': 'Android / AndroidX',
          'runtime': '语言运行时', 'other': '其他类型'}



def text(value):
    return escape(str(value if value is not None else '未知'))


def size(value):
    if value is None: return '未提供'
    n = int(value)
    if n >= 1048576: return '%.2f MiB' % (n/1048576)
    if n >= 1024: return '%.2f KiB' % (n/1024)
    return str(n)+' B'


def reachable_types(data):
    """Additive class self-byte ranking, never all-object or dominator totals."""
    groups = {}
    for row in data.get('classes', []):
        if not row.get('reachable_instances'): continue
        group = groups.setdefault(row['name'], {'name': row['name'], 'instances': 0,
                                                'java_bytes': 0, 'native_bytes': 0})
        group['instances'] += row['reachable_instances']
        group['java_bytes'] += row['reachable_java_bytes']
        native = row.get('reachable_native_bytes')
        if data.get('capabilities', {}).get('native_size') is False:
            native = None
        elif native is None:
            # Legacy measurements contain all-object native bytes only. Recover
            # a reachable value only when all instances are reachable or it is zero.
            all_native = row.get('associated_native_bytes')
            if all_native == 0 or row.get('instances') == row['reachable_instances']:
                native = all_native
        if native is None:
            group['native_bytes'] = None
        elif group['native_bytes'] is not None:
            group['native_bytes'] += native
    for row in groups.values():
        row['total_bytes'] = row['java_bytes'] + row['native_bytes'] if row['native_bytes'] is not None else None
    complete_native = all(r['native_bytes'] is not None for r in groups.values())
    metric = 'total_bytes' if complete_native else 'java_bytes'
    return sorted(groups.values(), key=lambda r: (-r[metric], r['name']))


def bars(rows, value, title, total):
    content = []
    largest = max([int(r.get(value) or 0) for r in rows] + [1])
    for row in rows:
        amount = int(row.get(value) or 0)
        label = LABELS.get(row.get(title), row.get(title))
        share = ' · %.2f%%' % (100 * amount / total) if total else ''
        content.append('<div class="bar-row"><div class="bar-label">%s</div><div class="bar-track"><i style="width:%.3f%%"></i></div><b>%s%s</b></div>' %
                       (text(label), 100 * amount / largest, size(amount), share))
    return ''.join(content)


def render(data):
    totals = data.get('totals', {})
    total = totals.get('java_bytes', 0)
    snapshot = data.get('snapshot', {})
    identity = snapshot.get('process_name') or ('PID ' + str(snapshot['pid']) if snapshot.get('pid') else data.get('source'))
    report = ['<header><h1>内存组成与泄漏分析</h1><p>%s</p></header>' % text(identity)]
    status = data.get('status')
    if status in ('selection_required', 'no_heap_graph'):
        report.append('<section><h2>%s</h2><pre>%s</pre></section>' %
                      ('请选择进程及堆快照' if status == 'selection_required' else '文件不包含可解析的堆对象图',
                       text(json.dumps(data.get('snapshots', []), ensure_ascii=False, indent=2))))
    else:
        if status == 'partial':
            report.append('<aside>对象图记录了错误或丢包，组成与引用结论需要完整快照复核。</aside>')
        report.append('<div class="cards">%s</div>' % ''.join(
            '<div><span>%s</span><strong>%s</strong></div>' % (label, text(value))
            for label, value in [('Java 自身占用（全部对象）', size(total)), ('对象数', format(totals.get('objects', 0), ',')),
              ('可达 Java 占用', size(totals.get('reachable_java_bytes'))),
              ('关联原生（全部对象）', size(totals.get('associated_native_bytes')) if data.get('capabilities', {}).get('native_size') else '未提供')]))
        native_available = data.get('capabilities', {}).get('native_size', True)
        native_total = (totals.get('associated_native_bytes') or 0) if native_available else 0
        native_chart = '<h3>已记录的关联 Native</h3>' + bars(data.get('composition', []), 'associated_native_bytes', 'name', native_total) if native_total else ''
        reachable_native = totals.get('reachable_native_bytes') if native_available else None
        unreachable_native = native_total-reachable_native if reachable_native is not None else None
        coverage = '<div class="table-scroll"><table><thead><tr><th>对象范围</th><th>对象数</th><th>Java 自身</th><th>关联原生</th></tr></thead><tbody>'
        for title, count, java, native in (
            ('可达', totals.get('reachable_objects', 0), totals.get('reachable_java_bytes', 0), reachable_native),
            ('不可达', totals.get('objects', 0)-totals.get('reachable_objects', 0), total-totals.get('reachable_java_bytes', 0), unreachable_native)):
            coverage += '<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>' % (title, format(count, ','), size(java), size(native))
        coverage += '</tbody></table></div>'
        report.append('<section><h2>内存组成</h2>%s<h3>Java 对象自身占用</h3>%s%s</section>' % (coverage, bars(data.get('composition', []), 'java_bytes', 'name', total), native_chart))
        acts = data.get('activities', [])
        if acts:
            report.append('<section><h2>Activity 实例</h2><div class="table-scroll"><table><thead><tr><th>Activity 类型</th><th>全部</th><th>可达</th><th>不可达</th></tr></thead><tbody>'+''.join(
                '<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>' % (text(r['name']), text(r['instances']), text(r['reachable']), text(r['unreachable'])) for r in acts)+'</tbody></table></div></section>')
        ranked = reachable_types(data)
        metric = 'total_bytes' if all(r['native_bytes'] is not None for r in ranked) else 'java_bytes'
        ranked_total = sum(r[metric] for r in ranked)
        rank_title = '大内存类型 Top 10 · 可达对象' if metric == 'total_bytes' else 'Java 自身占用 Top 10 · 可达对象（关联原生未完整记录）'
        table = '<div class="table-scroll"><table><thead><tr><th>类型（可达）</th><th>实例数</th><th>Java 自身</th><th>关联原生</th><th>合计</th></tr></thead><tbody>'+''.join(
            '<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>' % (text(r['name']), format(r['instances'], ','), size(r['java_bytes']), size(r['native_bytes']), size(r['total_bytes'])) for r in ranked[:10])+'</tbody></table></div>'
        report.append('<section><h2>类与实例</h2><h3>%s</h3>%s%s<details><summary>全部类型与实例数（含不可达对象）</summary><div class="table-scroll"><table><thead><tr><th>类型</th><th>实例数</th><th>Java 自身占用</th><th>关联原生</th></tr></thead><tbody>%s</tbody></table></div></details></section>' % (
            rank_title, bars(ranked[:10], metric, 'name', ranked_total), table,
            ''.join('<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>' %
                    (text(r['name']), text(r['instances']), size(r['java_bytes']), size(r['associated_native_bytes']) if native_available else '未提供') for r in data.get('classes', []))))
        report.append('<section><h2>主要保留对象</h2><p class="note">按 Java 与已记录的关联原生保留大小排序；各行可能嵌套，不相加。</p>%s</section>' %
                      bars(data.get('retainers', []), 'retained_recorded_bytes', 'class_name', total + native_total))
        report.append(chapter(data.get('leak_detection')))
        if data.get('context_trace'):
            report.append('<footer>附带性能上下文：%s。堆与 trace 分开采集；关联状态：%s。</footer>' %
                          (text(data['context_trace']), '进程身份已核验，非同一时刻' if data.get('context_association') == 'identity_checked_sequential_capture' else '未验证，需核查 manifest'))
    return '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>内存组成与泄漏分析</title><style>
*{box-sizing:border-box}body{margin:0;background:#f3f6fb;color:#1e293b;font:15px/1.65 system-ui,-apple-system,"PingFang SC",sans-serif}main{max-width:1320px;margin:auto;padding:32px}h1{font-size:30px}h2{font-size:21px;margin-top:0}section{background:white;padding:26px;margin:22px 0;border-radius:16px;border:1px solid #e2e8f0}.cards{display:grid;grid-template-columns:repeat(4,1fr);gap:16px}.cards>div{padding:20px;background:#fff;border-radius:12px}.cards span{display:block;color:#64748b}.cards strong{font-size:25px}.bar-row{display:grid;grid-template-columns:minmax(170px,2fr) 3fr 180px;align-items:center;gap:15px;margin:14px 0}.bar-label{overflow-wrap:anywhere;font-size:13px}.bar-track{background:#eff6ff;height:17px;border-radius:5px;overflow:hidden}.bar-track i{display:block;background:#3b82f6;height:100%;border-radius:5px}.bar-row b{font-size:13px;text-align:right}.note,footer{color:#64748b;font-size:13px}.path{margin:15px 0;padding:16px;background:#f8fafc;border-radius:10px}summary{cursor:pointer;overflow-wrap:anywhere}.root{color:#7c3aed;margin:16px 0}.edge{padding-left:20px;border-left:2px solid #93c5fd;overflow-wrap:anywhere}.edge span{display:block;color:#0369a1;padding:6px 0}.target{color:#c2410c;font-weight:600;padding:12px 20px;overflow-wrap:anywhere}table{width:100%;border-collapse:collapse;margin-top:15px}td,th{text-align:left;padding:8px;border-bottom:1px solid #e2e8f0;overflow-wrap:anywhere}aside{padding:15px;background:#fff7ed;color:#9a3412}pre{white-space:pre-wrap}@media(max-width:750px){main{padding:14px}.cards{grid-template-columns:repeat(2,1fr)}.bar-row{grid-template-columns:1fr}.bar-row b{text-align:left}}
</style><style>.table-scroll{overflow:auto;max-height:650px}td{max-width:540px}.table-scroll th{position:sticky;top:0;background:#fff}''' + LEAK_CSS + '</style><main>' + ''.join(report) + '</main></html>'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('json', type=Path)
    parser.add_argument('--findings', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    data = json.loads(args.json.read_text(encoding='utf-8'))
    if data.get('source') and (args.output or args.json.with_suffix('.html')).resolve() == Path(data['source']).resolve():
        parser.error('HTML must not overwrite the source heap')
    if args.findings:
        data['findings'] = json.loads(args.findings.read_text(encoding='utf-8'))
    output = args.output or args.json.with_suffix('.html')
    if output.resolve() == args.json.resolve() or (args.findings and output.resolve() == args.findings.resolve()):
        parser.error('HTML must not overwrite JSON')
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render(data), encoding='utf-8')
    print(output)


if __name__ == '__main__':
    main()
