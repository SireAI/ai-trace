import importlib.util
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'skills/android-memory/scripts'
sys.path.insert(0, str(SCRIPTS))
from analyze_heap import analyze, category, is_subclass, reference_path, select_snapshot
from perfetto_client import Client
from capture_heap import capture, heap_config
from render_memory import render, reachable_types
import perfetto_ring


def hprof_fixture(payload_size=128):
    """Small real Android HPROF: singleton -> destroyed Activity -> payload.

    A live Activity and WeakReference-only destroyed Activity are controls.
    IDs and binary encoding are deliberately generated, not copied artifacts.
    """
    u4 = lambda x: struct.pack('>I', x)
    u2 = lambda x: struct.pack('>H', x)
    strings = {1: 'java.lang.Object', 2: 'android.app.Activity', 3: 'com.example.app.Page',
               4: 'com.example.app.Holder', 5: 'java.lang.ref.Reference', 6: 'java.lang.ref.WeakReference',
               7: 'mDestroyed', 8: 'payload', 9: 'leaked', 10: 'referent', 11: 'weak', 12: 'com.example.app.Payload', 13: 'live'}
    def record(tag, body):
        return bytes([tag]) + u4(0) + u4(len(body)) + body
    result = b'JAVA PROFILE 1.0.3\0' + u4(4) + struct.pack('>Q', 0)
    for i, name in strings.items():
        result += record(1, u4(i) + name.encode())
    for serial, (cls, name) in enumerate([(100, 1), (101, 2), (102, 3), (103, 4), (104, 5), (105, 6), (106, 12)], 1):
        result += record(2, u4(serial) + u4(cls) + u4(0) + u4(name))
    def klass(i, parent, size, fields=(), static=()):
        body = b'\x20' + u4(i) + u4(0) + u4(parent) + u4(0)*5 + u4(size) + u2(0) + u2(len(static))
        for name, typ, value in static:
            body += u4(name) + bytes([typ]) + value
        body += u2(len(fields))
        for name, typ in fields:
            body += u4(name) + bytes([typ])
        return body
    def instance(i, cls, fields):
        return b'\x21' + u4(i) + u4(0) + u4(cls) + u4(len(fields)) + fields
    heap = b'\x05' + u4(103)
    heap += klass(100, 0, 8)
    heap += klass(101, 100, 16, [(7, 4)])
    heap += klass(102, 101, 24, [(8, 2)])
    heap += klass(103, 100, 8, static=[(9, 2, u4(200)), (11, 2, u4(202)), (13, 2, u4(204))])
    heap += klass(104, 100, 16, [(10, 2)]) + klass(105, 104, 16)
    heap += klass(106, 100, payload_size)
    heap += instance(200, 102, u4(201) + b'\x01')
    heap += instance(201, 106, b'')
    heap += instance(202, 105, u4(203))
    heap += instance(203, 102, u4(0) + b'\x01')
    heap += instance(204, 102, u4(0) + b'\x00')
    return result + record(0x1c, heap) + record(0x2c, b'')


class MemoryTests(unittest.TestCase):
    def test_reachable_top_types_does_not_mix_unreachable_or_retained_bytes(self):
        data = {'classes': [
            {'name': 'Bitmap', 'instances': 100, 'java_bytes': 999999,
             'associated_native_bytes': 99999999, 'reachable_instances': 1,
             'reachable_java_bytes': 50, 'reachable_native_bytes': 200},
            {'name': 'Bitmap', 'reachable_instances': 2, 'reachable_java_bytes': 100,
             'reachable_native_bytes': 300},
            {'name': 'DeadPayload', 'reachable_instances': 0, 'java_bytes': 99999999}]}
        rows = reachable_types(data)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['instances'], 3)
        self.assertEqual(rows[0]['total_bytes'], 650)

    def test_legacy_native_values_are_not_fabricated_for_reachable_objects(self):
        data = {'capabilities': {'native_size': True}, 'classes': [
            {'name':'Bitmap','instances':9,'java_bytes':450,'associated_native_bytes':9000000,
             'reachable_instances':1,'reachable_java_bytes':50},
            {'name':'Payload','instances':2,'java_bytes':200,'associated_native_bytes':0,
             'reachable_instances':1,'reachable_java_bytes':100}]}
        rows = reachable_types(data)
        self.assertEqual(rows[0]['name'], 'Payload')  # explicit Java fallback for the whole ranking
        bitmap = next(r for r in rows if r['name']=='Bitmap')
        self.assertIsNone(bitmap['native_bytes'])
        self.assertIsNone(bitmap['total_bytes'])
        html = render(dict(data,status='ok',totals={}))
        self.assertIn('关联原生未完整记录',html)

    def test_unavailable_native_column_and_activity_text_are_rendered_safely(self):
        data = {'status':'ok','capabilities':{'native_size':False},'totals':{},'activities':[
            {'name':'Activity','instances':'<script>x</script>','reachable':'1','unreachable':'0'}],
            'classes':[{'name':'A','instances':1,'reachable_instances':1,'java_bytes':10,
                        'reachable_java_bytes':10,'associated_native_bytes':0,'reachable_native_bytes':0}]}
        self.assertIsNone(reachable_types(data)[0]['native_bytes'])
        html=render(data)
        self.assertNotIn('<script>',html)
        self.assertIn('&lt;script&gt;',html)
        self.assertIn('关联原生未完整记录',html)

    def test_shallow_categories_and_snapshot_identity(self):
        self.assertEqual(category('com.example.app.Page[]', 'com.example.app'), 'arrays')
        rows = [{'upid': '1', 'graph_sample_ts': '10', 'process_name': 'com.example.app'},
                {'upid': '1', 'graph_sample_ts': '20', 'process_name': 'com.example.app'}]
        self.assertIsNone(select_snapshot(rows, 'com.example.app'))
        self.assertEqual(select_snapshot(rows, upid=1, ts=20), rows[1])
        self.assertTrue(is_subclass(2, 'android.app.Activity', {2: {'name': 'Page', 'superclass_id': 1}, 1: {'name': 'android.app.Activity'}}))

    def test_path_uses_fields_handles_cycles_and_reports_budget(self):
        edges = {3: [{'owner_id': 2, 'owned_id': 3, 'field_name': 'page'}],
                 2: [{'owner_id': 1, 'owned_id': 2, 'field_name': 'listener'},
                     {'owner_id': 3, 'owned_id': 2, 'field_name': 'cycle'}]}
        incoming = lambda i, limit: (edges.get(i, []), False)
        root = lambda i: 'ROOT_JAVA_STATIC' if i == 1 else None
        path = reference_path(3, incoming, root)
        self.assertEqual([e['field_name'] for e in path['edges']], ['listener', 'page'])
        self.assertEqual(reference_path(3, incoming, root, max_nodes=1)['status'], 'budget_exhausted')
        self.assertEqual(reference_path(99, incoming, root)['status'], 'no_recorded_strong_path')

    def test_profile_opt_in_and_capture_failure_retains_trace_bundle(self):
        self.assertNotIn('android.heapprofd', perfetto_ring.render_config('com.example.app'))
        enabled = perfetto_ring.render_config('com.example.app', heapprofd=True)
        self.assertIn('sampling_interval_bytes: 16384', enabled)
        self.assertIn('target_buffer: 3', enabled)
        self.assertIn('block_client: false', enabled)
        self.assertNotIn('android.java_hprof', enabled)
        self.assertIn('pid: 123', heap_config(123, 31))
        with self.assertRaises(ValueError): heap_config(123, 29)
        args = mock.Mock(package='com.example.app', tp=None, heap_buffer_kb=65536)
        with tempfile.TemporaryDirectory() as temp:
            def save(unused, dest): dest.write_bytes(b'valid trace')
            with mock.patch('capture_heap.identity', return_value={'pid': 123}), \
                 mock.patch('capture_heap.capture', return_value={'status': 'failed', 'error': 'unsupported'}), \
                 mock.patch.object(perfetto_ring, 'take_snapshot', save):
                with self.assertRaises(RuntimeError): perfetto_ring.snapshot_with_heap(args, Path(temp), 'snapshot')
            self.assertEqual((Path(temp)/'snapshot/trace.pftrace').read_bytes(), b'valid trace')
            data = json.loads((Path(temp)/'snapshot/manifest.json').read_text())
            self.assertEqual(data['trace']['status'], 'ok')
            self.assertEqual(data['heap']['status'], 'failed')

    def test_process_change_aborts_before_recording(self):
        with tempfile.TemporaryDirectory() as temp, mock.patch('capture_heap.identity', return_value={'pid': 2}), mock.patch('capture_heap.device') as device:
            result = capture(mock.Mock(), 'com.example.app', Path(temp)/'heap.pftrace', expected={'pid': 1})
            self.assertEqual(result['status'], 'failed')
            device.assert_not_called()

    def test_missing_heap_target_still_saves_ring_trace(self):
        args = mock.Mock(package='com.example.app', tp=None, heap_buffer_kb=65536)
        with tempfile.TemporaryDirectory() as temp, \
             mock.patch('capture_heap.identity', side_effect=RuntimeError('target not running')), \
             mock.patch.object(perfetto_ring, 'take_snapshot', side_effect=lambda args, dest: dest.write_bytes(b'trace')):
            with self.assertRaises(RuntimeError):
                perfetto_ring.snapshot_with_heap(args, Path(temp), 'snapshot')
            manifest = json.loads((Path(temp)/'snapshot/manifest.json').read_text())
            self.assertEqual(manifest['trace']['status'], 'ok')
            self.assertEqual(manifest['heap']['status'], 'failed')
            self.assertTrue((Path(temp)/'snapshot/trace.pftrace').is_file())

    def test_html_escapes_trace_and_findings(self):
        data = {'status': 'ok', 'totals': {}, 'snapshot': {'process_name': '<script>alert(1)</script>'},
                'findings': {'findings': [{'title': '<img src=x>', 'explanation': '<script>x</script>'}]}}
        html = render(data)
        self.assertNotIn('<script>', html)
        self.assertIn('&lt;script&gt;', html)
        self.assertNotIn('<h2>保留对象与引用路径</h2>', html)

    def test_real_hprof_lifecycle_and_weak_reference_control(self):
        with tempfile.TemporaryDirectory() as temp:
            heap = Path(temp)/'test.hprof'
            heap.write_bytes(hprof_fixture())
            with Client(heap) as client:
                data = analyze(client, top=8)
            self.assertEqual(data['status'], 'ok', data)
            self.assertEqual(data['accounting']['java_error_bytes'], 0)
            self.assertEqual(data['accounting']['objects_error'], 0)
            self.assertEqual(data['lifecycle_match_count'], 1, data['rules'])
            leaks = [c for c in data['candidates'] if c['reason'] == 'destroyed_activity']
            self.assertEqual(len(leaks), 1)
            self.assertEqual(leaks[0]['status'], 'suspected_leak')
            self.assertEqual(leaks[0]['path']['status'], 'found')
            self.assertTrue(any('leaked' in e['field_name'] for e in leaks[0]['path']['edges']))


if __name__ == '__main__': unittest.main()
