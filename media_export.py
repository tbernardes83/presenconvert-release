"""Organização da saída e cópia de mídias originais, sem executar o Prezi."""
from prezi_profile import measured, span, count
import hashlib, re, shutil, subprocess, unicodedata
from pathlib import Path
from security_limits import local_media_input, MAX_MEDIA_ALLOCATION, AUDIO_TIMEOUT
from parallel_tasks import worker_count
from concurrent.futures import ThreadPoolExecutor
import threading, tempfile, time

VIDEO_EXT = {'.mp4', '.m4v', '.mov', '.webm', '.avi', '.mpeg', '.mpg', '.wmv', '.mkv', '.flv', '.3gp', '.ogv', '.ts'}
AUDIO_EXT = {'.mp3', '.m4a', '.aac', '.wav', '.ogg', '.oga', '.opus', '.flac', '.wma', '.aif', '.aiff', '.amr', '.mka', '.ac3', '.mid', '.midi'}
MEDIA_EXT = VIDEO_EXT | AUDIO_EXT


def safe_name(text, fallback='Apresentação', limit=120):
    s = unicodedata.normalize('NFC', str(text))
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', '_', s)
    s = re.sub(r'\s+', ' ', s).strip(' .')[:limit].rstrip(' .')
    if not s or s in ('.', '..'): s = fallback
    if re.fullmatch(r'(?i:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?', s): s = '_' + s
    return s


def presentation_name(title, fallback):
    # Não deduz o número do nome do EXE: ele pode indicar o mês de envio.
    match = re.match(r'^\s*viv[eê]ncia\s*(?:n[º°o.]?\s*)?0*(\d+)\s*[-–—:.]?\s*(.+?)\s*$', title, re.I)
    if not match: return safe_name(title, fallback)
    number, subject = match.groups()
    if subject.isupper():
        small = {'a','as','o','os','e','de','da','das','do','dos','em','no','na','nos','nas','com','por','para','ao','aos','à','às'}
        subject = ' '.join(word.lower() if i and word.lower() in small else word.capitalize() for i, word in enumerate(subject.split()))
    return safe_name(f'{int(number):02d} {subject}', fallback)


def inventory(root):
    return sorted(p for p in root.rglob('*') if p.is_file() and p.suffix.lower() in MEDIA_EXT and p.resolve().is_relative_to(root.resolve()))


@measured('sha256_file')
def sha256_file(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024*1024), b''):h.update(block)
    return h.hexdigest()


@measured('export_media')
def export_media(root, destination, steps, report, with_audio=False, asset_names=None, *, formats=None):
    """Exporta todos os recursos encontrados, inclusive fora da sequência de navegação.
    MP4 é copiado byte a byte; a opção com áudio extrai uma faixa MP3 por vídeo.
    """
    if with_audio and not shutil.which('ffmpeg'):
        raise ValueError('Para --audio-dos-videos, instale ffmpeg (sudo pacman -S --needed ffmpeg).')
    formats = {'video','audio'} if formats is None else set(formats)
    assets = inventory(root)
    by_source = {}
    for entry, step in zip((e for e in report if e['type'] != 'cover'), steps):
        if step['type'] == 'video':
            by_source.setdefault(step['source'].resolve(), []).append((entry, step))
    ordered = sorted(assets, key=lambda p: (by_source.get(p.resolve(), [({'page': 10**9},None)])[0][0]['page'], p.as_posix()))
    records, used = [], set()
    audio_jobs=[]
    warnings = []
    asset_names=asset_names or {}
    grouped={}
    for source in ordered:
        typ='video' if source.suffix.lower() in VIDEO_EXT else 'audio'
        digest=sha256_file(source)
        grouped.setdefault((typ,source.suffix.lower(),digest),[]).append(source)
    for (typ,extension,digest),aliases in grouped.items():
        source=aliases[0]
        pages=sorted((pair for p in aliases for pair in by_source.get(p.resolve(),[])),key=lambda pair:pair[0]['page'])
        typ = 'video' if source.suffix.lower() in VIDEO_EXT else 'audio'
        folder = 'Vídeos' if typ == 'video' else 'Áudios'
        name = (f"{pages[0][0]['page']:02d} - " if pages else '') + safe_name(pages[0][1]['title'] if pages else asset_names.get(source.resolve(),source.stem), 'mídia')
        rel = Path(folder) / (name + source.suffix.lower())
        n = 2
        while rel.as_posix().casefold() in used:
            rel = Path(folder) / f'{name} ({n}){source.suffix.lower()}'; n += 1
        used.add(rel.as_posix().casefold())
        target = destination / rel
        exported = typ in formats
        if exported: target.parent.mkdir(parents=True, exist_ok=True)
        # Evita escrever por um link simbólico que redirecione para fora da pasta.
        if not target.resolve().is_relative_to(destination.resolve()): raise ValueError(f'Destino de mídia inseguro: {target}')
        if exported:
            with span('copy_original_media'):
                shutil.copy2(source, target)
            count('copied_media_bytes', source.stat().st_size)
        rec = {'type': typ, 'source': source.relative_to(root).as_posix(), 'file': rel.as_posix(), 'bytes': source.stat().st_size, 'exported':exported, 'pages': [e['page'] for e,_ in pages], 'original': True, 'sha256':digest, 'sources':[p.relative_to(root).as_posix() for p in aliases]}
        records.append(rec)
        if len(aliases)>1:print(f'INFO: {len(aliases)} mídias idênticas agrupadas em {rel}.',flush=True)
        for entry, _ in pages:
            entry['media_file'] = rel.as_posix()
            if 'pdf_video' in entry: entry['pdf_video']['mp4_filename'] = rel.name
        if exported: print(f'MÍDIA: {rel}', flush=True)
        if with_audio and typ == 'video' and 'audio' in formats:
            rel_audio = Path('Áudios') / f'{name} (áudio do vídeo).mp3'
            n=2
            while rel_audio.as_posix().casefold() in used:
                rel_audio = Path('Áudios') / f'{name} (áudio do vídeo {n}).mp3'; n+=1
            used.add(rel_audio.as_posix().casefold())
            audio = destination / rel_audio
            audio.parent.mkdir(parents=True, exist_ok=True)
            if not audio.resolve().is_relative_to(destination.resolve()): raise ValueError(f'Destino de áudio inseguro: {audio}')
            audio_jobs.append((len(records),source,audio,rel,rel_audio,rec))
    workers=worker_count(len(audio_jobs))
    count('audio_workers_selected',workers)
    if audio_jobs: print(f'INFO: limite efetivo áudio: {workers} trabalhador(es).',flush=True)
    if audio_jobs:
        if workers==1:
            results=[]
            for job in audio_jobs:
                with span('encode_audio'):
                    results.append(encode_audio(job))
        else:
            print(f'INFO: extração de áudio com {workers} trabalhadores.',flush=True)
            stop=threading.Event()
            with span('encode_audio_parallel'):
                executor=ThreadPoolExecutor(max_workers=workers)
                try:
                    results=[]
                    for offset in range(0,len(audio_jobs),workers):
                        futures=[executor.submit(encode_audio,job,stop) for job in audio_jobs[offset:offset+workers]]
                        results.extend(f.result() for f in futures)
                finally:
                    stop.set()
                    executor.shutdown(wait=True,cancel_futures=True)
        # A ordem dos registros e avisos independe da ordem de conclusão.
        inserted=0
        for job,error in zip(audio_jobs,results):
            index,source,audio,rel,rel_audio,rec=job
            if error is not None:
                msg=f'Não foi possível extrair áudio de {rel}: {error}'
                warnings.append(msg); print('AVISO: '+msg,flush=True); continue
            records.insert(index+inserted,{'type':'audio','source':source.relative_to(root).as_posix(),'file':rel_audio.as_posix(),'bytes':audio.stat().st_size,'pages':rec['pages'],'original':False,'exported':True,'derived_from':rel.as_posix()})
            inserted+=1
            print(f'MÍDIA: {rel_audio}',flush=True)
    return records, warnings

def encode_audio(job,stop=None):
    _,source,audio,rel,rel_audio,rec=job
    with tempfile.TemporaryDirectory(dir=audio.parent) as tmp:
        temp=Path(tmp)/'audio.mp3'
        try:
            opts,input_path=local_media_input(source)
            args=['ffmpeg','-nostdin','-hide_banner','-loglevel','error','-max_alloc',str(MAX_MEDIA_ALLOCATION),'-y',*opts,'-i',input_path,'-map','0:a:0','-vn','-c:a','libmp3lame','-q:a','2',str(temp)]
            if stop is None:
                result=subprocess.run(args,capture_output=True,text=True,timeout=AUDIO_TIMEOUT)
                rc,stderr=result.returncode,result.stderr
            else:
                if stop.is_set():
                    return 'cancelado'
                # Poll in a bounded interval to clean up on interruption.
                with subprocess.Popen(args,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,text=True) as proc:
                    deadline=time.monotonic()+AUDIO_TIMEOUT
                    try:
                        while True:
                            if stop.is_set():
                                return 'cancelado'
                            remaining=deadline-time.monotonic()
                            if remaining<=0:
                                raise subprocess.TimeoutExpired(args,AUDIO_TIMEOUT)
                            try:
                                _,stderr=proc.communicate(timeout=min(0.25,remaining))
                                break
                            except subprocess.TimeoutExpired:
                                continue
                        rc=proc.returncode
                    finally:
                        if proc.poll() is None:
                            proc.kill()
                            proc.communicate()
            if rc or not temp.is_file():
                return stderr.strip()[:500] or 'sem faixa de áudio'
            temp.replace(audio)
            return None
        except (OSError,ValueError,subprocess.SubprocessError) as exc:
            return str(exc)[:300]
