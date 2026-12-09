import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import install
spec=importlib.util.spec_from_file_location('build_release',ROOT/'scripts/build_release.py')
builder=importlib.util.module_from_spec(spec);spec.loader.exec_module(builder)

class DistributionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.dest=Path(self.tmp.name)/'skills'

    def test_install_update_protect_modified_and_uninstall(self):
        install.install(self.dest)
        self.assertTrue(install.check(self.dest))
        install.install(self.dest,update=True)
        edited=self.dest/'android-startup/SKILL.md'
        edited.write_text(edited.read_text()+'\nLocal customization\n')
        with self.assertRaises(ValueError):install.install(self.dest,update=True)
        with self.assertRaises(ValueError):install.uninstall(self.dest)
        self.assertTrue((self.dest/'perfetto').is_dir())
        shutil.copyfile(ROOT/'skills/android-startup/SKILL.md',edited)
        install.uninstall(self.dest)
        self.assertFalse((self.dest/'android-startup').exists())

    def test_external_perfetto_is_preserved(self):
        folder=self.dest/'perfetto';(folder/'bin').mkdir(parents=True)
        (folder/'SKILL.md').write_text('External skill')
        (folder/'bin/trace_processor').write_text('external tool')
        install.install(self.dest)
        self.assertEqual((folder/'SKILL.md').read_text(),'External skill')
        install.uninstall(self.dest)
        self.assertTrue(folder.is_dir())

    def test_failed_second_activation_rolls_back(self):
        install.install(self.dest)
        previous=install.files(self.dest/'android-startup')
        rename=Path.rename
        def fail(source,target):
            if source.name=='android-startup' and source.parent.name.startswith('.ai-trace-'):
                raise OSError('simulated activation failure')
            return rename(source,target)
        with mock.patch.object(Path,'rename',fail):
            with self.assertRaises(OSError):install.install(self.dest,update=True)
        self.assertEqual(install.files(self.dest/'android-startup'),previous)
        self.assertTrue(install.check(self.dest))

    def test_release_is_portable_and_excludes_private_artifacts(self):
        output=builder.build(Path(self.tmp.name)/'bundle.zip')
        digest=output.read_bytes()
        self.assertEqual(builder.build(output).read_bytes(),digest)
        with zipfile.ZipFile(output) as z:
            names=z.namelist()
            self.assertFalse(any('/snapshots/' in n or '/analysis/' in n or '__pycache__' in n or n.endswith('.pftrace') for n in names))
            z.extractall(Path(self.tmp.name)/'unpacked')
        root=Path(self.tmp.name)/'unpacked'/('ai-trace-'+(ROOT/'VERSION').read_text().strip())
        dest=Path(self.tmp.name)/'portable'
        subprocess.run([sys.executable,str(root/'install.py'),'--dest',str(dest)],check=True,capture_output=True)
        subprocess.run([sys.executable,str(root/'install.py'),'--dest',str(dest),'--check'],check=True,capture_output=True)
        subprocess.run([sys.executable,str(dest/'android-startup/scripts/analyze_startup.py'),'--help'],check=True,capture_output=True)
        subprocess.run([sys.executable,str(dest/'android-memory/scripts/analyze_heap.py'),'--help'],check=True,capture_output=True)

if __name__=='__main__':unittest.main()
