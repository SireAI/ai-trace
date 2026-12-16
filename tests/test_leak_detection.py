"""Official Shark integration with Perfetto composition and one HTML report."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'skills/android-memory/scripts'))
from analyze_heap import analyze
from perfetto_client import Client
from render_memory import render
from test_shark import android_hprof_fixture


@unittest.skipUnless(shutil.which('java') and os.environ.get('AI_TRACE_SHARK_CACHE'),
                     'Set AI_TRACE_SHARK_CACHE for official Shark integration')
class LeakDetectionTests(unittest.TestCase):
    def test_hprof_pipeline_preserves_composition_and_official_leaktrace(self):
        with tempfile.TemporaryDirectory() as temp:
            source=Path(temp)/'heap.hprof';source.write_bytes(android_hprof_fixture())
            with Client(source) as client: data=analyze(client,top=1)
            d=data['leak_detection']
            self.assertEqual(d['status'],'ok',d.get('error'))
            self.assertEqual(d['leak_count'],1)
            self.assertEqual(d['engine'],'shark')
            self.assertNotIn('legacy_leak_summary',data)
            self.assertNotIn('candidates',data)
            self.assertEqual(data['accounting']['java_error_bytes'],0)
            official=d['application_leaks'][0]['traces'][0]['text']
            from html import escape
            self.assertIn(escape(official),render(data))
            self.assertEqual(render(data).count('class="leak-trace"'),1)
            payload=Path(temp)/'memory.json';payload.write_text(json.dumps(data))
            html=Path(temp)/'memory.html'
            run=subprocess.run([sys.executable,str(ROOT/'skills/android-memory/scripts/build_explorer.py'),
                str(source),'--analysis',str(payload),'--output',str(html)],capture_output=True,text=True)
            self.assertEqual(run.returncode,0,run.stderr)
            self.assertIn(escape(official),html.read_text())
            self.assertEqual(len(list(Path(temp).glob('*.html'))),1)

    def test_composition_parser_errors_do_not_change_official_verdicts(self):
        with tempfile.TemporaryDirectory() as temp:
            source=Path(temp)/'heap.hprof';source.write_bytes(android_hprof_fixture())
            with Client(source) as client:
                query=client.query
                def errors(sql):
                    if "AND severity IN ('error','data_loss')" in sql:
                        return [{'name':'heap_graph_test','severity':'data_loss','value':'1'}]
                    return query(sql)
                client.query=errors
                data=analyze(client)
            self.assertEqual(data['status'],'partial')
            self.assertEqual(data['leak_detection']['status'],'ok')
            self.assertEqual(data['leak_summary']['leak_count'],1)
            self.assertTrue(data['leak_detection']['composition_parser_errors'])

if __name__=='__main__':unittest.main()
