/* Adapter only. Detection, reference matching, path selection and LeakTrace
 * rendering are executed by official com.squareup.leakcanary:shark-android:2.14.
 * Defaults mirror shark-cli v2.14 AnalyzeCommand.kt; no custom inspectors/matchers.
 */
import shark.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;

class AiTraceShark {
  static Map<String,Object> map(Object... values) {
    Map<String,Object> m = new LinkedHashMap<>();
    for (int i=0; i<values.length; i+=2) m.put((String)values[i], values[i+1]);
    return m;
  }
  static String json(Object value) {
    if (value == null) return "null";
    if (value instanceof Number || value instanceof Boolean) return value.toString();
    if (value instanceof Map) {
      List<String> parts = new ArrayList<>();
      for (Object entry: ((Map<?,?>) value).entrySet()) {
        Map.Entry<?,?> e = (Map.Entry<?,?>) entry;
        parts.add(json(e.getKey().toString())+":"+json(e.getValue()));
      }
      return "{"+String.join(",",parts)+"}";
    }
    if (value instanceof Iterable) {
      List<String> parts = new ArrayList<>();
      for (Object v: (Iterable<?>)value) parts.add(json(v));
      return "["+String.join(",",parts)+"]";
    }
    StringBuilder s = new StringBuilder("\"");
    for (char c: value.toString().toCharArray()) {
      if (c=='"' || c=='\\') s.append('\\').append(c);
      else if(c<32) s.append(String.format("\\u%04x", (int)c));
      else s.append(c);
    }
    return s.append('"').toString();
  }
  static Map<String,Object> object(LeakTraceObject o) {
    return map("class_name",o.getClassName(),"type",o.getType().name(),
      "leaking_status",o.getLeakingStatus().name(),"leaking_reason",o.getLeakingStatusReason(),
      "labels",o.getLabels(),"retained_heap_bytes",o.getRetainedHeapByteSize(),
      "retained_object_count",o.getRetainedObjectCount());
  }
  static List<Object> groups(List<? extends Leak> groups, String kind) {
    List<Object> result = new ArrayList<>();
    for (Leak group: groups) {
      List<Object> traces = new ArrayList<>();
      for (LeakTrace t: group.getLeakTraces()) {
        List<Object> references = new ArrayList<>();
        int index=0;
        for (LeakTraceReference r: t.getReferencePath()) {
          references.add(map("origin", object(r.getOriginObject()), "reference_type",r.getReferenceType().name(),
            "owning_class",r.getOwningClassName(), "reference_name",r.getReferenceName(),
            "reference_display_name",r.getReferenceDisplayName(),"suspect",t.referencePathElementIsSuspect(index++)));
        }
        traces.add(map("gc_root_type",t.getGcRootType().name(),"gc_root_description",t.getGcRootType().getDescription(),
          "reference_path",references,"leaking_object",object(t.getLeakingObject()),
          "signature",t.getSignature(),"retained_heap_bytes",t.getRetainedHeapByteSize(),
          "retained_object_count",t.getRetainedObjectCount(),"text",t.toString()));
      }
      Map<String,Object> g=map("kind",kind,"signature",group.getSignature(),"description",group.getShortDescription(),"traces",traces);
      if(group instanceof LibraryLeak) {
        g.put("library_pattern",((LibraryLeak)group).getPattern().toString());
        g.put("library_description",((LibraryLeak)group).getDescription());
      }
      result.add(g);
    }
    return result;
  }
  public static void main(String[] args) throws Exception {
    if(args.length!=2) throw new IllegalArgumentException("Expected input.hprof output.json");
    FilteringLeakingObjectFinder defaults = new FilteringLeakingObjectFinder(AndroidObjectInspectors.Companion.getAppLeakingObjectFilters());
    final int[] candidates={0};
    LeakingObjectFinder finder = graph -> {
      Set<Long> ids=defaults.findLeakingObjectIds(graph);
      candidates[0]=ids.size();
      return ids;
    };
    HeapAnalysis a = new HeapAnalyzer(step -> System.err.println("Shark: "+step.name())).analyze(
      new File(args[0]), finder, AndroidReferenceMatchers.getAppDefaults(), true,
      AndroidObjectInspectors.Companion.getAppDefaults(), AndroidMetadataExtractor.INSTANCE, null);
    Map<String,Object> output = map("engine","shark","engine_version","2.14",
      "configuration","shark-cli-2.14-android-app-defaults", "candidate_count",candidates[0],
      "analysis_text",a.toString());
    if(a instanceof HeapAnalysisFailure) {
      output.put("status","failed");output.put("error",((HeapAnalysisFailure)a).getException().toString());
    } else {
      HeapAnalysisSuccess success=(HeapAnalysisSuccess)a;
      List<Object> application=groups(success.getApplicationLeaks(),"application");
      List<Object> library=groups(success.getLibraryLeaks(),"library");
      List<Object> unreachable=new ArrayList<>();
      for(LeakTraceObject o:success.getUnreachableObjects()) unreachable.add(object(o));
      output.put("status","ok");output.put("application_leaks",application);
      output.put("library_leaks",library);output.put("unreachable_objects",unreachable);
      output.put("metadata",success.getMetadata());
      output.put("analysis_duration_ms",success.getAnalysisDurationMillis());
    }
    Files.write(Paths.get(args[1]),json(output).getBytes(StandardCharsets.UTF_8));
    if(a instanceof HeapAnalysisFailure) System.exit(2);
  }
}
