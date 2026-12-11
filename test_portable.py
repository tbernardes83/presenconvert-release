import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from portable_runtime import host_environment, setup_native

ROOT = Path(__file__).resolve().parent

class PortableTests(unittest.TestCase):
    def test_host_environment(self):
        with patch.dict(os.environ, {'LD_LIBRARY_PATH':'/bundle', 'LD_LIBRARY_PATH_ORIG':'/host',
                                    'QT_PLUGIN_PATH':'/bundle/qt', 'PATH':'/bundle/bin:/usr/bin',
                                    'PREZI_ORIGINAL_PATH':'/usr/bin'}, clear=True):
            env=host_environment()
            self.assertEqual(env['LD_LIBRARY_PATH'], '/host')
            self.assertEqual(env['PATH'], '/usr/bin')
            self.assertNotIn('QT_PLUGIN_PATH',env)
            self.assertEqual(os.environ['LD_LIBRARY_PATH'],'/bundle')
    def test_no_original_library_path(self):
        with patch.dict(os.environ, {'LD_LIBRARY_PATH':'/bundle'}, clear=True):
            self.assertNotIn('LD_LIBRARY_PATH',host_environment())
    def test_native_resolution(self):
        import ctypes.util
        with tempfile.TemporaryDirectory() as tmp:
            target=Path(tmp)/'libarchive.so.13';target.touch()
            config=Path(tmp)/'fontconfig'/'fonts.conf'
            config.parent.mkdir();config.write_text('<fontconfig/>')
            with patch.dict(os.environ, {}, clear=True), patch.object(sys,'frozen',True,create=True), patch.object(sys,'_MEIPASS',tmp,create=True), patch.object(ctypes.util,'find_library',return_value='fallback'):
                setup_native()
                self.assertEqual(ctypes.util.find_library('archive'),str(target))
                self.assertEqual(ctypes.util.find_library('m'), 'fallback')
    def test_version_without_qt(self):
        result=subprocess.run([sys.executable,str(ROOT/'portable_main.py'),'--version'],capture_output=True,text=True,check=True)
        self.assertEqual(result.stdout.strip(),'1.0.0-rc.6')
    def test_worker_help_without_qt(self):
        result=subprocess.run([sys.executable,str(ROOT/'portable_main.py'),'--worker','--help'],capture_output=True,text=True,check=True)
        self.assertIn('--formatos',result.stdout)
    def test_cli_help_without_qt(self):
        result=subprocess.run([sys.executable,str(ROOT/'portable_main.py'),'--cli','--help'],capture_output=True,text=True,check=True)
        self.assertIn('--audio-dos-videos',result.stdout)

if __name__=='__main__': unittest.main()
