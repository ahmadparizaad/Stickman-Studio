# Created by Atharv Hatwar
"""Bounded data-only vector drawings for procedural props. All coordinates are normalized."""
from __future__ import annotations

import math
import re

from PIL import Image, ImageDraw


def require(ok):
    if not ok:
        raise ValueError("Invalid or oversized vector drawing")


def scalar(value, lo=0., hi=1.):
    require(type(value) in (float, int) and lo <= value <= hi and math.isfinite(value))
    return value


def point(value):
    require(isinstance(value, list) and len(value) == 2)
    return [scalar(x) for x in value]


def color(value):
    require(isinstance(value, str) and re.fullmatch("#[0-9A-Fa-f]{6}", value))
    return value


def validate_drawing(data):
    require(isinstance(data, dict) and data.keys() <= {"layers", "anchors"})
    anchors = data.get("anchors", {})
    require(isinstance(anchors, dict) and len(anchors) <= 8)
    for name, xy in anchors.items():
        require(isinstance(name, str) and re.fullmatch("[a-z_]{1,24}", name))
        point(xy)
    remaining = 48

    def visit(nodes, depth):
        nonlocal remaining
        require(depth <= 3 and isinstance(nodes, list) and 0 < len(nodes) <= remaining)
        remaining -= len(nodes)
        for node in nodes:
            require(isinstance(node, dict))
            keys = node.get("keys", [])
            require(isinstance(keys, list) and len(keys) <= 12)
            last = -1
            for key in keys:
                require(isinstance(key, list) and len(key) == 5)
                require(scalar(key[0]) > last)
                last = key[0]
                scalar(key[1], -1, 1)
                scalar(key[2], -1, 1)
                scalar(key[3], .05, 2)
                scalar(key[4], -360, 360)
            kind = node.get("kind")
            if kind == "group":
                require(node.keys() <= {"kind", "keys", "layers"})
                visit(node.get("layers"), depth+1)
                continue
            require(node.keys() <= {"kind", "keys", "points", "color", "gradient", "stroke"})
            require(kind in ("line", "rect", "ellipse", "path", "bezier"))
            pts = node.get("points")
            require(isinstance(pts, list) and 2 <= len(pts) <= 32)
            require(len(pts) == 4 if kind == "bezier" else
                    len(pts) >= 3 if kind == "path" else len(pts) == 2)
            for xy in pts:
                point(xy)
            color(node.get("color"))
            if "gradient" in node:
                require(kind in ("rect", "ellipse", "path"))
                color(node["gradient"])
            scalar(node.get("stroke", .025), .002, .15)

    visit(data.get("layers"), 0)
    return data


def transform(keys, t):
    """Return normalized translation, scale and angle at time fraction t."""
    if not keys:
        return 0., 0., 1., 0.
    for a, b in zip(keys, keys[1:]):
        if t <= b[0]:
            f = max(0., (t-a[0])/(b[0]-a[0]))
            f = f*f*(3-2*f)
            return tuple(x+(y-x)*f for x, y in zip(a[1:], b[1:]))
    return tuple(keys[-1][1:])


def render_drawing(frame, drawing, box, t):
    """Rasterize to a clipped, bounded tile. Never interpret text or load external assets."""
    x, y, w, h = box
    require(0 < w <= 4096 and 0 < h <= 4096)
    validate_drawing(drawing)
    width, height = min(w, 512), min(h, 512)
    tile = Image.new("RGBA", (width, height))
    draw = ImageDraw.Draw(tile)

    def paint(nodes, parent):
        for node in nodes:
            dx, dy, scale, angle = transform(node.get("keys"), t)
            a = scale*math.cos(math.radians(angle))
            b = scale*math.sin(math.radians(angle))

            def local(u, v):
                return parent(.5+dx+(u-.5)*a-(v-.5)*b, .5+dy+(u-.5)*b+(v-.5)*a)

            kind = node["kind"]
            if kind == "group":
                paint(node["layers"], local)
                continue
            points = node["points"]
            if kind in ("ellipse", "rect"):
                (l, top), (r, bottom) = points
                if kind == "rect":
                    points = [(l, top), (r, top), (r, bottom), (l, bottom)]
                else:
                    points = [((r+l+(r-l)*math.cos(k*math.pi/20))/2,
                               (bottom+top+(bottom-top)*math.sin(k*math.pi/20))/2) for k in range(40)]
            elif kind == "bezier":
                def cubic(f):
                    weights = ((1-f)**3, 3*f*(1-f)**2, 3*f*f*(1-f), f**3)
                    return tuple(sum(weight*p[j] for p, weight in zip(points, weights)) for j in (0, 1))
                points = [cubic(i/32) for i in range(33)]
            pts = [local(*p) for p in points]
            fill = node["color"]
            if kind in ("line", "bezier"):
                draw.line(pts, fill=fill, width=max(1, round(min(width, height)*node.get("stroke", .025))))
            elif "gradient" in node:
                mask = Image.new("L", tile.size)
                ImageDraw.Draw(mask).polygon(pts, fill=255)
                strip = Image.new("RGB", (1, 2), fill)
                strip.putpixel((0, 1), tuple(bytes.fromhex(node["gradient"][1:])))
                tile.paste(strip.resize(tile.size), (0, 0), mask)
            else:
                draw.polygon(pts, fill=fill)

    paint(drawing["layers"], lambda u, v: (round(u*(width-1)), round(v*(height-1))))
    frame.paste(tile.resize((w, h)) if tile.size != (w, h) else tile, (x, y),
                tile.getchannel("A").resize((w, h)))


def compose_network(count, connected, accent, ink):
    """Build a variable diagram for connections, isolation or a broken link."""
    count = max(2, min(count, 8))
    centers = [[.1+.8*i/(count-1), .5+.24*math.sin(i*2.4)] for i in range(count)]
    layers = []
    for i, (a, b) in enumerate(zip(centers, centers[1:])):
        if not connected and i == count//2-1:
            continue
        mid = (a[0]+b[0])/2
        layers.append({"kind": "bezier", "color": ink, "points": [a, [mid,a[1]], [mid,b[1]], b]})
    for i, (u, v) in enumerate(centers):
        layers.append({"kind": "ellipse", "points": [[u-.054,v-.082],[u+.054,v+.082]],
                       "color": accent, "gradient": ink,
                       "keys": [[0,0,.08,1,0],[.25+i*.07,0,0,1,0]]})
    return {"layers": layers, "anchors": {"input": centers[0], "output": centers[-1]}}


def _orbit_beziers(cx, cy, rx, ry, angle_deg, color_hex, stroke=.022):
    """Return two cubic Bezier halves forming a rotated hollow ellipse inside [0, 1]."""
    rad = math.radians(angle_deg)
    ca, sa = math.cos(rad), math.sin(rad)
    k = 1.3333

    def rot(dx, dy):
        return [round(max(.01, min(.99, cx + dx*ca - dy*sa)), 4),
                round(max(.01, min(.99, cy + dx*sa + dy*ca)), 4)]

    return [
        {"kind": "bezier", "color": color_hex, "stroke": stroke,
         "points": [rot(-rx, 0), rot(-rx, -k*ry), rot(rx, -k*ry), rot(rx, 0)]},
        {"kind": "bezier", "color": color_hex, "stroke": stroke,
         "points": [rot(rx, 0), rot(rx, k*ry), rot(-rx, k*ry), rot(-rx, 0)]},
    ]


def compose_fractions(numerator=1, denominator=4, accent="#2563EB", ink="#1E293B", paper="#F8FAFC"):
    """Build a divided fraction disc and matching segmented bar without text clutter."""
    denom = max(2, min(8, int(denominator)))
    numer = max(1, min(denom - 1, int(numerator)))
    cx, cy, rx, ry = .30, .48, .22, .29
    layers = [
        {"kind": "ellipse", "points": [[cx-rx, cy-ry], [cx+rx, cy+ry]], "color": paper},
    ]
    # Shaded fraction sector (up to 18 arc points + center <= 32).
    sweep = 2 * math.pi * (numer / denom)
    steps = max(4, min(18, round(18 * numer / denom)))
    wedge = [[cx, cy]] + [
        [round(cx + rx * math.cos(-math.pi/2 + sweep * i / steps), 4),
         round(cy + ry * math.sin(-math.pi/2 + sweep * i / steps), 4)]
        for i in range(steps + 1)
    ]
    layers.append({"kind": "path", "points": wedge, "color": accent, "keys": [[0, 0, 0, .85, 0], [.35, 0, 0, 1., 0]]})
    layers.extend(_orbit_beziers(cx, cy, rx, ry, 0, ink, stroke=.028))
    for i in range(denom):
        ang = -math.pi / 2 + 2 * math.pi * i / denom
        layers.append({"kind": "line", "color": ink, "stroke": .024,
                       "points": [[cx, cy], [round(cx + rx*math.cos(ang), 4), round(cy + ry*math.sin(ang), 4)]]})
    # Matching horizontal fraction bar on the right half.
    bx0, bx1, by0, by1 = .58, .95, .36, .60
    seg_w = (bx1 - bx0) / denom
    layers.append({"kind": "rect", "points": [[bx0, by0], [bx1, by1]], "color": paper})
    layers.append({"kind": "rect", "points": [[bx0, by0], [round(bx0 + numer*seg_w, 4), by1]], "color": accent})
    for u0, v0, u1, v1 in ((bx0, by0, bx1, by0), (bx1, by0, bx1, by1), (bx1, by1, bx0, by1), (bx0, by1, bx0, by0)):
        layers.append({"kind": "line", "points": [[u0, v0], [u1, v1]], "color": ink, "stroke": .024})
    for i in range(1, denom):
        sx = round(bx0 + i * seg_w, 4)
        layers.append({"kind": "line", "points": [[sx, by0], [sx, by1]], "color": ink, "stroke": .022})
    return {"layers": layers[:48], "anchors": {"input": [cx, cy], "output": [bx0 + (bx1-bx0)*.5, (by0+by1)*.5]}}


def compose_atom(accent="#0284C7", nucleus="#EF4444", ink="#1E293B"):
    """Build an atomic nucleus with tilted electron orbits and animated electrons."""
    layers = []
    for deg in (0, 60, 120):
        layers.extend(_orbit_beziers(.5, .5, .42, .16, deg, ink if deg == 0 else accent, stroke=.022))
    layers.append({"kind": "ellipse", "points": [[.41, .41], [.59, .59]], "color": nucleus, "gradient": accent})
    for i, (ux, uy, phase) in enumerate(((.91, .50, .0), (.29, .86, .35), (.71, .14, .7))):
        layers.append({
            "kind": "ellipse",
            "points": [[ux-.042, uy-.042], [ux+.042, uy+.042]],
            "color": accent,
            "keys": [[0, 0, 0, .85, -18 if i % 2 else 18],
                     [.5, round(.05*math.cos(phase*6), 3), round(.05*math.sin(phase*6), 3), 1.1, 18 if i % 2 else -18],
                     [1, 0, 0, .85, -18 if i % 2 else 18]],
        })
    return {"layers": layers, "anchors": {"input": [.5, .5]}}


def compose_sprout(accent="#16A34A", pot="#B45309", ink="#1E293B"):
    """Build a sprouting seedling rising from a workshop pot."""
    layers = [
        {"kind": "path", "points": [[.34, .68], [.66, .68], [.61, .92], [.39, .92]], "color": pot, "gradient": ink},
        {"kind": "rect", "points": [[.31, .63], [.69, .69]], "color": pot},
        {"kind": "group", "keys": [[0, 0, .08, .75, -4], [.55, 0, 0, 1.05, 2], [1, 0, 0, 1.0, 0]], "layers": [
            {"kind": "bezier", "color": accent, "stroke": .038, "points": [[.50, .63], [.49, .48], [.52, .38], [.50, .26]]},
            {"kind": "path", "color": accent, "points": [[.50, .42], [.31, .30], [.36, .20], [.50, .34]]},
            {"kind": "path", "color": accent, "points": [[.50, .34], [.68, .22], [.64, .12], [.50, .26]]},
        ]},
    ]
    return {"layers": layers, "anchors": {"input": [.5, .36]}}
