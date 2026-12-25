"""Remove recognized glyphs and fit localized text into the same footprint."""

from functools import lru_cache
from pathlib import Path
import re
import unicodedata

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage


CANVAS = (1280, 720)
DIGITS = re.compile(r"\d+(?:[.,]\d+)*")
LUMINANCE = np.array([0.299, 0.587, 0.114], dtype=np.float32)
HOME_NAV_COLUMNS = ((390, 502), (509, 622), (628, 742), (749, 858), (865, 989), (997, 1121), (1126, 1253))


def source_text(value):
    return " ".join(unicodedata.normalize("NFKC", value).split())


@lru_cache(maxsize=96)
def font(face, size):
    return ImageFont.truetype(str(face), size)


# Font sizes: one size per text role, taken from the source glyphs and snapped to these steps, so labels
# of the same kind look alike on a page instead of each being fitted to its own box.
SIZE_STEPS = (10, 12, 14, 16, 18, 20, 22, 24, 26, 28, 32, 36, 40, 48)
# Without the source text, an in-game glyph is taken as 0.66 of its PP-OCR line height (283 Stage frames,
# 2026-12-18). The line height alone misjudges kana lines, whose boxes are lower than kanji lines of the same size.
SOURCE_EM = 0.66
# Ink height limits of the fixed controls (painted area, in canvas pixels).
CONTROL_CAPS = {
    "sidebar": (0.86, 23), "pill": (0.89, 16), "sidebar_timer": (1.0, 17),
    "shortcut": (0.90, 15), "home_nav": (0.95, 24), "action": (1.06, 29), "bulk_action": (1.02, 27),
    "item_title": (1.0, 19), "fine_print": (0.94, 15), "help_title": (1.16, 30),
}
_ROLES = {
    "": "body", "help_line": "body", "fine_print": "body",
    "pill": "caption", "item_title": "caption", "sidebar_timer": "caption", "shortcut": "caption",
    "help_title": "title", "action": "button", "bulk_action": "button", "home_nav": "button", "sidebar": "button",
}
# Source sizes of one role closer than SAME_SIZE_GAP (neighbour to neighbour) are one size on the page, as long as
# the group spans at most SAME_SIZE_SPAN; a wider group is split at its largest gap.
SAME_SIZE_GAP, SAME_SIZE_SPAN = 1.1, 1.25

def text_role(control):
    """body / caption / button / title; None for fixed layouts that keep their own reviewed size."""
    return _ROLES.get(control)


def snap_size(value):
    return min(SIZE_STEPS, key=lambda step: (abs(step - value), step))


def _advance_units(text):
    """Width of a game text in glyph advances: Japanese full width, Latin letters and digits about half."""
    return sum(1.0 if not ch.isascii() else 0.3 if ch in " .,:;!|'" else 0.6 for ch in text)


def source_em(box, sources=()):
    """The game's glyph size for an OCR line: a share of its height, raised to its width per glyph advance when
    that is larger (a kana line has a lower box than a kanji line of the same size)."""
    w, h = box[2], box[3]
    units = sum(_advance_units(text) for text in sources)
    if units >= 3:  # the padding dominates the width of a one- or two-glyph word
        # PP-OCR pads a line by about 0.15 of its height on each side.
        return min(max((w - 0.3 * h) / units, h * SOURCE_EM), h * 0.8)
    return h * SOURCE_EM


def preferred_size(height, control="", em=None):
    """The font size matching a source glyph size (or line height), within the control's ink limit."""
    size = snap_size(height * SOURCE_EM if em is None else em)
    if control in CONTROL_CAPS:
        trim, cap = CONTROL_CAPS[control]
        if control == "action" and height > 44:
            cap = min(43, round(height * 0.68))
        limit = min(cap, round(height * trim) - 2) / 1.05
        size = min(size, max([step for step in SIZE_STEPS if step <= limit], default=SIZE_STEPS[0]))
    return size


def _sources(box, readings):
    x, y, w, h = box
    exact = [text for other, text in readings if tuple(other) == tuple(box)]
    return exact or [text for (a, b, c, d), text in readings
                     if x <= a + c / 2 < x + w and y <= b + d / 2 < y + h and c <= w + 2]


def harmonized_sizes(labels, readings=()):
    """One size per role on a frame. Source sizes of a role are grouped where they sit close together (OCR boxes of
    one text size differ by a few pixels); each group is painted at the snapped median of its group.

    readings: the frame's (box, source text) lines, used to measure the source glyphs under each label.
    """
    ems = [source_em(label.box, _sources(label.box, readings)) for label in labels]
    sizes = [None] * len(labels)
    for role in {text_role(label.control) for label in labels} - {None}:
        members = sorted((ems[i], i) for i, label in enumerate(labels) if text_role(label.control) == role)
        groups = [[members[0]]]
        for previous, current in zip(members, members[1:]):
            if current[0] > previous[0] * SAME_SIZE_GAP:
                groups.append([])
            groups[-1].append(current)
        pending, groups = groups, []
        while pending:
            group = pending.pop()
            if group[-1][0] <= group[0][0] * SAME_SIZE_SPAN:
                groups.append(group)
                continue
            cut = max(range(1, len(group)), key=lambda k: group[k][0] / group[k - 1][0])
            pending += [group[:cut], group[cut:]]
        for group in groups:
            median = group[len(group) // 2][0] if len(group) % 2 else (group[len(group) // 2 - 1][0] + group[len(group) // 2][0]) / 2
            for _, index in group:
                sizes[index] = preferred_size(labels[index].box[3], labels[index].control, median)
    return sizes


def _paint_fitted(patch, text, face, slot, height, color, align="center", stroke=None, stroke_width=0,
                  size=None, room=(0, 0)):
    """Draw text in slot (x, y, w, h) of patch. Returns (patch, added_left) or None when nothing fits.

    Without size, the largest size that fits is used (fixed layouts). With size, that size is kept; a text wider than
    the slot first spreads into the patch's own margins, then widens the patch by up to room (left, right) pixels,
    and only then steps down in size.
    """
    x, y, w, h = slot
    if size is None:
        sizes = range(height + 3, 8, -1)
    else:
        # Below 0.6 of the role size a label reads as a different kind of text: keep the source instead.
        floor = max(9, round(size * 0.6))
        sizes = [size] + [step for step in reversed(SIZE_STEPS) if floor <= step < size] + ([floor] if floor < size else [])
    for candidate in sizes:
        fitted = font(face, candidate)
        # An outline thick enough for a button caption smears small glyphs: thinner below 18 px, none below 13 px.
        width = 0 if candidate < 13 else stroke_width if candidate >= 18 else min(stroke_width, 1)
        tx, ty, ex, ey = fitted.getbbox(text, stroke_width=width)
        if ey - ty > height:
            continue
        need = ex - tx - w
        if need <= 0:
            left, right = x, x + w
        elif size is None:
            continue
        else:
            inner_left, inner_right = x, patch.width - x - w
            if align == "left":
                spare_left, spare_right = 0, inner_right + room[1]
            else:
                spare_left, spare_right = inner_left + room[0], inner_right + room[1]
            if need > spare_left + spare_right:
                continue
            grow_left = min(spare_left, max(need // 2, need - spare_right)) if align != "left" else 0
            left, right = x - grow_left, x + w + need - grow_left
        added_left = max(0, -left)
        added_right = max(0, right - patch.width)
        if added_left or added_right:
            wider = Image.new("RGBA", (patch.width + added_left + added_right, patch.height))
            wider.paste(patch, (added_left, 0))
            patch, left, right = wider, left + added_left, right + added_left
        ink = Image.new("RGBA", patch.size)
        span = right - left
        tx = left - tx if align == "left" else left + (span - ex - tx) / 2
        ImageDraw.Draw(ink).text((tx, y + (h - ey - ty) / 2), text, font=fitted, fill=color,
                                stroke_width=width, stroke_fill=stroke)
        patch.alpha_composite(ink)
        return patch, added_left
    return None


def _paint_text(patch, text, face, slot, height, color, align="center", stroke=None, stroke_width=0):
    """Fixed layouts: the largest size that fits the slot, drawn onto patch in place."""
    return _paint_fitted(patch, text, face, slot, height, color, align, stroke, stroke_width) is not None


def _room(left, right, image_width):
    grow = max(6, round((right - left) * 0.2))
    return min(grow, left), min(grow, image_width - right)


def _fill_from_neighbours(strip, mask, surface, unavailable=None):
    """Interpolate between clean pixels on the same row and column."""
    value = surface[mask].copy() * 0.0025
    weight = np.full((len(value), 1), 0.0025, dtype=np.float32)
    rows, cols = np.where(mask)
    holes = mask if unavailable is None else unavailable
    for pixels, blocked, ys, xs in ((strip, holes, rows, cols), (strip.swapaxes(0, 1), holes.T, cols, rows)):
        columns = np.arange(pixels.shape[1], dtype=np.int32)
        first = np.maximum.accumulate(np.where(blocked, -1, columns), axis=1)[ys, xs]
        last = np.minimum.accumulate(np.where(blocked, pixels.shape[1], columns)[:, ::-1], axis=1)[:, ::-1][ys, xs]
        valid = (first >= 0) & (last < pixels.shape[1])
        low, high = first[valid], last[valid]
        span = (high - low).astype(np.float32)
        fraction = ((xs[valid] - low) / span).astype(np.float32)[:, None]
        blend = pixels[ys[valid], low] * (1 - fraction) + pixels[ys[valid], high] * fraction
        confidence = (1 / (span + 1) ** 2)[:, None]
        value[valid] += blend * confidence
        weight[valid] += confidence
    return value / weight


def _row_backdrop(strip, side):
    """Use matching margins as donors, rejecting the ends of long glyphs."""
    left = np.median(strip[:, :side], axis=1)
    right = np.median(strip[:, -side:], axis=1)
    good = np.max(np.abs(left - right), axis=1) < 18
    if good.mean() < 0.55:
        return None
    trace = (left + right) / 2
    if not good.all():
        for channel in trace.T:
            channel[~good] = np.interp(np.flatnonzero(~good), np.flatnonzero(good), channel[good])
    surface = np.broadcast_to(trace[:, None], strip.shape)
    if (np.max(np.abs(strip - surface), axis=2) < 10).mean() < 0.44:
        return None
    return surface


def _control_patch(image, box, text, font_dir, control, align, size=None):
    x, y, w, h = box
    trim, cap = CONTROL_CAPS[control]
    if control == "action" and h > 44:
        cap = min(43, round(h * 0.68))
    height = round(h * trim)
    center = y + h // 2 + (2 if control == "sidebar" else 1)
    top, bottom = max(0, center - height // 2), min(image.height, center + (height + 1) // 2)
    left, right = max(0, x - 3), min(image.width, x + w + 3)
    if control == "help_title":
        # The lower shadow of the heading extends past the OCR box.
        top, bottom = max(0, y - 6), min(image.height, y + h + 8)
        left, right = max(0, x - 8), min(image.width, x + w + 8)
    elif control == "sidebar":
        left, right = max(31, left), min(159 if center < 245 else 175, right + 3)
    elif control == "shortcut":
        left, right = 30, 95
    elif control == "sidebar_timer":
        left, right = max(32, left), min(172, right)
    elif control == "bulk_action":
        left, right = 1111, 1247
    elif control == "home_nav":
        for col_left, col_right in HOME_NAV_COLUMNS:
            if col_left <= x + w // 2 <= col_right:
                left, right = max(left, col_left), min(right, col_right)
                break
        if left < 861:
            top, bottom = max(top, 670), min(bottom, 699)
        elif left >= 997:
            top, bottom = max(top, 642), min(bottom, 672)
        else:
            # The current layout includes a counter below the 283 Stage
            # caption. Older layouts put the caption at the bottom instead.
            if center < 666:
                top, bottom = 642, 672
            else:
                top, bottom = max(top, 663), min(bottom + 2, 693)
    if right - left < 8 or bottom - top < 8:
        return None
    strip = np.asarray(image.crop((left, top, right, bottom)), dtype=np.float32)
    colored_nav = control == "home_nav" and left >= 862
    side = 2 if colored_nav else max(2, min(5, strip.shape[1] // 8))
    quantile = 75 if control == "shortcut" else 50
    start = np.percentile(strip[:, :side], quantile, axis=1)
    end = np.percentile(strip[:, -side:], quantile, axis=1)
    if control == "sidebar" and right == 159:
        end = start
    if colored_nav or control in ("item_title", "help_title"):
        # The far-left and far-right edges are narrow; a glyph can touch one
        # of them for a few rows. Smooth the edge traces through those rows.
        start = ndimage.median_filter(start, size=(5, 1))
        end = ndimage.median_filter(end, size=(5, 1))
    ramp = np.linspace(0, 1, strip.shape[1], dtype=np.float32)[None, :, None]
    surface = start[:, None] * (1 - ramp) + end[:, None] * ramp
    caption = control == "action" and w > 6 * h and np.median(strip) > 195
    if caption:
        # Fine help captions have a white outline on a pale panel. Its
        # nearly neutral base colour repeats on both sides of the lettering.
        margins = np.asarray(image.crop((left, max(0, top - 3), right, min(image.height, bottom + 3))))
        margins = np.concatenate([margins[:3], margins[-3:]])
        neutral = (np.ptp(margins, axis=2) <= 8) & (margins[:, :, 0] > 210)
        if neutral.mean() > 0.7 and np.std(margins[:, :, 0][neutral]) < 6:
            base = np.median(margins[:, :, 0][neutral])
            surface = np.full_like(strip, base)
        else:
            caption = False
    elif control == "item_title":
        clean = _row_backdrop(strip, 3)
        if clean is not None:
            surface = clean
    if control == "fine_print":
        above = np.mean(strip[:2], axis=0)
        below = np.mean(strip[-2:], axis=0)
        vertical = np.linspace(0, 1, strip.shape[0], dtype=np.float32)[:, None, None]
        surface = above[None, :] * (1 - vertical) + below[None, :] * vertical
    backdrop = np.median(surface.reshape(-1, 3), axis=0)
    pill = control in ("pill", "sidebar_timer")
    glossy = control in ("action", "bulk_action", "home_nav", "help_title")
    light = pill or backdrop @ LUMINANCE < 155 or (glossy and np.ptp(backdrop) > 76)
    if control == "action" and light and np.ptp(backdrop) < 32 and np.percentile(strip @ LUMINANCE, 95) < 165:
        # Disabled grey buttons darken both the face and the lettering.
        light = False
    if pill:
        # The game's dark label capsules have a common fill within each row.
        levels = strip @ LUMINANCE
        shade = levels <= np.percentile(levels, 42)
        backdrop = np.median(strip[shade], axis=0)
        surface = np.broadcast_to(backdrop, strip.shape)
    residual = (strip - surface) @ LUMINANCE
    contrast = residual if light else -residual
    strong = contrast > 23
    if pill:
        # A white border or a neighbouring caption must not seed the mask.
        capsule = np.max(np.abs(strip - backdrop), axis=2) < 13
        dark_rows = np.flatnonzero(capsule.mean(axis=1) > 0.32)
        if not dark_rows.size:
            return None
        row_support = ndimage.maximum_filter1d(capsule, size=5, axis=0)
        interior = (row_support.cumsum(axis=1) >= 2) & (row_support[:, ::-1].cumsum(axis=1)[:, ::-1] >= 2)
        interior[:dark_rows[0]] = False
        interior[dark_rows[-1] + 1:] = False
        strong &= interior
    if not pill and not 0.04 <= strong.mean() <= 0.65 and 0.04 <= (-contrast > 23).mean() <= 0.65:
        # The face colour guessed the wrong lettering polarity (dark text on a coloured button, white text on a
        # pale gradient header): the opposite polarity holds the glyphs.
        light = not light
        contrast = -contrast
        strong = contrast > 23
    if not 0.04 <= strong.mean() <= 0.65:
        return None
    ink = np.median(strip[contrast >= np.percentile(contrast[strong], 70)], axis=0)
    if control == "shortcut":
        ink = np.array([117, 111, 143])
    stroke = None
    stroke_width = 0
    if light and glossy and np.ptp(backdrop) > 65:
        shell = ndimage.binary_dilation(strong, iterations=2) & (residual < -13)
        edge_color = np.median(strip[shell], axis=0) if np.count_nonzero(shell) >= 8 else backdrop * 0.77
        stroke = (*tuple(np.round(edge_color).astype(int)), 255)
        stroke_width = 2 if cap >= 23 else 1
    elif control == "fine_print" and not light:
        stroke = (255, 255, 255, 255)
        stroke_width = 1
    # Include the outline and its antialiased edge while retaining pixels that
    # still match the estimated background. A full strip replacement would
    # remove the buttons' sparkles and gradients.
    nearby = ndimage.binary_dilation(strong, iterations=5 if stroke else (2 if pill else 4))
    difference = np.max(np.abs(strip - surface), axis=2)
    mask = nearby & (difference > 8)
    if caption:
        mask = ndimage.binary_dilation(strong, iterations=7) & (difference > 2)
    if control == "help_title" and image.size == CANVAS and backdrop[1] > backdrop[0] + 95:
        # Sample the same header's unlettered diagonal texture, clear of
        # the portrait, page number and stars. Mask the green outline too.
        sample = np.asarray(image.crop((710, top, 770, bottom)))
        surface = sample[:, (np.arange(left, right) - 710) % sample.shape[1]]
        mask = ndimage.binary_dilation(strong, iterations=9)
    if pill:
        mask = interior & (difference > 4)
    blocked = ndimage.binary_dilation(mask, iterations=2) if colored_nav else None
    if colored_nav and left < 997 and backdrop[2] - backdrop[0] > 80:
        # The blue stage tile has a dark cyan outline that is close in luma
        # to the background. Use the tile's blue ramp as the donor palette.
        red, green, blue = strip.transpose(2, 0, 1)
        donors = (red >= 62) & (red <= 140) & (green - red >= 54) & (green - red <= 80) & (blue >= 242)
        if donors.mean() >= 0.13:
            mask = ndimage.binary_dilation(strong, iterations=7) & ~donors
            blocked = ~donors
    rgba = np.zeros((*mask.shape, 4), dtype=np.uint8)
    if control == "fine_print":
        # This known notice sits directly on scenery. Restore its complete
        # outlined text band using the original pixels just above and below it.
        rows = np.arange(strip.shape[0])
        fade = np.minimum(rows, rows[::-1]).clip(0, 2) / 2
        rgba[:, :, :3] = surface.clip(0, 255).astype(np.uint8)
        rgba[:, :, 3] = (fade[:, None] * 255).astype(np.uint8)
    else:
        smooth = pill or caption or control in ("item_title", "help_title")
        filled = surface[mask] if smooth else _fill_from_neighbours(strip, mask, surface, blocked)
        rgba[mask, :3] = filled.clip(0, 255).astype(np.uint8)
        rgba[mask, 3] = 255
    patch = Image.fromarray(rgba)
    face = font_dir / "msyhbd.ttc"
    text_left = max(0, x - left) if align == "left" else 0
    # Fixed-column controls stay inside their column; free controls may widen a little before shrinking.
    fixed = control in ("sidebar", "shortcut", "sidebar_timer", "bulk_action", "home_nav")
    painted = _paint_fitted(patch, text, face, (text_left, 0, patch.width - text_left, patch.height),
                            min(cap, patch.height - 2), (*tuple(ink.astype(int)), 255), align=align, stroke=stroke,
                            stroke_width=stroke_width, size=size or preferred_size(h, control),
                            room=(0, 0) if fixed else _room(left, right, image.width))
    if painted:
        patch, added = painted
        return (left - added, top, left - added + patch.width, bottom), patch
    return None


def _banner_patch(image, box, text, font_dir, control):
    """Restore the striped background from the two margins of a fixed banner."""
    x, y, w, h = box
    strip = np.asarray(image.crop((x, y, x + w, y + h)), dtype=np.float32)
    if control == "pass_offer":
        # The jewel is flush with the right edge, so sample above and below.
        start = np.median(strip[:2], axis=0)
        end = np.median(strip[-2:], axis=0)
        ramp = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
        surface = start[None, :] * (1 - ramp) + end[None, :] * ramp
    else:
        start = np.median(strip[:, :4], axis=1)
        end = np.median(strip[:, -4:], axis=1)
        ramp = np.linspace(0, 1, w, dtype=np.float32)[None, :, None]
        surface = start[:, None] * (1 - ramp) + end[:, None] * ramp
    color, border, height, stroke = {
        "pass_offer": ("#9a39d2", "#ffffff", 27, 2),
        "report_next": ("#ffde35", "#721056", 46, 3),
    }[control]
    patch = Image.fromarray(surface.astype(np.uint8)).convert("RGBA")
    if _paint_text(patch, text, font_dir / "msyhbd.ttc", (0, 0, w, h), height, color,
                   stroke=border, stroke_width=stroke):
        return (x, y, x + w, y + h), patch
    return None


def _news_tab(image, box, text, font_dir):
    x, y, w, h = box
    sidebar = x < 200
    if sidebar:
        x, w = 26, 152
        if 401 <= y <= 425:
            y, h = 412, 55
        elif y in range(300, 329):
            y, h = 308, 25
        elif y in range(329, 360):
            y, h = 333, 31
    source = np.asarray(image.crop((x, y, x + w, y + h)), dtype=np.float32)
    # Use the edges inside the button, excluding the speech bubble and link icons.
    side = np.concatenate((source[:, :3], source[:, -3:]), axis=1)
    paper = np.median(side, axis=1)
    paper = ndimage.median_filter(paper, size=(5, 1))
    selected = (source[:, :, 0] - source[:, :, 1] > 85).mean() > .025
    patch = Image.fromarray(np.repeat(paper[:, None], w, axis=1).astype(np.uint8)).convert("RGBA")
    _paint_text(patch, text, font_dir / "msyhbd.ttc", (0, 0, w, h), min(h, 26 if sidebar else 22),
                "#ff439e" if selected else "#60546b", stroke="white", stroke_width=1)
    return (x, y, x + w, y + h), patch


def _event_patch(image, box, text, font_dir, control):
    x, y, w, h = box
    strip = np.asarray(image.crop((x, y, x + w, y + h)), dtype=np.float32)
    ramp = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
    top, bottom = np.median(strip[:2], axis=0), np.median(strip[-2:], axis=0)
    surface = ndimage.gaussian_filter(top * (1 - ramp) + bottom * ramp, sigma=(0, 1.5, 0))
    if control == "event_deadline":
        ink, outline, size = "white", None, 20
    elif h < 25:
        surface[:] = (249, 240, 222)
        ink, outline, size = "#665a6d", "white", 15
    else:
        # Match the cool gradient in the lower half of the circular menu tiles.
        surface = np.array([226, 230, 255]) * (1 - ramp) + np.array([202, 209, 249]) * ramp
        surface = np.broadcast_to(surface, strip.shape)
        ink, outline, size = "#867a9c", "white", 22
    patch = Image.fromarray(surface.astype(np.uint8)).convert("RGBA")
    if _paint_text(patch, text, font_dir / "msyhbd.ttc", (0, 0, w, h), size, ink,
                   stroke=outline, stroke_width=int(outline is not None)):
        return (x, y, x + w, y + h), patch
    return None


def render_patch(image, box, text, font_dir: Path, *, align="center", control="", size=None):
    """Return a transparent patch and its position, or keep the source visible.

    size: the font size chosen for this label's role on the frame (see harmonized_sizes); fixed layouts ignore it.
    """
    x, y, w, h = box
    if w < 8 or h < 8 or not (0 <= x < x + w <= image.width and 0 <= y < y + h <= image.height):
        return None
    if control == "news_tab":
        return _news_tab(image, box, text, font_dir)
    if control == "help_line":
        # A single help sentence can mix red emphasis and gray letters.
        # Restore both colours together on plain paper, keeping the row tint.
        block = np.asarray(image.crop((x, y, x + w, y + h)).convert("RGB"))
        shade = np.percentile(block, 80, axis=(0, 1))
        # Paper must dominate: white letters on a dark name plate also have a light 80th percentile.
        if min(shade) >= 211 and np.ptp(shade) < 24 and np.percentile(block, 50) >= 190:
            margin = min(7, x, image.width - x - w)
            pad = min(2, y, image.height - y - h)
            patch = Image.new("RGBA", (w + margin * 2, h + pad * 2), tuple(map(int, shade)))
            pink = (block[:, :, 0].astype(int) - block[:, :, 1] > 55).mean() > 0.06
            painted = _paint_fitted(patch, text, font_dir / "msyhbd.ttc", (margin, pad, w, h), h - 4,
                                    "#dd5789" if pink else "#605665", align=align,
                                    size=size or preferred_size(h, "help_line"),
                                    room=_room(x - margin, x + w + margin, image.width))
            if painted:
                patch, added = painted
                return (x - margin - added, y - pad, x - margin - added + patch.width, y + h + pad), patch
        control = ""
    if control in ("stage_logo", "stage_caption", "stage_metric", "stage_drag", "stage_rule"):
        if control == "stage_logo":
            # Keep the dotted paper visible along the edges of the lettering.
            strip = image.crop((x, y, x + w, y + h)).convert("RGBA")
            patch = strip.crop((0, 0, w, 2)).resize((w, h))
            patch = Image.blend(patch, Image.new("RGBA", (w, h), "white"), 0.55)
            height, color, stroke, width = 88, "white", "#e957a4", 7
        elif control == "stage_metric":
            patch = image.crop((x, y - 1, x + w, y)).resize((w, h)).convert("RGBA")
            patch.paste(image.crop((x, y + h, x + w, y + h + 1)).resize((w, 11)), (0, 13))
            height, color, stroke, width = 22, "#605365", "white", 2
        elif control == "stage_drag":
            patch = image.crop((x, y - 1, x + w, y)).resize((w, h)).convert("RGBA")
            height, color, stroke, width = 19, "white", None, 0
        elif control == "stage_rule":
            patch = image.crop((x - 3, y, x, y + h)).resize((w, h)).convert("RGBA")
            if not text:
                return (x, y, x + w, y + h), patch
            height, color, stroke, width = 17, "#605365", None, 0
        else:
            patch = image.crop((x, y, x + 3, y + h)).resize((w, h)).convert("RGBA")
            locked = x > 640 and sum(patch.getpixel((0, h // 2))[:3]) < 390
            height, color = min(h - 2, 28), "#ad978c" if locked else "white"
            stroke, width = ("#73351c" if locked else "#e957a4"), 2
        if _paint_text(patch, text, font_dir / "msyhbd.ttc", (0, 0, w, h), height, color,
                       align=align, stroke=stroke, stroke_width=width):
            return (x, y, x + w, y + h), patch
        return None
    if control in ("event_tile", "event_deadline"):
        return _event_patch(image, box, text, font_dir, control)
    if control in ("pass_offer", "report_next"):
        return _banner_patch(image, box, text, font_dir, control)
    if h > 96:
        return None
    if control:
        painted = _control_patch(image, box, text, font_dir, control, align, size)
        if painted is None and control == "pill":
            # Not one of the dark capsules (a grey header bar): paint it as a plain caption.
            painted = _control_patch(image, box, text, font_dir, "item_title", align, size)
        return painted
    pad = min(7, max(3, h // 5))
    left, top = max(0, x - pad), max(0, y - pad)
    right, bottom = min(image.width, x + w + pad), min(image.height, y + h + pad)
    block = np.asarray(image.crop((left, top, right, bottom)), dtype=np.float32)
    dx, dy = x - left, y - top
    core = np.s_[dy:dy + h, dx:dx + w]

    # A median wider than the typical stroke estimates the surface under the
    # letters and preserves gradients on buttons and shaded dialogue panels.
    edge = np.ones(block.shape[:2], dtype=bool)
    edge[core] = False
    background = np.median(block[edge], axis=0)
    variation = np.percentile(np.max(np.abs(block[edge] - background), axis=1), 80)
    clean = _row_backdrop(block, pad) if variation > 14 and w >= 2 * h else None
    flat = variation <= 14 or clean is not None
    if flat:
        surface = clean if clean is not None else np.broadcast_to(background, block.shape)
    else:
        radius = min(15, max(5, (h // 2) | 1))
        surface = ndimage.median_filter(block, size=(radius, radius, 1))
    residual = block - surface
    luma = residual @ LUMINANCE
    local_luma = luma[core]
    polarity = 1 if np.count_nonzero(local_luma > 35) >= np.count_nonzero(local_luma < -35) else -1
    contrast = polarity * luma
    strength = float(np.percentile(contrast[core], 85))
    if strength < 19:
        return None
    strong = contrast[core] >= max(18, strength * 0.38)
    neutral_background = np.ptp(background) < 25
    neutral_colors = np.ptp(block, axis=2) <= 46
    neutral_ink = neutral_background and np.count_nonzero(strong & neutral_colors[core]) >= 0.58 * np.count_nonzero(strong)
    if neutral_ink:
        # Do not erase a coloured icon when the OCR rectangle includes its edge.
        strong &= neutral_colors[core]
        if not DIGITS.search(text):
            occupied = np.flatnonzero(strong.sum(axis=0) >= 2)
            if occupied.size:
                groups = np.split(occupied, np.flatnonzero(np.diff(occupied) > max(5, h * 0.4)) + 1)
                main = max(groups, key=lambda group: strong[:, group].sum())
                if strong[:, main].sum() >= 0.84 * strong.sum():
                    strong[:, :main[0]] = False
                    strong[:, main[-1] + 1:] = False
    density = strong.mean()
    if not 0.045 <= density <= 0.58:
        return None
    core_pixels = block[core][strong]
    if variation > 45 and not neutral_background and (np.ptp(block[core], axis=2) > 105).mean() >= 0.20:
        return None
    ink_values = contrast[core][strong]
    color = tuple(np.median(core_pixels[ink_values >= np.percentile(ink_values, 65)], axis=0).astype(int))

    # Include adjacent anti-aliased and shadow pixels while retaining pixels
    # outside the local glyph mask, including the rest of the button or art.
    seed = np.zeros(block.shape[:2], dtype=bool)
    seed[core] = strong
    within_ink = np.max(np.abs(residual), axis=2) >= max(10, strength * 0.16)
    allowed = np.zeros_like(seed)
    allowed[core] = True
    grown = ndimage.binary_dilation(seed, mask=within_ink & allowed | seed, iterations=3)
    mask = ndimage.binary_dilation(grown, iterations=2 if h >= 17 else 1)
    if neutral_ink:
        mask &= np.ptp(block, axis=2) <= 55
    if mask.mean() > 0.8:
        return None
    filled = surface[mask] if flat else _fill_from_neighbours(block, mask, surface)

    face = font_dir / ("msyhbd.ttc" if density >= 0.16 else "msyh.ttc")
    text = text.strip()
    columns = np.flatnonzero(strong.sum(axis=0) >= 2)
    if columns.size:
        start, end = int(columns[0]), int(columns[-1]) + 1
        dx += start
        w = end - start
    rows = np.flatnonzero(strong.sum(axis=1) >= 2)
    ink_top, ink_bottom = (int(rows[0]), int(rows[-1]) + 1) if rows.size else (0, h)
    ink_height = ink_bottom - ink_top
    max_height = max(round(h * 0.76), min(ink_height + 2, h + 1))

    rgba = np.zeros((*mask.shape, 4), dtype=np.uint8)
    rgba[mask, :3] = filled.clip(0, 255).astype(np.uint8)
    rgba[mask, 3] = 255
    painted = _paint_fitted(Image.fromarray(rgba), text, face, (dx, dy + ink_top, w, ink_height), max_height,
                            (*color, 255), align=align, size=size or preferred_size(h),
                            room=_room(left, right, image.width))
    if painted is None:
        return None
    patch, added = painted
    return (left - added, top, left - added + patch.width, bottom), patch
