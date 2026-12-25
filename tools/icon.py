"""Draw the catalog icon: a 2 x 2 grid of four NALCMS legend colours
(temperate needleleaf forest, cropland, water, temperate grassland), like
four patches of land seen from above. It is not a CEC logo, which this mirror
does not use.

    python tools/icon.py      # writes catalog/_assets/icon.png
"""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "catalog" / "_assets" / "icon.png"
# CEC legend classes 1, 15, 18 and 10.
COLOURS = ["#003D00", "#E6AE66", "#4C70A3", "#E1CF8A"]
SIZE, GAP = 256, 12


def main() -> None:
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    half = (SIZE - 3 * GAP) // 2
    for i, colour in enumerate(COLOURS):
        x = GAP + (i % 2) * (half + GAP)
        y = GAP + (i // 2) * (half + GAP)
        draw.rounded_rectangle([x, y, x + half, y + half], radius=18, fill=colour)
    img.save(OUT, optimize=True)
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
