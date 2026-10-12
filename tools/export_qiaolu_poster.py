from pathlib import Path
import subprocess
import sys

import fitz


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "poster_output"
SVG = OUT / "qiaolu_huijian_80x85cm.svg"
PNG = OUT / "qiaolu_huijian_80x85cm.png"
PREVIEW = OUT / "qiaolu_huijian_full_template_preview.jpg"
CLEAN_PREVIEW = OUT / "qiaolu_huijian_full_template_clean_preview.jpg"
SOURCE_TEMPLATE = Path(r"C:\Users\nemo\Downloads\展板\展板.jpg")

TARGET_W = 9450
TARGET_H = 10039


def render_svg_to_png() -> None:
    doc = fitz.open(str(SVG))
    page = doc[0]
    zoom_x = TARGET_W / page.rect.width
    zoom_y = TARGET_H / page.rect.height
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom_x, zoom_y), alpha=False)
    pix.save(str(PNG))
    doc.close()


def composite_template() -> None:
    # The default Anaconda Pillow install on this workstation can discover PIL
    # but fails to load its native DLL. Use the standalone Python install that
    # has a working Pillow for image composition.
    py314 = Path(r"C:\Users\nemo\AppData\Local\Programs\Python\Python314\python.exe")
    code = rf"""
from pathlib import Path
from PIL import Image
Image.MAX_IMAGE_PIXELS = None
png = Path(r"{PNG}")
source = Path(r"{SOURCE_TEMPLATE}")
preview = Path(r"{PREVIEW}")
clean_preview = Path(r"{CLEAN_PREVIEW}")
poster = Image.open(png).convert("RGB")
if poster.size != ({TARGET_W}, {TARGET_H}):
    poster = poster.resize(({TARGET_W}, {TARGET_H}), Image.Resampling.LANCZOS)
template = Image.open(source).convert("RGB")

# Accurate 80x85cm placement, matching the official bottom white texture area.
y = template.height - {TARGET_H}
bottom_area = template.copy()
bottom_area.paste(poster, (0, y))
bottom_area.save(preview, quality=95, subsampling=0)

# Clean visual preview: keep only the blue competition header, then use the new
# design for the full remaining area so old placeholder boxes do not distract.
header_h = 2410
clean = Image.new("RGB", template.size, "white")
clean.paste(template.crop((0, 0, template.width, header_h)), (0, 0))
content_h = template.height - header_h
clean_content = poster.resize((template.width, content_h), Image.Resampling.LANCZOS)
clean.paste(clean_content, (0, header_h))
clean.save(clean_preview, quality=95, subsampling=0)
"""
    subprocess.run([str(py314), "-c", code], check=True)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    render_svg_to_png()
    composite_template()
    for p in (SVG, PNG, PREVIEW, CLEAN_PREVIEW):
        print(f"{p} {p.stat().st_size}")
