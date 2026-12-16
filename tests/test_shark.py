"""Official Shark engine integration, with real generated Android HPROF bytes."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills/android-memory/scripts'))
from shark_analysis import analyze_hprof, summarize, runtime, is_hprof
from leak_detection import detect
from render_leaks import chapter
from test_memory import hprof_fixture


def android_hprof_fixture():
    u4 = lambda x: struct.pack('>I', x)
    u2 = lambda x: struct.pack('>H', x)
    def record(tag, data): return bytes([tag]) + u4(0) + u4(len(data)) + data
    names = {14:'android.os.Build',15:'android.os.Build$VERSION',16:'java.lang.String',
             17:'MANUFACTURER',18:'SDK_INT',19:'ID',20:'value',21:'count',22:'offset',23:'[C'}
    extra = b''.join(record(1,u4(i)+name.encode()) for i,name in names.items())
    for serial,cid,sid in [(8,107,16),(9,108,14),(10,109,15),(11,110,23)]:
        extra += record(2,u4(serial)+u4(cid)+u4(0)+u4(sid))
    def klass(i, fields=(), static=()):
        body=b'\x20'+u4(i)+u4(0)+u4(100)+u4(0)*5+u4(24)+u2(0)+u2(len(static))
        for name,typ,value in static: body+=u4(name)+bytes([typ])+value
        body+=u2(len(fields))
        for name,typ in fields: body+=u4(name)+bytes([typ])
        return body
    heap=b'\x05'+u4(108)+b'\x05'+u4(109)
    heap+=klass(107,[(20,2),(21,10),(22,10)])+klass(110)
    heap+=klass(108,static=[(17,2,u4(210)),(19,2,u4(212))])
    heap+=klass(109,static=[(18,10,u4(35))])
    for i,arr,text in [(210,211,'Test'),(212,213,'test-build')]:
        fields=u4(arr)+u4(len(text))+u4(0)
        heap+=b'\x21'+u4(i)+u4(0)+u4(107)+u4(len(fields))+fields
        heap+=b'\x23'+u4(arr)+u4(0)+u4(len(text))+b'\x05'+text.encode('utf-16-be')
    return hprof_fixture()[:-9]+extra+record(0x1c,heap)+record(0x2c,b'')


class SharkRoutingTests(unittest.TestCase):
    def test_graph_routes_to_adapted_backend_not_shark(self):
        with tempfile.TemporaryDirectory() as temp:
            source=Path(temp)/'heap.pftrace';source.write_bytes(b'Perfetto')
            client=type('Client',(),{'trace':str(source)})()
            with patch('leak_detection.analyze_hprof') as engine, patch('heap_graph_leaks.detect',return_value={'engine':'perfetto_heap_graph'}) as adapter:
                result=detect(client,1,123,[10])
            engine.assert_not_called()
            adapter.assert_called_once_with(client,1,123,[10],(),())
            self.assertEqual(result['engine'],'perfetto_heap_graph')

    def test_perfetto_errors_do_not_override_official_hprof_parser(self):
        with tempfile.TemporaryDirectory() as temp:
            source=Path(temp)/'heap.hprof';source.write_bytes(b'JAVA PROFILE 1.0.3\0')
            client=type('Client',(),{'trace':str(source)})()
            with patch('leak_detection.analyze_hprof',return_value={'engine':'shark','status':'ok'}) as engine:
                result=detect(client,errors=[{'severity':'data_loss'}])
            engine.assert_called_once()
            self.assertTrue(result['complete'])
            self.assertTrue(result['composition_parser_errors'])

    def test_failure_is_not_zero_leaks(self):
        result=summarize({'engine':'shark','status':'failed','error':'invalid heap'})
        self.assertIsNone(result['leak_count']); self.assertFalse(result['complete'])

    def test_renderer_preserves_official_text_and_grouping(self):
        text='┬───\n│ GC Root: System class\n│ <Holder>\n╰→ Activity\n Leaking: YES'
        t={'gc_root_type':'STICKY_CLASS','text':text,'leaking_object':{'class_name':'Activity'}}
        result=summarize({'engine':'shark','status':'ok','application_leaks':[
            {'kind':'application','signature':'official','description':'Activity','traces':[t]}], 'library_leaks':[]})
        html=chapter(result)
        self.assertIn('&lt;Holder&gt;',html);self.assertNotIn('<Holder>',html)
        self.assertEqual(html.count('class="leak-trace"'),1)
        self.assertEqual(result['leak_count'],1)
        self.assertEqual(result['leaks'][0]['shark_text'],text)
        self.assertNotIn('shortest_guaranteed',str(result))


@unittest.skipUnless(shutil.which('java') and os.environ.get('AI_TRACE_SHARK_CACHE'),
                     'Set AI_TRACE_SHARK_CACHE to a verified Shark cache to run engine integration')
class OfficialSharkTests(unittest.TestCase):
    def test_official_defaults_leak_and_unreachable_control(self):
        with tempfile.TemporaryDirectory() as temp:
            source=Path(temp)/'heap.hprof';source.write_bytes(android_hprof_fixture())
            result=summarize(analyze_hprof(source))
            self.assertEqual(result['status'],'ok',result.get('error'))
            self.assertEqual(result['engine_version'],'2.14')
            self.assertEqual(result['candidate_count'],2) # both mDestroyed=true
            self.assertEqual(result['leak_count'],1)
            self.assertEqual(len(result['unreachable_objects']),1) # weak-only Activity
            trace=result['application_leaks'][0]['traces'][0]
            self.assertIn('Holder.leaked',trace['text'])
            self.assertIn('mDestroyed',trace['text'])
            self.assertEqual(trace['leaking_object']['leaking_status'],'LEAKING')
            self.assertEqual(trace['gc_root_type'],'STICKY_CLASS')
            self.assertIn('Shark',result['configuration'].replace('shark','Shark'))

    def test_incomplete_android_hprof_keeps_official_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            source=Path(temp)/'incomplete.hprof';source.write_bytes(hprof_fixture())
            result=summarize(analyze_hprof(source))
            self.assertEqual(result['status'],'failed')
            self.assertIsNone(result['leak_count'])
            self.assertIn('AndroidBuildMirror',result['error'])

if __name__=='__main__':unittest.main()
