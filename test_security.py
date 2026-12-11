"""Synthetic regression tests for input and subprocess policy."""
import ctypes as C
import ctypes.util
import io
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zlib

import converter
from render_swf import render
from swfinfo import parse
from security_limits import bounded_zlib, check_bitmap, validate_tree, local_media_input
from test_glyph_rendering import sample_swf, tag, rect


def write_7z(path, entries):
    """Generate small real archives through libarchive, no extra dependency."""
    lib=C.CDLL(ctypes.util.find_library("archive"))
    P=C.c_void_p
    def fn(name,rest,args):
        f=getattr(lib,name);f.restype=rest;f.argtypes=args;return f
    new=fn("archive_write_new",P,[])
    fmt=fn("archive_write_set_format_7zip",C.c_int,[P])
    op=fn("archive_write_open_filename",C.c_int,[P,C.c_char_p])
    header=fn("archive_write_header",C.c_int,[P,P])
    data=fn("archive_write_data",C.c_ssize_t,[P,C.c_char_p,C.c_size_t])
    close=fn("archive_write_close",C.c_int,[P])
    free=fn("archive_write_free",C.c_int,[P])
    entry=fn("archive_entry_new",P,[])
    entryfree=fn("archive_entry_free",None,[P])
    pathname=fn("archive_entry_set_pathname",None,[P,C.c_char_p])
    size=fn("archive_entry_set_size",None,[P,C.c_longlong])
    filetype=fn("archive_entry_set_filetype",None,[P,C.c_uint])
    perm=fn("archive_entry_set_perm",None,[P,C.c_uint])
    def ok(code):
        if code<0:raise RuntimeError("Falha ao criar fixture 7z")
    a=new()
    try:
        ok(fmt(a));ok(op(a,os.fsencode(path)))
        for name, payload in entries:
            e=entry()
            try:
                pathname(e,name.encode());size(e,len(payload));filetype(e,0o100000);perm(e,0o644)
                ok(header(a,e));ok(data(a,payload,len(payload)))
            finally:entryfree(e)
        ok(close(a))
    finally:free(a)


class SecurityTests(unittest.TestCase):
    def test_exact_zlib(self):
        self.assertEqual(bounded_zlib(zlib.compress(b"abc"),3),b"abc")

    def test_zlib_expansion(self):
        with self.assertRaises(ValueError):
            bounded_zlib(zlib.compress(b"x"*1_000_000),10)

    def test_zlib_truncation(self):
        with self.assertRaises(ValueError):
            bounded_zlib(zlib.compress(b"abc")[:-1],3)

    def test_zlib_trailing_stream(self):
        with self.assertRaises(ValueError):
            bounded_zlib(zlib.compress(b"abc")+zlib.compress(b"def"),3)

    def test_valid_compressed_swf(self):
        raw=sample_swf()
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"test.swf"
            p.write_bytes(raw)
            expected=parse(p)
            p.write_bytes(b"CWS"+raw[3:8]+zlib.compress(raw[8:]))
            self.assertEqual(parse(p),expected)

    def test_swf_wrong_declared_size(self):
        raw=sample_swf()
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"test.swf"
            for content in (raw[:4]+struct.pack("<I",8)+raw[8:],b"CWS"+raw[3:4]+struct.pack("<I",16)+zlib.compress(raw[8:])):
                p.write_bytes(content)
                with self.assertRaises(ValueError):parse(p)

    def test_bitmap_allocation_limit(self):
        for size in ((0,1),(1,0),(10000,10000)):
            with self.assertRaises(ValueError):check_bitmap(*size)

    def test_bitmap_compressed_overflow(self):
        # DefineBitsLossless2, ARGB, 1x1: only four expanded bytes allowed.
        payload=struct.pack("<HBHH",1,5,1,1)+zlib.compress(b"x"*100000)
        body=rect(2000,1125)+struct.pack("<HH",24<<8,1)+tag(36,payload)+tag(1)+tag(0)
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"bad.swf"
            p.write_bytes(b"FWS\x08"+struct.pack("<I",len(body)+8)+body)
            with self.assertRaisesRegex(ValueError,"Fluxo zlib"):render(p,io.BytesIO())

    def test_unpacked_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);root=base/"input";root.mkdir()
            (base/"secret").write_text("secret")
            (root/"prezi.xml").symlink_to(base/"secret")
            with self.assertRaises(ValueError):validate_tree(root)

    def test_unpacked_hardlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);root=base/"input";root.mkdir()
            (base/"secret").write_text("secret")
            os.link(base/"secret",root/"prezi.xml")
            with self.assertRaises(ValueError):validate_tree(root)

    def test_unpacked_metadata_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/"prezi.xml").write_bytes(b"1234")
            with patch("security_limits.MAX_METADATA_BYTES",3):
                with self.assertRaises(ValueError):validate_tree(root)

    def test_output_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/"input.exe";source.touch()
            p=root/"Test"/"Test.html";p.parent.mkdir();p.write_text("keep")
            self.assertNotEqual(converter.choose_output(source,"Test","a"*64),p)
            with self.assertRaises(ValueError):converter.choose_output(source,"Test","a"*64,p)
            self.assertEqual(p.read_text(),"keep")

    def test_output_broken_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/"input.exe";source.touch()
            p=root/"Test.html";p.symlink_to(root/"missing")
            with self.assertRaises(ValueError):converter.choose_output(source,"Test","a"*64,p)

    def test_media_policy(self):
        opts,path=local_media_input(Path("clip.mp4"))
        self.assertEqual(opts,["-protocol_whitelist","file","-f","mov","-enable_drefs","0","-use_absolute_path","0"])
        self.assertTrue(Path(path).is_absolute())
        with self.assertRaises(ValueError):local_media_input(Path("clip.m3u8"))

    @unittest.skipUnless(shutil.which("ffmpeg"),"FFmpeg ausente")
    def test_disguised_playlist_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"playlist.mp4"
            p.write_text("#EXTM3U\n#EXTINF:1,\nhttp://127.0.0.1:9/test.ts\n")
            opts,path=local_media_input(p)
            result=subprocess.run(["ffmpeg","-nostdin","-v","error",*opts,"-i",path,"-f","null","-"],capture_output=True,timeout=10)
            self.assertNotEqual(result.returncode,0)

    def test_archive_normal(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);a=base/"source.7z";dest=base/"dest";dest.mkdir()
            write_7z(a,[("contents.portable/prezi.xml",b"<prezi/>")])
            root=converter.extract(a,dest)
            self.assertEqual((root/"prezi.xml").read_bytes(),b"<prezi/>")

    def test_archive_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);a=base/"source.7z";dest=base/"dest";dest.mkdir()
            write_7z(a,[("contents.portable/prezi.xml",b"<prezi/>"),("contents.portable/../escape.mp4",b"x")])
            with self.assertRaises(ValueError):converter.extract(a,dest)
            self.assertFalse((dest/"escape.mp4").exists())

    def test_archive_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);a=base/"source.7z";dest=base/"dest";dest.mkdir()
            write_7z(a,[("contents.portable/prezi.xml",b"<prezi/>"),("other/contents.portable/prezi.xml",b"duplicate")])
            with self.assertRaises(ValueError):converter.extract(a,dest)

    def test_archive_metadata_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);a=base/"source.7z";dest=base/"dest";dest.mkdir()
            write_7z(a,[("contents.portable/prezi.xml",b"<prezi/>")])
            with patch("converter.MAX_METADATA_BYTES",4):
                with self.assertRaises(ValueError):converter.extract(a,dest)

    def test_audio_timeout_is_warning(self):
        from media_export import export_media
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"input";root.mkdir()
            (root/"video.mp4").write_bytes(b"video")
            dest=Path(tmp)/"output";dest.mkdir()
            with patch("media_export.shutil.which",return_value="/usr/bin/ffmpeg"),patch("media_export.subprocess.run",side_effect=subprocess.TimeoutExpired("ffmpeg",600)),patch("builtins.print"):
                records,warnings=export_media(root,dest,[],[],True,formats={"audio"})
            self.assertEqual(len(warnings),1)
            self.assertFalse(list(dest.rglob("*.mp3")))


if __name__=="__main__":unittest.main()
