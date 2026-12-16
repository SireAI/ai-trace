"""Heap Graph path priorities and lifecycle completeness, independent of AI."""
import sys
import os
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'skills/android-memory/scripts'))
from heap_graph_leaks import prioritized_paths, destroyed_rule

class GraphBackendTests(unittest.TestCase):
    def paths(self,edges,roots,targets):
        relations={i:dict(id=i,owner_id=a,owned_id=b,field_name='f'+str(i)) for i,(a,b,_) in enumerate(edges)}
        adjacency={}
        for i,(a,b,low) in enumerate(edges):adjacency.setdefault(a,[]).append((b,i,low))
        roots=[dict(id=i,root_type=kind,class_name='Root'+str(i),low_priority=low) for i,kind,low in roots]
        return prioritized_paths(roots,adjacency,targets,lambda i:{'class_name':'Node'+str(i)},lambda i:relations[i])

    def test_normal_path_wins_over_shorter_java_frame_root(self):
        r=self.paths([(1,2,False),(2,3,False),(3,4,False),(9,4,False)],
                     [(1,'ROOT_STICKY_CLASS',False),(9,'ROOT_JAVA_FRAME',True)],[4])[4]
        self.assertEqual(r['root_id'],1)
        self.assertEqual(r['edge_count'],3)
        self.assertEqual(r['priority'],'normal')
        self.assertFalse(r['global_shortest_guaranteed'])

    def test_deferred_root_used_if_only_recorded_path(self):
        r=self.paths([(9,4,False)],[(9,'ROOT_JAVA_FRAME',True)],[4])[4]
        self.assertEqual(r['root_id'],9);self.assertEqual(r['priority'],'deferred')

    def test_promotion_replaces_low_queue_predecessor(self):
        # Node 4 first queues low via 1, then high via 2 -> 3. Promotion must
        # replace its predecessor and skip the stale low entry.
        r=self.paths([(1,4,True),(2,3,False),(3,4,False),(4,5,False)],
                     [(1,'ROOT_STICKY_CLASS',False),(2,'ROOT_STICKY_CLASS',False)],[5])[5]
        self.assertEqual(r['root_id'],2)
        self.assertEqual([e['owner_id'] for e in r['edges']],[2,3,4])

    def test_deferred_phase_propagates_to_all_children(self):
        r=self.paths([(1,2,True),(2,3,False)],[(1,'ROOT_STICKY_CLASS',False)],[3])[3]
        self.assertEqual(r['priority'],'deferred');self.assertEqual(r['edge_count'],2)

    def test_cycles_unreachable_and_root_object(self):
        p=self.paths([(1,2,False),(2,1,False)],[(1,'ROOT_JNI_GLOBAL',False)],[1,2,3])
        self.assertEqual(p[1]['edge_count'],0)
        self.assertEqual(p[2]['edge_count'],1)
        self.assertEqual(p[3]['status'],'no_recorded_strong_path')

    def test_structural_rule_requires_explicit_fields_and_complete_registry(self):
        facts=dict(sdk=35,initialized=True,registry_known=True,cleanup_fields_recorded=True,
                   registered=False,activity_decor=None,fragment_host=None,fragment_container=None,
                   decor_parent=None,decor_attach_info=None)
        for sdk in range(29,37):self.assertEqual(destroyed_rule(dict(facts,sdk=sdk))[0],'matched')
        for update in [{'sdk':None},{'sdk':28},{'sdk':37},{'initialized':False},
                       {'registry_known':False},{'cleanup_fields_recorded':False}]:
            self.assertEqual(destroyed_rule(dict(facts,**update))[0],'unassessed')
        for key in ['registered','activity_decor','fragment_host','fragment_container','decor_parent','decor_attach_info']:
            self.assertNotEqual(destroyed_rule(dict(facts,**{key:1}))[0],'matched')
        self.assertEqual(destroyed_rule({'destroyed_value':True})[0],'matched')
        self.assertEqual(destroyed_rule({'destroyed_value':False})[0],'not_matched')

@unittest.skipUnless(os.environ.get('AI_TRACE_HEAP_GRAPH_FIXTURE'), 'Set AI_TRACE_HEAP_GRAPH_FIXTURE for recorded-heap regression')
class RecordedGraphRegression(unittest.TestCase):
    def test_dec11_recorded_fields_and_priority_paths(self):
        from perfetto_client import Client
        from analyze_heap import analyze
        from render_memory import render
        with Client(os.environ['AI_TRACE_HEAP_GRAPH_FIXTURE']) as client:
            data=analyze(client,upid=1,ts=12891202713032174)
        result=data['leak_detection']
        self.assertEqual(result['engine'],'perfetto_heap_graph')
        self.assertEqual(result['studied_count'],3)
        self.assertEqual(result['leak_count'],2)
        self.assertEqual(result['unassessed_count'],0)
        self.assertTrue(all(c['facts']['cleanup_fields_recorded'] for c in result['checks']))
        for leak in result['leaks']:
            self.assertEqual(leak['path']['status'],'found')
            self.assertEqual(leak['path']['method'],'heap_graph_shark_inspired_two_queue_v1')
            self.assertFalse(leak['path']['global_shortest_guaranteed'])
        self.assertEqual(render(data).count('class="leak-trace"'),2)
        self.assertEqual(data['totals']['objects'],458441)

if __name__=='__main__':unittest.main()
