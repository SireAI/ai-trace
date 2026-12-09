#!/usr/bin/env python3
"""Add target-Activity reportFullyDrawn measurements to an existing detailed startup JSON."""
import argparse,csv,io,json,subprocess,sys,shutil
from pathlib import Path
from startup_breakdown import analyze

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('json',type=Path);ap.add_argument('--tp',required=True);ap.add_argument('--output',type=Path,required=True);ap.add_argument('--remote',help='reuse an existing official Trace Processor session');args=ap.parse_args()
    data=json.loads(args.json.read_text());queries=[]
    def query(sql):
        queries.append(sql)
        tool=Path(shutil.which(args.tp) or args.tp)
        prefix=[sys.executable,str(tool)] if tool.read_bytes()[:100].startswith(b'#!/usr/bin/env python') else [str(tool)]
        target=['--remote',args.remote] if args.remote else [data['trace']]
        p=subprocess.run(prefix+['query','--format','csv']+target+[sql],capture_output=True,text=True,check=True)
        return list(csv.DictReader(io.StringIO(p.stdout)))
    package=data['package'].replace("'","''")
    for index,s in enumerate(data['startups']):
        if s.get('status')!='confirmed':continue
        upids={int(r['upid']) for r in s['initialization_evidence']}
        if len(upids)!=1:continue
        upid=next(iter(upids));start=s['start_ts_ns'];first=s['presentation_ts_ns']
        # A bounded discovery window is not proof of causal association.
        upper=min(start+10_000_000_000,data['startups'][index+1]['start_ts_ns'] if index+1<len(data['startups']) and data['startups'][index+1].get('start_ts_ns') else start+10_000_000_000)
        evidence=query(f"""SELECT s.id,s.name,s.ts,s.dur,t.utid,t.tid FROM slice s JOIN thread_track tt ON tt.id=s.track_id JOIN thread t USING(utid) WHERE t.upid={upid} AND t.is_main_thread=1 AND s.ts BETWEEN {start} AND {upper} AND s.name GLOB 'reportFullyDrawn() for {{*' AND instr(s.name,'{package}/')>0 ORDER BY s.ts;""")
        # Require the same Activity as the first latched window, not just its package.
        latch=s.get('presentation_evidence',[{}])[0].get('latch_name','')
        candidates=[r for r in evidence if r['name'].split('{',1)[-1].rstrip('}') in latch]
        if len(candidates)!=1:
            s['fulldrawn']={'status':'unknown','reason':'missing_or_ambiguous_matching_activity','evidence':evidence};continue
        event=candidates[0];end=int(event['ts'])
        if end<first:
            s['fulldrawn']={'status':'unknown','reason':'report_precedes_first_presentation','evidence':evidence};continue
        s['fulldrawn']={'status':'confirmed','start_ts_ns':start,'end_ts_ns':end,'duration_ms':(end-start)/1e6,'after_first_frame_ms':(end-first)/1e6,'end_boundary':'target_activity_reportFullyDrawn_start','association_policy':'unique main-thread report for first-latched Activity in same UPID; bounded 10s discovery window','evidence':evidence,'breakdown':analyze(query,upid,start,end,dependencies=False)}
    data['fulldrawn_provenance']={'queries':queries,'source_measurements':str(args.json.resolve())}
    args.output.write_text(json.dumps(data,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
