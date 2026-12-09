INCLUDE PERFETTO MODULE linux.memory.process;
INCLUDE PERFETTO MODULE android.memory.lmk;
INCLUDE PERFETTO MODULE android.garbage_collection;
SELECT 'process_memory' AS capability, COUNT(*) AS rows FROM memory_rss_and_swap_per_process
UNION ALL SELECT 'heap_allocations', COUNT(*) FROM heap_profile_allocation
UNION ALL SELECT 'heap_graph_objects', COUNT(*) FROM heap_graph_object
UNION ALL SELECT 'gc_events', COUNT(*) FROM android_garbage_collection_events
UNION ALL SELECT 'lmk_events', COUNT(*) FROM android_lmk_events;
SELECT t.name,COUNT(*) AS samples FROM counter c JOIN process_counter_track t ON c.track_id=t.id JOIN process p USING(upid) WHERE p.name='com.mi.car.mobile' GROUP BY t.name ORDER BY t.name;
SELECT name,value FROM stats WHERE value>0 AND (name GLOB '*heapprofd*' OR name GLOB '*heap_graph*' OR name GLOB '*ftrace*overrun*');
