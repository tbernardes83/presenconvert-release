"""Local, signature-only reference inventory. No image or media decoding."""
import argparse
from collections import Counter
import json
from pathlib import Path
import tempfile

from security_limits import validate_tree
from swfinfo import parse


def signature(data):
    if data.startswith(b'\x00\x00\x00\x0cjP  \r\n\x87\n') or data.startswith(b'\xff\x4f\xff\x51'):
        return "JPEG2000"
    if data.startswith(b'\xff\xd8\xff'):
        return "JPEG"
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return "PNG"
    if data.startswith((b'GIF87a', b'GIF89a')):
        return "GIF"
    if data.startswith(b'BM'):
        return "BMP"
    if data.startswith((b'II*\x00', b'MM\x00*')):
        return "TIFF"
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return "WEBP"
    return "UNKNOWN"


def inventory(root):
    validate_tree(root)
    counts = Counter()
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        with path.open("rb") as stream:
            head = stream.read(32)
        if head[:3] in (b'FWS', b'CWS', b'ZWS') or path.suffix.lower() == ".swf":
            try:
                _, tags = parse(path)
                counts["swf:parsed"] += 1
                for tag, data in tags:
                    if tag in (21, 35):
                        offset = 2 if tag == 21 else 6
                        if len(data) < offset:
                            counts[f"swf:{tag}:MALFORMED"] += 1
                            continue
                        end = len(data) if tag == 21 else offset + int.from_bytes(data[2:6], "little")
                        if end > len(data) or end <= offset:
                            counts[f"swf:{tag}:MALFORMED"] += 1
                            continue
                        counts[f"swf:{tag}:{signature(data[offset:min(end, offset+32)])}"] += 1
                    elif tag in (6, 20, 36, 90):
                        counts[f"swf:{tag}:other-bitmap-tag"] += 1
            except (OSError, ValueError):
                counts["swf:parse-error"] += 1
        else:
            fmt = signature(head)
            if fmt != "UNKNOWN" or rel.parts[0] == "images" or path.suffix.lower() in {".jpg",".jpeg",".png",".gif",".bmp",".tif",".tiff",".webp",".jp2",".j2k",".jpx",".jpf",".j2c",".jpc"}:
                counts[f"image:{fmt}"] += 1
    return dict(sorted(counts.items()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+", type=Path)
    args = parser.parse_args()
    results = []
    failed = False
    for number, source in enumerate(args.inputs, 1):
        try:
            with tempfile.TemporaryDirectory(prefix="presenconvert-inventory-") as tmp:
                if source.is_dir():
                    root = source
                elif source.is_file() and source.suffix.lower() in {".exe", ".7z"}:
                    from converter import extract
                    root = extract(source, Path(tmp))
                else:
                    raise ValueError("unsupported input")
                if not (root / "prezi.xml").is_file():
                    raise ValueError("missing metadata")
                counts = inventory(root)
                results.append({"input": number, "counts": counts})
                failed |= any("parse-error" in key or "MALFORMED" in key for key in counts)
        except Exception as exc:
            results.append({"input": number, "error_type": type(exc).__name__})
            failed = True
    print(json.dumps({"schema": 1, "results": results}, indent=2))
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
