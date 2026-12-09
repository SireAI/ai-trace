import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'skills/android-memory/scripts'))
from diff_heap import compare_classes, load_mapping, make_diff, normalize
from render_heap_diff import render
from test_memory import hprof_fixture


def row(name, instances, java, native=0):
    return {'name': name, 'instances': instances, 'java_bytes': java,
            'native_bytes': native, 'total_bytes': java+native}


class HeapDiffTests(unittest.TestCase):
    def test_added_removed_and_accounting(self):
        before = [row('Bitmap', 2, 100, 200), row('Old', 3, 60)]
        after = [row('Bitmap', 3, 150, 500), row('New', 1, 25)]
        diff = {r['name']: r for r in compare_classes(before, after)}
        self.assertEqual(diff['Bitmap']['delta']['total_bytes'], 350)
        self.assertEqual(diff['Bitmap']['delta']['instances'], 1)
        self.assertEqual(diff['New']['change'], 'added')
        self.assertIsNone(diff['New']['total_percent'])
        self.assertEqual(diff['Old']['delta']['total_bytes'], -60)
        self.assertEqual(diff['Old']['change'], 'removed')
        self.assertEqual(sum(r['delta']['total_bytes'] for r in diff.values()), 315)

    def test_each_version_class_mapping_and_arrays(self):
        with tempfile.TemporaryDirectory() as temp:
            f = Path(temp)/'mapping.txt'
            f.write_text('com.example.Page -> a.b:\n    boolean destroyed -> x\n')
            mapping = load_mapping(f)
            self.assertEqual(normalize('a.b[][]', mapping), 'com.example.Page[][]')
            self.assertEqual(normalize('java.lang.Class<a.b>', mapping), 'java.lang.Class<com.example.Page>')
            self.assertEqual(normalize('android.graphics.Bitmap', mapping), 'android.graphics.Bitmap')

    def test_render_escapes_payload(self):
        html = render({'scenario': '</script><img src=x onerror=alert(1)>'})
        self.assertNotIn('</script><img src=x', html)
        self.assertIn('\\u003c/script>', html)

    def test_real_hprof_diff_counts_sizes_and_both_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            a, b = folder/'before.hprof', folder/'after.hprof'
            a.write_bytes(hprof_fixture(128));b.write_bytes(hprof_fixture(256))
            output = folder/'diff.json'
            cli = ROOT/'skills/android-memory/scripts/diff_heap.py'
            command = [sys.executable, str(cli), str(a), str(b), '--context-top', '1',
                       '--instances-per-type', '1', '--output', str(output)]
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            d = json.loads(output.read_text())
            self.assertEqual(d['status'], 'ok')
            self.assertEqual(d['delta']['reachable']['java_bytes'], 128)
            self.assertTrue(all(v == 0 for v in d['accounting_error'].values()))
            payload = next(r for r in d['classes'] if r['name'] == 'com.example.app.Payload')
            self.assertEqual(payload['delta']['instances'], 0)
            self.assertEqual(payload['delta']['java_bytes'], 128)
            for side in ('before', 'after'):
                path = d['retention_context'][side]['com.example.app.Payload']['instances'][0]['path']
                self.assertEqual(path['status'], 'found')
                self.assertTrue(any('payload' in e['display_field'] for e in path['edges']))
            self.assertTrue(output.with_suffix('.html').is_file())
            # The input may never be overwritten by output, even on failure.
            rejected = subprocess.run(command[:-1]+[str(a)], capture_output=True, text=True)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertEqual(a.read_bytes(), hprof_fixture(128))


if __name__ == '__main__': unittest.main()
