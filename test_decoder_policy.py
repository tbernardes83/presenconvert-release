import io
import unittest
from unittest.mock import patch

from PIL import Image, UnidentifiedImageError
from security_limits import (
    open_bitmap, REFERENCE_IMAGE_FORMATS, SWF_JPEG_FORMATS,
    GENERATED_PNG_FORMATS,
)


def encoded(fmt):
    with io.BytesIO() as stream:
        Image.new("RGB", (8, 6), "red").save(stream, format=fmt)
        return stream.getvalue()


class DecoderPolicyTests(unittest.TestCase):
    def test_reference_formats(self):
        for fmt in ("JPEG", "PNG"):
            with self.subTest(fmt=fmt):
                with open_bitmap(io.BytesIO(encoded(fmt)), REFERENCE_IMAGE_FORMATS) as image:
                    self.assertEqual(image.format, fmt)
                    image.load()

    def test_context_restrictions(self):
        for fmt, policy in (("PNG", SWF_JPEG_FORMATS), ("JPEG", GENERATED_PNG_FORMATS),
                            ("GIF", REFERENCE_IMAGE_FORMATS), ("BMP", REFERENCE_IMAGE_FORMATS)):
            with self.subTest(fmt=fmt):
                with self.assertRaises(UnidentifiedImageError):
                    open_bitmap(io.BytesIO(encoded(fmt)), policy)

    def test_jpeg2000_not_dispatched(self):
        Image.init()
        for head in (b'\xff\x4f\xff\x51', b'\x00\x00\x00\x0cjP  \r\n\x87\n'):
            with self.subTest(head=head):
                with patch.dict(Image.OPEN, {"JPEG2000": (lambda *a: self.fail("JPEG2000 factory invoked"), lambda *a: self.fail("JPEG2000 accept invoked"))}):
                    with self.assertRaises(UnidentifiedImageError):
                        open_bitmap(io.BytesIO(head + bytes(32)), REFERENCE_IMAGE_FORMATS)

    def test_invalid_policy(self):
        for policy in ((), ("JPEG2000",), ("JPEG", "GIF")):
            with self.assertRaises(ValueError):
                open_bitmap(io.BytesIO(encoded("JPEG")), policy)

    def test_dimensions(self):
        with patch("security_limits.MAX_BITMAP_PIXELS", 47):
            with self.assertRaises(ValueError):
                open_bitmap(io.BytesIO(encoded("PNG")), GENERATED_PNG_FORMATS)


if __name__ == "__main__":
    unittest.main()
