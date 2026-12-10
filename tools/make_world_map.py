"""Make the atlas map from Natural Earth's India point-of-view country file.

Source (public domain), downloaded by hand:
https://github.com/nvkelso/natural-earth-vector/blob/master/geojson/ne_10m_admin_0_countries_ind.geojson

Neighbours share their borders: each stretch of border between two junctions is simplified once
and reused by both countries, so no gaps or overlaps appear. Standard library only.

    python3 tools/make_world_map.py ne_10m_admin_0_countries_ind.geojson skill/field-atlas/assets/world.geojson
"""
import json
import sys
from collections import defaultdict

TOLERANCE = 0.09  # degrees
SMALLEST = 0.02   # square degrees; smaller islands go, unless they are all a country has


def rings_of(geometry):
    polygons = geometry['coordinates'] if geometry['type'] == 'MultiPolygon' else [geometry['coordinates']]
    for polygon in polygons:
        cleaned = []
        for ring in polygon:
            points = []
            for x, y, *_ in ring:
                point = (round(x, 2), round(y, 2))
                if not points or points[-1] != point:
                    points.append(point)
            if points and points[0] == points[-1]:
                points.pop()
            if len(points) >= 3:
                cleaned.append(points)
        if cleaned:
            yield cleaned


def area(ring):
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1]))) / 2


def simplify(line):
    """Douglas–Peucker, without recursion."""
    keep, stack = {0, len(line) - 1}, [(0, len(line) - 1)]
    while stack:
        start, end = stack.pop()
        (ax, ay), (bx, by) = line[start], line[end]
        dx, dy, worst, index = bx - ax, by - ay, 0, None
        length = dx * dx + dy * dy
        for i in range(start + 1, end):
            px, py = line[i]
            t = max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / length)) if length else 0
            distance = ((px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2) ** .5
            if distance > worst:
                worst, index = distance, i
        if worst > TOLERANCE:
            keep.add(index)
            stack += [(start, index), (index, end)]
    return [line[i] for i in sorted(keep)]


def main(source, target):
    countries = [(f['properties']['NAME'], list(rings_of(f['geometry'])))
                 for f in json.load(open(source))['features'] if f['geometry']]
    neighbours = defaultdict(set)
    for _, polygons in countries:
        for polygon in polygons:
            for ring in polygon:
                for a, b in zip(ring, ring[1:] + ring[:1]):
                    neighbours[a].add(b)
                    neighbours[b].add(a)
    junctions = {point for point, others in neighbours.items() if len(others) != 2}

    def shared(line):
        # Always simplify in the same direction, so both countries get the same result.
        return simplify(line) if line <= line[::-1] else simplify(line[::-1])[::-1]

    def redraw(ring):
        cuts = [i for i, p in enumerate(ring) if p in junctions]
        if len(cuts) < 2:
            # An island, or one touching point: cut at its two extreme points.
            cuts = sorted({ring.index(min(ring)), ring.index(max(ring)), *cuts})
        out = []
        for start, end in zip(cuts, cuts[1:] + [cuts[0] + len(ring)]):
            line = [ring[i % len(ring)] for i in range(start, end + 1)]
            out += shared(line)[:-1]
        return out

    features = []
    for name, polygons in countries:
        if not polygons:
            continue
        biggest = max(area(p[0]) for p in polygons)
        drawn = []
        for polygon in polygons:
            if area(polygon[0]) < min(SMALLEST, biggest):
                continue
            rings = [redraw(r) for r in polygon]
            if len(rings[0]) < 3:
                rings = polygon[:1]
            drawn.append([r + r[:1] for r in rings if len(r) >= 3])
        features.append({'type': 'Feature', 'properties': {'name': name},
                         'geometry': {'type': 'MultiPolygon', 'coordinates': drawn}})
    with open(target, 'w') as out:
        json.dump({'type': 'FeatureCollection', 'features': features}, out, ensure_ascii=False, separators=(',', ':'))


if __name__ == '__main__':
    main(*sys.argv[1:])
