"""Regression: Graph route requires explicit snapshot selection and never calls Shark."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from leak_detection import detect

class OfficialEngineRouting(unittest.TestCase):
    def test_heap_graph_never_uses_old_structural_flags(self):
        with tempfile.TemporaryDirectory() as work:
            source=Path(work)/'heap.pftrace';source.write_bytes(b'Perfetto')
            client=type('Client',(),{'trace':str(source)})()
            with patch('leak_detection.analyze_hprof') as engine:
                result=detect(client,primitive_rows=[{'destroyed_value':True}])
            engine.assert_not_called()
            self.assertEqual(result['status'],'selection_required')
            self.assertIsNone(result['leak_count'])
            self.assertFalse(result['complete'])

if __name__=='__main__':unittest.main()
