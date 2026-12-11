from prezi_profile import measured, span
from swfinfo import *
from collections import defaultdict
from PIL import Image
import io,base64,os,math
import cairosvg
from vector_repair import repair_placed
from security_limits import check_bitmap, MAX_SWF_EDGES, open_bitmap, SWF_JPEG_FORMATS

def matrix(b):
 a=d=1;c=e=0
 if b.u(1):n=b.u(5);a=b.i(n)/65536;d=b.i(n)/65536
 if b.u(1):n=b.u(5);e=b.i(n)/65536;c=b.i(n)/65536
 n=b.u(5);x=b.i(n);y=b.i(n);b.align();return a,e,c,d,x,y
def mat(m):return 'matrix(%s)'%' '.join(map(str,m))
def color(b,alpha):
 r,g,bl=b.take(3);a=b.le(1)/255 if alpha else 1;return '#%02x%02x%02x'%(r,g,bl),a
def edges(b):
 nf=b.u(4);nl=b.u(4);x=y=f0=f1=l=0;fs=defaultdict(list);ls=defaultdict(list)
 count=0
 while True:
  count+=1
  if count>MAX_SWF_EDGES:raise ValueError("Limite de segmentos SWF excedido")
  if b.u(1):
   straight=b.u(1);n=b.u(4)+2;start=(x,y)
   if straight:
    if b.u(1):x+=b.i(n);y+=b.i(n)
    elif b.u(1):y+=b.i(n)
    else:x+=b.i(n)
    mid=None
   else:
    cx=x+b.i(n);cy=y+b.i(n);x=cx+b.i(n);y=cy+b.i(n);mid=(cx,cy)
   end=(x,y)
   if f1:fs[f1].append((start,mid,end))
   if f0:fs[f0].append((end,mid,start))
   if l:ls[l].append((start,mid,end))
  else:
   flags=b.u(5)
   if not flags:break
   if flags&1:n=b.u(5);x=b.i(n);y=b.i(n)
   if flags&2:f0=b.u(nf)
   if flags&4:f1=b.u(nf)
   if flags&8:l=b.u(nl)
   if flags&16:raise ValueError('new styles')
 return fs,ls
def path(edges,close=True):
 ed=list(edges);out=[]
 while ed:
  a,m,z=ed.pop(0);start=a;out.append(f'M{a[0]} {a[1]}')
  while True:
   out.append(f'Q{m[0]} {m[1]} {z[0]} {z[1]}' if m else f'L{z[0]} {z[1]}')
   if z==start:
    if close:out.append('Z')
    break
   j=next((j for j,v in enumerate(ed) if v[0]==z),None)
   if j is None:break
   a,m,z=ed.pop(j)
 return ' '.join(out)
@measured('render_swf')
def render(p,out):
 with span('parse_swf'):
  rect,tags=parse(p);
 if any(t not in {0,1,2,9,21,26,32,33,35,36,69,74,75} for t,_ in tags): raise ValueError("SWF contém tags não suportadas")
 if sum(t==1 for t,_ in tags)!=1: raise ValueError("SWF não estático")
 defs=[];objects={};fonts={};bitmaps={};placed=[];uid=0;bitmap_pixels=0
 for t,data in tags:
  b=B(data)
  if t in (21,35):
   id=b.le();raw=data[2:]
   if t==35:
    n=b.le(4)
    with open_bitmap(io.BytesIO(b.take(n)), SWF_JPEG_FORMATS) as source:
     im=source.convert('RGBA')
    im.putalpha(Image.frombytes('L',im.size,bounded_zlib(data[b.p//8:],im.width*im.height)));buf=io.BytesIO();im.save(buf,format='PNG');raw=buf.getvalue();typ='png'
   else:
    with open_bitmap(io.BytesIO(raw), SWF_JPEG_FORMATS) as source:
     im=source.convert('RGB')
    buf=io.BytesIO();im.save(buf,format='PNG');raw=buf.getvalue();typ='png'
   bitmap_pixels+=im.width*im.height
   if bitmap_pixels>50_000_000:raise ValueError("Limite total de pixels SWF excedido")
   bitmaps[id]=(im.width,im.height,typ,base64.b64encode(raw).decode());im.close()
  elif t==36:
   id=b.le();fmt=b.le(1);w=b.le();h=b.le()
   check_bitmap(w,h)
   bitmap_pixels+=w*h
   if bitmap_pixels>50_000_000:raise ValueError("Limite total de pixels SWF excedido")
   if fmt==3:
    n=b.le(1)+1;stride=(w+3)//4*4;raw=bounded_zlib(data[b.p//8:],4*n+stride*h)
    if len(raw)!=4*n+stride*h:raise ValueError('Bitmap SWF truncado')
    pal=[tuple(raw[4*i:4*i+4]) for i in range(n)]
    pal=[tuple(min(255,round(c*255/a)) if a else 0 for c in (r,g,bl))+(a,) for r,g,bl,a in pal]
    im=Image.new('RGBA',(w,h));im.putdata([pal[raw[4*n+y*stride+x]] for y in range(h) for x in range(w)])
   elif fmt==5:
    raw=bounded_zlib(data[b.p//8:],4*w*h);im=Image.frombytes('RGBA',(w,h),raw,'raw','ARGB')
    im.putdata([tuple(min(255,round(c*255/a)) if a else 0 for c in (r,g,bl))+(a,) for r,g,bl,a in im.getdata()])
   else:raise ValueError(f'Bitmap SWF lossless não suportado: {fmt}')
   buf=io.BytesIO();im.save(buf,format='PNG');bitmaps[id]=(w,h,'png',base64.b64encode(buf.getvalue()).decode())
  elif t==75:
   id=b.le();flags=b.le(1);lang=b.le(1);name=b.take(b.le(1));n=b.le();start=b.p//8;sz=4 if flags&8 else 2;offsets=[b.le(sz) for _ in range(n)];end=b.le(sz);glyphs=[]
   for off,stop in zip(offsets,offsets[1:]+[end]):
    if off==stop: glyphs.append("");continue
    f,_=edges(B(data[start+off:start+stop]+b"\x00\x00"));glyphs.append(path([e for v in f.values() for e in v]))
   fonts[id]=glyphs
  elif t in (2,32):
   id=b.le();bounds=b.rect();alpha=t==32;fills=[];n=b.le(1);n=b.le() if n==255 else n
   for _ in range(n):
    typ=b.le(1)
    if typ==0:
     c,a=color(b,alpha);fills.append((c,a,None))
    elif typ in (64,65,66,67):
     bitmap=b.le();m=matrix(b);fills.append((None,1,(bitmap,m)))
    elif typ in (16,18,19):
     m=matrix(b);flags=b.le(1);st=[]
     for j in range(flags&15):
      ratio=b.le(1);c,a=color(b,alpha);st.append(f'<stop offset="{ratio/255}" stop-color="{c}" stop-opacity="{a}"/>')
     if typ==19:b.le()
     uid+=1;tag='linearGradient' if typ==16 else 'radialGradient';attr='x1="-16384" x2="16384" y1="0" y2="0"' if typ==16 else 'cx="0" cy="0" r="16384"';defs.append(f'<{tag} id="g{uid}" gradientUnits="userSpaceOnUse" gradientTransform="{mat(m)}" {attr}>'+''.join(st)+f'</{tag}>');fills.append((f'url(#g{uid})',1,None))
    else:raise ValueError(('fill',typ))
   lines=[];n=b.le(1);n=b.le() if n==255 else n
   for _ in range(n):w=b.le();c,a=color(b,alpha);lines.append((w,c,a))
   fs,ls=edges(b);parts=[]
   for i,es in fs.items():
    c,a,bm=fills[i-1];d=path(es)
    if bm:
     bid,m=bm;w,h,typ,raw=bitmaps[bid];uid+=1;defs.append(f'<clipPath id="c{uid}"><path d="{d}"/></clipPath>');parts.append(f'<g clip-path="url(#c{uid})"><image width="{w}" height="{h}" transform="{mat(m)}" xlink:href="data:image/{typ};base64,{raw}"/></g>')
    else:parts.append(f'<path d="{d}" fill="{c}" fill-opacity="{a}" fill-rule="evenodd"/>')
   for i,es in ls.items():
    w,c,a=lines[i-1];parts.append(f'<path d="{path(es,False)}" fill="none" stroke="{c}" stroke-opacity="{a}" stroke-width="{w}" stroke-linejoin="round"/>')
   objects[id]=''.join(parts)
  elif t==33:
   id=b.le();r=b.rect();m=matrix(b);gb=b.le(1);ab=b.le(1);x=y=0;parts=[];font=0;h=0;c='#000';a=1
   while True:
    f=b.le(1)
    if not f:break
    if f&8:font=b.le()
    if f&4:c,a=color(b,True)
    if f&1:x=int.from_bytes(b.take(2),'little',signed=True)
    if f&2:y=int.from_bytes(b.take(2),'little',signed=True)
    if f&8:h=b.le()
    n=b.le(1)
    for i in range(n):
     g=b.u(gb);adv=b.i(ab);d=fonts[font][g];parts.append(f'<path d="{d}" transform="translate({x} {y}) scale({h/20480})" fill="{c}" fill-opacity="{a}" fill-rule="nonzero"/>');x+=adv
    b.align()
   objects[id]=f'<g transform="{mat(m)}">'+''.join(parts)+'</g>'
  elif t==26:
   f=b.le(1);depth=b.le();id=b.le() if f&2 else None;m=matrix(b) if f&4 else (1,0,0,1,0,0);
   if f not in (2,6): raise ValueError(f"PlaceObject2 não suportado: {f}")
   placed.append((depth,id,m))
 with span('assemble_svg'):
  x,X,y,Y=rect;svg=f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="{x} {y} {X-x} {Y-y}" width="1920" height="1080"><defs>'+''.join(defs)+'</defs><rect width="100%" height="100%" fill="white"/>'+''.join(f'<g transform="{mat(m)}">{markup}</g>' for m,markup in repair_placed(placed, objects))+'</svg>'
 with span('rasterize_svg'):
  cairosvg.svg2png(bytestring=svg.encode(),write_to=out)
