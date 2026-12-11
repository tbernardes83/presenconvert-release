"""Conservative repair of paired, polygonal SWF text outlines.

The second shape is a polygonal, slightly expanded outline. Only enclosed
voids close to the first shape, outside its own counters, are eligible.
This is a narrowly scoped heuristic, not a general SWF topology repair.
"""
from prezi_profile import measured
import re
from shapely import make_valid, GEOSException
from shapely.geometry import Polygon, GeometryCollection
from shapely.ops import unary_union

_PATH = re.compile(r'<path d="([MLZ0-9 -]+)" fill="(#[0-9a-f]{6})" fill-opacity="1(?:\.0)?" fill-rule="evenodd"/>')
_RING = re.compile(r'M(-?\d+) (-?\d+)((?: L-?\d+ -?\d+)+) Z')
_LINE = re.compile(r' L(-?\d+) (-?\d+)')


def parse_outline(markup):
    if len(markup) > 100_000 or not markup.startswith('<path d="'):
        return None
    match = _PATH.fullmatch(markup)
    if not match:
        return None
    d, color = match.groups()
    # Dark, near-neutral ink (including slightly tinted gray). Keep the
    # same strict pair geometry checks and exact equality of the two colors.
    rgb = tuple(int(color[i:i+2], 16) for i in (1, 3, 5))
    if max(rgb) > 160 or max(rgb) - min(rgb) > 8:
        return None
    rings = []
    degenerate = 0
    segments = d.split('Z')
    if len(segments) > 401 or segments[-1].strip():
        return None
    for s in segments[:-1]:
        m = _RING.fullmatch(s.strip() + ' Z')
        if not m:
            return None
        pts = [(int(m[1]), int(m[2]))] + [(int(x), int(y)) for x,y in _LINE.findall(m[3])]
        if pts[-1] == pts[0]:
            pts.pop()
        if len(set(pts)) < 3:
            degenerate += 1
            continue
        rings.append(pts)
    if not rings or sum(map(len,rings)) > 4000:
        return None
    return color, rings, degenerate


def polygons(geo):
    if geo.geom_type == 'Polygon':
        if not geo.is_empty:
            yield geo
    elif geo.geom_type in ('MultiPolygon', 'GeometryCollection'):
        for p in geo.geoms:
            yield from polygons(p)


def parity_geometry(rings):
    geo = GeometryCollection()
    for ring in rings:
        p = Polygon(ring)
        if not p.is_valid:
            p = make_valid(p)
        ps = list(polygons(p))
        if ps:
            geo = geo.symmetric_difference(unary_union(ps))
    return geo


def bounds(rings):
    xs,ys = zip(*(p for r in rings for p in r))
    return min(xs),min(ys),max(xs),max(ys)


def repair_pair(first, second):
    """Return merged opaque path, or empty string when uncertain."""
    a,b = parse_outline(first),parse_outline(second)
    if not a or not b or a[0] != b[0]:
        return ''
    r,s = a[1],b[1]
    if a[2] or b[2] < max(12, len(s)):
        return ''
    x,y,X,Y = bounds(r); u,v,U,V = bounds(s)
    margins = [x-u,y-v,U-X,V-Y]
    margin = sum(margins)/4
    if not 0 < margin <= 0.04*min(X-x,Y-y) or min(margins)<0.8*margin or max(margins)>1.2*margin:
        return ''
    try:
        base, fringe = parity_geometry(r), parity_geometry(s)
        if base.is_empty or fringe.is_empty or base.area <= 0 or fringe.area <= 0:
            return ''
        # The expanded layer must follow the core boundary.
        if not 0.2 <= base.intersection(fringe).area/base.area <= 0.5:
            return ''
        if not 0.4 <= fringe.area/base.area <= 1.0:
            return ''
        if fringe.intersection(base.boundary.buffer(2*margin)).area < 0.995*fringe.area:
            return ''
        combined = base.union(fringe)
        counters = [Polygon(h) for p in polygons(base) for h in p.interiors]
        near = base.buffer(3.5*margin)
        repairs = []
        for p in polygons(combined):
            for ring in p.interiors:
                h = Polygon(ring)
                if not 0 < h.area <= 32*margin**2:
                    continue
                if not 0.7*margin <= h.distance(base) <= 1.3*margin:
                    continue
                if any(c.intersection(h).area > 0 for c in counters):
                    continue
                if not near.covers(h):
                    continue
                repairs.append(h)
        if sum(h.area for h in repairs)>0.03*base.area:
            return ''
        # Merge only the two adjacent, equally opaque shapes, including the
        # selected tiny voids. A single fill avoids antialias seams between
        # the original layers and the repair. Keep every other interior ring.
        merged = combined.union(unary_union(repairs)) if repairs else combined
        def ring_path(ring):
            return 'M' + ' L'.join(f'{x:.8f} {y:.8f}' for x,y in ring.coords) + ' Z'
        d = ' '.join(' '.join([ring_path(p.exterior)] + [ring_path(h) for h in p.interiors]) for p in polygons(merged))
        return f'<path d="{d}" fill="{a[0]}" fill-opacity="1" fill-rule="evenodd"/>' if d else ''
    except (GEOSException, ValueError, OverflowError):
        return ''


@measured('repair_vector')
def repair_placed(placed, objects):
    """Only consecutive shapes with identical placement transform qualify."""
    ordered = sorted(placed)
    result = []
    i = 0
    while i < len(ordered):
        _, ident, m = ordered[i]
        markup = objects[ident]
        if i+1 < len(ordered) and ordered[i+1][2] == m:
            replacement = repair_pair(markup, objects[ordered[i+1][1]])
            if replacement:
                result.append((m, replacement))
                i += 2
                continue
        result.append((m, markup))
        i += 1
    return result
