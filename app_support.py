"""Diagnóstico e histórico local, sem rede e sem telemetria."""
from datetime import datetime, timezone
from pathlib import Path
import ctypes.util
import importlib
import json
import shutil
import sys
import os
import re
import stat
import fcntl

from prezi_profile import BUILD
VERSION = BUILD


def diagnostics():
    checks = [('Python', sys.version.split()[0], True)]
    for package in ('PIL', 'cairosvg', 'defusedxml', 'reportlab', 'PySide6', 'shapely'):
        try:
            module = importlib.import_module(package)
            checks.append((package, str(getattr(module,'__version__','disponível')), True))
        except Exception as exc:
            checks.append((package, str(exc), False))
    for name in ('archive', 'cairo'):
        path = ctypes.util.find_library(name)
        checks.append(('lib'+name, path or 'não encontrada', bool(path)))
    for name in ('ffmpeg','ffprobe'):
        path = shutil.which(name)
        checks.append((name, path or 'não encontrado (opcional; FFmpeg necessário para MP3)', bool(path)))
    return checks


def append_history(path, *, source, formats, result, status, log, seconds):
    record = dict(date=datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds'),
                  version=VERSION, source=str(source), formats=sorted(formats),
                  result=str(result) if result else None, status=status,
                  log=str(log) if log else None, seconds=round(seconds, 2))
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    fd=os.open(path,os.O_WRONLY|os.O_APPEND|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    with os.fdopen(fd,'a',encoding='utf-8') as f:
        st=os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1:
            raise OSError('Arquivo de histórico inseguro.')
        fcntl.flock(f.fileno(),fcntl.LOCK_EX)
        f.write(json.dumps(record,ensure_ascii=False)+'\n')
        f.flush()
    return record


def read_history(path, limit=200):
    from collections import deque
    path = Path(path)
    if not path.exists(): return []
    rows=deque(maxlen=limit)
    with path.open(encoding='utf-8') as f:
        for line in f:
            try:
                item=json.loads(line)
                if isinstance(item,dict): rows.append(item)
            except ValueError:
                continue
    return list(reversed(rows))


LOG_NAME = re.compile(r'\d{8}_\d{6}_\d{6}_.+\.log', re.DOTALL)


def clear_history(path):
    """Empty the complete history, preserving the inode for concurrent appenders."""
    try:
        fd=os.open(path,os.O_WRONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    except FileNotFoundError:
        return False
    try:
        st=os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1:
            raise OSError('Arquivo de histórico inseguro.')
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        os.ftruncate(fd,0)
        return True
    finally:
        os.close(fd)


def _log_directory_fd(folder):
    return os.open(folder,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)


def log_inventory(folder):
    """Only regular, single-link files matching the converter's log convention."""
    try:
        fd=_log_directory_fd(folder)
    except FileNotFoundError:
        return []
    try:
        rows=[]
        for name in sorted(os.listdir(fd),reverse=True):
            if not LOG_NAME.fullmatch(name):
                continue
            try:
                st=os.stat(name,dir_fd=fd,follow_symlinks=False)
            except FileNotFoundError:
                continue
            if stat.S_ISREG(st.st_mode) and st.st_nlink==1:
                rows.append((name,st.st_size))
        return rows
    finally:
        os.close(fd)


def clear_logs(folder):
    """Nonrecursive deletion; skip locked, linked, replaced or inaccessible files."""
    removed=0
    failures=[]
    try:
        rootfd=_log_directory_fd(folder)
    except FileNotFoundError:
        return removed,failures
    try:
        for name in sorted(os.listdir(rootfd)):
            if not LOG_NAME.fullmatch(name):
                continue
            fd=None
            try:
                original=os.stat(name,dir_fd=rootfd,follow_symlinks=False)
                if not stat.S_ISREG(original.st_mode) or original.st_nlink!=1:
                    continue
                fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=rootfd)
                st=os.fstat(fd)
                if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1:
                    continue
                if (st.st_dev,st.st_ino)!=(original.st_dev,original.st_ino):
                    continue
                fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                current=os.stat(name,dir_fd=rootfd,follow_symlinks=False)
                if (st.st_dev,st.st_ino)!=(current.st_dev,current.st_ino) or current.st_nlink!=1:
                    continue
                os.unlink(name,dir_fd=rootfd)
                removed+=1
            except FileNotFoundError:
                continue
            except OSError as exc:
                failures.append(f'{name}: {exc}')
            finally:
                if fd is not None:
                    os.close(fd)
    finally:
        os.close(rootfd)
    return removed,failures
