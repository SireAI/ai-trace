"""Small standard-library client for the bundled Trace Processor CLI."""
import csv
import io
from pathlib import Path
import shutil
import subprocess
import sys
import uuid


def default_tp():
    sibling = Path(__file__).resolve().parents[2] / 'perfetto/bin/trace_processor'
    return shutil.which('trace_processor') or str(sibling)


def prefix(tp):
    executable = shutil.which(str(tp)) or str(tp)
    with open(executable, 'rb') as source:
        header = source.read(150)
    return [sys.executable, executable] if header.startswith(b'#!') and b'python' in header else [executable]


def literal(text):
    return "'" + str(text).replace("'", "''") + "'"


class Client:
    def __init__(self, trace, tp=None):
        self.trace = str(trace)
        self.command = prefix(tp or default_tp())
        self.name = 'memory_' + uuid.uuid4().hex[:12]
        self.log = []

    def run(self, args):
        result = subprocess.run(self.command + args, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, encoding='utf-8')
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or result.stdout.strip())
        return result.stdout

    def __enter__(self):
        self.run(['server', 'unix', '--name', self.name, '--daemonize', self.trace])
        return self

    def query(self, sql):
        entry = {'sql': sql}
        self.log.append(entry)
        try:
            rows = list(csv.DictReader(io.StringIO(self.run(
                ['query', '--remote', self.name, '--format', 'csv', sql]))))
            entry['rows'] = len(rows)
            return [{k: None if v == '[NULL]' else v for k, v in row.items()} for row in rows]
        except RuntimeError as error:
            entry['error'] = str(error)
            raise

    def columns(self, table):
        rows = self.query('SELECT name FROM pragma_table_info(%s);' % literal(table))
        return {r['name'] for r in rows}

    def __exit__(self, *unused):
        try:
            self.run(['server', 'kill', self.name])
        except RuntimeError:
            pass
