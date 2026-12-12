import os
from PIL import Image

def validate_image(image_path: str) -> bool:
    """
    Validates the input image.
    Checks:
    1. File existence.
    2. Format (JPG).
    3. Resolution (>= 800x600).
    """
    if not os.path.exists(image_path):
        raise FileNotFoundError(f"File not found: {image_path}")

    try:
        with Image.open(image_path) as img:
            # Check format
            if img.format != 'JPEG':
                raise ValueError("Image must be in JPG format")
            
            # Check resolution
            width, height = img.size
            if width < 800 or height < 600:
                raise ValueError(f"Resolution must be at least 800x600. Current: {width}x{height}")
            
            return True
    except Exception as e:
        # Re-raise known errors, wrap others if needed
        raise e
