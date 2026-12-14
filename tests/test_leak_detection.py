"""Leak rule prerequisites, shortest path guarantees, census and Shark rendering."""
import json
import subprocess
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'skills/android-memory/scripts'))
from analyze_heap import analyze
from leak_detection import bfs_depths, destroyed_rule, shortest_path
from perfetto_client import Client
from render_leaks import chapter
from render_memory import render
from test_memory import hprof_fixture


class LeakDetectionTests(unittest.TestCase):
    def test_structural_rule_requires_initialization_registry_and_known_version(self):
        facts = dict(sdk=35, initialized=True, registry_known=True, registered=False,
                     activity_decor=None, fragment_host=None, fragment_container=None,
                     decor_parent=None, decor_attach_info=None)
        self.assertEqual(destroyed_rule(facts), ('matched', 'aosp15_destroy_cleanup'))
        for override in ({'sdk': 34}, {'sdk': None}, {'initialized': False}, {'registry_known': False}):
            self.assertEqual(destroyed_rule(dict(facts, **override))[0], 'unassessed')
        # Missing root alone, or a stopped/registered Activity, is not a destroyed match.
        for key in ('registered', 'activity_decor', 'fragment_host', 'fragment_container', 'decor_parent', 'decor_attach_info'):
            self.assertNotEqual(destroyed_rule(dict(facts, **{key: 1}))[0], 'matched')
        self.assertEqual(destroyed_rule(dict(facts, registered=True, fragment_host=1, fragment_container=1))[0], 'not_matched')
        self.assertEqual(destroyed_rule({'destroyed_value': False}), ('not_matched', 'activity_mDestroyed'))
        self.assertEqual(destroyed_rule({'destroyed_value': True}), ('matched', 'activity_mDestroyed'))

    def test_single_globally_shortest_path_and_stable_equal_length_choice(self):
        # Longer route from root 1; equal shortest routes via roots 9 and 10.
        edges = [(1, 2), (2, 3), (3, 5), (9, 5), (10, 5), (5, 3)]
        edge_rows = [dict(id=i, owner_id=a, owned_id=b, field_name='field'+str(i))
                     for i, (a, b) in enumerate(edges)]
        incoming = lambda target: [r for r in reversed(edge_rows) if r['owned_id'] == target]
        node = lambda i: {'class_name': 'Node'+str(i), 'root_type': 'ROOT_JNI_GLOBAL' if i in (1,9,10) else None}
        depths = {1:0, 9:0, 10:0, 2:1, 3:2, 5:1}
        p = shortest_path(5, depths, incoming, node)
        self.assertEqual(p['edge_count'], 1)
        self.assertEqual(p['root_id'], 9)
        self.assertEqual(len(p['edges']), 1)
        self.assertTrue(p['shortest_guaranteed'])
        self.assertEqual(shortest_path(9, depths, incoming, node)['edges'], [])
        self.assertEqual(shortest_path(99, depths, incoming, node)['status'], 'no_strong_path')
        self.assertEqual(shortest_path(5, depths, lambda unused: [], node)['status'], 'incomplete')

    def test_bfs_depths_handles_multiple_roots_and_unordered_rows(self):
        rows = [{'node_id':'3','parent_node_id':'2'}, {'node_id':'2','parent_node_id':'1'},
                {'node_id':'8','parent_node_id':None}, {'node_id':'1','parent_node_id':None}]
        self.assertEqual(bfs_depths(rows), {1:0,2:1,3:2,8:0})

    def test_real_hprof_census_not_limited_by_retainer_top(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)/'sample.hprof'; p.write_bytes(hprof_fixture())
            with Client(p) as client:
                data = analyze(client, top=1)
            d = data['leak_detection']
            self.assertEqual(d['studied_count'], 2)  # live and destroyed; weak-only is excluded
            self.assertEqual(d['assessed_count'], 2)
            self.assertEqual(d['leak_count'], 1)
            self.assertEqual(data['leak_summary']['leak_count'], 1)
            self.assertEqual(len(data['leak_groups']), 1)
            self.assertEqual(d['unassessed_count'], 0)
            self.assertEqual(d['leaks'][0]['path']['edge_count'], 1)
            self.assertTrue(d['leaks'][0]['path']['shortest_guaranteed'])
            html = chapter(d)
            self.assertIn('内存泄漏', html)
            self.assertIn('┬───', html)
            self.assertIn('╰→ com.example.app.Page instance', html)
            self.assertNotIn('疑似', html)
            self.assertEqual(html.count('class="leak-trace"'), 1)
            self.assertIn(html, render(data))
            # The former Explorer entrypoint reuses the same report, without displaying AI findings,
            # and does not create a second measurement/HTML artifact when re-rendering.
            source = Path(temp)/'memory.json'; source.write_text(json.dumps(data))
            findings = Path(temp)/'findings.json'
            findings.write_text(json.dumps({'findings':[{'title':'Unique AI finding'}]}))
            output = Path(temp)/'memory.html'
            cli = ROOT/'skills/android-memory/scripts/build_explorer.py'
            result = subprocess.run([sys.executable,str(cli),str(p),'--analysis',str(source),
                                     '--findings',str(findings),'--output',str(output)],
                                    capture_output=True,text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            rendered = output.read_text()
            self.assertIn('<h1>内存组成与泄漏分析</h1>', rendered)
            self.assertNotIn('Unique AI finding', rendered)
            self.assertNotIn('<h2>AI 原因分析</h2>', rendered)
            self.assertEqual(len(list(Path(temp).glob('*.html'))), 1)
            self.assertEqual(json.loads(source.read_text()), data)

    def test_no_matches_omit_chapter_and_escape_fields(self):
        self.assertEqual(chapter({'leak_count':0}), '')
        leak = {'object_id':1,'class_name':'<Activity>', 'rule':'activity_mDestroyed',
                'object':{}, 'path':{'root_type':'ROOT_JNI_GLOBAL','edges':[
                    {'owner_class':'<Holder>','field_name':'<script>'}]}}
        d = {'studied_count':2,'assessed_count':1,'unassessed_count':1,'leak_count':1,'leaks':[leak]}
        html = chapter(d)
        self.assertNotIn('<script>', html)
        self.assertIn('&lt;script&gt;', html)
        self.assertNotIn('未完成判定', html)
        self.assertIn('ROOT_JNI_GLOBAL <b>1</b> 个', html)

    def test_capture_errors_disable_leak_verdicts_and_keep_unknown_coverage(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)/'sample.hprof'; p.write_bytes(hprof_fixture())
            with Client(p) as client:
                query = client.query
                def with_error(sql):
                    if "AND severity IN ('error','data_loss')" in sql:
                        return [{'name': 'config_write_into_file_discard', 'idx': '0',
                                 'severity': 'data_loss', 'value': '1'}]
                    return query(sql)
                client.query = with_error
                data = analyze(client, top=1)
            self.assertEqual(data['status'], 'partial')
            d = data['leak_detection']
            self.assertEqual(d['leak_count'], 0)
            self.assertEqual(d['studied_count'], 2)
            self.assertEqual(d['assessed_count'], 0)
            self.assertEqual(d['unassessed_count'], 2)
            self.assertNotIn('id="memory-leaks"', render(data))


if __name__ == '__main__': unittest.main()
