import cv2
import numpy as np
from PIL import Image
import rembg
import os

def remove_background(image: Image.Image) -> Image.Image:
    """
    Removes background using rembg and returns a generic white background image.
    """
    # rembg expects numpy array or PIL image
    # We want to replace background with White (#FFFFFF)
    # rembg.remove returns RGBA with transparent background
    result_rgba = rembg.remove(image)
    
    # Create white background
    white_bg = Image.new("RGBA", result_rgba.size, "WHITE")
    # Paste result on top
    white_bg.paste(result_rgba, (0, 0), result_rgba)
    
    return white_bg.convert("RGB")

def detect_face(image: Image.Image):
    """
    Detects the largest face in the image.
    Returns (x, y, w, h) or None.
    """
    # Convert PIL to CV2 (OpenCV expects BGR)
    img_cv = cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)
    gray = cv2.cvtColor(img_cv, cv2.COLOR_BGR2GRAY)
    
    # Load Haar Cascade
    cascade_path = cv2.data.haarcascades + 'haarcascade_frontalface_default.xml'
    face_cascade = cv2.CascadeClassifier(cascade_path)
    
    faces = face_cascade.detectMultiScale(gray, 1.1, 4)
    
    if len(faces) == 0:
        return None
    
    # Return largest face
    return max(faces, key=lambda r: r[2] * r[3])

def crop_with_padding(image: Image.Image, crop_box, fill=(255, 255, 255)) -> Image.Image:
    left, top, right, bottom = [int(x) for x in crop_box]

    pad_left = max(0, -left)
    pad_top = max(0, -top)
    pad_right = max(0, right - image.size[0])
    pad_bottom = max(0, bottom - image.size[1])

    if pad_left or pad_top or pad_right or pad_bottom:
        new_w = image.size[0] + pad_left + pad_right
        new_h = image.size[1] + pad_top + pad_bottom
        padded = Image.new("RGB", (new_w, new_h), fill)
        padded.paste(image.convert("RGB"), (pad_left, pad_top))
        image = padded
        left += pad_left
        right += pad_left
        top += pad_top
        bottom += pad_top

    return image.crop((left, top, right, bottom))

def calculate_crop_box(img_size, face_rect, target_mm):
    """
    Calculates the crop box (left, top, right, bottom) based on face position and target aspect ratio.
    Target: Head (Face) ~ 2/3 of photo height.
    """
    img_w, img_h = img_size
    fx, fy, fw, fh = face_rect
    target_w_mm, target_h_mm = target_mm
    
    aspect_ratio = target_w_mm / target_h_mm

    face_cx = fx + (fw / 2.0)
    eye_y = fy + (fh * 0.35)

    crop_h = int(round(fh / 0.50))
    crop_w = int(round(crop_h * aspect_ratio))

    crop_x = int(round(face_cx - (crop_w / 2.0)))
    crop_y = int(round(eye_y - (crop_h * 0.42)))

    return (crop_x, crop_y, crop_x + crop_w, crop_y + crop_h)

def resize_image(image: Image.Image, size: tuple) -> Image.Image:
    """
    Resizes image to target size using LANCZOS.
    """
    return image.resize(size, Image.Resampling.LANCZOS)
