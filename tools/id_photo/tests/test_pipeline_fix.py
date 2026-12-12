import pytest
from unittest.mock import patch, MagicMock
import numpy as np
from PIL import Image
from src.cli import process_pipeline

@pytest.fixture
def dummy_image():
    return Image.new('RGB', (100, 100), color='white')

@patch('src.cli.remove_background')
@patch('src.cli.detect_face')
@patch('src.cli.calculate_crop_box')
@patch('src.cli.resize_image')
def test_process_pipeline_numpy_array_check(mock_resize, mock_crop, mock_detect, mock_rembg, tmp_path, dummy_image):
    # Setup
    input_path = tmp_path / "input.jpg"
    dummy_image.save(input_path)
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    
    # Mock rembg to return image
    mock_rembg.return_value = dummy_image
    
    # Mock detect_face to return a numpy array (simulating opencv result)
    # This caused the "ambiguous truth value" error before fix
    mock_detect.return_value = np.array([10, 10, 50, 50]) 
    
    # Mock other functions
    mock_crop.return_value = (0, 0, 50, 50)
    mock_resize.return_value = dummy_image
    
    # Execute
    # Should NOT raise ValueError: The truth value of an array with more than one element is ambiguous
    process_pipeline(
        str(input_path),
        str(output_dir),
        ['1inch'],
        'JPG',
        sheet=None,
        paper=None,
        copies=None,
        orientation='auto',
        margin_mm=5.0,
        gap_mm=2.0,
        cut_lines=False,
        sheet_output=None,
    )
    
    # Verify
    mock_detect.assert_called_once()
    mock_crop.assert_called_once()

@patch('src.cli.remove_background')
@patch('src.cli.detect_face')
def test_process_pipeline_no_face(mock_detect, mock_rembg, tmp_path, dummy_image):
    # Setup
    input_path = tmp_path / "input.jpg"
    dummy_image.save(input_path)
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    
    mock_rembg.return_value = dummy_image
    mock_detect.return_value = None
    
    # Execute
    with pytest.raises(ValueError, match="No face detected"):
        process_pipeline(
            str(input_path),
            str(output_dir),
            ['1inch'],
            'JPG',
            sheet=None,
            paper=None,
            copies=None,
            orientation='auto',
            margin_mm=5.0,
            gap_mm=2.0,
            cut_lines=False,
            sheet_output=None,
        )
