import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from prezi_profile import measured, span, count, run_profiled
from benchmark import discover, summarize, inventory


class ProfileTests(unittest.TestCase):
    def test_disabled(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(run_profiled(lambda: 7), 7)

    def test_nested_and_counters(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/"profile.json"
            @measured("outer")
            def work():
                with span("inner"):
                    count("bytes", 3)
                with span("inner"):
                    count("bytes", 4)
                return 0
            with patch.dict(os.environ, {"PREZI_PROFILE_PATH": str(p)}):
                self.assertEqual(run_profiled(work), 0)
            d=json.loads(p.read_text())
            self.assertEqual(d["status"], "ok")
            self.assertEqual(d["stages"]["inner"]["calls"], 2)
            self.assertEqual(d["counters"]["bytes"], 7)
            self.assertEqual(d["stages"]["outer"]["inclusive_ns"],
                d["stages"]["outer"]["exclusive_ns"] + d["stages"]["inner"]["inclusive_ns"])
            self.assertEqual(sum(s["exclusive_ns"] for s in d["stages"].values()), d["stages"]["worker"]["inclusive_ns"])

    def test_failed_profile_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"profile.json"
            with patch.dict(os.environ, {"PREZI_PROFILE_PATH":str(p)}):
                self.assertEqual(run_profiled(lambda: 3), 3)
                self.assertEqual(json.loads(p.read_text())["status"], "failed")
                with self.assertRaises(FileExistsError):
                    run_profiled(lambda:0)

    def test_exception_records_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"profile.json"
            def fail(): raise ValueError("test")
            with patch.dict(os.environ, {"PREZI_PROFILE_PATH":str(p)}):
                with self.assertRaises(ValueError):
                    run_profiled(fail)
            self.assertEqual(json.loads(p.read_text())["status"], "failed")

    def test_discover_dedup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            p=root/"a.EXE"; p.touch()
            (root/"b.txt").touch()
            self.assertEqual(discover([root,p]),[p])

    def test_inventory(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); (p/"a").write_bytes(b"abc")
            self.assertEqual(inventory(p)[0]["bytes"],3)
            self.assertEqual(inventory(p,True)[0]["sha256"],
                "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")

    def test_summary_and_batch(self):
        rows=[dict(scenario="A",source="x",repetition=i,wall_s=v,ok=True) for i,v in enumerate((2,4,9),1)]
        rows += [dict(scenario="G",source=s,repetition=i,wall_s=v,ok=True) for i,v in [(1,2),(2,4)] for s in ("x","y")]
        d=summarize(rows)
        self.assertEqual(d[0]["median_s"],4)
        self.assertEqual(d[1]["median_s"],6)
