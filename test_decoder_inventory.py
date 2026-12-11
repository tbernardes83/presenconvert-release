import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from decoder_inventory import signature, inventory


class DecoderInventoryTests(unittest.TestCase):
    def test_signatures(self):
        cases = {
            b'\xff\xd8\xff': 'JPEG',
            b'\x89PNG\r\n\x1a\n': 'PNG',
            b'GIF89a': 'GIF',
            b'BM': 'BMP',
            b'II*\x00': 'TIFF',
            b'RIFF\x00\x00\x00\x00WEBP': 'WEBP',
            b'\x00\x00\x00\x0cjP  \r\n\x87\n': 'JPEG2000',
            b'\xff\x4f\xff\x51': 'JPEG2000',
            b'': 'UNKNOWN',
        }
        for head, expected in cases.items():
            with self.subTest(expected=expected):
                self.assertEqual(signature(head), expected)

    def test_mislabeled_image_and_embedded_tags(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'images').mkdir()
            (root / 'images' / 'fake.jpg').write_bytes(b'\xff\x4f\xff\x51')
            (root / 'images' / 'unknown').write_bytes(b'unknown')
            (root / 'slide.swf').write_bytes(b'FWS')
            tags = [(21, b'\x01\x00\xff\xd8\xff'),
                    (35, b'\x02\x00\x04\x00\x00\x00\xff\x4f\xff\x51'),
                    (35, b'\x03\x00\xff\xff\xff\xff'),
                    (36, b'')]
            with patch('decoder_inventory.parse', return_value=([], tags)):
                counts = inventory(root)
            self.assertEqual(counts['image:JPEG2000'], 1)
            self.assertEqual(counts['image:UNKNOWN'], 1)
            self.assertEqual(counts['swf:21:JPEG'], 1)
            self.assertEqual(counts['swf:35:JPEG2000'], 1)
            self.assertEqual(counts['swf:35:MALFORMED'], 1)
            self.assertEqual(counts['swf:36:other-bitmap-tag'], 1)

    def test_invalid_swf(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'invalid.swf').write_bytes(b'FWS')
            self.assertEqual(inventory(root), {'swf:parse-error': 1})


if __name__ == '__main__':
    unittest.main()
