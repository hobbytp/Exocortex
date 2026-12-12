from __future__ import annotations

from typing import Literal

from PIL import Image, ImageDraw


def mm_to_px(mm: float, dpi: int) -> int:
    return int(round(mm / 25.4 * dpi))


def plan_grid(
    *,
    paper_px: tuple[int, int],
    photo_px: tuple[int, int],
    margin_px: int,
    gap_px: int,
    copies: int | None,
) -> tuple[int, int, list[tuple[int, int]]]:
    paper_w, paper_h = paper_px
    photo_w, photo_h = photo_px

    usable_w = max(0, paper_w - 2 * margin_px)
    usable_h = max(0, paper_h - 2 * margin_px)

    if photo_w <= 0 or photo_h <= 0:
        return 0, 0, []

    cols = (usable_w + gap_px) // (photo_w + gap_px) if usable_w > 0 else 0
    rows = (usable_h + gap_px) // (photo_h + gap_px) if usable_h > 0 else 0

    cols = int(max(0, cols))
    rows = int(max(0, rows))

    if cols == 0 or rows == 0:
        return 0, 0, []

    grid_w = cols * photo_w + (cols - 1) * gap_px
    grid_h = rows * photo_h + (rows - 1) * gap_px

    offset_x = margin_px + max(0, (usable_w - grid_w) // 2)
    offset_y = margin_px + max(0, (usable_h - grid_h) // 2)

    max_copies = cols * rows
    use_copies = max_copies if copies is None else int(min(max_copies, max(0, copies)))

    positions: list[tuple[int, int]] = []
    for idx in range(use_copies):
        r = idx // cols
        c = idx % cols
        x = offset_x + c * (photo_w + gap_px)
        y = offset_y + r * (photo_h + gap_px)
        positions.append((int(x), int(y)))

    return cols, rows, positions


def _max_copies_for_orientation(
    *,
    paper_px: tuple[int, int],
    photo_px: tuple[int, int],
    margin_px: int,
    gap_px: int,
) -> int:
    cols, rows, _ = plan_grid(
        paper_px=paper_px,
        photo_px=photo_px,
        margin_px=margin_px,
        gap_px=gap_px,
        copies=None,
    )
    return cols * rows


def compose_sheet(
    *,
    photo: Image.Image,
    paper_mm: tuple[float, float],
    dpi: int,
    copies: int | None,
    margin_mm: float,
    gap_mm: float,
    orientation: Literal["auto", "portrait", "landscape"],
    cut_lines: bool,
    background_rgb: tuple[int, int, int] = (255, 255, 255),
) -> Image.Image:
    paper_w_mm, paper_h_mm = paper_mm
    paper_portrait = (mm_to_px(paper_w_mm, dpi), mm_to_px(paper_h_mm, dpi))
    paper_landscape = (paper_portrait[1], paper_portrait[0])

    margin_px = mm_to_px(margin_mm, dpi)
    gap_px = mm_to_px(gap_mm, dpi)

    photo_rgb = photo.convert("RGB")
    photo_px = photo_rgb.size

    if orientation == "portrait":
        paper_px = paper_portrait
        orientation_used = "portrait"
    elif orientation == "landscape":
        paper_px = paper_landscape
        orientation_used = "landscape"
    else:
        portrait_max = _max_copies_for_orientation(
            paper_px=paper_portrait,
            photo_px=photo_px,
            margin_px=margin_px,
            gap_px=gap_px,
        )
        landscape_max = _max_copies_for_orientation(
            paper_px=paper_landscape,
            photo_px=photo_px,
            margin_px=margin_px,
            gap_px=gap_px,
        )
        if portrait_max >= landscape_max:
            paper_px = paper_portrait
            orientation_used = "portrait"
        else:
            paper_px = paper_landscape
            orientation_used = "landscape"

    cols, rows, positions = plan_grid(
        paper_px=paper_px,
        photo_px=photo_px,
        margin_px=margin_px,
        gap_px=gap_px,
        copies=copies,
    )

    sheet = Image.new("RGB", paper_px, background_rgb)
    for (x, y) in positions:
        sheet.paste(photo_rgb, (x, y))

    if cut_lines and positions:
        draw = ImageDraw.Draw(sheet)
        line_color = (200, 200, 200)
        photo_w, photo_h = photo_px
        for (x, y) in positions:
            draw.rectangle((x, y, x + photo_w - 1, y + photo_h - 1), outline=line_color, width=1)

    sheet.info["dpi"] = (dpi, dpi)
    sheet.info["layout"] = {
        "paper_px": paper_px,
        "photo_px": photo_px,
        "cols": cols,
        "rows": rows,
        "requested_copies": copies,
        "placed_copies": len(positions),
        "orientation_used": orientation_used,
        "margin_px": margin_px,
        "gap_px": gap_px,
    }
    return sheet
