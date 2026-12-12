"""A05/A06/A18/A20. Use the photo venv, never load the portrait pipeline."""
from __future__ import annotations

import os
from pathlib import Path
import unittest
import uuid

from PIL import Image, ImageDraw

from support import Case, PHOTO_PY, digest, run
from test_files import junction
from exo.files import approval_for
from exo.protocol import check_result


BLUE = (10, 93, 202)
WHITE = (255, 255, 255)
GRAY = (200, 200, 200)
# Independent reference for 1800x1200, 59 px minimum margin, 24 px gutter.
ORIGINS = [(114 + col * 319, 175 + row * 437) for row in range(2) for col in range(5)]


def make_photo(path, size=(295, 413), *, alpha=None, color=BLUE, pattern=False):
    img = Image.new("RGB", size, color)
    if alpha is not None:
        img = img.convert("RGBA")
        img.putpixel((22, 36), (*color, alpha))
    if pattern:
        ImageDraw.Draw(img).ellipse((80, 60, 155, 300), fill=BLUE)
    img.save(path, format="PNG")
    return path


class Sheet(Case):
    def setUp(self):
        super().setUp()
        self.source = make_photo(self.folder / "一寸 图.png")
        self.target = self.folder / "sheet.png"

    def sheet(self, code, *opts, target=None, overwrite=False):
        self.uid = str(uuid.uuid4())
        path = target or self.target
        if overwrite:
            opts += ("--overwrite", "--snapshot", approval_for(path, self.uid))
        proc = self.invoke(self.source.name, "-o", path, *opts, tool="id-photo-sheet", py=PHOTO_PY)
        result = self.result(proc, code)
        check_result(self.uid, code, proc.stdout)
        return result

    def verify_png(self, path, count, *, cut=True):
        with Image.open(path) as image, Image.open(self.source) as src:
            self.assertEqual(image.size, (1800, 1200))
            self.assertEqual(image.format, "PNG")
            self.assertEqual(image.mode, "RGB")
            for dpi in image.info["dpi"]:
                self.assertAlmostEqual(dpi, 300, delta=1)
            expected = Image.new("RGB", image.size, WHITE)
            for x, y in ORIGINS[:count]:
                expected.paste(src.convert("RGB"), (x, y))
                if cut:
                    ImageDraw.Draw(expected).rectangle((x, y, x+294, y+412), outline=GRAY)
            self.assertTrue(image.tobytes() == expected.tobytes())

    def test_A05_actual_count_and_limited_delivery(self):
        for requested, placed in ((6, 6), (None, 10), (18, 10)):
            with self.subTest(requested=requested):
                target = self.folder / f"output-{requested}.png"
                args = [] if requested is None else ["--copies", str(requested)]
                result = self.sheet(3 if requested == 18 else 0, *args, target=target)
                numbers = result["checks"]
                self.assertEqual(numbers["requested"], requested or 10)
                self.assertEqual(numbers["capacity"], 10)
                self.assertEqual(numbers["placed"], placed)
                self.assertEqual(numbers["missing"], (requested or 10) - placed)
                if requested == 18:
                    for n in ("18", "10", "8"):
                        self.assertIn(n, result["reason"])
                self.verify_png(target, placed)

    def test_A06_zero_capacity(self):
        result = self.sheet(1, "--margin-mm", "200")
        self.assertIn("capacity", result["reason"])
        self.assertFalse(self.target.exists())

    def test_A06_A20_corrupt_after_composition(self):
        self.target.write_bytes(b"previous")
        before = digest(self.target)
        for fault in ("blank", "wrong-photo", "extra", "margin", "rotate", "dimensions",
                      "dpi", "cut", "shift", "missing", "invalid", "layout"):
            with self.subTest(fault=fault):
                p = run([PHOTO_PY, "-IB", "-X", "utf8", Path(__file__).with_name("fault_sheet.py"),
                         fault, self.source, "-o", self.target, "--copies", 6, "--overwrite"], self.folder)
                self.assertEqual(p.returncode, 1, p.stdout)
                self.assertIn("verify", p.stderr)
                self.assertEqual(digest(self.target), before)
                self.assertEqual(set(self.folder.iterdir()), {self.target, self.source})

    def test_A18_full_replacement_and_limited_alternate(self):
        self.target.write_bytes(b"old")
        occupied = self.folder / "sheet-limited-1.png"
        occupied.write_bytes(b"first")
        self.sheet(1)
        self.assertEqual(self.target.read_bytes(), b"old")
        for auth, number in [(False, 2), (True, 3)]:
            result = self.sheet(3, "--copies", "18", overwrite=auth)
            actual = self.folder / f"sheet-limited-{number}.png"
            self.assertEqual(Path(result["output"]), actual)
            self.verify_png(actual, 10)
            self.assertEqual(self.target.read_bytes(), b"old")
            self.assertEqual(occupied.read_bytes(), b"first")
        self.sheet(0, "--copies", "6", overwrite=True)
        self.verify_png(self.target, 6)

    def test_A18_original_is_never_a_target(self):
        before = digest(self.source)
        folder = self.folder / "real"
        folder.mkdir()
        copy = folder / "hardlink.png"
        os.link(self.source, copy)
        alias = self.folder / "alias"
        junction(folder, alias)
        for target in (self.source, folder / ".." / self.source.name, copy, alias / copy.name):
            for copies in ("1", "18"):
                for auth in (False, True):
                    with self.subTest(target=str(target), copies=copies, auth=auth):
                        self.sheet(1, "--copies", copies, target=target, overwrite=auth)
                        self.assertEqual(before, digest(self.source))
                        self.assertFalse(list(self.folder.glob("*-limited-*.png")))

    def test_A20_illegal_fields(self):
        for flag, values in (("--copies", ("0", "-1", "1.2", "NaN")),
                             ("--margin-mm", ("-1", "inf", "nan")),
                             ("--gap-mm", ("-5", "inf", "nan"))):
            for value in values:
                with self.subTest(flag=flag, value=value):
                    result = self.sheet(1, flag, value)
                    self.assertIn(flag[2:].split("-")[0], result["reason"])
                    self.assertFalse(self.target.exists())

    def test_A20_wrong_size_alpha_and_blank(self):
        for opts in (dict(size=(413, 579)), dict(alpha=0), dict(alpha=128), dict(color=WHITE)):
            with self.subTest(opts=opts):
                make_photo(self.source, **opts)
                self.sheet(1, "--copies", "18")
                self.assertFalse(self.target.exists())

    def test_A20_white_background_is_valid(self):
        make_photo(self.source, alpha=255, color=WHITE, pattern=True)
        for cut in (True, False):
            target = self.folder / f"cut-{cut}.png"
            self.sheet(0, "--copies", "6", "--cut-lines" if cut else "--no-cut-lines", target=target)
            self.verify_png(target, 6, cut=cut)

    def test_A20_palette_transparency_and_zero_spacing(self):
        img = Image.new("P", (295, 413), 1)
        img.putpalette([0, 0, 0, *BLUE])
        img.save(self.source, transparency=1)
        self.sheet(1)
        make_photo(self.source)
        result = self.sheet(0, "--margin-mm", "0", "--gap-mm", "0")
        self.assertEqual(result["checks"]["placed"], 12)
        self.assertEqual(result["checks"]["missing"], 0)


if __name__ == "__main__":
    unittest.main()
