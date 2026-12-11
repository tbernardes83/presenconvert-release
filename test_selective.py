import io
"""Regressão dos exportadores, sem necessidade de executáveis proprietários."""
import base64
import itertools
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile
from PIL import Image, ImageOps
from defusedxml import ElementTree as ET
import converter
from desktop_backend import FORMATS
from visual_assets import contained_panel, poster_score, video_poster, original_poster_uri, jpeg_uri, sampled_poster_uri
from app_support import append_history, read_history


class SelectiveTests(unittest.TestCase):
    def test_crc_known_vector(self):
        self.assertEqual(converter.crc64_we('123456789'), 0x62EC59E3F1A4F00A)

    def test_cover_preserves_edges(self):
        im=Image.new('RGB',(200,100),'red')
        im.paste('blue',(0,0,10,100)); im.paste('green',(190,0,200,100))
        panel=contained_panel(im,(200,200))
        self.assertEqual(panel.size,(200,200))
        self.assertEqual(panel.getpixel((0,100)),(0,0,255))
        self.assertEqual(panel.getpixel((199,100)),(0,128,0))
        self.assertNotEqual(panel.getpixel((100,0)),(255,0,0))

    def test_poster_fallback_without_ffmpeg(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'clip.mp4';p.touch()
            thumb=p.with_name('thumb_clip.mp4.jpg')
            Image.new('RGB',(160,90),'pink').save(thumb)
            self.assertLess(poster_score(Image.open(thumb)),18)
            with patch('visual_assets.shutil.which',return_value=None):
                uri,method=video_poster(p)
            self.assertEqual(method,'original')
            with Image.open(io.BytesIO(base64.b64decode(uri.split(',')[1]))) as normalized:
                self.assertEqual(normalized.format,'PNG')
                self.assertEqual(normalized.size,(160,90))
                with Image.open(thumb) as reference:
                    self.assertEqual(normalized.tobytes(),reference.convert('RGB').tobytes())

    def test_original_poster_lossless_and_metadata_free(self):
        with Image.new('RGB',(1920,1080),'navy') as image:
            image.putpixel((123,456),(1,2,3))
            image.info['exif']=b'untrusted metadata'
            uri=original_poster_uri(image)
            self.assertTrue(uri.startswith('data:image/png;base64,'))
            with Image.open(io.BytesIO(base64.b64decode(uri.split(',')[1]))) as result:
                self.assertEqual(result.size,image.size)
                self.assertEqual(result.tobytes(),image.tobytes())
                self.assertNotIn('exif',result.info)

    def test_original_poster_budget_fallback(self):
        with Image.new('RGB',(160,90),'navy') as image:
            with patch('visual_assets.MAX_POSTER_BYTES',1):
                uri=original_poster_uri(image)
            self.assertTrue(uri.startswith('data:image/jpeg;base64,'))
            with Image.open(io.BytesIO(base64.b64decode(uri.split(',')[1]))) as result:
                self.assertEqual(result.size,image.size)

    def test_original_fallback_does_not_upscale(self):
        with Image.new('RGB',(960,540),'navy') as image:
            uri=jpeg_uri(image)
            with Image.open(io.BytesIO(base64.b64decode(uri.split(',')[1]))) as result:
                self.assertEqual(result.size,image.size)

    def test_sampled_poster_matches_rc5(self):
        for size, expected in (((960,540),(1280,720)), ((720,540),(960,720))):
            with self.subTest(size=size), Image.new('RGB',size,'navy') as image:
                image.paste('orange',(10,20,100,80))
                image.putpixel((123,456),(1,2,3))
                with io.BytesIO() as reference:
                    ImageOps.contain(image.convert('RGB'),(1280,720)).save(reference,'JPEG',quality=88)
                    uri=sampled_poster_uri(image)
                    self.assertEqual(base64.b64decode(uri.split(',')[1]),reference.getvalue())
                    with Image.open(io.BytesIO(reference.getvalue())) as decoded:
                        self.assertEqual(decoded.size,expected)

    def test_video_poster_sample_uses_rc5_encoder(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'clip.mp4';p.touch()
            with io.BytesIO() as out, Image.new('RGB',(960,540),'navy') as frame:
                frame.save(out,'PNG')
                expected=sampled_poster_uri(frame)
                with patch('visual_assets.shutil.which',side_effect=lambda name: '/usr/bin/ffmpeg' if name=='ffmpeg' else None), patch('visual_assets.subprocess.run',return_value=SimpleNamespace(stdout=out.getvalue())):
                    uri,method=video_poster(p)
                self.assertEqual(method,'ffmpeg_sample')
                self.assertEqual(uri,expected)

    def test_all_selective_combinations(self):
        # Mock only the original plan and expensive rendering; actual media export,
        # JSON, ZIP and HTML generation exercise all 62 output combinations.
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'source';root.mkdir();(root/'prezi.xml').write_text('<prezi/>')
            (root/'prezi.json').write_text('{"title":"Teste"}')
            (root/'swfs').mkdir();(root/'videos').mkdir();(root/'audio').mkdir()
            slide=root/'swfs'/'a.swf';slide.write_bytes(b'swf')
            clip=root/'videos'/'clip.mp4';clip.write_bytes(b'original-video')
            (root/'audio'/'original.wav').write_bytes(b'original-audio')
            steps=[dict(type='swf',source=slide,object_id='s',title='Slide',path_step=1,match_method='portable_crc64'),
                   dict(type='video',source=clip,object_id='v',title='Clip',path_step=2)]
            def image_out(path): Image.new('RGB',(32,18),'red').save(path)
            def mock_pdf(items,output,title,links,report,fit,zipflag,**kw):
                self.assertEqual(len(items),3)
                self.assertEqual('path' in items[2], 'html' in selected)
                self.assertFalse(zipflag)
                out=output.with_suffix('.pdf');out.write_bytes(b'pdf');return out
            def mock_ffmpeg(args,**kwargs):
                Path(args[-1]).write_bytes(b'mp3')
                class Result: returncode=0;stderr=''
                return Result()
            combos=[set(c) for n in range(1,6) for c in itertools.combinations(FORMATS,n)]
            for idx,(selected,zipflag) in enumerate(itertools.product(combos,(False,True))):
                with self.subTest(formats=selected,zip=zipflag):
                    out=Path(tmp)/f'out{idx}'/'test.html'
                    with patch('converter.plan',return_value=(ET.fromstring('<prezi/>'),{},set(),steps)), \
                         patch('converter.cover',side_effect=lambda *a:image_out(a[-1])) as cover, \
                         patch('converter.render',side_effect=lambda *a:image_out(a[-1])) as render, \
                         patch('converter.video_poster',return_value=('', 'unavailable')) as poster, \
                         patch('converter.export_pdf',side_effect=mock_pdf) as pdf, \
                         patch('media_export.shutil.which',return_value='/usr/bin/ffmpeg'), \
                         patch('media_export.subprocess.run',side_effect=mock_ffmpeg) as ffmpeg, \
                         patch('builtins.print'):
                        converter.convert(root,out,{},False,export_videos=zipflag,with_audio=True,formats=selected)
                    visual=bool({'html','pdf'} & selected)
                    self.assertEqual(render.call_count,int(visual));self.assertEqual(cover.call_count,int(visual))
                    self.assertEqual(poster.call_count,int(visual));self.assertEqual(pdf.call_count,int('pdf' in selected))
                    self.assertEqual(ffmpeg.call_count,int('audio' in selected))
                    self.assertEqual(out.exists(),'html' in selected)
                    self.assertEqual(out.with_suffix('.pdf').exists(),'pdf' in selected)
                    self.assertEqual((out.parent/'Vídeos').exists(),'video' in selected)
                    self.assertEqual((out.parent/'Áudios').exists(),'audio' in selected)
                    self.assertEqual(out.with_suffix('.videos.zip').exists(),zipflag)
                    if zipflag:
                        with ZipFile(out.with_suffix('.videos.zip')) as z:self.assertEqual(z.read('03 - Clip.mp4'),clip.read_bytes())
                    d=json.loads(out.with_suffix('.relatorio.json').read_text())
                    self.assertEqual([r['page'] for r in d['steps']],[1,2,3])
                    self.assertEqual(d['mapping_counts']['portable_crc64'],1)
                    for record in d['media']:
                        self.assertEqual((out.parent/record['file']).exists(),record['exported'])
                    self.assertFalse(d['warnings'])

    def test_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'history.jsonl'
            self.assertEqual(read_history(p),[])
            record=append_history(p,source='Vivência.exe',formats={'pdf'},result='/tmp/out',status='Sucesso',log=None,seconds=1.237)
            with p.open('a') as f:f.write('linha incompleta\n')
            self.assertEqual(read_history(p),[record]);self.assertEqual(record['seconds'],1.24)

if __name__=='__main__':unittest.main()
