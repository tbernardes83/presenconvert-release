import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from reportlab.pdfgen.canvas import Canvas
from pdf_png import read_rgb_idat, draw_png
from parallel_tasks import worker_count, render_parallel
from test_glyph_rendering import sample_swf
from media_export import export_media
import shutil
import subprocess
import hashlib


class ParallelTests(unittest.TestCase):
    def test_worker_cap(self):
        with patch.dict(os.environ,{"PREZI_WORKERS":"4"}),patch("parallel_tasks.available_memory",return_value=3*1024**3),patch("parallel_tasks.cpu_capacity",return_value=8):
            self.assertEqual(worker_count(8),4)
            self.assertEqual(worker_count(2),2)
            self.assertEqual(worker_count(0),1)
        with patch.dict(os.environ,{"PREZI_WORKERS":"auto"}),patch("parallel_tasks.available_memory",return_value=600*1024**2):
            self.assertEqual(worker_count(8),1)
        with patch.dict(os.environ,{"PREZI_WORKERS":"invalid"}):
            with self.assertRaises(ValueError):
                worker_count(8)

    def test_rgb_png_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"rgb.png";Image.new("RGB",(1920,1080),"red").save(p)
            dims,data=read_rgb_idat(p)
            self.assertEqual(dims,(1920,1080))
            out=io.BytesIO();c=Canvas(out,pagesize=(960,540))
            with patch.dict(os.environ,{"PREZI_PDF_FAST":"1"}):
                self.assertTrue(draw_png(c,p))
            c.showPage();c.save()
            self.assertIn(b"/Predictor 15",out.getvalue())
            self.assertIn(data,out.getvalue())

    def test_png_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"rgba.png";Image.new("RGBA",(1920,1080),(0,0,0,255)).save(p)
            self.assertIsNone(read_rgb_idat(p))
            c=Canvas(io.BytesIO())
            self.assertFalse(draw_png(c,p))
            Image.new("RGB",(1920,1080),"white").save(p)
            with patch.dict(os.environ,{"PREZI_PDF_FAST":"0"}):
                self.assertFalse(draw_png(c,p))
            data=bytearray(p.read_bytes());data[-1]^=1;p.write_bytes(data)
            self.assertIsNone(read_rgb_idat(p))

    def test_parallel_swf(self):
        from render_swf import render
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);swf=p/"a.swf";swf.write_bytes(sample_swf())
            serial=p/"serial.png";render(swf,str(serial))
            jobs=[(str(swf),str(p/f"{i}.png")) for i in range(2)]
            render_parallel(jobs,2,32*1024**2)
            for _,out in jobs:
                self.assertEqual(Path(out).read_bytes(),serial.read_bytes())

    def test_parallel_swf_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);swf=p/"bad.swf";swf.write_bytes(b"bad")
            with self.assertRaises(ValueError):
                render_parallel([(str(swf),str(p/"out.png"))],2,32*1024**2)

    @unittest.skipUnless(shutil.which("ffmpeg"),"FFmpeg ausente")
    def test_parallel_audio_order_and_hashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);root=p/"source";root.mkdir()
            for i in range(2):
                subprocess.run(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i",f"sine=frequency={440+i*100}:duration=0.25","-c:a","aac",str(root/f"{i}.mp4")],check=True,timeout=30)
            results=[]
            for n in (1,2):
                dest=p/f"out{n}";dest.mkdir()
                with patch("media_export.worker_count",return_value=n):
                    records,warnings=export_media(root,dest,[],[],True,formats={"audio"})
                self.assertFalse(warnings)
                hashes=[hashlib.sha256((dest/r["file"]).read_bytes()).hexdigest() for r in records if not r["original"]]
                results.append((records,hashes))
            self.assertEqual(results[0],results[1])

    def test_group_rss_sampler(self):
        from benchmark import group_rss_kib
        self.assertGreater(group_rss_kib(os.getpgrp()),0)

    def test_auto_recommends_four(self):
        from parallel_tasks import select_workers
        self.assertEqual(select_workers("auto",20,8,4*1024**3),4)
        self.assertEqual(select_workers("auto",3,8,4*1024**3),3)
        self.assertEqual(select_workers("auto",20,2,4*1024**3),2)

    def test_resource_limits_apply_to_manual(self):
        from parallel_tasks import select_workers
        self.assertEqual(select_workers("4",20,8,1024**3),1)
        self.assertEqual(select_workers("4",20,8,1536*1024**2),2)
        self.assertEqual(select_workers("4",20,8,None),1)
        self.assertEqual(select_workers("1",20,8,8*1024**3),1)
        self.assertEqual(select_workers("4",20,8,8*1024**3,True),2)

    def test_snapshot(self):
        from parallel_tasks import resource_snapshot
        with patch("parallel_tasks.cpu_capacity",return_value=8),patch("parallel_tasks.total_memory",return_value=16*1024**3),patch("parallel_tasks.available_memory",return_value=4*1024**3):
            d=resource_snapshot("2")
            self.assertEqual(d["recommended"],4)
            self.assertEqual(d["selected"],2)
            self.assertEqual(d["total_memory"],16*1024**3)

    def test_frozen_parallel_policy(self):
        from parallel_tasks import select_workers, available_profiles
        memory=4*1024**3
        self.assertEqual(available_profiles(True),("auto","1","2"))
        self.assertEqual(available_profiles(False),("auto","1","2","4"))
        for setting in ("auto","2","4"):
            self.assertEqual(select_workers(setting,20,8,memory,True),2)
        self.assertEqual(select_workers("1",20,8,memory,True),1)
        self.assertEqual(select_workers("2",1,8,memory,True),1)
        self.assertEqual(select_workers("2",20,1,memory,True),1)
        self.assertEqual(select_workers("2",20,8,None,True),1)
        self.assertEqual(select_workers("auto",20,8,1280*1024**2-1,True),1)
        self.assertEqual(select_workers("auto",20,8,1280*1024**2,True),2)
        self.assertEqual(select_workers("4",20,8,memory,False),4)

    def test_frozen_parallel_environment(self):
        from parallel_tasks import resource_snapshot
        with patch("parallel_tasks.sys.frozen",True,create=True),patch("parallel_tasks.cpu_capacity",return_value=8),patch("parallel_tasks.available_memory",return_value=4*1024**3):
            for flag in ("","0","true","1"):
                with patch.dict(os.environ,{"PREZI_FROZEN_PARALLEL":flag}):
                    d=resource_snapshot("2")
                    self.assertEqual(d["selected"],2)
                    self.assertEqual(d["recommended"],2)
            self.assertEqual(resource_snapshot("1")["selected"],1)

    def test_portable_fontconfig_environment(self):
        import ctypes.util
        from portable_runtime import setup_native, host_environment
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "fontconfig" / "fonts.conf"
            config.parent.mkdir()
            config.write_text("<fontconfig/>")
            with patch("sys.frozen", True, create=True), patch("sys._MEIPASS", tmp, create=True), patch.object(ctypes.util, "find_library", ctypes.util.find_library):
                with patch.dict(os.environ, {"FONTCONFIG_FILE": "/host/custom.conf", "FONTCONFIG_PATH": ""}, clear=True):
                    setup_native()
                    setup_native()
                    self.assertEqual(os.environ["FONTCONFIG_FILE"], str(config))
                    self.assertEqual(os.environ["FONTCONFIG_PATH"], str(config.parent))
                    restored = host_environment()
                    self.assertEqual(restored["FONTCONFIG_FILE"], "/host/custom.conf")
                    self.assertEqual(restored["FONTCONFIG_PATH"], "")
                    self.assertNotIn("PREZI_FONTCONFIG_ACTIVE", restored)
                    self.assertNotIn("PREZI_ORIGINAL_FONTCONFIG_FILE", restored)
                with patch.dict(os.environ, {}, clear=True):
                    setup_native()
                    self.assertNotIn("FONTCONFIG_FILE", host_environment())
                    self.assertNotIn("FONTCONFIG_PATH", host_environment())
                config.unlink()
                with patch.dict(os.environ, {}, clear=True):
                    with self.assertRaises(FileNotFoundError):
                        setup_native()
        with patch("sys.frozen", False, create=True), patch.dict(os.environ, {"FONTCONFIG_FILE": "native.conf"}, clear=True):
            setup_native()
            self.assertEqual(os.environ["FONTCONFIG_FILE"], "native.conf")
