"""Accounting invariants independent of a device trace."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from startup_breakdown import analyze


class AccountingTest(unittest.TestCase):
    def run_analysis(self, extra_states=()):
        def query(sql):
            if 'FROM thread WHERE' in sql:
                return [{'utid': '1', 'tid': '10', 'start_ts': '[NULL]'}]
            if 'FROM thread_state' in sql:
                common = dict(blocked_function='[NULL]', io_wait='[NULL]',
                              waker_utid='[NULL]', waker_name='[NULL]')
                return [dict(common, id='1', ts='200000', dur='500000', state='Running'),
                        dict(common, id='2', ts='700000', dur='-1', state='S')] + list(extra_states)
            if 'FROM slice' in sql:
                return [dict(id='1', name='bindApplication', ts='200000', dur='900000', depth='0'),
                        dict(id='2', name='app.onCreate', ts='300000', dur='300000', depth='1')]
            if 'FROM sched' in sql:
                return [dict(utid='1', tid='10', name='main', is_main_thread='1', cpu_ns='500000'),
                        dict(utid='2', tid='11', name='worker', is_main_thread='0', cpu_ns='200000')]
            raise AssertionError(sql)
        return analyze(query, 1, 100000, 1100000, dependencies=False)

    def test_nested_cpu_gaps_and_open_state(self):
        b = self.run_analysis()
        states = {r['state']: r['ms'] for r in b['main_composition']}
        self.assertEqual(states, {'Running': .5, 'S': .4, 'Unknown': .1})
        # Integer accounting is checked before rounding to milliseconds.
        self.assertEqual(b['coverage']['accounting_error_ns'], 0)
        self.assertEqual(b['main_running_minus_sched_ms'], 0)
        self.assertIsNone(b['coverage']['pre_thread_creation_ms'])
        cpu = {r['name']: r['exclusive_cpu_ms'] for r in b['top_running_operations']}
        self.assertEqual(cpu, {'bindApplication': .2, 'app.onCreate': .3})
        self.assertEqual(sum(r['wall_ms'] for r in b['phases']), 1.0)
        self.assertEqual(b['average_cpu_parallelism'], .7)
        self.assertEqual(len(b['other_threads_cpu']), 1)

    def test_conflicting_state_is_not_double_counted(self):
        b = self.run_analysis([dict(id='3', ts='400000', dur='100000', state='D',
                                   blocked_function='[NULL]', io_wait='[NULL]',
                                   waker_utid='[NULL]', waker_name='[NULL]')])
        self.assertIn('Conflicting states', [r['state'] for r in b['main_composition']])
        self.assertEqual(b['coverage']['accounting_error_ns'], 0)


if __name__ == '__main__':
    unittest.main()
