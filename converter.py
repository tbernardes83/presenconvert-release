#!/usr/bin/env python3
"""Conversor local para Prezi portátil (PDFs importados como SWF estático)."""
from prezi_profile import measured, span, count
from parallel_tasks import worker_count, render_parallel
from html_export import export_html
from security_limits import MAX_HTML_SINGLE_VIDEO_BYTES, MAX_POSTER_CACHE_BYTES, MAX_RENDERED_BYTES
import argparse, base64, hashlib, ctypes as C, ctypes.util, html, io, json, math, mmap, re, shutil, subprocess, sys, tempfile
from pathlib import Path
from urllib.parse import urlsplit, unquote
from PIL import Image, ImageOps, ImageDraw, ImageFont
from defusedxml import ElementTree as ET
from render_swf import render, matrix
from swfinfo import parse, B
from export_pdf import export_pdf, read_links
from visual_assets import contained_panel, video_poster
from zipfile import ZipFile, ZIP_STORED
from media_export import MEDIA_EXT, presentation_name, safe_name, export_media, sha256_file
from security_limits import (MAX_ARCHIVE_BYTES, MAX_ENTRY_BYTES, MAX_TOTAL_BYTES, MAX_METADATA_BYTES, MAX_ENTRIES,
    MAX_HTML_VIDEO_BYTES, MAX_STEPS, MAX_OBJECTS, MAX_ASSIGNMENT_STATES, validate_tree, check_bitmap, open_bitmap, REFERENCE_IMAGE_FORMATS, GENERATED_PNG_FORMATS)


@measured("extract_archive")
def extract(source, dest):
    """Lê o arquivo 7z embutido; não executa o EXE. Extrai somente mídia e metadados."""
    if not 0 < source.stat().st_size <= MAX_ARCHIVE_BYTES: raise ValueError('Limite do arquivo de entrada excedido')
    archive = dest/'payload.7z'
    with source.open('rb') as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        off = mm.find(b'7z\xbc\xaf\x27\x1c')
        if off < 0: raise ValueError('Não foi encontrado um pacote 7z no arquivo.')
        with archive.open('wb') as out:
            mm.seek(off)
            shutil.copyfileobj(mm, out, 1024*1024)
    lib = ctypes.util.find_library('archive')
    if not lib: raise ValueError('Instale a biblioteca libarchive.')
    l=C.CDLL(lib); P=C.c_void_p; S=C.c_char_p; I=C.c_int
    def fn(n,rest,args):
        f=getattr(l,n); f.restype=rest; f.argtypes=args; return f
    new=fn('archive_read_new',P,[]); support=fn('archive_read_support_format_7zip',I,[P]); op=fn('archive_read_open_filename',I,[P,S,C.c_size_t]); nxt=fn('archive_read_next_header',I,[P,C.POINTER(P)]); name=fn('archive_entry_pathname',S,[P]); size=fn('archive_entry_size',C.c_longlong,[P]); read=fn('archive_read_data',C.c_ssize_t,[P,P,C.c_size_t]); typ=fn('archive_entry_filetype',I,[P]); err=fn('archive_error_string',S,[P]); free=fn('archive_read_free',I,[P]); skip=fn('archive_read_data_skip',I,[P]);
    hardlink=fn('archive_entry_hardlink',S,[P]); symlink=fn('archive_entry_symlink',S,[P])
    a=new()
    if not a: raise MemoryError('Não foi possível iniciar libarchive')
    total=0; declared_total=0; entries=0; seen=set(); root=dest/'contents.portable'; root.mkdir()
    def check(r):
        if r<0: raise ValueError(f'Falha no 7z: {err(a)}')
    try:
        check(support(a)); check(op(a, str(archive).encode(), 10240)); e=P(); buf=C.create_string_buffer(1024*1024)
        while True:
            r=nxt(a,C.byref(e))
            if r==1: break
            check(r); entries+=1
            if entries>MAX_ENTRIES: raise ValueError('Limite de entradas no pacote excedido')
            rawname=name(e)
            if not rawname or len(rawname)>4096: raise ValueError('Nome inválido no pacote')
            n=Path(rawname.decode('utf-8').replace('\\','/')); parts=n.parts
            if typ(e)==0o100000:
                declared_total+=max(0,size(e))
                if declared_total>MAX_ARCHIVE_BYTES: raise ValueError('Limite global declarado do pacote excedido')
            if 'contents.portable' not in parts:
                check(skip(a)); continue
            if n.is_absolute() or '..' in parts or hardlink(e) or symlink(e):
                raise ValueError('Caminho ou link inseguro no pacote')
            if typ(e)!=0o100000:
                if typ(e)!=0o040000: raise ValueError('Arquivo especial no pacote')
                check(skip(a)); continue
            rel=Path(*parts[parts.index('contents.portable')+1:]); target=root/rel
            if not target.resolve().is_relative_to(root.resolve()): raise ValueError('Caminho inseguro no pacote')
            if rel.as_posix() not in ('prezi.xml','prezi.json') and rel.suffix.lower() not in MEDIA_EXT and (len(rel.parts)!=2 or rel.parts[0] not in ('images','videos','swfs')):
                check(skip(a)); continue
            if rel in seen: raise ValueError('Entrada duplicada no pacote')
            seen.add(rel)
            length=size(e); total+=length
            limit=MAX_METADATA_BYTES if rel.as_posix() in ('prezi.xml','prezi.json') else MAX_ENTRY_BYTES
            if length<0 or length>limit or total>MAX_TOTAL_BYTES: raise ValueError('Limite de extração excedido')
            target.parent.mkdir(parents=True,exist_ok=True)
            with target.open('xb') as out:
                count=0
                while True:
                    k=read(a,buf,len(buf)); check(k)
                    if k==0: break
                    count+=k
                    if count>length: raise ValueError('Tamanho inesperado no pacote')
                    out.write(buf.raw[:k])
                if count!=length: raise ValueError('Arquivo truncado no pacote')
    finally: free(a)
    if not (root/'prezi.xml').is_file(): raise ValueError('prezi.xml não encontrado.')
    return root


def field(node, key):
    if node is None:return None
    x=node.find(f'xField[@name="{key}"]')
    if x is None:x=node.find(key)
    return x


def value(node,key,default=None):
    x=field(node,key)
    return next((a.get('value') for a in x.iter() if a.get('value') is not None),default) if x is not None else default


def kind(o): return o.get('name',o.tag)


def bounds(p):
    r,tags=parse(p); objects={}; placements=[]
    for t,d in tags:
        b=B(d)
        if t in (2,32,33):
            ident=b.le(); objects[ident]=b.rect()
        if t==26:
            f=b.le(1); b.le(); ident=b.le()
            if f not in (2,6): raise ValueError('SWF não suportado: '+p.name)
            a,e,c,d,x,y=matrix(b) if f&4 else (1,0,0,1,0,0)
            X0,X1,Y0,Y1=objects[ident]; q=[(a*X+c*Y+x,e*X+d*Y+y) for X in (X0,X1) for Y in (Y0,Y1)]
            box=(min(v[0] for v in q),max(v[0] for v in q),min(v[1] for v in q),max(v[1] for v in q))
            if any(abs(v-w)>10 for v,w in zip(box,r)): placements.append(box)
    q=placements or [r]
    return ((max(v[1] for v in q)-min(v[0] for v in q))/20,(max(v[3] for v in q)-min(v[2] for v in q))/20)


def by_url(root, node, folder):
    url=value(node,'onlineAssetUrl',''); n=Path(unquote(urlsplit(url).path)).name
    p=root/folder/n
    if n and p.is_file() and p.resolve().is_relative_to(root.resolve()):return p
    ident=value(node,'onlineAssetId','')
    matches=list((root/folder).glob(ident+'-*')) if ident and re.fullmatch(r'[\w-]+',ident) else []
    if len(matches)==1 and matches[0].is_file() and matches[0].resolve().is_relative_to(root.resolve()):return matches[0]
    raise ValueError(f'Mídia não encontrada: {n or ident}')


def frame_geometry(o):
    """Retorna posição, dimensões no mundo e rotação de um quadro/slide."""
    t=field(o,'localToWorld')
    t=t.find('xTransform2D') if t is not None else None
    if t is None:return None
    try:
        x,y,scale,rot=(float(t.get(k)) for k in ('x','y','scale','rotation'))
        w,h=float(value(o,'width'))*scale,float(value(o,'height'))*scale
    except (TypeError,ValueError):return None
    if not all(math.isfinite(v) for v in (x,y,w,h,rot)) or min(w,h)<=0:return None
    return x,y,w,h,rot


def recover_empty_frame(frame, objs, reserved, pos):
    """Só infere referência quando há um único slide quase coincidente.
    Não interpreta quadros vazios arbitrários como composições.
    """
    g=frame_geometry(frame)
    if g is None:raise ValueError(f'Etapa {pos}: quadro sem referências e sem geometria válida.')
    x,y,w,h,rot=g; group=value(frame,'groupId')
    matches=[]
    for ident,o in objs.items():
        if kind(o)!='zSlide' or ident in reserved:continue
        if value(o,'groupId')!=group:continue
        q=frame_geometry(o)
        if q is None:continue
        X,Y,W,H,R=q
        errors=[abs(X-x)/w,abs(Y-y)/h,abs(W-w)/w,abs(H-h)/h]
        if max(errors)<=.02 and abs(math.remainder(R-rot,2*math.pi))<=.005:
            matches.append((ident,max(errors)))
    if len(matches)!=1:
        raise ValueError(f'Etapa {pos}: quadro sem referências; {len(matches)} slides geometricamente compatíveis. Não é possível inferir com segurança.')
    return matches[0]



@measured("crc64")
def crc64_we(text):
    """CRC-64/WE (ECMA-182, init/xorout all ones, non-reflected)."""
    mask=(1<<64)-1
    crc=mask
    for byte in text.encode('utf-8'):
        crc ^= byte << 56
        for _ in range(8):
            crc=((crc<<1) ^ (0x42F0E1EBA9EA3693 if crc>>63 else 0)) & mask
    return crc ^ mask


def exact_swf(root, obj):
    """Reconstruct the portable asset key from the original PDF record.
    Only accept a filename actually present in the archive. No external access.
    """
    pdf=obj.find('.//xField[@name="originalPdfAsset"]/xRecord')
    if pdf is None:return None
    fields=[value(pdf,k,'') for k in ('onlineAssetId','offlineAssetId','onlineAssetUrl','assetSourceFilename')]
    asset=fields[0]
    if not re.fullmatch(r'[A-Za-z0-9_-]+',asset) or not fields[2]:return None
    try:page=int(value(pdf,'pageNumber','1'))
    except (TypeError,ValueError):return None
    if page<1:return None
    key=f'{crc64_we("|".join(fields)):016x}'
    p=root/'swfs'/f'{asset}-{key}_page_{page}.swf'
    return p if p.is_file() and p.resolve().is_relative_to(root.resolve()) else None

@measured("navigation_plan")
def plan(root, overrides, strict=False):
    xml=ET.parse(root/'prezi.xml').getroot()
    for e in xml.iter():e.tag=e.tag.split('}')[-1]
    objs={value(o,'id'):o for o in xml.findall('zObjects/array/*') if value(o,'id')}
    swfs=sorted((root/'swfs').glob('*.swf')); cache={}
    actions=xml.findall('path/array/flyToOverview/actions/array/xConstructor')
    if len(actions)>MAX_STEPS or len(objs)>MAX_OBJECTS:raise ValueError('Limite de objetos ou etapas excedido')
    if not actions:raise ValueError('Estrutura de navegação desconhecida; necessário adaptar o conversor.')
    targets=[value(a,'target') for a in actions]
    result=[]; children=set(); requests={}; groups={}; assignments={}; diagnostics={}
    # Não apropriar slides já referenciados explicitamente por outros quadros.
    reserved={e.get('value') for o in objs.values() if kind(o)=='zSmartObject' for e in o.findall('.//xField[@name="contentChildren"]//xRef')}
    reserved.update(t for t in targets if t in objs and kind(objs[t])=='zSlide')
    inferred={}

    for pos,action in enumerate(actions,1):
        if action.get('name')!='zoomToObject':raise ValueError(f'Ação não suportada na etapa {pos}: {action.get("name")}')
        ident=targets[pos-1]; o=objs.get(ident)
        if o is None:raise ValueError(f'Objeto não encontrado: {ident}')
        object_id=ident; embedded=[]; frame_recovery=None
        if kind(o)=='zSmartObject':
            refs=[e.get('value') for e in o.findall('.//xField[@name="contentChildren"]//xRef')]
            if not refs:
                if ident not in inferred:
                    inferred[ident]=recover_empty_frame(o,objs,reserved,pos)
                    reserved.add(inferred[ident][0])
                recovered,error=inferred[ident]
                refs=[recovered]
                frame_recovery={'method':'unique_spatial_match','object_id':recovered,'max_relative_error':error}
                print(f'INFO: etapa {pos}: referência vazia recuperada por geometria ({recovered}, erro {error:.5f}).',flush=True)
            children.update(refs)
            if any(j not in objs for j in refs):raise ValueError(f'Etapa {pos}: referência não encontrada.')
            if len(refs)==1:object_id=refs[0]
            else:
                slides=[j for j in refs if kind(objs[j])=='zSlide']
                videos=[j for j in refs if kind(objs[j])=='zVideo']
                # Preserva o slide e o vídeo como etapas separadas somente se o percurso
                # original visitar o vídeo imediatamente após o quadro.
                if len(slides)!=1 or len(videos)!=1 or len(refs)!=2 or targets[pos:pos+1]!=videos:
                    raise ValueError(f'Etapa {pos}: quadro composto não suportado; requer composição específica.')
                object_id=slides[0];embedded=videos
                print(f'INFO: etapa {pos}: slide e vídeo; vídeo preservado na etapa seguinte.',flush=True)
            o=objs[object_id]
        children.add(ident)
        k=kind(o); entry=dict(id=ident,object_id=object_id,title=f'Slide {pos}',score=None,path_step=pos)
        if embedded:entry['embedded_video_ids']=embedded
        if frame_recovery:entry['frame_recovery']=frame_recovery
        if k=='zSlide':
            pdf=o.find('.//xField[@name="noBackgroundPdfAsset"]/xRecord')
            if pdf is None:raise ValueError(f'Etapa {pos}: slide sem metadados PDF.')
            asset=value(pdf,'onlineAssetId');page=int(value(pdf,'pageNumber','1'));w=float(value(pdf,'width'));h=float(value(pdf,'height'))
            if w<=0 or h<=0:raise ValueError(f'Etapa {pos}: dimensões inválidas.')
            candidates=[p for p in swfs if p.name.startswith(asset+'-') and p.name.endswith(f'_page_{page}.swf')]
            override=overrides.get(ident,overrides.get(object_id))
            exact=exact_swf(root,o) if override is None else None
            if exact is not None:
                # A valid portable asset key is stronger than geometric similarity.
                # Repeated occurrences of the same asset may intentionally reuse it.
                if object_id in requests:raise ValueError(f'Correções conflitantes: {object_id}')
                assignments[object_id]=(exact,None,'portable_crc64')
                diagnostics[object_id]={'needs_review':False,'global_margin':None,'alternative':None,'alternative_assignment':None}
                entry['type']='swf'
                result.append(entry)
                continue
            if object_id in assignments:raise ValueError(f'Correções conflitantes: {object_id}')
            ranks=[]
            for p in candidates:
                if p not in cache:cache[p]=bounds(p)
                W,H=cache[p];ranks.append((math.hypot((W-w)/w,(H-h)/h),p))
            ranks.sort()
            override=overrides.get(ident,overrides.get(object_id))
            if override is not None:
                chosen=root/'swfs'/Path(override).name
                if chosen not in candidates:raise ValueError(f'Etapa {pos}: SWF de correção não pertence ao conjunto esperado: {chosen.name}')
                ranks=[(next(s for s,p in ranks if p==chosen),chosen)]
            if object_id in requests and requests[object_id]['ranks']!=ranks:raise ValueError(f'Correções conflitantes: {object_id}')
            requests[object_id]=dict(ranks=ranks,manual=override is not None,pos=pos)
            groups.setdefault((asset,page),set()).add(object_id)
            entry['type']='swf'
        elif k=='zVideo':
            p=by_url(root,o,'videos');entry.update(type='video',source=p,title=Path(value(o,'assetSourceFilename',p.name)).stem)
        elif k=='zImage':entry.update(type='image',source=by_url(root,o,'images'))
        else:raise ValueError(f'Etapa {pos}: objeto {k} não suportado.')
        result.append(entry)
    exact_paths={p for p,_,_ in assignments.values()}
    from functools import lru_cache
    for key,ids in groups.items():
        ids=sorted(ids); paths=sorted({p for j in ids for _,p in requests[j]['ranks'] if p not in exact_paths}); index={p:i for i,p in enumerate(paths)}
        if len(paths)>20:raise ValueError(f'Grupo {key} grande demais; necessita mapeamento específico.')
        opts=[[(s,index[p]) for s,p in requests[j]['ranks'] if p in index and (s<=.12 or requests[j]['manual'])] for j in ids]
        # Retém as duas melhores atribuições completas sem duplicar mídias.
        states=0
        def count_state():
            nonlocal states
            states+=1
            if states>MAX_ASSIGNMENT_STATES:raise ValueError('Limite de busca geométrica excedido; use mapeamento específico')
        @lru_cache(None)
        def solve(i,mask):
            count_state()
            if i==len(ids):return [(0.,())]
            out=[]
            for s,k in opts[i]:
                if mask&(1<<k):continue
                for total,seq in solve(i+1,mask|(1<<k)):
                    out.append((s+total,(k,)+seq))
            return sorted(out)[:2]
        best=solve(0,0)
        if not best:
            detail=' | '.join(f"etapa {requests[j]['pos']} objeto {j}: "+', '.join(f'{p.name} ({s:.3f})' for s,p in requests[j]['ranks']) for j in ids)
            raise ValueError(f'Não existe atribuição completa dentro da tolerância (asset/página {key}). {detail}')
        # Calcula, para cada objeto, a melhor atribuição que alteraria sua escolha.
        # Isso identifica todas as páginas realmente incertas, não apenas as que
        # mudam na segunda melhor solução global.
        def alternative_for(target_index, forbidden):
            @lru_cache(None)
            def alt(i,mask):
                count_state()
                if i==len(ids):return (0.,())
                options=[]
                for score,k in opts[i]:
                    if mask&(1<<k) or (i==target_index and k==forbidden):continue
                    tail=alt(i+1,mask|(1<<k))
                    if tail is not None:options.append((score+tail[0],(k,)+tail[1]))
                return min(options) if options else None
            return alt(0,0)
        for i,(j,k) in enumerate(zip(ids,best[0][1])):
            p=paths[k];score=next(s for s,q in requests[j]['ranks'] if q==p)
            alt=alternative_for(i,k) if len(opts[i])>1 else None
            margin=max(0.,alt[0]-best[0][0]) if alt is not None else None
            uncertain=margin is not None and margin<.012
            if uncertain:
                msg=f"Etapa {requests[j]['pos']}: associação automática incerta (margem {margin:.5f}); confira o slide no original."
                if strict:raise ValueError(msg+' Use o modo padrão para converter com aviso.')
                print('AVISO: '+msg,flush=True)
            assignments[j]=(p,score,'manual' if requests[j]['manual'] else 'global_geometry')
            diagnostics[j]={'needs_review':uncertain,'global_margin':margin,'alternative':paths[alt[1][i]].name if alt is not None else None,'alternative_assignment':{obj:paths[idx].name for obj,idx in zip(ids,alt[1])} if uncertain else None}
    for e in result:
        if e['type']=='swf':
            e['source'],e['score'],e['match_method']=assignments[e['object_id']]
            e['match_diagnostics']=diagnostics[e['object_id']]
    return xml,objs,children,result


def alternative_overrides(steps, pages, no_cover):
    """Seleciona a melhor atribuição alternativa do grupo para cada página pedida."""
    chosen={}
    for page in pages:
        i=page-(1 if no_cover else 2)
        if not 0<=i<len(steps):raise ValueError(f'Página {page} fora do percurso (ou é a capa).')
        alt=steps[i].get('match_diagnostics',{}).get('alternative_assignment')
        if not alt:raise ValueError(f'Página {page} não tem alternativa ambígua registrada.')
        for obj,name in alt.items():
            if obj in chosen and chosen[obj]!=name:
                raise ValueError('Alternativas conflitantes para um mesmo grupo; escolha apenas uma página do grupo.')
            chosen[obj]=name
    return chosen


def font(size,bold=False):
    for name in ('DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf', 'LiberationSans-Bold.ttf' if bold else 'LiberationSans-Regular.ttf'):
        try:return ImageFont.truetype(name,size)
        except OSError:pass
    return ImageFont.load_default(size=size)


def fit_text(draw,text,box,fontsize,bold=False,fill='black'):
    x,y,w,h=box
    for sz in range(fontsize,11,-2):
        f=font(sz,bold); lines=[]
        for para in text.splitlines():
            row=''
            for word in para.split():
                candidate=(row+' '+word).strip()
                if draw.textlength(candidate,font=f)>w and row:lines.append(row);row=word
                else:row=candidate
            if row:lines.append(row)
        s='\n'.join(lines); b=draw.multiline_textbbox((0,0),s,font=f,spacing=8,align='center')
        if b[2]-b[0]<=w and b[3]-b[1]<=h:
            draw.multiline_text((x+w/2,y+h/2),s,font=f,fill=fill,anchor='mm',spacing=8,align='center');return
    raise ValueError('Texto da capa não cabe; use --sem-capa para omitir a capa simplificada.')


@measured("cover")
def cover(root,xml,objs,children,title,path):
    # Capa simplificada: imagem de fundo, título, textos e imagens fora do percurso.
    im=Image.new('RGB',(1920,1080),'white'); d=ImageDraw.Draw(im); bg=xml.find('.//backgroundImage'); left=0
    if bg is not None:
        try:
            p=by_url(root,bg,'images')
            with open_bitmap(p, REFERENCE_IMAGE_FORMATS) as source_image:
                im.paste(contained_panel(source_image,(1080,1080)),(0,0));left=1080
        except ValueError: print('AVISO: imagem de fundo não encontrada.',file=sys.stderr)
    extras=[]; logos=[]
    for ident,o in objs.items():
        if ident in children:continue
        if kind(o)=='zRichText':
            lines=[]
            for para in o.findall('.//xRecord[@type="paragraph"]'):
                lines.append(''.join(e.get('value','') for e in para.findall('.//xRecord[@type="span"]/xField[@name="text"]/xString')).strip())
            if any(lines):extras.append('\n'.join(x for x in lines if x))
        elif kind(o)=='zImage':logos.append(by_url(root,o,'images'))
        elif kind(o) not in ('zSmartObject','zVideo'): print(f'AVISO: objeto fora do percurso não reproduzido: {kind(o)} {ident}',file=sys.stderr)
    w=1920-left;top=40
    if logos:
        height=min(300,200*len(logos)); slot=w//len(logos)
        for i,p in enumerate(logos):
            with open_bitmap(p, REFERENCE_IMAGE_FORMATS) as source_image:
                logo=ImageOps.contain(source_image.convert('RGB'),(max(1,slot-30),height));im.paste(logo,(left+i*slot+(slot-logo.width)//2,top+(height-logo.height)//2))
        top+=height+20
    norm=lambda s:re.sub(r'\W','',s.lower())
    extras=[t for t in extras if norm(t) not in norm(title)]
    fit_text(d,title,(left+35,top,w-70,360),72,True,'#b52c2c')
    if extras:fit_text(d,'\n'.join(extras),(left+35,top+380,w-70,max(100,1050-top-380)),36)
    im.save(path)


@measured("encode_image")
def data_uri(p,mime):return 'data:'+mime+';base64,'+base64.b64encode(p.read_bytes()).decode('ascii')



@measured("input_fingerprint")
def input_fingerprint(source, root):
    if source.is_file() and source.suffix.lower() in ('.exe','.7z'):
        return sha256_file(source), 'archive_bytes'
    # For an unpacked presentation, bind the fingerprint to its input assets.
    paths=[root/'prezi.xml',root/'prezi.json']
    for folder in ('images','swfs','videos','audio','audios','mediaAssets'):
        paths.extend(p for p in (root/folder).rglob('*') if p.is_file())
    h=hashlib.sha256()
    for p in sorted(set(paths)):
        if p.is_file() and p.resolve().is_relative_to(root.resolve()):
            h.update(p.relative_to(root).as_posix().encode('utf-8')+b'\0'+bytes.fromhex(sha256_file(p)))
    return h.hexdigest(), 'unpacked_assets'


def same_input(output, digest):
    try:
        return json.loads(output.with_suffix('.relatorio.json').read_text(encoding='utf-8')).get('source_sha256')==digest
    except (OSError,ValueError,AttributeError):return False


def choose_output(source, label, digest, explicit=None):
    if explicit is not None:
        targets=[explicit]+[explicit.with_suffix(ext) for ext in ('.html','.pdf','.relatorio.json','.videos.zip','.pdf.tmp')]
        targets += [explicit.parent/folder for folder in ('Vídeos','Áudios')]
        if explicit.parent.is_symlink() or any(p.exists() or p.is_symlink() for p in targets):
            raise ValueError('Destino explícito ocupado ou inseguro; escolha outro caminho.')
        return explicit
    base=source.parent/label
    for idx in range(1000):
        dest=base if idx==0 else base.with_name(f'{label} [{digest[:12]}'+(f'-{idx}' if idx>1 else '')+']')
        out=dest/(dest.name+'.html')
        if not dest.is_symlink() and (not dest.exists() or (dest.is_dir() and not any(dest.iterdir()))):
            if idx:print(f'INFO: destino anterior ocupado por outra origem ou versão sem SHA-256; preservado: {base}',flush=True)
            return out
    raise ValueError('Não foi possível escolher pasta de destino sem colisão.')

def convert(source, output, overrides, no_cover, links=None, export_videos=False, folder_name=None, with_audio=False, strict=False, alternate_pages=(), *, formats=None):
    # A CLI tradicional conserva todos os formatos; a GUI seleciona exportadores.
    formats = {'html','pdf','video','audio','json'} if formats is None else set(formats)
    if not formats or not formats <= {'html','pdf','video','audio','json'}: raise ValueError('Formatos de saída inválidos.')
    need_html = 'html' in formats; need_pdf = 'pdf' in formats
    visual = need_html or need_pdf
    with_audio = with_audio and 'audio' in formats
    with tempfile.TemporaryDirectory(prefix='prezi-converter-') as tmp:
        temp=Path(tmp); root=extract(source,temp) if source.is_file() and source.suffix.lower() in ('.exe','.7z') else source.parent if source.is_file() and source.name=='prezi.xml' else source
        with span('validate_tree'):
            validate_tree(root)
        if not (root/'prezi.xml').is_file():raise ValueError('Informe um EXE, um 7z ou a pasta que contém prezi.xml e suas mídias.')
        title=source.stem
        if (root/'prezi.json').exists():title=json.loads((root/'prezi.json').read_text(encoding='utf-8')).get('title') or title
        label = safe_name(folder_name) if folder_name else presentation_name(title, source.stem)
        digest, fingerprint_kind = input_fingerprint(source,root)
        output = choose_output(source,label,digest,output)
        if with_audio and not shutil.which('ffmpeg'):
            raise ValueError('Para --audio-dos-videos, instale ffmpeg (sudo pacman -S --needed ffmpeg).')
        if output.resolve() == source.resolve(): raise ValueError('Saída não pode substituir a entrada.')
        print(f'DESTINO: {output.parent}',flush=True)
        xml,objs,children,steps=plan(root,overrides,strict and not alternate_pages)
        if alternate_pages:
            selected=alternative_overrides(steps,alternate_pages,no_cover)
            print('INFO: usando alternativa solicitada para página(s) '+', '.join(map(str,alternate_pages)),flush=True)
            xml,objs,children,steps=plan(root,selected,strict)
        if need_html and (sum(step['source'].stat().st_size for step in steps if step['type']=='video')>MAX_HTML_VIDEO_BYTES or any(step['source'].stat().st_size>MAX_HTML_SINGLE_VIDEO_BYTES for step in steps if step['type']=='video')):
            raise ValueError('Limite de vídeos incorporados ao HTML excedido; exporte vídeos separadamente')
        items=[]; report=[]; zip_entries=[]; poster_cache={}; poster_bytes=0; rendered_bytes=0
        if not no_cover:
            report.append(dict(type='cover',title=title,page=1))
            if visual:
                p=temp/'cover.png';cover(root,xml,objs,children,title,p)
                items.append(dict(type='image',title=title,path=p))
                rendered_bytes+=p.stat().st_size
        jobs=[(str(s['source']),str(temp/f'{i}.png')) for i,s in enumerate(steps,1) if visual and s['type']=='swf']
        workers=worker_count(len(jobs))
        count('render_workers_selected',workers)
        if jobs: print(f'INFO: limite efetivo SWF: {workers} trabalhador(es).',flush=True)
        parallel_rendered=workers>1
        if parallel_rendered:
            print(f'INFO: rasterização SWF com {workers} trabalhadores.',flush=True)
            render_parallel(jobs,workers,MAX_RENDERED_BYTES-rendered_bytes)
        for i,s in enumerate(steps,1):
            p=s['source']; print(f'[{i}/{len(steps)}] {p.name}',flush=True)
            page=i+(0 if no_cover else 1)
            entry={**s,'source':p.name,'page':page}
            if s['type']=='video':
                if p.suffix.lower()!='.mp4':raise ValueError(f'Vídeo não MP4: {p.name}')
                if visual:
                    if p not in poster_cache:
                        poster_cache[p]=video_poster(p)
                        poster_bytes+=len(poster_cache[p][0])
                        if poster_bytes>MAX_POSTER_CACHE_BYTES:raise ValueError('Limite de miniaturas em memória excedido')
                    poster, method=poster_cache[p]; entry['poster_method']=method
                    item=dict(type='video',title=s['title'],poster=poster)
                    # PDF só precisa da miniatura; não lê nem codifica o MP4 inteiro.
                    if need_html:
                        item['path']=p
                    items.append(item)
                if export_videos:
                    safe=re.sub(r'[^\w .-]+','_',s['title']).strip(' .')[:120] or 'video'
                    zip_entries.append((p,f'{page:02d} - {safe}.mp4'))
            elif visual:
                png=temp/f'{i}.png'
                if s['type']=='swf':
                    if not parallel_rendered:render(p,str(png))
                else:
                    with open_bitmap(p, REFERENCE_IMAGE_FORMATS) as source_image:
                        im=ImageOps.contain(source_image.convert('RGB'),(1920,1080)); canvas=Image.new('RGB',(1920,1080),'white');canvas.paste(im,((1920-im.width)//2,(1080-im.height)//2));canvas.save(png)
                # Reutiliza PNG RGB; se CairoSVG produzir transparência,
                # conserva a semântica RGB histórica dos exportadores.
                with span("verify_slide_png"):
                    with open_bitmap(png, GENERATED_PNG_FORMATS) as check:
                        if check.mode != 'RGB':
                            # RGBA opaco também é equivalente à antiga saída RGB.
                            if check.mode != 'RGBA' or check.getchannel('A').getextrema() != (255,255):
                                rgb=check.convert('RGB')
                                rgb.save(png,format='PNG',compress_level=6)
                                rgb.close()
                items.append(dict(type='image',title=s['title'],path=png))
                rendered_bytes+=png.stat().st_size
                if rendered_bytes>MAX_RENDERED_BYTES:raise ValueError('Limite de imagens rasterizadas excedido')
            report.append(entry)
        count('navigation_steps', len(steps))
        count('rendered_image_bytes', rendered_bytes)
        count('poster_cache_bytes', poster_bytes)
        count('input_bytes', source.stat().st_size if source.is_file() else 0)
        if not steps:raise ValueError('Nenhum slide recuperado.')
        output.parent.mkdir(parents=True,exist_ok=True)
        pdf=None
        if need_pdf:
            pdf=export_pdf(items,output,title,links or {},report,fit_text,False,
                           external_video_available=need_html or 'video' in formats or export_videos)
        if need_html:
            template=Path(__file__).with_name('template.html').read_text(encoding='utf-8')
            export_html(items,output,title,template)
        if export_videos:
            with span("export_video_zip"):
                with ZipFile(output.with_suffix('.videos.zip'),'w',compression=ZIP_STORED) as z:
                    for path,name in zip_entries:z.write(path,name)
        asset_names={}
        outside=[]
        for ident,o in objs.items():
            k=kind(o)
            if k=='zVideo':
                try:
                    source_file=by_url(root,o,'videos')
                    asset_names[source_file.resolve()]=Path(value(o,'assetSourceFilename',source_file.name)).stem
                except ValueError:source_file=None
            else:source_file=None
            if ident not in children and k not in ('zImage','zRichText'):
                rec={'object_id':ident,'type':k,'in_navigation':False}
                if k=='zSmartObject':rec['references']=[e.get('value') for e in o.findall('.//xField[@name="contentChildren"]//xRef')]
                if source_file is not None:rec['source']=source_file.relative_to(root).as_posix()
                outside.append(rec)
        media, warnings = export_media(root, output.parent, steps, report, with_audio, asset_names, formats=formats)
        originals={alias:m for m in media if m['original'] for alias in m.get('sources',[m['source']])}
        for rec in outside:
            if rec['type']=='zVideo':
                m=originals.get(rec.get('source'))
                if m:
                    rec.update(media_file=m['file'],pages=m['pages'],status='duplicate_or_shared_in_path' if m['pages'] else ('exported_outside_path' if m['exported'] else 'inventoried_outside_path'))
                else:
                    rec['status']='missing_media';warnings.append(f"Vídeo fora do percurso não encontrado: {rec['object_id']}")
            elif rec['type']=='zSmartObject':
                rec['status']='not_in_navigation'
            else:rec['status']='not_rendered'
        if outside:print(f'INFO: {len(outside)} objetos fora do percurso registrados no JSON; não foram acrescentados à sequência.',flush=True)
        auto_map={s['object_id']:s['source'].name for s in steps if s['type']=='swf'}
        review_pages=[{'page':i+(0 if no_cover else 1),'path_step':s['path_step'],'object_id':s['object_id'],'chosen':s['source'].name,**s['match_diagnostics']} for i,s in enumerate(steps,1) if s.get('match_diagnostics',{}).get('needs_review')]
        warnings.extend(f"Conferir visualmente página {r['page']}: associação geométrica próxima de outra solução." for r in review_pages)
        output.with_suffix('.relatorio.json').write_text(json.dumps({'title':title,'folder':output.parent.name,'source_sha256':digest,'source_fingerprint_kind':fingerprint_kind,'steps':report,'version':'0.3.2','mapping_version':'0.2.5','automatic_map':auto_map,'user_alternative_pages':list(alternate_pages),'review_pages':review_pages,'recovered_frames':[{'page':i+(0 if no_cover else 1),'path_step':s['path_step'],**s['frame_recovery']} for i,s in enumerate(steps,1) if 'frame_recovery' in s],'mapping_status':'needs_review' if review_pages else 'matched','mapping_counts':{method:sum(s.get('match_method')==method for s in steps) for method in ('portable_crc64','global_geometry','manual')},'outputs':{'html':output.name if need_html else None,'pdf':pdf.name if pdf else None,'videos_zip':output.with_suffix('.videos.zip').name if export_videos else None},'media':media,'outside_path_objects':outside,'media_counts':{'videos':sum(m['type']=='video' for m in media),'original_audio':sum(m['type']=='audio' and m['original'] for m in media),'derived_audio':sum(m['type']=='audio' and not m['original'] for m in media)},'warnings':warnings,'note':'Capa simplificada; a associação por CRC-64 corresponde ao nome do recurso portátil; associações geométricas de contingência devem ser verificadas visualmente. PDF sem reprodução interna de vídeo. Áudios avulsos são extraídos; não há reprodução de áudio de fundo no HTML.'},ensure_ascii=False,indent=2),encoding='utf-8')
        if review_pages: print('ATENÇÃO: conferir páginas '+', '.join(str(r['page']) for r in review_pages)+' no original; veja review_pages no JSON.',flush=True)
        print(f'OK: {output.parent} — {len(report)} etapas; HTML: {output if need_html else None}; PDF: {pdf}; relatório: {output.with_suffix(".relatorio.json")}',flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('entrada',type=Path);p.add_argument('-o','--saida',type=Path);p.add_argument('--mapa',type=Path,help='JSON objeto_ID -> nome SWF para corrigir associações');p.add_argument('--sem-capa',action='store_true');p.add_argument('--links-videos',type=Path,help='JSON página do PDF -> URL HTTPS do vídeo');p.add_argument('--extrair-videos',action='store_true',help='Também exportar ZIP com MP4 do percurso');p.add_argument('--nome-pasta',help='Nome personalizado da pasta e dos arquivos (padrão: título interno)');p.add_argument('--audio-dos-videos',action='store_true',help='Também extrair a primeira faixa de áudio de cada vídeo em MP3 (requer ffmpeg)');p.add_argument('--revisao-estrita',action='store_true',help='Interromper se houver associação geométrica ambígua (padrão: converter e avisar)');p.add_argument('--usar-alternativa',type=int,action='append',default=[],metavar='PAGINA',help='Usar outra atribuição para a página ambígua do HTML/PDF; repetível para grupos distintos');a=p.parse_args()
    src=a.entrada.expanduser().resolve(); out=a.saida.expanduser().absolute() if a.saida else None
    if not src.exists():p.error('Entrada não existe')
    if out is not None and (out.suffix.lower()!='.html' or out==src):p.error('Saída deve ser um arquivo .html distinto da entrada')
    if out is not None and a.nome_pasta: p.error('Use --saida ou --nome-pasta, não ambos.')
    if a.mapa and a.usar_alternativa:p.error('Use --mapa ou --usar-alternativa, não ambos.')
    try:convert(src,out,json.loads(a.mapa.read_text()) if a.mapa else {},a.sem_capa,read_links(a.links_videos),a.extrair_videos,a.nome_pasta,a.audio_dos_videos,a.revisao_estrita,a.usar_alternativa)
    except Exception as e:print(f'ERRO: {e}',file=sys.stderr);return 1
    return 0
if __name__=='__main__':sys.exit(main())
