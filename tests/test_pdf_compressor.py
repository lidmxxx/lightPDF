from __future__ import annotations

import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw
from pypdf import PdfReader, PdfWriter
from reportlab import rl_config
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from pdf_compressor import PRESETS, compress_pdf, estimate_target_bytes


def _make_image_heavy_pdf(path: Path, pages: int = 3) -> None:
    page_size = (595.0, 842.0)
    document = canvas.Canvas(str(path), pagesize=page_size, pageCompression=1)
    for page_index in range(pages):
        # Deterministic high-frequency content produces a meaningfully large
        # source PDF and exercises JPEG recompression/downsampling.
        gray = Image.effect_noise((1300, 1840), 92 + page_index * 5).convert("L")
        red = gray
        green = gray.transform(gray.size, Image.Transform.AFFINE, (1, 0, 9, 0, 1, 0))
        blue = gray.transform(gray.size, Image.Transform.AFFINE, (1, 0, 0, 0, 1, 11))
        image = Image.merge("RGB", (red, green, blue))
        draw = ImageDraw.Draw(image)
        draw.rectangle((55, 55, 1245, 250), fill=(250, 249, 241), outline=(18, 31, 24), width=8)
        draw.text((90, 110), f"PDF QUALITY TEST · PAGE {page_index + 1}", fill=(18, 31, 24))

        jpeg = io.BytesIO()
        image.save(jpeg, "JPEG", quality=97, subsampling=0)
        jpeg.seek(0)
        document.drawImage(ImageReader(jpeg), 0, 0, width=page_size[0], height=page_size[1])
        document.setFont("Helvetica-Bold", 16)
        document.drawString(36, 24, f"Vector footer {page_index + 1}")
        document.showPage()
        image.close()
        gray.close()
    document.save()


def _make_small_pdf(path: Path) -> None:
    document = canvas.Canvas(str(path), pagesize=(300, 300), pageCompression=1)
    document.setFont("Helvetica", 18)
    document.drawString(40, 150, "Small PDF")
    document.showPage()
    document.save()


def _make_transparency_pdf(path: Path) -> None:
    page_size = (600.0, 360.0)
    background = Image.effect_noise((1600, 960), 88).convert("L")
    background = Image.merge(
        "RGB",
        (
            background.point(lambda value: int(value * 0.12)),
            background.point(lambda value: int(value * 0.1)),
            background.point(lambda value: min(255, int(value * 0.22 + 20))),
        ),
    )
    background_jpeg = io.BytesIO()
    background.save(background_jpeg, "JPEG", quality=97, subsampling=0)
    background_jpeg.seek(0)

    overlay = Image.new("RGBA", (1200, 720), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    draw.rounded_rectangle(
        (230, 130, 970, 610),
        radius=70,
        fill=(255, 235, 242, 238),
        outline=(255, 190, 215, 255),
        width=8,
    )
    draw.text((320, 250), "TRANSPARENT CARD", fill=(20, 20, 35, 255))
    overlay_png = io.BytesIO()
    overlay.save(overlay_png, "PNG", optimize=True)
    overlay_png.seek(0)

    document = canvas.Canvas(str(path), pagesize=page_size, pageCompression=1)
    document.drawImage(
        ImageReader(background_jpeg),
        0,
        0,
        width=page_size[0],
        height=page_size[1],
    )
    document.drawImage(
        ImageReader(overlay_png),
        0,
        0,
        width=page_size[0],
        height=page_size[1],
        mask="auto",
    )
    document.showPage()
    document.save()
    background.close()
    overlay.close()


def _render_first_page(path: Path) -> Image.Image:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(path))
    page = pdf[0]
    bitmap = page.render(scale=1.0)
    rendered = bitmap.to_pil().convert("RGB")
    bitmap.close()
    page.close()
    pdf.close()
    return rendered


class PdfCompressorTests(unittest.TestCase):
    def test_small_pdf_is_copied_without_quality_loss(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "small.pdf"
            output = root / "small-output.pdf"
            _make_small_pdf(source)

            result = compress_pdf(source, output, target_bytes=900_000)

            self.assertEqual(result.method, "unchanged")
            self.assertEqual(source.read_bytes(), output.read_bytes())
            self.assertEqual(len(PdfReader(str(output)).pages), 1)

    def test_image_pdf_reaches_strict_target_and_keeps_pages(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "large.pdf"
            output = root / "compressed.pdf"
            _make_image_heavy_pdf(source, pages=4)
            target = 1_500_000

            result = compress_pdf(source, output, target_bytes=target)

            self.assertLessEqual(output.stat().st_size, target)
            self.assertLess(output.stat().st_size, source.stat().st_size)
            self.assertEqual(len(PdfReader(str(output)).pages), 4)
            self.assertEqual(result.page_count, 4)
            self.assertEqual(result.method, "budgeted_raster")
            self.assertEqual(result.attempts, 1)

    def test_non_image_payload_uses_verified_raster_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            base = root / "base.pdf"
            source = root / "attachment-heavy.pdf"
            output = root / "fallback-output.pdf"
            _make_small_pdf(base)

            writer = PdfWriter(clone_from=base)
            writer.add_attachment("payload.bin", os.urandom(2_000_000))
            writer.write(source)
            writer.close()

            result = compress_pdf(source, output, target_bytes=500_000)

            self.assertEqual(result.method, "budgeted_raster")
            self.assertLessEqual(output.stat().st_size, 500_000)
            self.assertEqual(len(PdfReader(str(output)).pages), 1)
            self.assertIsNotNone(result.warning)

    def test_transparent_layers_keep_the_background_visible(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "transparency.pdf"
            output = root / "transparency-output.pdf"
            _make_transparency_pdf(source)

            result = compress_pdf(source, output, target_bytes=500_000)

            self.assertLessEqual(output.stat().st_size, 500_000)
            self.assertEqual(result.method, "budgeted_raster")

            original_render = _render_first_page(source)
            output_render = _render_first_page(output)
            # This point lies inside the transparent canvas but outside the
            # rounded card. Flattening the overlay would turn it white.
            sample_point = (40, 40)
            original_pixel = original_render.getpixel(sample_point)
            output_pixel = output_render.getpixel(sample_point)
            self.assertLess(max(output_pixel), 110)
            self.assertLess(
                max(abs(a - b) for a, b in zip(original_pixel, output_pixel)),
                55,
            )
            original_render.close()
            output_render.close()

    def test_presets_match_the_three_expected_size_bands(self) -> None:
        source_size = 29_000_000

        self.assertEqual(estimate_target_bytes(source_size, "clear"), 10_440_000)
        self.assertEqual(estimate_target_bytes(source_size, "balanced"), 5_220_000)
        self.assertEqual(estimate_target_bytes(source_size, "extreme"), 1_950_000)
        self.assertLess(PRESETS["extreme"].max_bytes, 2_000_000)

    def test_clear_target_caps_only_large_estimates(self) -> None:
        self.assertEqual(estimate_target_bytes(90_000, "clear"), 90_000)
        self.assertEqual(estimate_target_bytes(55_555_550, "clear"), 19_999_998)
        self.assertEqual(estimate_target_bytes(55_555_560, "clear"), 20_000_000)
        self.assertEqual(estimate_target_bytes(1_000_000_000, "clear"), 20_000_000)
        self.assertEqual(estimate_target_bytes(1_000_000_000, "balanced"), 180_000_000)

    def test_clear_preset_limits_output_to_twenty_mb_at_full_resolution(self) -> None:
        # Keep the sample size independent of ReportLab's global encoding setting.
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(rl_config, "useA85", False),
        ):
            root = Path(directory)
            source = root / "large.pdf"
            output = root / "clear.pdf"
            _make_image_heavy_pdf(source, pages=10)
            self.assertGreater(source.stat().st_size * PRESETS["clear"].ratio, 20_000_000)

            result = compress_pdf(source, output, preset="clear")

            self.assertEqual(result.target_size, 20_000_000)
            self.assertLessEqual(output.stat().st_size, 20_000_000)
            pages = PdfReader(str(output)).pages
            self.assertEqual(len(pages), 10)
            # The 595 × 842 pt sample still fits at 180 DPI.
            for page in pages:
                xobjects = page["/Resources"]["/XObject"]
                raster = next(iter(xobjects.values())).get_object()
                self.assertEqual((raster["/Width"], raster["/Height"]), (1488, 2105))

    def test_extreme_preset_is_strictly_below_two_megabytes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "large.pdf"
            output = root / "extreme.pdf"
            _make_image_heavy_pdf(source, pages=4)

            result = compress_pdf(source, output, preset="extreme")

            self.assertLess(output.stat().st_size, 2_000_000)
            self.assertLessEqual(output.stat().st_size, result.target_size)
            self.assertEqual(result.target_size, 1_950_000)
            self.assertEqual(len(PdfReader(str(output)).pages), 4)


if __name__ == "__main__":
    unittest.main()
