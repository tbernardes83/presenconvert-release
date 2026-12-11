from prezi_profile import measured, span
from pdf_png import draw_png
from security_limits import open_bitmap, REFERENCE_IMAGE_FORMATS
import base64, io, json, re
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZipFile, ZIP_STORED
from PIL import Image, ImageOps, ImageDraw
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader

def read_links(path):
    if path is None: return {}
    links=json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(links,dict): raise ValueError('JSON deve ser um objeto página -> URL HTTPS.')
    for page,url in links.items():
        if not re.fullmatch(r'[1-9][0-9]*',page) or not isinstance(url,str): raise ValueError('Link inválido.')
        u=urlsplit(url)
        if u.scheme!='https' or not u.hostname or any(c.isspace() for c in url): raise ValueError('URL HTTPS inválida.')
    return links

def decode(uri):
    with open_bitmap(io.BytesIO(base64.b64decode(uri.split(',',1)[1])), REFERENCE_IMAGE_FORMATS) as image:
        return image.convert('RGB')

@measured('export_pdf')
def export_pdf(items,output,title,links,report,fit_text,export_videos=False,*,external_video_available=True):
    pages={str(i) for i,item in enumerate(items,1) if item['type']=='video'}
    if set(links)-pages: raise ValueError('Links indicados para páginas sem vídeo.')
    pdf=output.with_suffix('.pdf'); tmp=pdf.with_suffix('.pdf.tmp')
    c=canvas.Canvas(str(tmp),pagesize=(960,540),pageCompression=1); c.setTitle(title); c.setCreator('Prezi Converter v0.3.2')
    names=[]
    for i,item in enumerate(items,1):
        report[i-1]['page']=i
        if item['type']=='image' and 'path' in item:
            with span('pdf_direct_png'):
                direct=draw_png(c,item['path'])
            if direct:
                c.showPage()
                continue
        if item['type']=='video':
            im=Image.new('RGB',(1920,1080),'white')
            url=links.get(str(i)); d=ImageDraw.Draw(im)
            fit_text(d,'VÍDEO',(100,25,1720,50),36,True,'#4b5563')
            fit_text(d,item['title'],(100,85,1720,105),54,True,'#111827')
            if item.get('poster'):
                poster=ImageOps.contain(decode(item['poster']),(1540,690)); im.paste(poster,((1920-poster.width)//2,205+(690-poster.height)//2))
            else:
                d.rounded_rectangle((190,205,1730,895),radius=24,fill='#e5e7eb'); fit_text(d,'Miniatura indisponível — conteúdo de vídeo',(250,280,1420,500),46,False,'#374151')
            d.rounded_rectangle((270,925,1650,1020),radius=24,fill='#174a76' if url else '#e5e7eb')
            fit_text(d,'Toque aqui para assistir ao vídeo' if url else ('Assista ao vídeo na versão HTML5 ou no MP4 separado' if external_video_available else 'Vídeo não incluído neste PDF. Consulte a apresentação original.'),(290,935,1340,75),34,True,'white' if url else '#374151')
            if url: c.linkURL(url,(135,30,825,307.5),relative=0,thickness=0)
            safe=re.sub(r'[^\w .-]+','_',item['title']).strip(' .')[:120] or 'video'; name=f'{i:02d} - {safe}.mp4'
            if export_videos: names.append((name,item['data']))
            report[i-1]['pdf_video']={'mode':'external_link' if url else 'static_poster','url':url,'mp4_filename':name,'poster_available':bool(item.get('poster'))}
        else:
            with span('pdf_prepare_image'):
                if 'path' in item:
                    with open_bitmap(item['path'], REFERENCE_IMAGE_FORMATS) as source:
                        im=source.convert('RGB')
                else:
                    im=decode(item['data'])
                if im.size != (1920,1080):
                    source=ImageOps.contain(im,(1920,1080))
                    im=Image.new('RGB',(1920,1080),'white')
                    im.paste(source,((1920-source.width)//2,(1080-source.height)//2))
        with span('pdf_draw_image'):
            c.drawImage(ImageReader(im),0,0,960,540); c.showPage()
        im.close()
    with span('pdf_save'):
        c.save(); tmp.replace(pdf)
    if export_videos:
        with ZipFile(output.with_suffix('.videos.zip'),'w',compression=ZIP_STORED) as z:
            for name,data in names: z.writestr(name,base64.b64decode(data))
    return pdf
