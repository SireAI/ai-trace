"""Ensure a CPU slice crossing the presentation milestone is split without duplication."""
import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from render_fused import components

class FusedTest(unittest.TestCase):
    def test_crossing_boundary_with_nested_operation(self):
        b={'timeline':[{'start_ns':0,'end_ns':100,'state':'Running'}],
           'raw_main_states':[{'ts':0,'dur':100,'state':'Running'}],
           'raw_main_slices':[{'ts':0,'dur':100,'depth':0,'name':'outer'},
                              {'ts':40,'dur':30,'depth':1,'name':'inner'}],
           'wait_intervals':[], 'scheduler_wait_intervals':[]}
        a=components(b,0,50);z=components(b,50,100)
        self.assertEqual(dict(a[1]),{'outer':40,'inner':10})
        self.assertEqual(dict(z[1]),{'inner':20,'outer':30})
        self.assertEqual(sum(a[1].values())+sum(z[1].values()),100)
