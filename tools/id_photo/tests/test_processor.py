import pytest
from unittest.mock import patch, MagicMock
from PIL import Image
import numpy as np
from src.processor import remove_background, resize_image, calculate_crop_box, crop_with_padding

@pytest.fixture
def dummy_image():
    # Create a 1000x1000 white image
    return Image.new('RGB', (1000, 1000), color='white')

@patch('src.processor.rembg.remove')
def test_remove_background(mock_remove, tmp_path, dummy_image):
    # Setup
    input_path = tmp_path / "input.jpg"
    dummy_image.save(input_path)
    
    # Mock return value of rembg.remove must be RGBA
    rgba_image = dummy_image.convert("RGBA")
    mock_remove.return_value = rgba_image
    
    # Execute
    result = remove_background(Image.open(input_path))
    
    # Verify
    assert isinstance(result, Image.Image)
    assert result.mode == "RGB"
    mock_remove.assert_called_once()

def test_calculate_crop_box():
    # Image size 1000x1000
    # Face at (400, 300, 200, 200) -> Center (500, 400), Width 200, Height 200
    # Goal: Head (Face) takes 2/3 of height.
    # So Target Height = Face Height / (2/3) = 200 / 0.666 = 300.
    # Wait, usually "Head" in ID photo means top of hair to chin. Face detection usually gives forehead to chin or eyebrows to chin.
    # Let's assume the face rect is the "head" for simplicity or add padding.
    # If we assume Face Rect is roughly the head area we want to occupy 2/3.
    # Then Crop Height = 300.
    # Aspect Ratio for 1 inch (25mm x 35mm) = 5:7.
    # Crop Width = Crop Height * (5/7) = 300 * 0.714 = 214.
    
    # Let's implement calculate_crop_box(img_size, face_rect, output_size_mm)
    img_size = (1000, 1000)
    face_rect = (400, 300, 200, 200) # x, y, w, h
    target_mm = (25, 35) # 1 inch
    
    crop_box = calculate_crop_box(img_size, face_rect, target_mm)
    
    # Verify basics
    assert len(crop_box) == 4
    left, top, right, bottom = crop_box
    assert left < right
    assert top < bottom
    # Verify aspect ratio
    crop_w = right - left
    crop_h = bottom - top
    assert abs(crop_w / crop_h - 25/35) < 0.1
    # Verify face containment (Face center should be roughly horizontally centered)
    face_cx = 400 + 100
    crop_cx = left + crop_w / 2
    assert abs(face_cx - crop_cx) < 20 # Tolerance

def test_crop_with_padding_out_of_bounds(dummy_image):
    crop_box = (-10, -20, 110, 120)
    cropped = crop_with_padding(dummy_image, crop_box, fill=(255, 255, 255))
    assert cropped.size == (120, 140)
    assert cropped.getpixel((0, 0)) == (255, 255, 255)

def test_resize_image(dummy_image):
    # 1 inch at 300 dpi: 295 x 413
    target_size = (295, 413)
    resized = resize_image(dummy_image, target_size)
    assert resized.size == target_size
