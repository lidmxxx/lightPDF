from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter


ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"


def create_icon() -> Image.Image:
    size = 1024
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))

    shadow = Image.new("RGBA", image.size, (0, 0, 0, 0))
    shadow_draw = ImageDraw.Draw(shadow)
    shadow_draw.rounded_rectangle(
        (82, 92, 942, 952),
        radius=210,
        fill=(23, 75, 131, 95),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(32))
    image.alpha_composite(shadow)

    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(
        (72, 62, 952, 942),
        radius=210,
        fill=(37, 99, 168, 255),
    )

    # Folded PDF page.
    draw.rounded_rectangle(
        (280, 198, 744, 828),
        radius=52,
        fill=(255, 255, 255, 255),
    )
    draw.polygon(
        [(594, 198), (744, 348), (594, 348)],
        fill=(196, 221, 244, 255),
    )
    draw.line(
        [(594, 198), (594, 348), (744, 348)],
        fill=(37, 99, 168, 255),
        width=18,
        joint="curve",
    )

    # Compression badge.
    draw.ellipse((488, 522, 814, 848), fill=(232, 138, 22, 255))
    white = (255, 255, 255, 255)
    draw.line((582, 616, 708, 742), fill=white, width=34)
    draw.line((708, 616, 582, 742), fill=white, width=34)
    draw.polygon([(548, 616), (625, 616), (548, 693)], fill=white)
    draw.polygon([(742, 742), (665, 742), (742, 665)], fill=white)

    draw.rounded_rectangle((356, 430, 650, 458), radius=14, fill=(99, 145, 193, 255))
    draw.rounded_rectangle((356, 482, 548, 510), radius=14, fill=(154, 184, 216, 255))
    return image


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    base = create_icon()
    base.save(ASSETS / "LightPDF.png")
    base.save(
        ASSETS / "LightPDF.ico",
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )

    # Pillow writes a multi-resolution ICNS file directly. This avoids
    # iconutil incompatibilities found on some newer macOS releases.
    base.save(ASSETS / "LightPDF.icns", format="ICNS")


if __name__ == "__main__":
    main()
