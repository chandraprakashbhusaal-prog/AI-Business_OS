from pathlib import Path
from PIL import ImageFont


def find_font(weight: str = "regular") -> ImageFont.FreeTypeFont:
    candidates = {
        "bold": [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
        ],
        "regular": [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
        ],
    }
    for path in candidates.get(weight, candidates["regular"]):
        if Path(path).is_file():
            return ImageFont.truetype(path, 48)
    return ImageFont.load_default()
