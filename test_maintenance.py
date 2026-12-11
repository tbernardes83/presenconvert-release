"""Maintenance is restricted to converter-owned files; no private inputs."""
import tempfile
import unittest
import os
import fcntl
from pathlib import Path
from app_support import append_history, read_history, clear_history, clear_logs, log_inventory


class MaintenanceTests(unittest.TestCase):
    def test_clear_entire_history_and_append_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"history.jsonl"
            for i in range(205):
                append_history(p,source=f"file{i}.exe",formats=["pdf"],result=None,status="OK",log=None,seconds=1)
            self.assertEqual(len(read_history(p)),200)
            self.assertTrue(clear_history(p))
            self.assertEqual(p.stat().st_size,0)
            self.assertEqual(read_history(p),[])
            append_history(p,source="new.exe",formats=["html"],result=None,status="OK",log=None,seconds=1)
            self.assertEqual(read_history(p)[0]["source"],"new.exe")

    def test_missing_history_or_logs(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"missing"
            self.assertFalse(clear_history(p))
            self.assertEqual(log_inventory(p),[])
            self.assertEqual(clear_logs(p),(0,[]))
            self.assertFalse(p.exists())

    def test_history_link_protection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            protected=root/"other.txt"
            protected.write_text("keep")
            p=root/"history.jsonl"
            p.symlink_to(protected)
            with self.assertRaises(OSError):
                clear_history(p)
            p.unlink()
            os.link(protected,p)
            with self.assertRaises(OSError):
                clear_history(p)
            self.assertEqual(protected.read_text(),"keep")

    def test_history_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"history.jsonl"
            p.write_text("keep")
            with p.open("r+") as stream:
                fcntl.flock(stream.fileno(),fcntl.LOCK_EX)
                with self.assertRaises(BlockingIOError):
                    clear_history(p)
            self.assertEqual(p.read_text(),"keep")

    def test_logs_only_owned_regular_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            folder=root/"logs";folder.mkdir()
            good=folder/"20261207_153000_000001_test.log";good.write_text("abc")
            other=folder/"notes.log";other.write_text("keep")
            nested=folder/"20261207_153000_000002_dir.log";nested.mkdir()
            (nested/"private.log").write_text("keep")
            outside=root/"presentation.pdf";outside.write_text("keep")
            symlink=folder/"20261207_153000_000003_link.log";symlink.symlink_to(outside)
            hardlink=folder/"20261207_153000_000004_hard.log";os.link(outside,hardlink)
            history=root/"history.jsonl";history.write_text("keep")
            self.assertEqual(log_inventory(folder),[(good.name,3)])
            self.assertEqual(clear_logs(folder),(1,[]))
            self.assertFalse(good.exists())
            self.assertTrue(other.exists())
            self.assertTrue(nested.is_dir())
            self.assertTrue(symlink.is_symlink())
            self.assertTrue(hardlink.exists())
            self.assertEqual(outside.read_text(),"keep")
            self.assertEqual(history.read_text(),"keep")

    def test_locked_log_skipped_and_then_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            p=folder/"20261207_153000_000005_active.log"
            p.write_text("keep")
            with p.open("r+") as stream:
                fcntl.flock(stream.fileno(),fcntl.LOCK_EX)
                n,errors=clear_logs(folder)
                self.assertEqual(n,0)
                self.assertEqual(len(errors),1)
                self.assertTrue(p.exists())
            self.assertEqual(clear_logs(folder),(1,[]))

    def test_log_directory_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            other=root/"outside";other.mkdir()
            p=other/"20261207_153000_000006_test.log";p.write_text("keep")
            link=root/"logs";link.symlink_to(other,target_is_directory=True)
            with self.assertRaises(OSError):
                clear_logs(link)
            self.assertTrue(p.exists())
