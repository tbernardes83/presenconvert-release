import tempfile
import unittest
from pathlib import Path
from PIL import Image
from visual_regression import metrics, slides, compare


class VisualRegressionTests(unittest.TestCase):
    def test_identical(self):
        with Image.new("RGB",(17,19),"red") as a:
            r=metrics(a,a)
            self.assertTrue(r["identical_pixels"])
            self.assertEqual(r["mae"],0)
            self.assertAlmostEqual(r["ssim_block8"],1)
            self.assertIsNone(r["psnr_db"])

    def test_difference(self):
        with Image.new("RGB",(8,8),"black") as a, Image.new("RGB",(8,8),"white") as b:
            r=metrics(a,b)
            self.assertEqual(r["changed_pixel_fraction"],1)
            self.assertEqual(r["mae"],255)
            self.assertAlmostEqual(r["psnr_db"],0)
            self.assertLess(r["ssim_block8"],.01)

    def test_dimensions(self):
        with Image.new("RGB",(8,8)) as a, Image.new("RGB",(9,8)) as b:
            self.assertFalse(metrics(a,b)["same_dimensions"])

    def test_poster_common_resolution(self):
        with Image.new("RGB",(128,72),"red") as a, Image.new("RGB",(96,54),"red") as b:
            r=compare(a,b,None,"poster",.995,False,kind="poster")
            self.assertFalse(r["same_dimensions"])
            self.assertEqual(r["normalized"]["dimensions"],[96,54])
            self.assertTrue(r["normalized"]["identical_pixels"])
            self.assertFalse(r["review"])

    def test_poster_incompatible_aspect(self):
        with Image.new("RGB",(128,72),"red") as a, Image.new("RGB",(96,72),"red") as b:
            r=compare(a,b,None,"poster",.995,False,kind="poster")
            self.assertTrue(r["review"])
            self.assertNotIn("normalized",r)

    def test_poster_different_content(self):
        with Image.new("RGB",(128,72),"red") as a, Image.new("RGB",(96,54),"blue") as b:
            self.assertTrue(compare(a,b,None,"poster",.995,False,kind="poster")["review"])

    def test_static_requires_exact_pixels(self):
        with Image.new("RGB",(128,72),"white") as a, a.copy() as b:
            b.putpixel((0,0),(254,255,255))
            r=compare(a,b,None,"static",.995,False)
            self.assertGreater(r["ssim_block8"],.995)
            self.assertTrue(r["review"])

    def test_static_resolution_change(self):
        with Image.new("RGB",(128,72),"red") as a, Image.new("RGB",(96,54),"red") as b:
            r=compare(a,b,None,"static",.995,False)
            self.assertTrue(r["review"])
            self.assertNotIn("normalized",r)

    def test_html_json_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"test.html"
            p.write_text('<script>const slides=[{"type":"image","title":"x"}];throw Error();</script>')
            self.assertEqual(slides(p),[{"type":"image","title":"x"}])


if __name__=="__main__":
    unittest.main()
