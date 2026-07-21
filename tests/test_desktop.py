from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import app
from desktop import DesktopApi, _desktop_url


class _FakeWindow:
    def __init__(self, destination: Path | None) -> None:
        self.destination = destination
        self.dialog_args: tuple[object, ...] | None = None
        self.dialog_kwargs: dict[str, object] | None = None

    def create_file_dialog(self, *args: object, **kwargs: object):
        self.dialog_args = args
        self.dialog_kwargs = kwargs
        return (str(self.destination),) if self.destination else None


class DesktopApiTests(unittest.TestCase):
    def test_save_pdf_uses_native_destination(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "compressed.pdf"
            selected_destination = root / "saved-copy"
            destination = selected_destination.with_suffix(".pdf")
            source.write_bytes(b"%PDF-test")

            original_jobs = app.JOBS
            app.JOBS = app.JobStore()
            app.JOBS.add(
                app.Job(
                    job_id="job-1",
                    original_name="source.pdf",
                    input_path=root / "input.pdf",
                    output_path=source,
                    download_name="source-压缩.pdf",
                    preset="clear",
                    target_size=100,
                    status="done",
                )
            )
            try:
                api = DesktopApi()
                fake_window = _FakeWindow(selected_destination)
                api.bind_window(fake_window)
                fake_webview = SimpleNamespace(
                    FileDialog=SimpleNamespace(SAVE="save")
                )
                with (
                    patch.dict(sys.modules, {"webview": fake_webview}),
                    patch("desktop._preferred_save_directory", return_value=root),
                ):
                    result = api.save_pdf("job-1")
            finally:
                app.JOBS = original_jobs

            self.assertTrue(result["ok"])
            self.assertEqual(destination.read_bytes(), source.read_bytes())
            self.assertEqual(result["path"], str(destination))
            self.assertEqual(fake_window.dialog_args, ("save",))
            self.assertEqual(fake_window.dialog_kwargs["directory"], str(root))
            self.assertEqual(
                fake_window.dialog_kwargs["save_filename"],
                "source-压缩.pdf",
            )
            self.assertEqual(
                fake_window.dialog_kwargs["file_types"],
                ("PDF 文件 (*.pdf)",),
            )

    def test_save_pdf_reports_missing_job(self) -> None:
        api = DesktopApi()
        result = api.save_pdf("missing")
        self.assertFalse(result["ok"])

    def test_desktop_url_forces_native_save_mode(self) -> None:
        self.assertEqual(
            _desktop_url(45678),
            "http://127.0.0.1:45678/?desktop=1",
        )


if __name__ == "__main__":
    unittest.main()
