"""Compose only a pre-cropped one-inch photo. Does not import the AI pipeline."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import math
from pathlib import Path
import sys

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
from src.sheet import compose_sheet
from exo.files import Target, sha256, staged_file
from exo.protocol import emit

SIZE, PAPER, DPI = (295, 413), (1800, 1200), 300
WHITE, LINE = (255, 255, 255), (200, 200, 200)


@dataclass(frozen=True)
class Plan:
    margin: int
    gap: int
    cols: int
    rows: int
    copies: int | None
    cut: bool

    @property
    def capacity(self):
        return self.cols * self.rows

    @property
    def requested(self):
        return self.capacity if self.copies is None else self.copies

    @property
    def placed(self):
        return min(self.requested, self.capacity)

    def positions(self):
        width, height = SIZE
        dx, dy = width + self.gap, height + self.gap
        left = (PAPER[0] - self.cols * dx + self.gap) // 2
        top = (PAPER[1] - self.rows * dy + self.gap) // 2
        for i in range(self.placed):
            row, col = divmod(i, self.cols)
            yield left + col * dx, top + row * dy

    def layout(self):
        return dict(paper_px=PAPER, photo_px=SIZE, cols=self.cols, rows=self.rows,
                    requested_copies=self.copies, placed_copies=self.placed,
                    orientation_used="landscape", margin_px=self.margin, gap_px=self.gap)

    def checks(self):
        return dict(requested=self.requested, placed=self.placed, missing=self.requested-self.placed,
                    capacity=self.capacity, cut_lines=self.cut, paper_px=list(PAPER), dpi=DPI)


def plan(copies, margin, gap, cut):
    if copies is not None and (type(copies) is not int or copies <= 0):
        raise ValueError("copies must be a positive integer")
    for field, value in (("margin", margin), ("gap", gap)):
        if value < 0 or not math.isfinite(value) or not math.isfinite(value / 25.4 * DPI):
            raise ValueError(f"{field} must be finite and nonnegative")
    border, space = (round(n / 25.4 * DPI) for n in (margin, gap))

    def fit(span, dimension):
        available = span - 2 * border
        # Enumerate the physically possible positions independently of compose_sheet.
        return sum(1 for n in range(1, span // dimension + 1)
                   if n * dimension + (n - 1) * space <= available)

    counts = [fit(span, dim) for span, dim in zip(PAPER, SIZE)]
    if min(counts) == 0:
        raise ValueError("sheet capacity is zero")
    return Plan(border, space, *counts, copies, cut)


def read_photo(path, cut):
    with Image.open(path) as original:
        if original.size != SIZE:
            raise ValueError("photo size must be 295x413 pixels")
        rgba = original.convert("RGBA")
        if rgba.getchannel("A").getextrema() != (255, 255):
            raise ValueError("photo contains transparent or translucent pixels")
        photo = rgba.convert("RGB")
    interior = photo.crop((1, 1, SIZE[0]-1, SIZE[1]-1)) if cut else photo
    if interior.getextrema() == ((255, 255),) * 3:
        raise ValueError("blank photo has no visible content")
    return photo


def verify_png(path: Path, photo, expected: Plan):
    """Check every pixel, including unoccupied slots and the one-pixel cutting rules."""
    with Image.open(path) as image:
        if (image.format != "PNG" or image.size != PAPER or image.mode != "RGB"
                or image.info.get("transparency") is not None or getattr(image, "n_frames", 1) != 1):
            raise ValueError("invalid sheet format, dimensions, opacity or orientation")
        dpi = image.info.get("dpi", ())
        if len(dpi) != 2 or not all(abs(n - DPI) <= 1 for n in dpi):
            raise ValueError("invalid sheet DPI")
        slot = photo
        if expected.cut:
            slot = Image.new("RGB", SIZE, LINE)
            slot.paste(photo.crop((1, 1, SIZE[0]-1, SIZE[1]-1)), (1, 1))
        reference = Image.new("RGB", PAPER, WHITE)
        for idx, (x, y) in enumerate(expected.positions(), 1):
            observed = image.crop((x, y, x+SIZE[0], y+SIZE[1]))
            if observed.tobytes() != slot.tobytes():
                raise ValueError(f"incorrect content or cut lines at position {idx}")
            reference.paste(slot, (x, y))
        if image.tobytes() != reference.tobytes():
            raise ValueError("extra content in a margin or an unused slot")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("source", type=Path)
    parser.add_argument("-o", "--output", type=Path)
    parser.add_argument("--copies", type=int)
    parser.add_argument("--margin-mm", type=float, default=5.0)
    parser.add_argument("--gap-mm", type=float, default=2.0)
    parser.add_argument("--cut-lines", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--report-json", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    phase = "input"
    try:
        path = args.output or args.source.with_name(args.source.stem + "-sheet.png")
        target = Target(args.source, path, overwrite=args.overwrite)
        if path.suffix.lower() != ".png":
            raise ValueError("output must be a PNG path")
        expected = plan(args.copies, args.margin_mm, args.gap_mm, args.cut_lines)
        photo = read_photo(target.source, expected.cut)
        limited = expected.placed < expected.requested
        if not limited:
            target.require_full()
        phase = "compose"
        sheet = compose_sheet(photo=photo.copy(), paper_mm=(101.6, 152.4), dpi=DPI,
                              copies=args.copies, margin_mm=args.margin_mm, gap_mm=args.gap_mm,
                              orientation="landscape", cut_lines=args.cut_lines)
        phase = "verify"
        if sheet.info.get("layout") != expected.layout():
            raise ValueError("layout does not match independent plan")
        with staged_file(target.path) as temp:
            sheet.save(temp, format="PNG", dpi=(DPI, DPI))
            verify_png(temp, photo, expected)
            checks = dict(expected.checks(), sha256=sha256(temp))
            phase = "commit"
            saved = target.commit(temp, checks["sha256"], limited=limited)
    except Exception as exc:
        reason = f"{phase}: {exc}"
        print(reason, file=sys.stderr)
        if args.report_json:
            emit({"output": None, "checks": {"stage": phase}, "reason": reason}, 1)
        raise SystemExit(1)
    summary = (f"Requested {expected.requested}, placed {expected.placed}, "
               f"missing {expected.requested - expected.placed}")
    code = 3 if limited else 0
    if args.report_json:
        emit({"output": str(saved), "checks": checks, "reason": summary if limited else None}, code)
    print(f"{summary}. Saved {saved}")
    raise SystemExit(code)


if __name__ == "__main__":
    main()
