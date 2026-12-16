"""Route original HPROF to Shark and Perfetto Heap Graph to its adapted backend."""
from shark_analysis import analyze_hprof, is_hprof, summarize, VERSION


def detect(client, upid=None, ts=None, activity_types=(), primitive_rows=(), errors=()):
    if not is_hprof(client.trace):
        if upid is None or ts is None:
            return {'engine':'perfetto_heap_graph', 'status':'selection_required',
                    'complete':False,'leak_count':None,'leaks':[],
                    'message':'请选择一个 Heap Graph 进程和快照后再分析。'}
        from heap_graph_leaks import detect as detect_graph
        return detect_graph(client, upid, ts, activity_types, primitive_rows, errors)
    try:
        result = summarize(analyze_hprof(client.trace))
        if errors:
            result['composition_parser_errors'] = errors
        return result
    except (OSError, ValueError, RuntimeError) as error:
        return {'engine': 'shark', 'engine_version': VERSION, 'status': 'runtime_error',
                'complete': False, 'leak_count': None, 'leaks': [], 'message': str(error)}
