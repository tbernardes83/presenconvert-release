"""Desktop v0.9.0: exportação seletiva e isolada."""
from prezi_profile import measured, BUILD
import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import sys
import tempfile

FORMATS = ("html", "pdf", "video", "audio", "json")
ROOT = Path(__file__).resolve().parent


def parse_formats(value):
    selected = set(value.split(","))
    if not selected or not selected <= set(FORMATS):
        raise argparse.ArgumentTypeError("Selecione formatos válidos.")
    return selected


def unique_destination(base, label):
    for i in range(1, 10000):
        candidate = base / (label if i == 1 else f"{label} ({i})")
        try:
            candidate.mkdir()
            return candidate
        except FileExistsError:
            continue
    raise OSError("Não foi possível reservar uma pasta de destino.")


def filter_exports(folder, report_path, formats, videozip):
    report = json.loads(report_path.read_text(encoding="utf-8"))
    outputs = report["outputs"]
    for key in ("html", "pdf", "videos_zip"):
        name = outputs.get(key)
        keep = key in formats or (key == "videos_zip" and videozip)
        if name and not keep:
            p = folder / name
            if p.parent != folder or not p.is_file():
                raise ValueError(f"Saída inesperada: {name}")
            p.unlink()
            outputs[key] = None
    for record in report.get("media", []):
        record["exported"] = record["type"] in formats
    for kind, dirname in (("video", "Vídeos"), ("audio", "Áudios")):
        p = folder / dirname
        if kind not in formats and p.is_dir():
            shutil.rmtree(p)
    # Mantém inventário completo; caminhos de itens não exportados são apenas
    # referências lógicas, identificadas por exported=false.
    report["desktop_export"] = {
        "version": BUILD, "formats": sorted(formats),
        "videos_zip": videozip,
        "media_paths_note": "Itens com exported=false não foram gravados na saída final."
    }
    report["exported_media_counts"] = {
        k: sum(m["type"] == k and m["exported"] for m in report.get("media", []))
        for k in ("video", "audio")
    }
    return report


@measured('desktop_conversion')
def run(source, base, formats, no_cover=False, strict=False, videozip=False):
    from converter import convert
    source = source.expanduser().resolve(strict=True)
    if not source.is_file() or source.suffix.lower() != ".exe":
        raise ValueError("Selecione um arquivo EXE.")
    base = (base or source.parent).expanduser().resolve()
    base.mkdir(parents=True, exist_ok=True)
    if "audio" in formats and not shutil.which("ffmpeg"):
        raise ValueError("FFmpeg ausente: necessário para gerar MP3 dos vídeos.")
    # O motor lê apenas o EXE. Um hardlink evita copiar o arquivo quando
    # possível; em outros sistemas de arquivos, cria-se uma cópia temporária.
    with tempfile.TemporaryDirectory(prefix=".prezi-stage-", dir=base) as tmp:
        stage = Path(tmp)
        entry = stage / source.name
        try:
            os.link(source, entry)
        except OSError:
            shutil.copy2(source, entry)
        print("INFO: convertendo em área temporária isolada.", flush=True)
        convert(entry, None, {}, no_cover, {}, videozip, None,
                "audio" in formats, strict, formats=formats)
        reports = list(stage.glob("*/*.relatorio.json"))
        if len(reports) != 1:
            raise ValueError("Relatório do motor ausente ou duplicado.")
        report_path = reports[0]
        folder = report_path.parent
        report = filter_exports(folder, report_path, formats, videozip)
        warnings = report.get("warnings", [])
        for w in warnings:
            print(f"REVISÃO: {w}", flush=True)
        if not any(p.is_file() and p != report_path for p in folder.rglob("*")) and "json" not in formats:
            raise ValueError("Nenhum arquivo disponível nos formatos escolhidos.")
        dest = unique_destination(base, folder.name)
        try:
            report["folder"] = dest.name
            if "json" in formats:
                report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            else:
                report_path.unlink()
            # Linux: rename substitui somente o diretório vazio que reservamos.
            # Não apaga nem reutiliza resultados anteriores.
            os.replace(folder, dest)
        except BaseException:
            try:
                dest.rmdir()
            except OSError:
                pass
            raise
        print(f"RESULTADO: {dest}", flush=True)
        print(f"RESUMO: {len(report['steps'])} etapas; {len(warnings)} aviso(s).", flush=True)
        return dest


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("--destino", type=Path)
    p.add_argument("--formatos", type=parse_formats, required=True)
    p.add_argument("--sem-capa", action="store_true")
    p.add_argument("--revisao-estrita", action="store_true")
    p.add_argument("--zip-videos", action="store_true")
    a = p.parse_args()
    # Processo separado para cancelamento da árvore de processos no Linux.
    if os.name == "posix":
        if os.getpgrp() != os.getpid():
            os.setsid()
        def interrupt(signum, frame):
            raise KeyboardInterrupt
        signal.signal(signal.SIGTERM, interrupt)
    try:
        run(a.source, a.destino, a.formatos, a.sem_capa,
            a.revisao_estrita, a.zip_videos)
    except KeyboardInterrupt:
        print("CANCELADO: operação interrompida.", file=sys.stderr, flush=True)
        return 130
    except Exception as exc:
        detail = str(exc)
        if isinstance(exc, ValueError) and any(t in detail for t in (
            'pacote 7z', 'prezi.xml', 'Falha no 7z', 'Estrutura de navegação desconhecida',
            'quadro composto não suportado', 'objeto não suportado', 'Ação não suportada')):
            print('ERRO: arquivo incompatível ou danificado; este conversor suporta Prezi portátil com slides estáticos. ' + detail, file=sys.stderr, flush=True)
        else:
            print(f"ERRO: {detail}", file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
