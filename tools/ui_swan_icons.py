"""Draws the swan icons of the Produce tasks: 283 Stage = two swans whose necks form an arch (own
drawing), say "Halo" = the game's W.I.N.G. swan (ui/game-assets/glyphs/wing_0.png, private) with a halo for the crown.
Writes the private layers ``arch_0..2.png`` / ``halo_0..1.png``; ``--paths`` prints the outlines kept in glyphs.js, the
fallback without private images (both own drawings).

    python tools/ui_swan_icons.py [--paths]
"""
import json
import math
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

GLYPHS = Path(__file__).resolve().parents[1] / "ui" / "game-assets" / "glyphs"
SIZE, GRID, S = 96, 24, 40   # layer pixels; the drawing is on a 24x24 grid, drawn 40x larger


def curve(points, steps=14):
    """Cubic Bezier chain: p0, (c, c, p) ..."""
    out = []
    for i in range(0, len(points) - 1, 3):
        a, b, c, d = points[i:i + 4]
        for k in range(steps + (i + 3 >= len(points) - 1)):
            t = k / steps
            u = 1 - t
            out.append(tuple(u**3 * a[j] + 3 * u * u * t * b[j] + 3 * u * t * t * c[j] + t**3 * d[j] for j in (0, 1)))
    return out


def ribbon(line, half_width):
    left, right, last = [], [], len(line) - 1
    for i, (x, y) in enumerate(line):
        a, b = line[max(0, i - 1)], line[min(last, i + 1)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        size, w = math.hypot(dx, dy) or 1, half_width(i / last)
        left.append((x - dy / size * w, y + dx / size * w))
        right.append((x + dy / size * w, y - dx / size * w))
    return left + right[::-1]


NECK = curve([(5.4, 21.0), (9.6, 20.6), (9.0, 16.8), (6.7, 13.4), (4.7, 10.2), (4.8, 5.0), (7.7, 4.5), (9.3, 4.3), (10.2, 5.4), (9.9, 6.7)])
BODY = ribbon(NECK, lambda t: 1.75 - .75 * min(1, t * 1.5) if t < .86 else 1 + .3 * math.sin((t - .86) / .14 * math.pi))
BEAK = [(8.95, 6.6), (10.85, 6.2), (11.25, 9.3)]
WING = curve([(1.7, 5.9), (3.5, 7.2), (3.1, 9.6), (4.3, 12.2), (5.6, 14.8), (7.2, 16.4), (6.0, 18.6), (5.0, 19.6), (2.6, 18.6),
              (1.5, 16.2), (2.0, 16.4), (2.2, 16.3), (2.4, 16.1), (1.0, 15.0), (.4, 13.4), (.4, 11.8), (.9, 12.3), (1.3, 12.4),
              (1.6, 12.3), (.7, 10.2), (.6, 7.6), (1.7, 5.9)])
FEATHER = curve([(2.3, 17.2), (3.6, 18.0), (4.9, 17.6), (5.4, 16.4)])
BASE = [(2.2, 21.0), (8.6, 21.0), (9.2, 22.8), (1.6, 22.8)]
STAR = [(12, .6), (12.55, 2.05), (14, 2.6), (12.55, 3.15), (12, 4.6), (11.45, 3.15), (10, 2.6), (11.45, 2.05)]


def canvas():
    return Image.new("L", (GRID * S, GRID * S), 0)


def swan(place):
    image = canvas()
    draw = ImageDraw.Draw(image)
    at = lambda points: [tuple(v * S for v in place(x, y)) for x, y in points]  # noqa: E731
    for shape in (BODY, BEAK, WING, BASE):
        draw.polygon(at(shape), 255)
    draw.line(at(FEATHER), 0, int(.55 * S))
    return image


def ring(cx, cy, rx, ry, side, top):
    image = canvas()
    draw = ImageDraw.Draw(image)
    draw.ellipse([(cx - rx) * S, (cy - ry) * S, (cx + rx) * S, (cy + ry) * S], fill=255)
    draw.ellipse([(cx - rx + side) * S, (cy - ry + top) * S, (cx + rx - side) * S, (cy + ry - top) * S], fill=0)
    return image


def star():
    image = canvas()
    ImageDraw.Draw(image).polygon([(x * S, y * S) for x, y in STAR], 255)
    return image


def arch():
    return [swan(lambda x, y: (x, y)), swan(lambda x, y: (GRID - x, y)), star()]


def halo_swan():
    """The game's swan without its crown, a little smaller, below the ring."""
    big, small = GRID * S, int(GRID * S * .9)
    mark = Image.open(GLYPHS / "wing_0.png").getchannel("A").resize((big, big), Image.LANCZOS)
    ImageDraw.Draw(mark).rectangle((0, 0, big, int(3.6 * S)), fill=0)
    image = canvas()
    image.paste(mark.resize((small, small), Image.LANCZOS), ((big - small) // 2, big - small))
    return image


def own_halo_swan():
    """Fallback: one own swan, centred, below the ring."""
    return swan(lambda x, y: (x * .92 + 5.6, y * .86 + 4.0))


def simplify(points, tolerance):
    """Douglas-Peucker on an open line."""
    (ax, ay), (bx, by) = points[0], points[-1]
    length = math.hypot(bx - ax, by - ay)
    away = [abs((bx - ax) * (ay - y) - (ax - x) * (by - ay)) / length if length else math.hypot(x - ax, y - ay) for x, y in points]
    far = max(range(len(points)), key=away.__getitem__)
    if away[far] <= tolerance:
        return [points[0], points[-1]]
    return simplify(points[:far + 1], tolerance)[:-1] + simplify(points[far:], tolerance)


def outline(images):
    """Traced outlines of the joined shapes (inside on the left); glyphs.js fills them even-odd."""
    joined = Image.new("L", images[0].size, 0)
    for image in images:
        joined = ImageChops.lighter(joined, image)
    width, height = joined.size
    pixel = joined.load()
    inside = lambda x, y: 0 <= x < width and 0 <= y < height and pixel[x, y] > 127  # noqa: E731
    after = {}
    for y in range(height):
        for x in range(width):
            if pixel[x, y] > 127:
                for neighbour, start, end in (((x, y - 1), (x + 1, y), (x, y)), ((x - 1, y), (x, y), (x, y + 1)),
                                              ((x, y + 1), (x, y + 1), (x + 1, y + 1)), ((x + 1, y), (x + 1, y + 1), (x + 1, y))):
                    if not inside(*neighbour):
                        after.setdefault(start, []).append(end)
    number = lambda v: f"{v / S:.2f}".rstrip("0").rstrip(".")  # noqa: E731
    paths = []
    while after:
        start = next(iter(after))
        line = [start]
        while line[-1] in after:
            ends = after[line[-1]]
            line.append(ends.pop())
            if not ends:
                del after[line[-2]]
            if line[-1] == start:
                break
        if len(line) > 60:
            half = len(line) // 2
            points = simplify(line[:half + 1], 1.7)[:-1] + simplify(line[half:], 1.7)[:-1]
            paths.append("M" + "L".join(f"{number(x)} {number(y)}" for x, y in points) + "Z")
    return paths


def main(argv):
    if "--paths" in argv:
        print(json.dumps(outline(arch())))
        print(json.dumps(outline([own_halo_swan(), ring(12, 2.9, 5.2, 2.1, 1.4, .95)])))
        return
    layers = {"arch": arch(), "halo": [halo_swan(), ring(12.5, 2.5, 5.5, 2, 1.6, 1.05)]}
    for name, images in layers.items():
        for i, image in enumerate(images):
            alpha = image.resize((SIZE, SIZE), Image.LANCZOS)
            layer = Image.new("RGBA", alpha.size, (0, 0, 0, 0))
            layer.putalpha(alpha)
            layer.save(GLYPHS / f"{name}_{i}.png")
            print(f"{name}_{i}.png")


if __name__ == "__main__":
    main(sys.argv[1:])
