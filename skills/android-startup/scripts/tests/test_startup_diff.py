"""Startup diff invariants: exact clipping, complete attribution, identity and missing data."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from startup_diff_data import account, build, intervals, select
from render_startup_diff import render


def breakdown(end=100):
    return {'status': 'analyzed', 'window_start_ns': 0, 'window_end_ns': end,
            'raw_main_states': [{'id': 1, 'ts': 10, 'dur': 40, 'state': 'Running'},
                                {'id': 2, 'ts': 50, 'dur': 30, 'state': 'S'},
                                {'id': 3, 'ts': 80, 'dur': -1, 'state': 'R'}],
            'raw_main_slices': [{'id': 1, 'name': 'parent', 'ts': 0, 'dur': -1, 'depth': 0},
                                {'id': 2, 'name': 'child', 'ts': 20, 'dur': 20, 'depth': 1},
                                {'id': 3, 'name': 'wait op', 'ts': 60, 'dur': 10, 'depth': 1}],
            'all_running_threads': [{'utid': 2, 'name': 'pool', 'cpu_ns': 30, 'is_main_thread': False},
                                    {'utid': 3, 'name': 'pool', 'cpu_ns': 20, 'is_main_thread': False}]}


def startup():
    return {'startup_id': 1, 'status': 'confirmed', 'start_ts_ns': 0, 'presentation_ts_ns': 100,
            'breakdown': breakdown()}


class StartupDiffTest(unittest.TestCase):
    def test_exact_exclusive_attribution_and_unknown(self):
        a = account(breakdown(), 0, 100)
        self.assertEqual({r['name']: r['ns'] for r in a['states']},
                         {'Unknown': 10, 'Running': 40, 'S': 30, 'R': 20})
        self.assertEqual({r['name']: r['ns'] for r in a['running']}, {'parent': 20, 'child': 20})
        self.assertEqual(a['accounting_error_ns'], 0)
        self.assertEqual(a['running_accounting_error_ns'], 0)
        parent = next(r for r in a['waits'] if r['state'] == 'S' and r['name'] == 'parent')
        self.assertEqual(parent['ns'], 20)
        self.assertEqual(parent['longest_ns'], 10)
        self.assertEqual(parent['count'], 1)  # two context intervals in one state record

    def test_milestone_clipping_and_thread_name_aggregation(self):
        s = startup(); full = breakdown(160)
        full['all_running_threads'][0]['cpu_ns'] = 45
        s['fulldrawn'] = {'status': 'confirmed', 'start_ts_ns': 0, 'end_ts_ns': 160, 'breakdown': full}
        a = intervals(s)
        self.assertEqual(a['after_first_frame']['duration_ns'], 60)
        self.assertEqual(a['after_first_frame']['states'], [{'name': 'R', 'ns': 60}])
        self.assertEqual(a['after_first_frame']['threads'][0]['ns'], 15)
        self.assertEqual(a['first_frame']['threads'][0]['count'], 2)
        self.assertEqual(a['fulldrawn']['threads'][0]['ns'], 65)
        for key in ('states', 'running'):
            self.assertEqual(sum(r['ns'] for r in a['fulldrawn'][key]),
                             sum(r['ns'] for r in a['first_frame'][key])+sum(r['ns'] for r in a['after_first_frame'][key]))
        result = build(a, a)
        self.assertTrue(all(x['delta_ns'] == 0 for x in result.values()))

    def test_missing_fulldrawn_and_ambiguous_selection(self):
        s = startup(); d = {'package': 'com.example.app', 'startups': [s]}
        self.assertIs(select(d), s)
        with self.assertRaises(ValueError): select(d, package='other.app')
        d['startups'].append(dict(s, startup_id=2))
        with self.assertRaises(ValueError): select(d)
        self.assertEqual(select(d, 2)['startup_id'], 2)
        x = build(intervals(s), intervals(s))
        self.assertEqual(x['fulldrawn']['status'], 'unavailable')

    def test_complete_operations_not_top_ten_and_state_delta_identity(self):
        a = breakdown(100)
        a['raw_main_states'] = [{'id': 1, 'ts': 0, 'dur': -1, 'state': 'Running'}]
        a['raw_main_slices'] = [{'id': i, 'ts': i*5, 'dur': 5, 'depth': 0, 'name': 'op '+str(i)} for i in range(20)]
        b = copy.deepcopy(a); b['window_end_ns'] = 110
        first = account(a, 0, 100); second = account(b, 0, 110)
        first['threads'] = []; second['threads'] = []
        x = build({'first_frame': first}, {'first_frame': second})['first_frame']
        self.assertEqual(len(x['running']), 21)  # 20 operations plus uninstrumented extension
        self.assertEqual(sum(r['delta_ns'] for r in x['running']), 10)
        self.assertEqual(sum(r['delta_ns'] for r in x['states']), x['delta_ns'])
        self.assertEqual(x['accounting_error_ns'], 0)

    def test_reject_inconsistent_raw_full_measurements(self):
        s = startup(); full = breakdown(160)
        full['raw_main_states'][0]['dur'] = 30
        s['fulldrawn'] = {'status': 'confirmed', 'start_ts_ns': 0, 'end_ts_ns': 160, 'breakdown': full}
        with self.assertRaises(ValueError): intervals(s)

    def test_cli_json_pair_zero_difference_and_protected_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'input.json'; out = Path(tmp)/'diff.json'
            path.write_text(json.dumps({'package': 'com.example.app', 'startups': [startup()]}))
            cmd = [sys.executable, str(ROOT/'diff_startup.py'), str(path), str(path), '--output', str(out)]
            r = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            data = json.loads(out.read_text())
            self.assertEqual(data['intervals']['first_frame']['delta_ns'], 0)
            self.assertEqual(data['status'], 'partial')  # no full parser quality check
            r = subprocess.run(cmd[:-1]+[str(path)], capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertEqual(json.loads(path.read_text())['package'], 'com.example.app')

    def test_html_escapes_trace_and_finding_text(self):
        text = render({'scenario': '</script><img src=x onerror=alert(1)>'})
        self.assertNotIn('</script><img', text)
        self.assertIn('\\u003c/script>', text)

    def test_list_preserves_multi_package_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            before, after = folder/'before.json', folder/'after.json'
            before.write_text(json.dumps({'status': 'selection_required',
                                         'candidates': ['com.a.app', 'com.b.app']}))
            after.write_text(json.dumps({'status': 'analyzed', 'package': 'com.c.app',
                                        'candidates': ['com.c.app'], 'startups': [startup()]}))
            r = subprocess.run([sys.executable, str(ROOT/'diff_startup.py'), str(before),
                                str(after), '--list'], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            result = json.loads(r.stdout)
            self.assertEqual(result['before']['status'], 'selection_required')
            self.assertEqual(result['before']['candidates'], ['com.a.app', 'com.b.app'])
            self.assertIn('--before-package', result['before']['selection_hint'])
            self.assertEqual(result['after']['startups'][0]['startup_id'], 1)

    def test_renderer_protects_both_source_traces_and_aliases(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            a, b = folder/'before.pftrace', folder/'after.pftrace'
            a.write_bytes(b'BEFORE TRACE'); b.write_bytes(b'AFTER TRACE')
            source = folder/'diff.json'
            source.write_text(json.dumps({'before': {'trace': str(a)},
                                          'after': {'measurement': {'trace': str(b)}}}))
            alias = folder/'trace-alias.html'; alias.symlink_to(a)
            for output in (a, b, alias):
                with self.subTest(output=output.name):
                    r = subprocess.run([sys.executable, str(ROOT/'render_startup_diff.py'),
                                        str(source), '--output', str(output)],
                                       capture_output=True, text=True)
                    self.assertNotEqual(r.returncode, 0)
                    self.assertIn('must not overwrite source', r.stderr)
                    self.assertEqual(a.read_bytes(), b'BEFORE TRACE')
                    self.assertEqual(b.read_bytes(), b'AFTER TRACE')
            output = folder/'report.html'
            r = subprocess.run([sys.executable, str(ROOT/'render_startup_diff.py'),
                                str(source), '--output', str(output)],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(output.read_text().startswith('<!doctype html>'))


if __name__ == '__main__': unittest.main()
