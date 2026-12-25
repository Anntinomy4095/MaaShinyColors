import os
from pathlib import Path
import unittest

from PIL import Image, ImageDraw, ImageFont

from agent.core.immersive_translation import CANVAS, render_patch


FONTS = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"


@unittest.skipUnless((FONTS / "msyhbd.ttc").exists(), "需要 Windows 中文字体")
class PaintTests(unittest.TestCase):
    def test_heading_removes_shadow_below_ocr_bounds_and_preserves_neighbour(self):
        green = (75, 235, 100)
        source = Image.new("RGB", CANVAS, green)
        draw = ImageDraw.Draw(source)
        face = ImageFont.truetype(str(FONTS / "msyhbd.ttc"), 31)
        title = "设施强化帮助说明"
        left, top, right, bottom = draw.textbbox((190, 73), title, font=face)
        draw.text((190, 76), title, font=face, fill="#207533", stroke_width=2, stroke_fill="#207533")
        draw.text((190, 73), title, font=face, fill="white", stroke_width=2, stroke_fill="#28bb42")
        draw.rectangle((165, 75, 179, 110), fill="yellow")
        bounds, patch = render_patch(source, (left, top, right-left, bottom-top), "设施", FONTS,
                                     align="left", control="help_title")
        output = source.convert("RGBA")
        output.alpha_composite(patch, bounds[:2])
        self.assertEqual(output.getpixel((179, 90)), (255, 255, 0, 255))
        tail = output.crop((right - 65, top - 3, right + 3, bottom + 6))
        self.assertEqual(tail.getcolors(), [(tail.width * tail.height, (*green, 255))])
