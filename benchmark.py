#!/usr/bin/env python3
"""Benchmark local do PresenConvert, com saída isolada e métricas JSON/CSV."""
import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import platform
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SCENARIOS = {
    "A": "html,pdf,video,audio,json",
    "B": "pdf", "C": "html", "D": "audio",
    "E": "video", "F": "json",
    "G": "html,pdf,video,audio,json",
}


def discover(inputs):
    paths = []
    for item in inputs:
        p = item.expanduser().resolve(strict=True)
        candidates = sorted(p.iterdir()) if p.is_dir() else [p]
        paths.extend(x.resolve() for x in candidates if x.is_file() and x.suffix.lower() == ".exe")
    return list(dict.fromkeys(paths))


def worker_default():
    entry = Path(__file__).with_name("portable_main.py")
    if entry.is_file():
        return [sys.executable, str(entry)]
    installed = shutil.which("presenconvert") or shutil.which("prezi-converter")
    if installed:
        return [installed]
    raise FileNotFoundError("presenconvert não encontrado")


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def inventory(folder, hashes=False):
    result = []
    for p in sorted(folder.rglob("*")):
        if p.is_file():
            item = {"file": str(p.relative_to(folder)), "bytes": p.stat().st_size}
            if hashes:
                h = hashlib.sha256()
                with p.open("rb") as stream:
                    for block in iter(lambda: stream.read(1024*1024), b""):
                        h.update(block)
                item["sha256"] = h.hexdigest()
            result.append(item)
    return result


def group_rss_kib(pgid):
    """Sample sum of RSS (shared pages can be counted multiple times)."""
    total=0
    found=False
    try:
        page=os.sysconf("SC_PAGE_SIZE")
        for p in Path("/proc").iterdir():
            if not p.name.isdecimal():
                continue
            try:
                fields=(p/"stat").read_text().rsplit(")",1)[1].split()
                if int(fields[2])==pgid:
                    total+=max(0,int(fields[21]))*page//1024
                    found=True
            except (OSError,ValueError,IndexError):
                continue
    except (OSError,ValueError):
        return None
    return total if found else None


def one_run(worker, source, scenario, repetition, folder, timeout, profile=True, keep=False, hashes=False):
    folder.mkdir()
    dest = folder / "output"
    dest.mkdir()
    metrics = folder / "profile.json"
    env = os.environ.copy()
    env.pop("PREZI_PROFILE_PATH", None)
    if profile:
        env["PREZI_PROFILE_PATH"] = str(metrics)
    command = worker + ["--worker", str(source), "--destino", str(dest), "--formatos", SCENARIOS[scenario]]
    start = time.perf_counter()
    timed_out = False
    group_peak=None
    samples=0
    with (folder / "worker.log").open("wb") as log:
        proc = subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            deadline=time.monotonic()+timeout
            while True:
                rss=group_rss_kib(proc.pid)
                if rss is not None:
                    samples+=1
                    group_peak=max(group_peak or 0,rss)
                remaining=deadline-time.monotonic()
                if remaining<=0:
                    raise subprocess.TimeoutExpired(command,timeout)
                try:
                    rc=proc.wait(timeout=min(0.25,remaining))
                    break
                except subprocess.TimeoutExpired:
                    continue
        except (subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
            timed_out = isinstance(exc, subprocess.TimeoutExpired)
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
            if not timed_out:
                raise
            rc = 124
    wall = time.perf_counter() - start
    try:
        data = json.loads(metrics.read_text()) if metrics.is_file() and metrics.stat().st_size else {}
    except (OSError, ValueError):
        data = {}
    files = inventory(dest, hashes)
    logtext = (folder / "worker.log").read_text(encoding="utf-8", errors="replace")
    warnings = sum(1 for l in logtext.splitlines() if l.startswith("REVISÃO:"))
    ok = rc == 0 and bool(files) and (not profile or data.get("status") == "ok")
    row = {"source": source.name, "source_bytes": source.stat().st_size,
           "scenario": scenario, "repetition": repetition, "wall_s": wall, "ok": ok,
           "returncode": rc, "timeout": timed_out, "warnings": warnings,
           "output_bytes": sum(x["bytes"] for x in files), "output_files": len(files),
           "run_dir": folder.name, "rss": {**data.get("rss", {}),
              "group_rss_sampled_peak_kib":group_peak, "group_rss_samples":samples}, "cpu": data.get("cpu", {}),
           "stages": data.get("stages", {}), "counters": data.get("counters", {})}
    write_json(folder / "inventory.json", files)
    write_json(folder / "result.json", row)
    if not keep and ok:
        shutil.rmtree(dest)
    return row


def summarize(rows):
    groups = {}
    for r in rows:
        if r["scenario"] != "G":
            groups.setdefault((r["scenario"], r["source"]), []).append(r)
    # G measures sum of sequential worker wall times per repetition.
    batch = {}
    for r in rows:
        if r["scenario"] == "G":
            batch.setdefault(r["repetition"], []).append(r)
    if batch:
        groups[("G", "LOTE SEQUENCIAL")] = [
            {"wall_s": sum(x["wall_s"] for x in rs), "ok": all(x["ok"] for x in rs)}
            for rs in batch.values()
        ]
    summaries = []
    for (scenario, source), rs in groups.items():
        values = [r["wall_s"] for r in rs if r["ok"]]
        summaries.append({"scenario": scenario, "source": source, "runs": len(rs),
                          "successful": len(values), "median_s": statistics.median(values) if values else None,
                          "min_s": min(values) if values else None, "max_s": max(values) if values else None})
    return summaries


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("inputs", nargs="+", type=Path, help="EXEs ou pasta (busca não recursiva)")
    p.add_argument("--saida", type=Path, default=Path.home() / "prezi-benchmarks")
    p.add_argument("--cenarios", default="A,B,C,D,E,F,G")
    p.add_argument("--repeticoes", type=int, default=3)
    p.add_argument("--timeout", type=int, default=1800, help="segundos por conversão")
    p.add_argument("--executavel", type=Path, help="executável instalado ou AppImage compatível")
    p.add_argument("--sem-perfil", action="store_true", help="controle sem instrumentação")
    p.add_argument("--trabalhadores", choices=["auto","1","2","4"],default=None,help="limite de concorrência")
    p.add_argument("--pdf-tradicional", action="store_true",help="desativa incorporação direta PNG")
    p.add_argument("--manter-saidas", action="store_true")
    p.add_argument("--hashes", action="store_true", help="inventário SHA-256 fora da medição")
    a = p.parse_args(argv)
    if a.trabalhadores is not None:
        os.environ["PREZI_WORKERS"]=a.trabalhadores
    if a.pdf_tradicional:
        os.environ["PREZI_PDF_FAST"]="0"
    if a.repeticoes < 1 or a.timeout < 1:
        p.error("repetições e timeout devem ser positivos")
    scenarios = list(dict.fromkeys(s.strip().upper() for s in a.cenarios.split(",")))
    if not scenarios or not set(scenarios) <= SCENARIOS.keys():
        p.error("cenários válidos: A,B,C,D,E,F,G")
    sources = discover(a.inputs)
    if not sources:
        p.error("nenhum EXE encontrado")
    if len({x.name for x in sources}) != len(sources):
        p.error('nomes de EXE duplicados; use nomes distintos para a comparação')
    worker = [str(a.executavel.expanduser().resolve(strict=True))] if a.executavel else worker_default()
    parent = a.saida.expanduser().resolve()
    parent.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="benchmark-", dir=parent))
    rows = []
    cpu_model = ""
    try:
        cpu_model = next((l.split(":",1)[1].strip() for l in Path("/proc/cpuinfo").read_text().splitlines()
                          if l.startswith("model name") and ":" in l), "")
    except OSError:
        pass
    meta = {"workers_requested":os.environ.get("PREZI_WORKERS","auto"),
            "pdf_fast_requested":os.environ.get("PREZI_PDF_FAST","1"),
            "schema": 1, "cpu_model": cpu_model, "started": dt.datetime.now(dt.timezone.utc).isoformat(),
            "platform": platform.platform(), "python_driver": sys.version,
            "cpu_logical": os.cpu_count(), "command": worker,
            "version": subprocess.run(worker + ["--version"], capture_output=True, text=True, check=True, timeout=60).stdout.strip(),
            "profile": not a.sem_perfil, "scenarios": scenarios, "repetitions": a.repeticoes,
            "timeout_s": a.timeout, "keep_outputs": a.manter_saidas,
            "hashes": a.hashes, "tmpdir": tempfile.gettempdir(),
            "dependencies": {name: subprocess.run([tool, "-version"], capture_output=True, text=True, timeout=15).stdout.splitlines()[:1]
                             for name, tool in (("ffmpeg", shutil.which("ffmpeg")), ("ffprobe", shutil.which("ffprobe"))) if tool},
            "sources": [{"name": x.name, "bytes": x.stat().st_size} for x in sources],
            "note": "G é soma de tempos de workers sequenciais, não mede a GUI. Cache do SO não é limpo."}
    write_json(root / "environment.json", meta)
    total = len(sources) * len(scenarios) * a.repeticoes
    print(f"BENCHMARK: {root} | {total} conversões", flush=True)
    try:
        for scenario in scenarios:
            for repetition in range(1, a.repeticoes + 1):
                for i, source in enumerate(sources, 1):
                    run = root / f"{scenario}-r{repetition:02d}-{i:02d}"
                    r = one_run(worker, source, scenario, repetition, run, a.timeout,
                                not a.sem_perfil, a.manter_saidas, a.hashes)
                    rows.append(r)
                    write_json(root / "runs.json", rows)
                    print(f"[{len(rows)}/{total}] {scenario} r{repetition} {source.name}: "
                          f"{r['wall_s']:.3f}s {'OK' if r['ok'] else 'FALHA'}", flush=True)
    finally:
        summary = summarize(rows)
        write_json(root / "summary.json", summary)
        with (root / "summary.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["scenario","source","runs","successful","median_s","min_s","max_s"])
            w.writeheader()
            w.writerows(summary)
        with (root / "runs.csv").open("w", newline="", encoding="utf-8") as f:
            keys = ["scenario","source","repetition","wall_s","ok","returncode","warnings","output_bytes","output_files",
                    "self_peak_rss_kib","children_peak_rss_kib","group_rss_sampled_peak_kib","group_rss_samples","self_user_s","self_system_s","children_user_s","children_system_s"]
            w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore")
            w.writeheader()
            for r in rows:
                w.writerow({**r, **r["rss"], **r["cpu"]})
        # Exclusive stages avoid counting nested operations twice.
        with (root / "stages.csv").open("w", newline="", encoding="utf-8") as f:
            keys = ["scenario","source","repetition","stage","calls","inclusive_s","exclusive_s"]
            w = csv.DictWriter(f, fieldnames=keys)
            w.writeheader()
            for r in rows:
                for name, stage in sorted(r["stages"].items()):
                    w.writerow(dict(scenario=r["scenario"], source=r["source"], repetition=r["repetition"],
                                    stage=name, calls=stage["calls"],
                                    inclusive_s=stage["inclusive_ns"]/1e9, exclusive_s=stage["exclusive_ns"]/1e9))
        print(f"RESULTADOS: {root}", flush=True)
    return 0 if len(rows) == total and all(r["ok"] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
