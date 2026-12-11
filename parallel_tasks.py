"""Concorrência limitada; processamento sequencial continua disponível."""
import os
import sys
import signal
import multiprocessing as mp
from pathlib import Path
from prezi_profile import span, count


def available_memory():
    values = []
    try:
        for line in Path('/proc/meminfo').read_text().splitlines():
            if line.startswith('MemAvailable:'):
                values.append(int(line.split()[1])*1024)
                break
    except (OSError, ValueError, IndexError):
        pass
    # cgroup v2: política conservadora, considera limite adicional se legível.
    try:
        cg = next(line.split(':',2)[2] for line in Path('/proc/self/cgroup').read_text().splitlines()
                  if line.startswith('0::'))
        root = Path('/sys/fs/cgroup')
        p = root / cg.lstrip('/')
        if not p.is_dir():
            p = root
        while p.is_relative_to(root):
            maximum = (p/'memory.max').read_text().strip()
            if maximum != 'max':
                usage=int((p/'memory.current').read_text())
                try:
                    stats=dict(line.split() for line in (p/'memory.stat').read_text().splitlines())
                    reclaimable=max(0,int(stats.get('inactive_file',0))-int(stats.get('file_dirty',0))-int(stats.get('file_writeback',0)))
                except (OSError,ValueError):
                    reclaimable=0
                values.append(max(0,int(maximum)-usage+reclaimable//2))
            if p == root:
                break
            p = p.parent
    except (OSError, ValueError, StopIteration):
        pass
    return min(values) if values else None


def cpu_capacity():
    try:
        cpus = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        cpus = os.cpu_count() or 1
    try:
        cg=next(line.split(':',2)[2] for line in Path('/proc/self/cgroup').read_text().splitlines() if line.startswith('0::'))
        root=Path('/sys/fs/cgroup')
        p=root/cg.lstrip('/')
        if not p.is_dir():
            p=root
        while p.is_relative_to(root):
            quota,period=(p/'cpu.max').read_text().split()
            if quota!='max':
                cpus=min(cpus,max(1,int(quota)//int(period)))
            if p==root:
                break
            p=p.parent
    except (OSError,ValueError,StopIteration):
        pass
    return cpus


PROFILES = ('auto','1','2','4')


def total_memory():
    try:
        for line in Path('/proc/meminfo').read_text().splitlines():
            if line.startswith('MemTotal:'):
                return int(line.split()[1])*1024
    except (OSError,ValueError,IndexError):
        pass
    return None


def available_profiles(frozen=False):
    return PROFILES[:-1] if frozen else PROFILES


def select_workers(setting, tasks, cpus, memory, frozen=False):
    if setting not in PROFILES:
        raise ValueError('PREZI_WORKERS deve ser auto, 1, 2 ou 4')
    # Reserva empírica conservadora, não limite de RAM imposto pelo SO.
    cap = max(1,(memory-512*1024**2)//(384*1024**2)) if memory is not None else 1
    requested = 4 if setting == 'auto' else int(setting)
    ceiling = min(requested,max(1,cpus),cap)
    if frozen:
        # Four workers have not been validated in the frozen distribution.
        ceiling = min(ceiling, 2)
    # Seleção entre as configurações efetivamente avaliadas.
    limit = 4 if ceiling>=4 else 2 if ceiling>=2 else 1
    return min(limit,max(1,tasks))


def resource_snapshot(setting='auto', tasks=4):
    cpus=cpu_capacity()
    memory=available_memory()
    frozen=bool(getattr(sys,'frozen',False))
    return dict(cpu_logical=os.cpu_count() or 1,cpu_available=cpus,
                total_memory=total_memory(),available_memory=memory,
                recommended=select_workers('auto',tasks,cpus,memory,frozen),
                selected=select_workers(setting,tasks,cpus,memory,frozen),
                frozen=frozen)


def worker_count(tasks):
    return resource_snapshot(os.environ.get('PREZI_WORKERS','auto'),tasks)['selected']


def _render_init():
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    os.environ.pop('PREZI_PROFILE_PATH',None)


def _render_job(job):
    from render_swf import render
    source, output = job
    render(source,output)
    return Path(output).stat().st_size


def render_parallel(jobs, workers, max_bytes):
    """Janela limitada; mantém ordem, encerra processos em exceções."""
    if workers < 2:
        raise ValueError('render_parallel requer ao menos dois trabalhadores')
    total = 0
    with span('render_swf_parallel'):
        pool = mp.get_context('spawn').Pool(workers, initializer=_render_init)
        try:
            for offset in range(0,len(jobs),workers):
                batch = jobs[offset:offset+workers]
                results = [pool.apply_async(_render_job,(job,)) for job in batch]
                for result in results:
                    # Tempo limite por tarefa; não altera limites de entrada.
                    total += result.get(timeout=180)
                    if total > max_bytes:
                        raise ValueError('Limite de imagens rasterizadas excedido')
            pool.close()
            pool.join()
        except BaseException:
            pool.terminate()
            pool.join()
            raise
    count('parallel_rendered_slides',len(jobs))
    count('render_workers',workers)
