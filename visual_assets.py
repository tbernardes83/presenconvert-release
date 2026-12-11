"""Capa sem recortes e seleção conservadora de miniaturas, sem recodificar MP4."""
from prezi_profile import measured
import base64
import io
import json
import math
import shutil
import subprocess
from security_limits import local_media_input, MAX_MEDIA_ALLOCATION, check_bitmap, MAX_POSTER_BYTES, open_bitmap, REFERENCE_IMAGE_FORMATS, GENERATED_PNG_FORMATS
from PIL import Image, ImageOps, ImageStat, ImageFilter


def contained_panel(image, size, background='#f0f1f3'):
    """Toda a imagem permanece visível, inclusive texto nas bordas."""
    image = ImageOps.exif_transpose(image).convert('RGB')
    image = ImageOps.contain(image, size, Image.Resampling.LANCZOS)
    panel = Image.new('RGB', size, background)
    panel.paste(image, ((size[0]-image.width)//2, (size[1]-image.height)//2))
    return panel


def poster_score(image):
    """Heurística de informação visual; não estima relevância semântica."""
    small = image.convert('RGB').resize((160, 90), Image.Resampling.LANCZOS)
    variation = sum(ImageStat.Stat(small).stddev) / 3
    gray = small.convert('L')
    edges = gray.filter(ImageFilter.FIND_EDGES).crop((2, 2, 158, 88))
    return variation + ImageStat.Stat(edges).mean[0]


def jpeg_uri(image):
    out = io.BytesIO()
    with image.convert('RGB') as normalized:
        normalized.info.clear()
        normalized.thumbnail((1280, 720), Image.Resampling.LANCZOS)
        normalized.save(out, 'JPEG', quality=88)
    return 'data:image/jpeg;base64,' + base64.b64encode(out.getvalue()).decode('ascii')

def sampled_poster_uri(image):
    """Reproduce RC5 rendering for validated FFmpeg PNG frames only."""
    with io.BytesIO() as out, image.convert('RGB') as rgb:
        rgb.info.clear()
        # Deliberately retain RC5's default Pillow resampler and enlargement.
        with ImageOps.contain(rgb, (1280, 720)) as normalized:
            normalized.save(out, 'JPEG', quality=88)
        return 'data:image/jpeg;base64,' + base64.b64encode(out.getvalue()).decode('ascii')


def original_poster_uri(image):
    """Re-encode validated pixels, preserving resolution without JPEG loss.

    Keep the existing encoded-poster budget; oversized PNGs fall back to
    bounded JPEG normalization without enlargement.
    """
    with io.BytesIO() as out, image.convert('RGB') as normalized:
        # A fresh image prevents source metadata from propagating.
        normalized.info.clear()
        normalized.save(out, 'PNG', compress_level=3)
        if out.tell() <= MAX_POSTER_BYTES:
            return 'data:image/png;base64,' + base64.b64encode(out.getvalue()).decode('ascii')
    return jpeg_uri(image)



@measured('video_poster')
def video_poster(video):
    """Preserva a miniatura original se informativa; caso contrário amostra o vídeo."""
    opts, input_path = local_media_input(video)
    original = video.with_name('thumb_' + video.name + '.jpg')
    best = None
    score = -1.0
    if original.is_file() and original.stat().st_size <= MAX_POSTER_BYTES:
        try:
            with open_bitmap(io.BytesIO(original.read_bytes()), REFERENCE_IMAGE_FORMATS) as image:
                score = poster_score(image)
                best = original_poster_uri(image)
        except (OSError, ValueError):
            pass
    method = 'original' if best else 'unavailable'
    if score >= 18 or not shutil.which('ffmpeg'):
        return best or '', method
    times = [0.5, 2.0, 5.0, 10.0]
    if shutil.which('ffprobe'):
        try:
            proc = subprocess.run(['ffprobe','-v','error','-max_alloc',str(MAX_MEDIA_ALLOCATION),'-show_entries','format=duration',
                                   '-of','json',*opts,input_path], capture_output=True, timeout=12, check=True)
            duration = float(json.loads(proc.stdout)['format']['duration'])
            if math.isfinite(duration) and duration > 0:
                times = sorted({round(duration * f, 3) for f in (0.12, 0.30, 0.50, 0.72)})
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            pass
    for t in times:
        try:
            proc = subprocess.run(['ffmpeg','-nostdin','-hide_banner','-loglevel','error',
                                   '-max_alloc',str(MAX_MEDIA_ALLOCATION),'-ss',str(t),'-threads','2',*opts,'-i',input_path,'-map','0:v:0',
                                   '-frames:v','1','-vf','scale=960:540:force_original_aspect_ratio=decrease',
                                   '-threads','1','-f','image2pipe','-vcodec','png','pipe:1'],
                                  capture_output=True, timeout=20, check=True)
            with open_bitmap(io.BytesIO(proc.stdout), GENERATED_PNG_FORMATS) as image:
                s = poster_score(image)
                if s > score + 5 or best is None:
                    score, best, method = s, sampled_poster_uri(image), 'ffmpeg_sample'
        except (OSError, ValueError, subprocess.SubprocessError):
            continue
    return best or '', method
