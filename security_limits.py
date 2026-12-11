"""Resource and path policies for private, local conversion. Not a sandbox."""
import os
import stat
import zlib
from pathlib import Path

MAX_SWF_BYTES = 100_000_000
MAX_BITMAP_PIXELS = 25_000_000
MAX_METADATA_BYTES = 16 * 1024**2
MAX_ARCHIVE_BYTES = 4 * 1024**3
MAX_ENTRY_BYTES = 1024**3
MAX_TOTAL_BYTES = 2 * 1024**3
MAX_ENTRIES = 20_000
MAX_HTML_VIDEO_BYTES = 512 * 1024**2
MAX_HTML_SINGLE_VIDEO_BYTES = 256 * 1024**2
MAX_HTML_BYTES = 1024**3
MAX_POSTER_BYTES = 16 * 1024**2
MAX_POSTER_CACHE_BYTES = 64 * 1024**2
MAX_RENDERED_BYTES = 512 * 1024**2
MAX_STEPS = 1000
MAX_OBJECTS = 10_000
MAX_ASSIGNMENT_STATES = 100_000
MAX_SWF_TAGS = 20_000
MAX_SWF_EDGES = 100_000
MAX_MEDIA_ALLOCATION = 256 * 1024**2
AUDIO_TIMEOUT = 600


def bounded_zlib(data, expected):
    """Decode exactly one complete stream, with at most expected+1 output bytes."""
    if not isinstance(expected, int) or not 0 <= expected <= MAX_SWF_BYTES:
        raise ValueError("Limite de descompressão excedido")
    try:
        decoder = zlib.decompressobj()
        result = decoder.decompress(data, expected + 1)
    except zlib.error as exc:
        raise ValueError("Fluxo zlib inválido") from exc
    if len(result) != expected or not decoder.eof or decoder.unconsumed_tail or decoder.unused_data:
        raise ValueError("Fluxo zlib truncado, excedente ou com tamanho incompatível")
    return result


def check_bitmap(width, height):
    if width <= 0 or height <= 0 or width * height > MAX_BITMAP_PIXELS:
        raise ValueError("Bitmap grande demais ou com dimensões inválidas")


def validate_tree(root):
    """Reject links and special files in unpacked input; not race-proof."""
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Diretório de entrada inseguro")
    count = total = 0
    def fail(exc):
        raise exc
    for base, dirs, files in os.walk(root, followlinks=False, onerror=fail):
        for name in dirs + files:
            count += 1
            if count > MAX_ENTRIES:
                raise ValueError("Limite de entradas excedido")
            path = Path(base) / name
            st = path.lstat()
            if stat.S_ISDIR(st.st_mode):
                continue
            if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                raise ValueError(f"Link ou arquivo especial não permitido: {path}")
            total += st.st_size
            limit = MAX_METADATA_BYTES if path.name in ("prezi.xml", "prezi.json") else MAX_ENTRY_BYTES
            if st.st_size > limit or total > MAX_TOTAL_BYTES:
                raise ValueError("Limite de tamanho da entrada excedido")


def local_media_input(path):
    """Explicit demuxers prevent playlist auto-detection; no network protocols."""
    path = Path(path).absolute()
    formats = {
        ".mp4":"mov", ".m4v":"mov", ".mov":"mov", ".3gp":"mov",
        ".webm":"matroska", ".mkv":"matroska", ".avi":"avi",
        ".mpeg":"mpeg", ".mpg":"mpeg", ".wmv":"asf", ".flv":"flv",
        ".ogv":"ogg", ".ts":"mpegts",
    }
    fmt = formats.get(path.suffix.lower())
    if fmt is None:
        raise ValueError("Formato de vídeo não permitido para decodificação")
    opts = ["-protocol_whitelist", "file", "-f", fmt]
    if fmt == "mov":
        opts += ["-enable_drefs", "0", "-use_absolute_path", "0"]
    return opts, str(path)


# Explicit per-context decoder policies, derived from the reference inventory.
REFERENCE_IMAGE_FORMATS = ("JPEG", "PNG")
SWF_JPEG_FORMATS = ("JPEG",)
GENERATED_PNG_FORMATS = ("PNG",)


def open_bitmap(source, formats):
    """Open only explicitly permitted Pillow plugins; caller owns the image."""
    from PIL import Image
    if not formats or not set(formats) <= set(REFERENCE_IMAGE_FORMATS):
        raise ValueError("Política de decodificação inválida")
    image = Image.open(source, formats=formats)
    try:
        check_bitmap(*image.size)
    except BaseException:
        image.close()
        raise
    return image
