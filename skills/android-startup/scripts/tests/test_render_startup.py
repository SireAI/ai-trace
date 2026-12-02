"""Preserve measured JSON and escape trace/AI text in standalone reports."""
import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from render_startup import render


class RenderTest(unittest.TestCase):
    def test_embedded_json_and_untrusted_labels(self):
        data = {'package': '</script><script>alert(1)</script>', 'startups': []}
        result = render(data)
        raw = result.split('<script type="application/json" id="raw">', 1)[1].split('</script>', 1)[0]
        self.assertEqual(json.loads(raw), data)
        self.assertNotIn('</script><script>alert(1)</script>', result)
        self.assertNotIn('src="https://', result)


if __name__ == '__main__':
    unittest.main()
