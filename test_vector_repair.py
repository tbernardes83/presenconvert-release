"""Private-data-free regression fixtures for conservative outline reconstruction."""
import io
import re
import struct
import tempfile
import unittest
from pathlib import Path
from PIL import Image
from shapely.geometry import Polygon, box
from render_swf import render
from vector_repair import parse_outline, repair_pair, repair_placed, parity_geometry
from test_glyph_rendering import bits, rect, tag


def contours(geom):
    ps = [geom] if geom.geom_type == 'Polygon' else list(geom.geoms)
    return [[(round(x), round(y)) for x,y in ring.coords[:-1]]
            for p in ps for ring in [p.exterior, *p.interiors]]


def fixture():
    core = box(100,50,1100,1050).difference(box(200,150,1000,950))
    # Adjacent expanded outlines contain small voids both outside and within
    # a legitimate counter. The latter is intentionally protected.
    fringe = core.boundary.buffer(20, join_style=2).difference(box(550,32,570,35)).difference(box(550,165,570,168))
    a, b = contours(core), contours(fringe)
    b += [[(80,30),(81,30)]] * 12  # degenerate subpaths, no filled area
    return a,b


def markup(rings, color='#000000', opacity='1'):
    d=' '.join('M'+' L'.join(f'{x} {y}' for x,y in r+[r[0]])+' Z' for r in rings)
    return f'<path d="{d}" fill="{color}" fill-opacity="{opacity}" fill-rule="evenodd"/>'


def shape_tag(ident, rings, rgb=(0,0,0)):
    fields=[(1,4),(0,4)]
    for points in rings:
        x,y=points[0]
        fields += [(0,1),(5,5),(16,5),(x,16),(y,16),(1,1)]
        for nx,ny in points[1:]+points[:1]:
            fields += [(1,1),(1,1),(14,4),(1,1),(nx-x,16),(ny-y,16)]
            x,y=nx,ny
    shape=struct.pack('<H',ident)+rect(2000,1125)+bytes([1,0,*rgb,255,0])+bits(*fields,(0,1),(0,5))
    return tag(32,shape)


def sample_swf(rgb=(0,0,0)):
    a,b=fixture()
    body=rect(2000,1125)+struct.pack('<HH',24<<8,1)+shape_tag(1,a,rgb)+shape_tag(2,b,rgb)
    body+=tag(26,struct.pack('<BHH',2,1,1))+tag(26,struct.pack('<BHH',2,2,2))+tag(1)+tag(0)
    return b'FWS\x08'+struct.pack('<I',len(body)+8)+body


class VectorRepairTests(unittest.TestCase):
    def test_swf_void_repaired_and_counter_preserved(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/'synthetic.swf';p.write_bytes(sample_swf());out=io.BytesIO();render(p,out)
            im=Image.open(out).convert('RGB')
            self.assertEqual(im.size,(1920,1080))
            self.assertEqual(im.getpixel((537,32)),(0,0,0),'repair the small exterior void')
            self.assertEqual(im.getpixel((537,159)),(255,255,255),'preserve the void inside the original counter')
            self.assertEqual(im.getpixel((576,480)),(255,255,255),'preserve the original counter')
            self.assertEqual(im.getpixel((48,480)),(255,255,255),'preserve background')
            self.assertEqual(im.getpixel((144,480)),(0,0,0),'preserve ink')
    def test_tinted_gray_swf_void_and_counter(self):
        rgb=(83,86,90)
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/'synthetic.swf'
            p.write_bytes(sample_swf(rgb))
            out=io.BytesIO();render(p,out)
            im=Image.open(out).convert('RGB')
            self.assertEqual(im.getpixel((537,32)),rgb)
            self.assertEqual(im.getpixel((576,480)),(255,255,255))
            self.assertEqual(im.getpixel((537,159)),(255,255,255))
            self.assertEqual(im.getpixel((48,480)),(255,255,255))
            self.assertEqual(im.getpixel((144,480)),rgb)

    def test_near_neutral_color_bounds(self):
        a,b=fixture()
        for color in ('#53565a','#505058','#989da0'):
            self.assertTrue(repair_pair(markup(a,color),markup(b,color)),color)
        for color in ('#505059','#a0a0a1','#c0504d','#ffffff'):
            self.assertFalse(repair_pair(markup(a,color),markup(b,color)),color)
        self.assertFalse(repair_pair(markup(a,'#53565a'),markup(b,'#53565b')))

    def test_pair_only_with_signature(self):
        a,b=fixture()
        self.assertTrue(repair_pair(markup(a),markup(b)))
        self.assertFalse(repair_pair(markup(a),markup(b[:-12])))
        self.assertFalse(repair_pair(markup(a),markup(b,color='#333333')))
        self.assertFalse(repair_pair(markup(a,color='#ff0000'),markup(b,color='#ff0000')))
        self.assertFalse(repair_pair(markup(a,opacity='0.5'),markup(b,opacity='0.5')))
    def test_placement_order_and_transform(self):
        a,b=fixture();objs={1:markup(a),2:markup(b),3:'<image/>'}
        ident=(1,0,0,1,0,0);translated=(1,0,0,1,2,0)
        self.assertEqual(len(repair_placed([(1,1,ident),(2,2,ident)],objs)),1)
        self.assertEqual(repair_placed([(1,1,ident),(2,2,translated)],objs),[(ident,objs[1]),(translated,objs[2])])
        self.assertEqual(len(repair_placed([(1,1,ident),(2,3,ident),(3,2,ident)],objs)),3)
    def test_unrelated_paths_and_limits(self):
        self.assertIsNone(parse_outline('<path d="M1 1 Q2 2 3 3 Z" fill="#000000" fill-opacity="1" fill-rule="evenodd"/>'))
        self.assertIsNone(parse_outline('x'*100001))
        self.assertIsNone(parse_outline(markup([[(0,0),(1,0),(1,1)]]*401)))
        self.assertFalse(repair_pair(markup([[(0,0),(100,0),(100,100),(0,100)]]),markup([[(0,0),(100,0),(100,100),(0,100)]])))

if __name__=='__main__': unittest.main()
