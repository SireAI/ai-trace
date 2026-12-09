#!/usr/bin/env python3
"""Render heap measurement/findings JSON as a standalone Chinese HTML report."""
import argparse
from html import escape
import json
from pathlib import Path

LABELS = {'arrays': '数组', 'strings': '字符串', 'collections': '集合',
          'application': '应用包内类型', 'android': 'Android / AndroidX',
          'runtime': '语言运行时', 'other': '其他类型'}
STATUS = {'suspected_leak': '疑似泄漏：已销毁 Activity 仍被强引用',
          'lifecycle_violation_candidate': '生命周期异常候选', 'retention_only': '大保留对象，尚无泄漏依据',
          'graph_incomplete_candidate': '对象图有完整性问题，待验证',
          'object_not_in_selected_snapshot': '不属于所选堆快照'}


def text(value):
    return escape(str(value if value is not None else '未知'))


def size(value):
    return '%.2f MiB' % (int(value or 0) / 1048576)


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
            for label, value in [('Java 对象自身占用', size(total)), ('对象数', format(totals.get('objects', 0), ',')),
              ('可达 Java 占用', size(totals.get('reachable_java_bytes'))),
              ('关联 Native 占用', size(totals.get('associated_native_bytes')) if data.get('capabilities', {}).get('native_size') else '未提供')]))
        native_total = totals.get('associated_native_bytes', 0)
        native_chart = '<h3>已记录的关联 Native</h3>' + bars(data.get('composition', []), 'associated_native_bytes', 'name', native_total) if native_total else ''
        report.append('<section><h2>1. 内存组成</h2><h3>Java 对象自身占用</h3>%s%s</section>' % (bars(data.get('composition', []), 'java_bytes', 'name', total), native_chart))
        report.append('<section><h2>2. 类与实例</h2>%s<details><summary>全部类型与实例数</summary><table><thead><tr><th>类型</th><th>实例数</th><th>Java 自身占用</th><th>关联 Native</th></tr></thead><tbody>%s</tbody></table></details></section>' % (
            bars(data.get('classes', [])[:20], 'java_bytes', 'name', total),
            ''.join('<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>' %
                    (text(r['name']), r['instances'], size(r['java_bytes']), size(r['associated_native_bytes'])) for r in data.get('classes', []))))
        report.append('<section><h2>3. 主要保留对象</h2><p class="note">按 Java 与已记录的关联 Native 保留大小排序；各行可能嵌套，不相加。</p>%s</section>' %
                      bars(data.get('retainers', []), 'retained_recorded_bytes', 'class_name', total + native_total))
        paths = []
        for item in data.get('candidates', []):
            obj = item.get('object', {})
            path = item.get('path', {})
            edges = path.get('edges', [])
            chain = '<div class="root">%s</div>' % text(path.get('root_type')) if path.get('status') == 'found' else '<p>强引用路径未完成：%s</p>' % text(path.get('status'))
            for edge in edges:
                chain += '<div class="edge"><b>%s</b><span>↓ %s</span></div>' % (text(edge['owner_class']), text(edge['field_name']))
            if path.get('status') == 'found':
                chain += '<div class="target">%s</div>' % text(item.get('class_name'))
            lifecycle = item.get('lifecycle_evidence')
            proof = '<p>状态字段：%s = true</p>' % text(lifecycle['field']) if lifecycle else ''
            paths.append('<details class="path" %s><summary>%s · %s · 保留 %s</summary>%s%s</details>' %
                         ('open' if item['reason'] == 'destroyed_activity' else '', text(item.get('class_name')),
                          text(STATUS.get(item['status'], item['status'])), size(obj.get('retained_java_bytes')), proof, chain))
        capability = any(r.get('id') == 'destroyed_activity' and r.get('status') == 'evaluated' for r in data.get('rules', []))
        message = '已执行销毁 Activity 状态检查；大保留对象仅作为调查线索。' if capability else '当前堆缺少生命周期字段值，无法执行完整销毁状态判断；以下展示保留关系，不能据此认定泄漏。'
        report.append('<section><h2>4. 泄漏候选与引用路径</h2><p>%s</p><p class="note">已定位生命周期规则匹配 %s 个实例；路径最多展开 %s 个候选。没有匹配不代表无泄漏。</p>%s</section>' %
                      (message, data.get('lifecycle_match_count', 0), data.get('path_budget', {}).get('max_candidates', 0), ''.join(paths)))
        findings = data.get('findings')
        conclusions = []
        if findings:
            for finding in findings.get('findings', []):
                conclusions.append('<article><h3>%s</h3><p>%s</p><p>%s</p></article>' %
                                   (text(finding.get('title')), text(finding.get('explanation')), text(finding.get('recommendation'))))
        report.append('<section><h2>5. AI 原因分析</h2>%s</section>' % (''.join(conclusions) or '<p>待 Agent 根据重点成分、引用路径及生命周期证据继续调查。</p>'))
        if data.get('context_trace'):
            report.append('<footer>附带性能上下文：%s。堆与 trace 分开采集；关联状态：%s。</footer>' %
                          (text(data['context_trace']), '进程身份已核验，非同一时刻' if data.get('context_association') == 'identity_checked_sequential_capture' else '未验证，需核查 manifest'))
    return '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>内存组成与泄漏分析</title><style>
*{box-sizing:border-box}body{margin:0;background:#f3f6fb;color:#1e293b;font:15px/1.65 system-ui,-apple-system,"PingFang SC",sans-serif}main{max-width:1320px;margin:auto;padding:32px}h1{font-size:30px}h2{font-size:21px;margin-top:0}section{background:white;padding:26px;margin:22px 0;border-radius:16px;border:1px solid #e2e8f0}.cards{display:grid;grid-template-columns:repeat(4,1fr);gap:16px}.cards>div{padding:20px;background:#fff;border-radius:12px}.cards span{display:block;color:#64748b}.cards strong{font-size:25px}.bar-row{display:grid;grid-template-columns:minmax(170px,2fr) 3fr 180px;align-items:center;gap:15px;margin:14px 0}.bar-label{overflow-wrap:anywhere;font-size:13px}.bar-track{background:#eff6ff;height:17px;border-radius:5px;overflow:hidden}.bar-track i{display:block;background:#3b82f6;height:100%;border-radius:5px}.bar-row b{font-size:13px;text-align:right}.note,footer{color:#64748b;font-size:13px}.path{margin:15px 0;padding:16px;background:#f8fafc;border-radius:10px}summary{cursor:pointer;overflow-wrap:anywhere}.root{color:#7c3aed;margin:16px 0}.edge{padding-left:20px;border-left:2px solid #93c5fd;overflow-wrap:anywhere}.edge span{display:block;color:#0369a1;padding:6px 0}.target{color:#c2410c;font-weight:600;padding:12px 20px;overflow-wrap:anywhere}table{width:100%;border-collapse:collapse;margin-top:15px}td,th{text-align:left;padding:8px;border-bottom:1px solid #e2e8f0;overflow-wrap:anywhere}aside{padding:15px;background:#fff7ed;color:#9a3412}pre{white-space:pre-wrap}@media(max-width:750px){main{padding:14px}.cards{grid-template-columns:repeat(2,1fr)}.bar-row{grid-template-columns:1fr}.bar-row b{text-align:left}}
</style><main>''' + ''.join(report) + '</main></html>'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('json', type=Path)
    parser.add_argument('--findings', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    data = json.loads(args.json.read_text(encoding='utf-8'))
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
