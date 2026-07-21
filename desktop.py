from __future__ import annotations

import shutil
import tempfile
import threading
from pathlib import Path
from typing import Any

import app as web_app


APP_TITLE = "轻压 PDF"
WINDOW_SIZE = (980, 780)
MIN_WINDOW_SIZE = (720, 620)


def _preferred_save_directory() -> Path:
    """Return a friendly initial folder without creating user directories."""
    home = Path.home()
    for candidate in (home / "Downloads", home / "Desktop", home):
        if candidate.is_dir():
            return candidate
    return home


def _desktop_url(port: int) -> str:
    """Mark the page as desktop mode so downloads never bypass native Save As."""
    return f"http://127.0.0.1:{port}/?desktop=1"


class DesktopApi:
    """Small native bridge used only inside the packaged desktop window."""

    def __init__(self) -> None:
        self._window: Any | None = None

    def bind_window(self, window: Any) -> None:
        self._window = window

    def save_pdf(self, job_id: str) -> dict[str, object]:
        """Show a native Save As dialog and copy a completed result there."""
        job = web_app.JOBS.get(str(job_id))
        if job is None or job.status != "done" or not job.output_path.is_file():
            return {"ok": False, "error": "压缩文件不存在或已经过期。"}
        if self._window is None:
            return {"ok": False, "error": "桌面窗口尚未准备好。"}

        try:
            import webview

            dialog_type = (
                webview.FileDialog.SAVE
                if hasattr(webview, "FileDialog")
                else webview.SAVE_DIALOG
            )
            selected = self._window.create_file_dialog(
                dialog_type,
                directory=str(_preferred_save_directory()),
                save_filename=job.download_name,
                file_types=("PDF 文件 (*.pdf)",),
            )
            if not selected:
                return {"ok": False, "cancelled": True}

            raw_path = selected[0] if isinstance(selected, (tuple, list)) else selected
            if not str(raw_path).strip():
                return {"ok": False, "cancelled": True}
            destination = Path(str(raw_path)).expanduser()
            if destination.suffix.lower() != ".pdf":
                destination = destination.with_suffix(".pdf")
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(job.output_path, destination)
            return {
                "ok": True,
                "filename": destination.name,
                "path": str(destination),
            }
        except Exception:
            return {"ok": False, "error": "保存失败，请换一个位置后重试。"}


def _serve_in_background() -> tuple[Any, threading.Thread, Path, str]:
    session_root = Path(tempfile.mkdtemp(prefix="lightpdf-desktop-"))
    web_app.JOB_ROOT = session_root / "jobs"
    server = web_app.create_server("127.0.0.1", 0)
    thread = threading.Thread(
        target=server.serve_forever,
        name="lightpdf-local-server",
        daemon=True,
    )
    thread.start()
    port = server.server_address[1]
    return server, thread, session_root, _desktop_url(port)


def main() -> None:
    try:
        import webview
    except ImportError as exc:
        raise SystemExit(
            "桌面依赖尚未安装，请运行：pip install -r requirements-desktop.txt"
        ) from exc

    server, server_thread, session_root, url = _serve_in_background()
    api = DesktopApi()
    try:
        window = webview.create_window(
            APP_TITLE,
            url,
            js_api=api,
            width=WINDOW_SIZE[0],
            height=WINDOW_SIZE[1],
            min_size=MIN_WINDOW_SIZE,
            background_color="#eef5fb",
            text_select=True,
        )
        api.bind_window(window)
        webview.start()
    finally:
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=3)
        web_app.EXECUTOR.shutdown(wait=True, cancel_futures=True)
        shutil.rmtree(session_root, ignore_errors=True)


if __name__ == "__main__":
    main()
