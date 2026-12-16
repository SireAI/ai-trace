#!/usr/bin/env python3
"""Build an allowlisted, deterministic skill distribution without local trace data."""
import hashlib
import json
from pathlib import Path
import sys
import zipfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from install import verify_bundle


def build(output=None):
    verify_bundle()
    version=(ROOT/'VERSION').read_text().strip()
    plugin=json.loads((ROOT/'.codex-plugin/plugin.json').read_text())
    if plugin['version']!=version:raise ValueError('Plugin and VERSION disagree')
    if json.loads((ROOT/'package.json').read_text())['version']!=version:raise ValueError('npm and VERSION disagree')
    output=Path(output) if output else ROOT/'dist'/('ai-trace-'+version+'.zip')
    output.parent.mkdir(parents=True,exist_ok=True)
    allowed=['VERSION','README.md','LICENSE','THIRD_PARTY_NOTICES','upstream-lock.json','install.py','analyze_startup.py','perfetto_ring.py','perfetto-ring.sh','app-performance.pbtxt','.codex-plugin/plugin.json','.agents/plugins/marketplace.json']
    allowed.append('package.json')
    for base in ['skills','scripts','tests','bin','src','test']:
        for f in sorted((ROOT/base).rglob('*')):
            if f.is_file() and '__pycache__' not in f.parts and 'reports' not in f.parts and f.suffix not in ('.pyc','.pftrace','.hprof','.zip','.tgz'):allowed.append(f.relative_to(ROOT).as_posix())
    with zipfile.ZipFile(str(output),'w',zipfile.ZIP_DEFLATED) as z:
        for name in sorted(allowed):
            source=ROOT/name
            if source.is_symlink():raise ValueError('Symlink in release: '+name)
            info=zipfile.ZipInfo('ai-trace-'+version+'/'+name, (2026,1,1,0,0,0))
            info.compress_type=zipfile.ZIP_DEFLATED
            info.external_attr=(0o100755 if name.endswith('bin/trace_processor') or name=='bin/ai-trace.js' else 0o100644)<<16
            z.writestr(info,source.read_bytes())
    output.with_suffix('.zip.sha256').write_text(hashlib.sha256(output.read_bytes()).hexdigest()+'  '+output.name+'\n')
    return output

if __name__=='__main__':print(build())
