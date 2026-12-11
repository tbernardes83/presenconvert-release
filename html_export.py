"""Exportação autocontida incremental; sem manter mídia Base64 em RAM."""
import base64
import html
import json
import os
import tempfile
from pathlib import Path
from prezi_profile import measured, span, count
from security_limits import MAX_HTML_BYTES, MAX_HTML_VIDEO_BYTES, MAX_HTML_SINGLE_VIDEO_BYTES

CHUNK = 3 * 256 * 1024


def json_text(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')


def encoded_size(n):
    return 4 * ((n + 2) // 3)


def write_base64(stream, path, expected):
    actual = 0
    remainder = b''
    with Path(path).open('rb') as f:
        while True:
            block = f.read(CHUNK)
            if not block:
                break
            actual += len(block)
            if actual > expected:
                raise ValueError("Arquivo mudou durante exportação HTML")
            block = remainder + block
            cut = len(block) - len(block)%3
            stream.write(base64.b64encode(block[:cut]))
            remainder = block[cut:]
    if remainder:
        stream.write(base64.b64encode(remainder))
    if actual != expected:
        raise ValueError("Arquivo mudou durante exportação HTML")


@measured('export_html')
def export_html(items, output, title, template):
    """Preserva a estrutura JSON do visualizador; grava temporário exclusivo."""
    head, tail = template.split('__DATA__')
    head = head.replace('<title>Apresentação</title>', '<title>'+html.escape(title)+'</title>')
    budget = len(head.encode('utf-8')) + len(tail.encode('utf-8')) + 2
    video_bytes = 0
    prepared = []
    for item in items:
        p = Path(item['path'])
        n = p.stat().st_size
        if item['type'] == 'video':
            video_bytes += n
            if n > MAX_HTML_SINGLE_VIDEO_BYTES or video_bytes > MAX_HTML_VIDEO_BYTES:
                raise ValueError("Limite de vídeos incorporados ao HTML excedido; exporte vídeos separadamente")
        metadata = {k:v for k,v in item.items() if k != 'path'}
        prefix = (json_text(metadata)[:-1] + ',"data":"'
                  + ('data:image/png;base64,' if item['type']=='image' else '')).encode('utf-8')
        budget += len(prefix) + encoded_size(n) + 3
        if budget > MAX_HTML_BYTES:
            raise ValueError("Limite de tamanho do HTML excedido; exporte vídeos separadamente")
        prepared.append((p,n,item))
    count('html_estimated_bytes', budget)
    count('embedded_video_bytes', video_bytes)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode='wb', dir=output.parent, prefix='.prezi-html-', delete=False) as stream:
            temp = Path(stream.name)
            stream.write(head.encode('utf-8'))
            stream.write(b'[')
            for i,(path,n,item) in enumerate(prepared):
                kind=item['type']
                metadata={k:v for k,v in item.items() if k != 'path'}
                prefix=(json_text(metadata)[:-1] + ',"data":"' + ('data:image/png;base64,' if kind=='image' else '')).encode('utf-8')
                if i:
                    stream.write(b',')
                stream.write(prefix)
                with span('embed_video' if kind=='video' else 'embed_image'):
                    write_base64(stream,path,n)
                stream.write(b'"}')
            stream.write(b']')
            stream.write(tail.encode('utf-8'))
        if temp.stat().st_size > MAX_HTML_BYTES:
            raise ValueError("Limite de tamanho do HTML excedido")
        temp.replace(output)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
