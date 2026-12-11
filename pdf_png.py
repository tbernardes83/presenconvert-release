"""PNG RGB de 8 bits, sem entrelaçamento: reutiliza IDAT com Predictor 15."""
import hashlib
import os
import struct
import zlib
from pathlib import Path
from reportlab.pdfbase import pdfdoc
from prezi_profile import count

SIGNATURE=b'\x89PNG\r\n\x1a\n'
MAX_PNG=32*1024**2


def read_rgb_idat(path):
    path=Path(path)
    if path.stat().st_size>MAX_PNG:
        return None
    raw=path.read_bytes()
    if not raw.startswith(SIGNATURE):
        return None
    pos=8
    parts=[]
    dimensions=None
    ended=False
    idat_closed=False
    while pos+12<=len(raw):
        length,kind=struct.unpack_from('>I4s',raw,pos)
        end=pos+12+length
        if end>len(raw):
            return None
        data=raw[pos+8:end-4]
        crc=struct.unpack_from('>I',raw,end-4)[0]
        if zlib.crc32(data,zlib.crc32(kind)) & 0xffffffff != crc:
            return None
        if kind==b'IHDR':
            if dimensions is not None or pos!=8 or length!=13:
                return None
            w,h,depth,typ,comp,filt,interlace=struct.unpack('>IIBBBBB',data)
            if (w,h,depth,typ,comp,filt,interlace)!=(1920,1080,8,2,0,0,0):
                return None
            dimensions=(w,h)
        elif kind==b'IDAT':
            if dimensions is None or idat_closed:
                return None
            parts.append(data)
        elif kind==b'IEND':
            if length or not parts or end!=len(raw):
                return None
            ended=True
            break
        else:
            if parts:
                idat_closed=True
            # Rejeita transparência, perfil ou chunks críticos desconhecidos.
            if kind in (b'tRNS',b'iCCP',b'cHRM',b'gAMA',b'sRGB') or not kind[0]&32:
                return None
        pos=end
    if not ended or dimensions is None:
        return None
    return dimensions,b''.join(parts)


class PNGImage(pdfdoc.PDFImageXObject):
    def __init__(self,name,dimensions,data):
        super().__init__(name)
        self.width,self.height=dimensions
        self.streamContent=data
        self.bitsPerComponent=8
        self.colorSpace='DeviceRGB'
        self.mask=None
        self._filters=('FlateDecode',)

    def format(self,document):
        stream=pdfdoc.PDFStream(content=self.streamContent)
        d=stream.dictionary
        for key,value in {'Type':'XObject','Subtype':'Image','ColorSpace':'DeviceRGB','Filter':'FlateDecode'}.items():
            d[key]=pdfdoc.PDFName(value)
        d['Width']=self.width
        d['Height']=self.height
        d['BitsPerComponent']=8
        d['DecodeParms']=pdfdoc.PDFDictionary({'Predictor':15,'Colors':3,'BitsPerComponent':8,'Columns':self.width})
        return stream.format(document)


def draw_png(canvas,path):
    if os.environ.get('PREZI_PDF_FAST','1')=='0':
        return False
    # APIs internas do ReportLab: retorna ao caminho tradicional se ausentes.
    if not all(hasattr(canvas,k) for k in ('_doc','_setXObjects','_code','_formsinuse','_currentPageHasImages')):
        return False
    doc=canvas._doc
    if not all(hasattr(doc,k) for k in ('getXObjectName','idToObject','Reference','addForm')):
        return False
    parsed=read_rgb_idat(path)
    if parsed is None:
        return False
    dimensions,data=parsed
    name='prezipng'+hashlib.sha256(data).hexdigest()
    reg=doc.getXObjectName(name)
    if reg not in doc.idToObject:
        obj=PNGImage(name,dimensions,data)
        canvas._setXObjects(obj)
        doc.Reference(obj,reg)
        doc.addForm(name,obj)
    canvas._currentPageHasImages=1
    canvas.saveState()
    canvas.scale(960,540)
    canvas._code.append('/%s Do' % reg)
    canvas.restoreState()
    canvas._formsinuse.append(name)
    count('pdf_direct_png_pages',1)
    return True
