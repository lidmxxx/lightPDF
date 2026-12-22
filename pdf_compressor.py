from __future__ import annotations

import io
import math
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

from PIL import Image, ImageChops, ImageStat
from pypdf import PdfReader


ProgressCallback = Callable[[int, str], None]
MIN_TARGET_BYTES = 120_000


class PdfCompressionError(RuntimeError):
    """Raised when a PDF cannot be safely compressed."""


@dataclass(frozen=True)
class CompressionPreset:
    key: str
    label: str
    ratio: float
    dpi: int
    jpeg_quality: int
    max_bytes: int | None = None


PRESETS: dict[str, CompressionPreset] = {
    "clear": CompressionPreset(
        key="clear",
        label="清晰压缩",
        ratio=0.36,
        dpi=180,
        jpeg_quality=90,
        max_bytes=20_000_000,
    ),
    "balanced": CompressionPreset(
        key="balanced",
        label="均衡压缩",
        ratio=0.18,
        dpi=135,
        jpeg_quality=78,
    ),
    "extreme": CompressionPreset(
        key="extreme",
        label="极致压缩",
        ratio=0.07,
        dpi=96,
        jpeg_quality=58,
        max_bytes=1_950_000,
    ),
}
DEFAULT_PRESET = "clear"


@dataclass
class CompressionResult:
    original_size: int
    output_size: int
    target_size: int
    page_count: int
    method: str
    preset: str
    quality_label: str
    attempts: int
    warning: str | None = None

    @property
    def saved_percent(self) -> float:
        if not self.original_size:
            return 0.0
        return max(0.0, (1 - self.output_size / self.original_size) * 100)

    def to_dict(self) -> dict[str, object]:
        payload = asdict(self)
        payload["saved_percent"] = round(self.saved_percent, 1)
        return payload


def estimate_target_bytes(original_size: int, preset: str) -> int:
    """Return the user-facing target for a preset and input size."""
    if preset not in PRESETS:
        raise ValueError(f"unknown preset: {preset}")
    config = PRESETS[preset]
    target = max(MIN_TARGET_BYTES, round(original_size * config.ratio))
    if config.max_bytes is not None:
        target = min(target, config.max_bytes)
    return min(original_size, target)


def _notify(callback: ProgressCallback | None, progress: int, message: str) -> None:
    if callback:
        callback(max(0, min(100, progress)), message)


def _reader_for(path: Path) -> PdfReader:
    try:
        reader = PdfReader(str(path), strict=False)
    except Exception as exc:
        raise PdfCompressionError("无法读取这个 PDF，文件可能已损坏。") from exc

    if reader.is_encrypted:
        try:
            unlocked = reader.decrypt("")
        except Exception as exc:
            raise PdfCompressionError("PDF 受密码保护，请先解除密码后再压缩。") from exc
        if not unlocked:
            raise PdfCompressionError("PDF 受密码保护，请先解除密码后再压缩。")
    return reader


def inspect_pdf(path: str | Path) -> int:
    """Validate a PDF and return its page count."""
    source = Path(path)
    if not source.is_file():
        raise PdfCompressionError("没有找到要压缩的 PDF 文件。")
    with source.open("rb") as handle:
        if b"%PDF-" not in handle.read(1024):
            raise PdfCompressionError("所选文件不是有效的 PDF。")
    reader = _reader_for(source)
    try:
        pages = len(reader.pages)
    except Exception as exc:
        raise PdfCompressionError("无法读取 PDF 页面结构，文件可能已损坏。") from exc
    if pages < 1:
        raise PdfCompressionError("PDF 中没有可压缩的页面。")
    return pages


def _looks_grayscale(image: Image.Image) -> bool:
    if image.mode in {"1", "L", "LA"}:
        return True
    sample = image.convert("RGB")
    sample.thumbnail((96, 96), Image.Resampling.BILINEAR)
    red, green, blue = sample.split()
    rg = ImageChops.difference(red, green)
    gb = ImageChops.difference(green, blue)
    stat_rg = ImageStat.Stat(rg)
    stat_gb = ImageStat.Stat(gb)
    result = stat_rg.mean[0] < 0.8 and stat_gb.mean[0] < 0.8
    sample.close()
    return result


def _jpeg_bytes(image: Image.Image, quality: int) -> bytes:
    output = io.BytesIO()
    image.save(
        output,
        "JPEG",
        quality=max(12, min(95, quality)),
        # Pillow's optimize pass scans every page again.  The page already has
        # a strict byte budget, so that extra CPU work buys little here.
        optimize=False,
        progressive=False,
        subsampling=0 if quality >= 84 else 1 if quality >= 62 else 2,
    )
    return output.getvalue()


def _encode_to_budget(
    image: Image.Image,
    byte_budget: int,
    initial_quality: int,
) -> tuple[bytes, int, tuple[int, int]]:
    """Encode one rendered page within its byte budget without re-rendering."""
    byte_budget = max(1_200, byte_budget)
    working = image
    owned_working = False
    min_quality = 16

    try:
        for _ in range(4):
            initial = _jpeg_bytes(working, initial_quality)
            if len(initial) <= byte_budget:
                return initial, initial_quality, working.size

            minimum = _jpeg_bytes(working, min_quality)
            if len(minimum) <= byte_budget:
                low = min_quality
                high = initial_quality - 1
                best_quality = min_quality
                best_data = minimum
                # Five probes are enough for the 1-95 JPEG quality range and
                # are substantially faster than rebuilding the PDF repeatedly.
                for _probe in range(5):
                    if low > high:
                        break
                    quality = (low + high) // 2
                    data = _jpeg_bytes(working, quality)
                    if len(data) <= byte_budget:
                        best_quality = quality
                        best_data = data
                        low = quality + 1
                    else:
                        high = quality - 1
                return best_data, best_quality, working.size

            shrink = max(0.42, min(0.88, math.sqrt(byte_budget / len(minimum)) * 0.94))
            next_size = (
                max(24, round(working.width * shrink)),
                max(24, round(working.height * shrink)),
            )
            resized = working.resize(next_size, Image.Resampling.LANCZOS)
            if owned_working:
                working.close()
            working = resized
            owned_working = True
            initial_quality = max(min_quality, initial_quality - 5)

        data = _jpeg_bytes(working, min_quality)
        return data, min_quality, working.size
    finally:
        if owned_working:
            working.close()


def _rasterize_budgeted(
    source: Path,
    destination: Path,
    *,
    target_bytes: int,
    dpi: int,
    jpeg_quality: int,
    callback: ProgressCallback | None,
    progress_start: int,
    progress_end: int,
) -> tuple[int, int]:
    try:
        import pypdfium2 as pdfium
        from reportlab import rl_config
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen import canvas
    except ImportError as exc:
        raise PdfCompressionError(
            "缺少压缩组件，请安装 requirements.txt 中的依赖。"
        ) from exc

    # ASCII85 makes already-compressed JPEG streams roughly 25% larger and
    # used to push an otherwise valid first pass over budget.  PDF readers can
    # consume DCT/JPEG streams directly, so embed them without that wrapper.
    rl_config.useA85 = False

    pdf = pdfium.PdfDocument(str(source))
    page_count = len(pdf)
    if page_count < 1:
        pdf.close()
        raise PdfCompressionError("PDF 中没有可压缩的页面。")

    # Reserve room for page dictionaries, xref data, and document metadata.
    structural_reserve = max(120_000, page_count * 1_800)
    payload_budget = max(
        1_200,
        (target_bytes - structural_reserve) // page_count,
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    output = canvas.Canvas(
        str(destination),
        pageCompression=1,
        invariant=1,
    )
    lowest_quality = jpeg_quality

    try:
        for index in range(page_count):
            page = pdf[index]
            width, height = page.get_size()
            bitmap = page.render(scale=dpi / 72.0)
            rendered = bitmap.to_pil()
            converted = (
                rendered.convert("L")
                if _looks_grayscale(rendered)
                else rendered.convert("RGB")
            )

            jpeg_data, used_quality, _ = _encode_to_budget(
                converted,
                payload_budget,
                jpeg_quality,
            )
            lowest_quality = min(lowest_quality, used_quality)
            jpeg = io.BytesIO(jpeg_data)

            output.setPageSize((width, height))
            output.drawImage(
                ImageReader(jpeg),
                0,
                0,
                width=width,
                height=height,
                preserveAspectRatio=True,
            )
            output.showPage()

            converted.close()
            rendered.close()
            bitmap.close()
            page.close()

            completed = (index + 1) / page_count
            progress = round(
                progress_start + (progress_end - progress_start) * completed
            )
            _notify(
                callback,
                progress,
                f"一次压缩中 · 第 {index + 1}/{page_count} 页",
            )
    finally:
        output.save()
        pdf.close()

    return dpi, lowest_quality


def _verify_output(path: Path, expected_pages: int, target_bytes: int) -> int:
    if not path.is_file():
        raise PdfCompressionError("压缩完成后没有生成输出文件。")
    size = path.stat().st_size
    if size > target_bytes:
        raise PdfCompressionError("压缩结果超过所选档位的目标大小。")
    try:
        reader = PdfReader(str(path), strict=False)
        output_pages = len(reader.pages)
    except Exception as exc:
        raise PdfCompressionError("压缩结果无法重新打开，请重试。") from exc
    if output_pages != expected_pages:
        raise PdfCompressionError("压缩结果的页数与原文件不一致。")
    return size


def _settings_for_custom_target(
    original_size: int,
    target_bytes: int,
) -> tuple[int, int, str]:
    ratio = target_bytes / max(1, original_size)
    if ratio >= 0.28:
        return 180, 90, "清晰压缩"
    if ratio >= 0.12:
        return 135, 78, "均衡压缩"
    return 96, 58, "极致压缩"


def compress_pdf(
    source: str | Path,
    destination: str | Path,
    *,
    preset: str = DEFAULT_PRESET,
    target_bytes: int | None = None,
    progress_callback: ProgressCallback | None = None,
) -> CompressionResult:
    """Compress a PDF in one budgeted pass for the selected preset."""
    source_path = Path(source).resolve()
    destination_path = Path(destination).resolve()
    if source_path == destination_path:
        raise ValueError("source and destination must be different files")
    if preset not in PRESETS:
        raise ValueError(f"unknown preset: {preset}")

    original_size = source_path.stat().st_size if source_path.exists() else 0
    if target_bytes is None:
        target_bytes = estimate_target_bytes(original_size, preset)
        config = PRESETS[preset]
        dpi = config.dpi
        jpeg_quality = config.jpeg_quality
        quality_label = config.label
    else:
        target_bytes = int(target_bytes)
        dpi, jpeg_quality, quality_label = _settings_for_custom_target(
            original_size,
            target_bytes,
        )
    if target_bytes < MIN_TARGET_BYTES and original_size > target_bytes:
        raise ValueError(f"target_bytes must be at least {MIN_TARGET_BYTES}")

    _notify(progress_callback, 2, "正在检查 PDF…")
    page_count = inspect_pdf(source_path)
    destination_path.parent.mkdir(parents=True, exist_ok=True)

    if original_size <= target_bytes:
        shutil.copyfile(source_path, destination_path)
        output_size = _verify_output(destination_path, page_count, target_bytes)
        _notify(progress_callback, 100, "文件已经小于目标大小，无需压缩。")
        return CompressionResult(
            original_size=original_size,
            output_size=output_size,
            target_size=target_bytes,
            page_count=page_count,
            method="unchanged",
            preset=preset,
            quality_label="原始画质",
            attempts=0,
        )

    work_dir = destination_path.parent / f".{destination_path.stem}-work"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True)

    attempts = 0
    try:
        # The page is rendered exactly as the PDF viewer composites it, so
        # transparency, blend modes, and masks cannot turn into white blocks.
        # A per-page byte budget avoids the former nine full-document passes.
        for attempt in range(3):
            attempts += 1
            adjusted_dpi = max(54, round(dpi * (0.82**attempt)))
            adjusted_quality = max(28, jpeg_quality - attempt * 9)
            candidate = work_dir / f"candidate-{attempt + 1}.pdf"
            start = 8 if attempt == 0 else 82 + attempt * 5
            end = 88 if attempt == 0 else min(96, start + 5)
            _notify(
                progress_callback,
                start,
                "正在按所选档位一次压缩…" if attempt == 0 else "正在收紧文件封装…",
            )
            used_dpi, used_quality = _rasterize_budgeted(
                source_path,
                candidate,
                target_bytes=target_bytes,
                dpi=adjusted_dpi,
                jpeg_quality=adjusted_quality,
                callback=progress_callback,
                progress_start=start,
                progress_end=end,
            )
            if candidate.stat().st_size <= target_bytes:
                shutil.copyfile(candidate, destination_path)
                output_size = _verify_output(
                    destination_path,
                    page_count,
                    target_bytes,
                )
                _notify(progress_callback, 100, "压缩完成，正在准备下载。")
                return CompressionResult(
                    original_size=original_size,
                    output_size=output_size,
                    target_size=target_bytes,
                    page_count=page_count,
                    method="budgeted_raster",
                    preset=preset,
                    quality_label=f"{quality_label} · {used_dpi} DPI",
                    attempts=attempts,
                    warning="为优先保证视觉一致和处理速度，页面已合成为图像；文字外观保留，但不再支持复制搜索。",
                )

        if preset == "clear" and target_bytes == PRESETS["clear"].max_bytes:
            raise PdfCompressionError(
                "无法将这份 PDF 压缩到 20 MB 以内，请拆分文件后重试。"
            )
        raise PdfCompressionError(
            "无法达到所选档位的大小，请选择更高画质档位后重试。"
        )
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
