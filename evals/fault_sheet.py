"""A06/A20: corrupt an otherwise valid composition before its independent readback."""
from pathlib import Path
import sys
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "id_photo"))
import sheet_only

fault = sys.argv.pop(1)
save = Image.Image.save
compose = sheet_only.compose_sheet


def altered_image(self, fp, *args, **kw):
    if fault == "blank":
        self.paste("white", (0, 0, *self.size))
    elif fault == "missing":
        self.paste("white", (114, 175, 409, 588))
    elif fault == "wrong-photo":
        self.paste("red", (115, 176, 408, 587))
    elif fault == "extra":
        self.paste("red", (434, 613, 727, 1024))
    elif fault == "margin":
        self.putpixel((10, 10), (4, 5, 6))
    elif fault == "cut":
        self.putpixel((114, 175), (255, 255, 255))
    elif fault == "rotate":
        self = self.transpose(Image.Transpose.ROTATE_90)
    elif fault == "dimensions":
        self = self.crop((0, 0, 1799, 1200))
    elif fault == "dpi":
        kw["dpi"] = (72, 72)
    elif fault == "shift":
        self.paste(self.crop((114, 175, 409, 588)), (115, 175))
    elif fault == "invalid":
        Path(fp).write_bytes(b"not a PNG")
        return
    return save(self, fp, *args, **kw)


def altered_layout(**kw):
    sheet = compose(**kw)
    if fault == "layout":
        sheet.info["layout"]["placed_copies"] = 9
    return sheet


Image.Image.save = altered_image
sheet_only.compose_sheet = altered_layout
sheet_only.main()
