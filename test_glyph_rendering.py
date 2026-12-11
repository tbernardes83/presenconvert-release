"""Synthetic SWF regression: overlapping glyph contours must not erase ink."""
import io
import struct
import tempfile
import unittest
from pathlib import Path
from PIL import Image
from render_swf import render


def bits(*fields):
    text = ''.join(format(value & ((1 << width) - 1), f'0{width}b') for value, width in fields)
    text += '0' * (-len(text) % 8)
    return int(text, 2).to_bytes(len(text) // 8, 'big') if text else b''


def rect(xmax, ymax):
    return bits((16, 5), (0, 16), (xmax, 16), (0, 16), (ymax, 16))


def tag(code, payload=b''):
    n = len(payload)
    return struct.pack('<H', (code << 6) | min(n, 63)) + (struct.pack('<I', n) if n >= 63 else b'') + payload


def glyph():
    fields = [(1, 4), (0, 4)]  # one fill bit, no line bits
    # Two equally oriented overlapping contours and an oppositely oriented hole.
    for points in [((1000, 1000), (9000, 1000), (9000, 9000), (1000, 9000)),
                   ((7000, 1000), (15000, 1000), (15000, 9000), (7000, 9000)),
                   ((3000, 3000), (3000, 5000), (5000, 5000), (5000, 3000))]:
        x, y = points[0]
        fields += [(0, 1), (5, 5), (16, 5), (x, 16), (y, 16), (1, 1)]
        for nx, ny in points[1:] + points[:1]:
            fields += [(1, 1), (1, 1), (14, 4), (1, 1), (nx-x, 16), (ny-y, 16)]
            x, y = nx, ny
    return bits(*fields, (0, 1), (0, 5))


def sample_swf():
    outline = glyph()
    font = struct.pack('<HBBB', 1, 0, 0, 1) + b'T' + struct.pack('<HHH', 1, 4, 4+len(outline)) + outline
    text = (struct.pack('<H', 2) + rect(2000, 1125) + b'\0' + bytes([1, 1, 0x8c]) +
            struct.pack('<H', 1) + bytes([0, 0, 0, 255]) + struct.pack('<H', 1000) + bytes([1, 0, 0]))
    body = rect(2000, 1125) + struct.pack('<HH', 24 << 8, 1) + tag(75, font) + tag(33, text) + tag(26, struct.pack('<BHH', 2, 1, 2)) + tag(1) + tag(0)
    return b'FWS\x08' + struct.pack('<I', len(body)+8) + body


class GlyphRenderingTests(unittest.TestCase):
    def test_overlapping_ink_and_counter(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp) / 'synthetic.swf'
            p.write_bytes(sample_swf())
            out = io.BytesIO()
            render(p, out)
            im = Image.open(out).convert('RGB')
            self.assertEqual(im.size, (1920, 1080))
            self.assertEqual(im.getpixel((375, 220)), (0, 0, 0), 'overlapping strokes must remain filled')
            self.assertEqual(im.getpixel((187, 187)), (255, 255, 255), 'the counter must remain empty')
            self.assertEqual(im.getpixel((100, 100)), (0, 0, 0))
            self.assertEqual(im.getpixel((850, 500)), (255, 255, 255))

if __name__ == '__main__':
    unittest.main()
