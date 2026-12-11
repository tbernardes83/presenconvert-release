"""Testes sem GUI nem arquivos Prezi proprietários."""
import itertools
import json
from pathlib import Path
import tempfile
import unittest

from desktop_backend import FORMATS, filter_exports, unique_destination, parse_formats


class ExportTests(unittest.TestCase):
    def test_filter_all_combinations(self):
        for n in range(1, len(FORMATS) + 1):
            for combination in itertools.combinations(FORMATS, n):
                for videozip in (False, True):
                    with self.subTest(formats=combination, zip=videozip):
                        with tempfile.TemporaryDirectory() as tmp:
                            folder = Path(tmp)
                            for name in ("a.html", "a.pdf", "a.videos.zip"):
                                (folder / name).write_bytes(b"test")
                            for dirname, name in (("Vídeos", "a.mp4"), ("Áudios", "a.mp3")):
                                (folder / dirname).mkdir()
                                (folder / dirname / name).write_bytes(b"test")
                            report_path = folder / "a.relatorio.json"
                            report_path.write_text(json.dumps({
                                "outputs": {"html":"a.html","pdf":"a.pdf","videos_zip":"a.videos.zip"},
                                "media": [
                                    {"type":"video","file":"Vídeos/a.mp4"},
                                    {"type":"audio","file":"Áudios/a.mp3"}]}))
                            selected = set(combination)
                            report = filter_exports(folder, report_path, selected, videozip)
                            self.assertEqual((folder / "a.html").exists(), "html" in selected)
                            self.assertEqual((folder / "a.pdf").exists(), "pdf" in selected)
                            self.assertEqual((folder / "a.videos.zip").exists(), videozip)
                            for entry in report["media"]:
                                self.assertEqual(entry["exported"], entry["type"] in selected)
                                self.assertEqual((folder / entry["file"]).exists(), entry["exported"])

    def test_collision_preserves_old_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            old = unique_destination(base, "Vivência")
            (old / "antigo").write_text("original")
            new = unique_destination(base, "Vivência")
            self.assertEqual(new.name, "Vivência (2)")
            self.assertEqual((old / "antigo").read_text(), "original")

    def test_invalid_formats(self):
        import argparse
        for value in ("", "html,zip", "unknown"):
            with self.assertRaises(argparse.ArgumentTypeError):
                parse_formats(value)


if __name__ == "__main__":
    unittest.main()
