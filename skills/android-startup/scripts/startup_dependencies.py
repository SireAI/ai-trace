"""Workload measurements and dependency evidence; no inferred lock ownership."""
from collections import Counter


def collect(query, upid, utid, start, end, waits):
    life = query(f'''SELECT utid,tid,name,start_ts,end_ts FROM thread
      WHERE upid={upid} AND (start_ts IS NULL OR start_ts<{end})
        AND (end_ts IS NULL OR end_ts>{start});''')
    for row in life:
        birth = row['start_ts']
        row['creation'] = ('unknown' if birth == '[NULL]' else
                           'new' if start <= int(birth) < end else 'existing')
    sched = query(f'''SELECT s.utid,MIN(MAX(s.ts,{start})) AS first_run_ns,
      MAX(MIN(s.ts+s.dur,{end})) AS last_run_ns FROM sched s
      JOIN thread t USING(utid) WHERE t.upid={upid} AND s.dur>0
      AND s.ts<{end} AND s.ts+s.dur>{start} GROUP BY s.utid;''')
    step = max(1, (end-start+79)//80)
    load = query(f'''WITH RECURSIVE bins(ts) AS
      (SELECT {start} UNION ALL SELECT ts+{step} FROM bins WHERE ts+{step}<{end}),
      cpu AS (SELECT s.ts,s.ts+s.dur AS en,t.upid,t.utid FROM sched s
        LEFT JOIN thread t USING(utid) WHERE s.dur>0 AND s.utid!=0
        AND COALESCE(t.is_idle,0)=0 AND s.ts<{end} AND s.ts+s.dur>{start}),
      ready AS (SELECT s.ts,CASE WHEN s.dur=-1 THEN {end} ELSE s.ts+s.dur END AS en,t.upid
        FROM thread_state s JOIN thread t USING(utid)
        WHERE s.state IN ('R','R+') AND s.ts<{end}
          AND (s.dur=-1 OR s.ts+s.dur>{start}))
      SELECT b.ts AS start_ns,MIN(b.ts+{step},{end}) AS end_ns,
        (SELECT COALESCE(SUM(MIN(c.en,b.ts+{step},{end})-MAX(c.ts,b.ts)),0)
          FROM cpu c WHERE c.ts<MIN(b.ts+{step},{end}) AND c.en>b.ts) AS system_cpu_ns,
        (SELECT COALESCE(SUM(MIN(c.en,b.ts+{step},{end})-MAX(c.ts,b.ts)),0)
          FROM cpu c WHERE c.upid={upid} AND c.ts<MIN(b.ts+{step},{end}) AND c.en>b.ts) AS app_cpu_ns,
        (SELECT COALESCE(SUM(MIN(r.en,b.ts+{step},{end})-MAX(r.ts,b.ts)),0)
          FROM ready r WHERE r.ts<MIN(b.ts+{step},{end}) AND r.en>b.ts) AS system_ready_ns,
        (SELECT COALESCE(SUM(MIN(r.en,b.ts+{step},{end})-MAX(r.ts,b.ts)),0)
          FROM ready r WHERE r.upid={upid} AND r.ts<MIN(b.ts+{step},{end}) AND r.en>b.ts) AS app_ready_ns
      FROM bins b;''')
    load = [{k:int(v) for k,v in r.items()} for r in load]
    for r in load:
        span = r['end_ns']-r['start_ns']
        for prefix in ('system', 'app'):
            r[prefix+'_cpu_parallelism'] = round(r[prefix+'_cpu_ns']/span, 4)
            r[prefix+'_runnable_threads'] = round(r[prefix+'_ready_ns']/span, 4)
        r['new_threads'] = sum(t['creation']=='new' and r['start_ns']<=int(t['start_ts'])<r['end_ns'] for t in life)
    binder = query(f'''INCLUDE PERFETTO MODULE android.binder;
      SELECT binder_txn_id,binder_reply_id,interface,method_name,client_ts,client_dur,
        server_ts,server_dur,server_process,server_thread,server_utid,is_sync
      FROM android_binder_txns WHERE client_utid={utid}
      AND client_ts<{end} AND client_ts+client_dur>{start} ORDER BY client_ts;''')
    # Preserve source flow edges involving the main thread in this interval.
    flows = query(f'''SELECT f.id,f.slice_out,f.slice_in,a.name AS source_name,
        a.ts AS source_ts,b.name AS destination_name,b.ts AS destination_ts,
        ta.utid AS source_utid,tb.utid AS destination_utid
      FROM flow f JOIN slice a ON a.id=f.slice_out JOIN slice b ON b.id=f.slice_in
      LEFT JOIN thread_track ta ON ta.id=a.track_id LEFT JOIN thread_track tb ON tb.id=b.track_id
      WHERE (ta.utid={utid} OR tb.utid={utid})
        AND MAX(a.ts,b.ts)>={start} AND MIN(a.ts,b.ts)<{end};''')
    competitors = query(f'''WITH ready AS (
        SELECT ts,CASE WHEN dur=-1 THEN {end} ELSE ts+dur END AS en
        FROM thread_state WHERE utid={utid} AND state IN ('R','R+')
        AND ts<{end} AND (dur=-1 OR ts+dur>{start}))
      SELECT t.utid,t.name,p.name AS process_name,t.upid,
        SUM(MIN(s.ts+s.dur,r.en,{end})-MAX(s.ts,r.ts,{start})) AS overlap_cpu_ns
      FROM ready r JOIN sched s ON s.ts<MIN(r.en,{end}) AND s.ts+s.dur>MAX(r.ts,{start})
      JOIN thread t USING(utid) LEFT JOIN process p USING(upid)
      WHERE s.dur>0 AND COALESCE(t.is_idle,0)=0 AND t.utid!={utid}
      GROUP BY t.utid ORDER BY overlap_cpu_ns DESC;''')
    groups = {}
    for w in waits:
        key = (w['state'], w['enclosing_slice'], w['blocked_function'])
        g = groups.setdefault(key, {'state':w['state'], 'operation':w['enclosing_slice'],
                                    'blocked_function':w['blocked_function'], 'count':0,
                                    'total_ns':0,'max_ns':0,'state_ids':[]})
        g['count'] += 1; g['total_ns'] += w['duration_ns']
        g['max_ns'] = max(g['max_ns'],w['duration_ns']); g['state_ids'].append(w['state_id'])
        w['binder_overlaps'] = []
        for txn in binder:
            lo, hi = int(txn['client_ts']), int(txn['client_ts'])+int(txn['client_dur'])
            overlap = min(w['end_ts_ns'],hi)-max(w['start_ts_ns'],lo)
            if overlap > 0:
                w['binder_overlaps'].append({'transaction_id':int(txn['binder_txn_id']),
                                            'overlap_ns':overlap,'server_thread':txn['server_thread'],
                                            'server_process':txn['server_process'],
                                            'server_utid':txn['server_utid'],
                                            'is_sync':txn['is_sync']})
    for g in groups.values():
        g['total_ms'] = round(g['total_ns']/1e6,3)
        g['max_ms'] = round(g['max_ns']/1e6,3)
        g['pct_of_startup'] = round(g['total_ns']*100/(end-start),2)
    return {'thread_lifetimes':life, 'thread_creation_counts':dict(Counter(t['creation'] for t in life)),
            'thread_run_ranges':sched, 'load_timeline':load,
            'wait_groups':sorted(groups.values(),key=lambda g:-g['total_ns']),
            'binder_transactions':binder,'main_thread_flows':flows,
            'cpu_during_main_runnable':competitors,
            'dependency_policy':'Temporal overlap is a lead, not proof. Lock identity/owner requires explicit contention evidence. Unknown birth is not first observed scheduling.'}
