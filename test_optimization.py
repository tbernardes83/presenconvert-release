import base64
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from html_export import export_html, write_base64, encoded_size, json_text

TEMPLATE = '<title>Apresentação</title><script>const slides=__DATA__;</script>'


class OptimizationTests(unittest.TestCase):
    def test_chunked_base64(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"clip.mp4"
            data=bytes(range(256))*8193+b'x'
            p.write_bytes(data)
            output=io.BytesIO()
            with patch("html_export.CHUNK",1001):
                write_base64(output,p,len(data))
            self.assertEqual(output.getvalue(),base64.b64encode(data))
            self.assertEqual(encoded_size(len(data)),len(output.getvalue()))

    def test_streamed_json_escapes_and_media(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            im=p/"slide.png"; Image.new("RGB",(24,12),"white").save(im)
            video=p/"clip.mp4"; video.write_bytes(b"video\x00\xff")
            title="</script> __DATA__"
            items=[dict(type="image",title=title,path=im),dict(type="video",title="Vídeo",poster="",path=video)]
            out=p/"out.html"
            export_html(items,out,title,TEMPLATE)
            text=out.read_text()
            payload=text.split("const slides=",1)[1].split(";</script>",1)[0]
            self.assertNotIn("</script>",payload)
            data=json.loads(payload)
            self.assertEqual(data[0]["title"],title)
            self.assertEqual(base64.b64decode(data[0]["data"].split(",")[1]),im.read_bytes())
            self.assertEqual(base64.b64decode(data[1]["data"]),video.read_bytes())
            self.assertNotIn("path",data[0])

    def test_total_video_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); f=p/"video.mp4"; f.write_bytes(b"1234")
            out=p/"out.html"
            with patch("html_export.MAX_HTML_VIDEO_BYTES",7):
                with self.assertRaises(ValueError):
                    export_html([dict(type="video",title="x",path=f)]*2,out,"x",TEMPLATE)
            self.assertFalse(out.exists())

    def test_single_video_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); f=p/"video.mp4"; f.write_bytes(b"1234")
            out=p/"out.html"
            with patch("html_export.MAX_HTML_SINGLE_VIDEO_BYTES",3):
                with self.assertRaises(ValueError):
                    export_html([dict(type="video",title="x",path=f)],out,"x",TEMPLATE)
            self.assertFalse(out.exists())

    def test_output_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); f=p/"video.mp4"; f.write_bytes(b"x"*1000)
            out=p/"out.html"
            with patch("html_export.MAX_HTML_BYTES",100):
                with self.assertRaises(ValueError):
                    export_html([dict(type="video",title="x",path=f)],out,"x",TEMPLATE)
            self.assertFalse(out.exists())

    def test_changed_input_and_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); f=p/"video.mp4"; f.write_bytes(b"1234")
            with self.assertRaises(ValueError):
                write_base64(io.BytesIO(),f,3)
            with self.assertRaises(ValueError):
                write_base64(io.BytesIO(),f,5)
            out=p/"out.html"
            with patch("html_export.write_base64",side_effect=OSError("simulated")):
                with self.assertRaises(OSError):
                    export_html([dict(type="video",title="x",path=f)],out,"x",TEMPLATE)
            self.assertFalse(out.exists())
            self.assertFalse(list(p.glob(".prezi-html-*")))
