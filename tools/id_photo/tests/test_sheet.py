import pytest
from PIL import Image

from src.sheet import compose_sheet, mm_to_px, plan_grid


def test_mm_to_px_round_trip_basic():
    assert mm_to_px(25, 300) in (295, 296)


def test_plan_grid_expected_counts():
    paper_px = (100, 100)
    photo_px = (20, 30)
    margin_px = 10
    gap_px = 5
    cols, rows, positions = plan_grid(
        paper_px=paper_px,
        photo_px=photo_px,
        margin_px=margin_px,
        gap_px=gap_px,
        copies=None,
    )
    assert (cols, rows) == (3, 2)
    assert len(positions) == 6


def test_compose_sheet_auto_orientation_prefers_more_copies():
    photo = Image.new("RGB", (413, 579), (255, 255, 255))
    sheet = compose_sheet(
        photo=photo,
        paper_mm=(127, 177.8),
        dpi=300,
        copies=None,
        margin_mm=5,
        gap_mm=2,
        orientation="auto",
        cut_lines=False,
    )
    assert sheet.size == (1500, 2100)
    assert sheet.info["layout"]["placed_copies"] == sheet.info["layout"]["cols"] * sheet.info["layout"]["rows"]
    assert sheet.info["layout"]["requested_copies"] is None


def test_compose_sheet_cut_lines_draws_pixels():
    photo = Image.new("RGB", (295, 413), (255, 255, 255))
    sheet = compose_sheet(
        photo=photo,
        paper_mm=(127, 177.8),
        dpi=300,
        copies=6,
        margin_mm=5,
        gap_mm=2,
        orientation="landscape",
        cut_lines=True,
    )
    assert sheet.size == (2100, 1500)
    margin_px = mm_to_px(5, 300)
    gap_px = mm_to_px(2, 300)
    _, _, positions = plan_grid(
        paper_px=sheet.size,
        photo_px=photo.size,
        margin_px=margin_px,
        gap_px=gap_px,
        copies=6,
    )
    x, y = positions[0]
    assert sheet.getpixel((x, y)) == (200, 200, 200)


def test_compose_sheet_caps_requested_copies():
    photo = Image.new("RGB", (295, 413), (255, 255, 255))
    sheet = compose_sheet(
        photo=photo,
        paper_mm=(101.6, 152.4),
        dpi=300,
        copies=18,
        margin_mm=5,
        gap_mm=2,
        orientation="landscape",
        cut_lines=False,
    )
    assert sheet.info["layout"]["requested_copies"] == 18
    assert sheet.info["layout"]["placed_copies"] < 18
