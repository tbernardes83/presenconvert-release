"""Instrumentação opcional por processo; nenhum arquivo no uso normal."""
import os
import json
import time
import resource
from contextlib import contextmanager
from functools import wraps
from pathlib import Path

_ACTIVE = None
BUILD = "1.0.0-rc.6"


class Profile:
    def __init__(self):
        self.stages = {}
        self.stack = []
        self.counters = {}

    @contextmanager
    def span(self, name):
        frame = [time.perf_counter_ns(), 0]
        self.stack.append(frame)
        try:
            yield
        finally:
            elapsed = time.perf_counter_ns() - frame[0]
            self.stack.pop()
            if self.stack:
                self.stack[-1][1] += elapsed
            stage = self.stages.setdefault(name, {"calls": 0, "inclusive_ns": 0, "exclusive_ns": 0})
            stage["calls"] += 1
            stage["inclusive_ns"] += elapsed
            stage["exclusive_ns"] += max(0, elapsed - frame[1])

    def count(self, name, amount):
        self.counters[name] = self.counters.get(name, 0) + amount


@contextmanager
def span(name):
    active = _ACTIVE
    if active is None:
        yield
    else:
        with active.span(name):
            yield


def measured(name):
    def decorate(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if _ACTIVE is None:
                return fn(*args, **kwargs)
            with _ACTIVE.span(name):
                return fn(*args, **kwargs)
        return wrapper
    return decorate


def count(name, amount):
    if _ACTIVE is not None:
        _ACTIVE.count(name, amount)


def _usage():
    own = resource.getrusage(resource.RUSAGE_SELF)
    child = resource.getrusage(resource.RUSAGE_CHILDREN)
    return {
        "self_user_s": own.ru_utime, "self_system_s": own.ru_stime,
        "children_user_s": child.ru_utime, "children_system_s": child.ru_stime,
        "self_peak_rss_kib": own.ru_maxrss,
        "children_peak_rss_kib": child.ru_maxrss,
    }


def run_profiled(fn):
    """PREZI_PROFILE_PATH deve indicar um novo arquivo, em pasta existente."""
    global _ACTIVE
    target = os.environ.get("PREZI_PROFILE_PATH")
    if not target:
        return fn()
    if _ACTIVE is not None:
        raise RuntimeError("Sessão de perfil já ativa")
    # Reserva antes da conversão; não sobrescreve nenhum arquivo.
    fd = os.open(Path(target), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    profile = Profile()
    _ACTIVE = profile
    start = time.perf_counter_ns()
    before = _usage()
    rc = None
    try:
        with profile.span("worker"):
            rc = fn()
        return rc
    finally:
        elapsed = time.perf_counter_ns() - start
        after = _usage()
        _ACTIVE = None
        metrics = {
            "schema": 1, "build": BUILD,
            "status": "ok" if rc in (None, 0) and rc is not None else "failed",
            "returncode": rc, "wall_ns": elapsed,
            "cpu": {k: after[k] - before[k] for k in after if k.endswith("_s")},
            "rss": {k: after[k] for k in after if k.endswith("_kib")},
            "stages": profile.stages, "counters": profile.counters,
        }
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(metrics, stream, indent=2)
            stream.write("\n")
