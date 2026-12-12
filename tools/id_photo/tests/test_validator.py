import os
import pytest
from PIL import Image
from src.validator import validate_image

def create_dummy_image(path, size, format='JPEG'):
    img = Image.new('RGB', size, color='red')
    img.save(path, format=format)

@pytest.fixture
def valid_image(tmp_path):
    p = tmp_path / "valid.jpg"
    create_dummy_image(p, (800, 600))
    return str(p)

@pytest.fixture
def low_res_image(tmp_path):
    p = tmp_path / "low_res.jpg"
    create_dummy_image(p, (799, 599))
    return str(p)

@pytest.fixture
def wrong_format_image(tmp_path):
    p = tmp_path / "wrong.png"
    create_dummy_image(p, (800, 600), format='PNG')
    return str(p)

def test_validate_valid_image(valid_image):
    assert validate_image(valid_image) == True

def test_validate_not_exist():
    with pytest.raises(FileNotFoundError):
        validate_image("non_existent.jpg")

def test_validate_low_resolution(low_res_image):
    with pytest.raises(ValueError, match="Resolution must be at least 800x600"):
        validate_image(low_res_image)

def test_validate_wrong_format(wrong_format_image):
    # Depending on implementation, checking extension or actual content
    # Requirement says "JPG format". 
    with pytest.raises(ValueError, match="Image must be in JPG format"):
        validate_image(wrong_format_image)
