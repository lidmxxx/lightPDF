from __future__ import annotations

import argparse
import json
import mimetypes
import shutil
import sys
import threading
import time
import uuid
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

from pdf_compressor import (
    PRESETS,
    PdfCompressionError,
    compress_pdf,
    estimate_target_bytes,
)


PROJECT_ROOT = Path(__file__).resolve().parent
STATIC_ROOT = PROJECT_ROOT / "static"
JOB_ROOT = PROJECT_ROOT / "tmp" / "pdfs" / "jobs"
MAX_UPLOAD_BYTES = 1_000_000_000
JOB_TTL_SECONDS = 2 * 60 * 60
CHUNK_SIZE = 1024 * 1024


def _content_security_policy(*, desktop_mode: bool) -> str:
    # pywebview 6 creates exposed API functions with JavaScript's Function
    # constructor. Permit that only for the explicitly marked desktop page;
    # the regular browser UI keeps the stricter policy.
    script_policy = (
        "script-src 'self' 'unsafe-eval'; "
        if desktop_mode
        else "script-src 'self'; "
    )
    return (
        "default-src 'self'; style-src 'self'; "
        f"{script_policy}"
        "img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; "
        "base-uri 'none'"
    )


@dataclass
class Job:
    job_id: str
    original_name: str
    input_path: Path
    output_path: Path
    download_name: str
    preset: str
    target_size: int
    status: str = "queued"
    progress: int = 0
    message: str = "等待开始…"
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    result: dict[str, object] | None = None
    error: str | None = None

    def public_payload(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "job_id": self.job_id,
            "filename": self.original_name,
            "status": self.status,
            "progress": self.progress,
            "message": self.message,
            "preset": self.preset,
            "target_size": self.target_size,
        }
        if self.result is not None:
            payload["result"] = self.result
        if self.error:
            payload["error"] = self.error
        if self.status == "done":
            payload["download_url"] = f"/api/jobs/{self.job_id}/download"
        return payload


class JobStore:
    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.RLock()

    def add(self, job: Job) -> None:
        with self._lock:
            self._jobs[job.job_id] = job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def update(self, job_id: str, **changes: object) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            for key, value in changes.items():
                setattr(job, key, value)
            job.updated_at = time.time()

    def cleanup(self) -> None:
        cutoff = time.time() - JOB_TTL_SECONDS
        expired: list[Job] = []
        with self._lock:
            for job_id, job in list(self._jobs.items()):
                if job.updated_at < cutoff and job.status in {"done", "error"}:
                    expired.append(self._jobs.pop(job_id))
        for job in expired:
            shutil.rmtree(job.input_path.parent, ignore_errors=True)


JOBS = JobStore()
EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pdf-compressor")


def _safe_filename(value: str) -> str:
    name = Path(value).name.strip().replace("\x00", "")
    if not name:
        return "document.pdf"
    if not name.lower().endswith(".pdf"):
        name += ".pdf"
    return name[:180]


def _download_name(original_name: str) -> str:
    stem = Path(original_name).stem.rstrip(" .") or "document"
    return f"{stem}-压缩.pdf"


def _run_job(job: Job) -> None:
    JOBS.update(
        job.job_id,
        status="processing",
        progress=1,
        message="正在读取 PDF…",
    )

    def on_progress(progress: int, message: str) -> None:
        # The browser uses 0-6% for streaming the upload. Keep server-side
        # progress monotonic when polling begins.
        mapped_progress = 7 + round(progress * 0.93)
        JOBS.update(job.job_id, progress=mapped_progress, message=message)

    try:
        result = compress_pdf(
            job.input_path,
            job.output_path,
            preset=job.preset,
            progress_callback=on_progress,
        )
        JOBS.update(
            job.job_id,
            status="done",
            progress=100,
            message="压缩完成，可以下载了。",
            result=result.to_dict(),
        )
    except PdfCompressionError as exc:
        JOBS.update(
            job.job_id,
            status="error",
            message="压缩失败",
            error=str(exc),
        )
    except Exception:
        JOBS.update(
            job.job_id,
            status="error",
            message="压缩失败",
            error="处理时发生意外错误，请确认 PDF 可正常打开后重试。",
        )


class PdfCompressorHandler(BaseHTTPRequestHandler):
    server_version = "LightPDF/0.2.0"

    def log_message(self, format_string: str, *args: object) -> None:
        # PyInstaller's windowed mode intentionally has no stdout stream.
        if sys.stdout is not None:
            print(f"[{self.log_date_time_string()}] {format_string % args}")

    def _send_json(
        self,
        payload: dict[str, object],
        status: HTTPStatus = HTTPStatus.OK,
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _send_error_json(self, status: HTTPStatus, message: str) -> None:
        self._send_json({"error": message}, status)

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        parsed = urlparse(self.path)
        if parsed.path != "/api/jobs":
            self._send_error_json(HTTPStatus.NOT_FOUND, "接口不存在。")
            return

        origin = self.headers.get("Origin")
        host = self.headers.get("Host", "")
        if origin and origin not in {f"http://{host}", f"https://{host}"}:
            self._send_error_json(HTTPStatus.FORBIDDEN, "拒绝跨站上传请求。")
            return

        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            content_length = 0
        if content_length <= 0:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "没有收到 PDF 文件。")
            return
        if content_length > MAX_UPLOAD_BYTES:
            self._send_error_json(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                "文件超过 1GB，建议先拆分后再压缩。",
            )
            return

        query = parse_qs(parsed.query)
        original_name = _safe_filename(
            query.get("filename", ["document.pdf"])[0]
        )
        preset = query.get("preset", ["clear"])[0]
        if preset not in PRESETS:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "压缩档位无效。")
            return
        if not original_name.lower().endswith(".pdf"):
            self._send_error_json(HTTPStatus.BAD_REQUEST, "只支持 PDF 文件。")
            return

        JOB_ROOT.mkdir(parents=True, exist_ok=True)
        JOBS.cleanup()
        job_id = uuid.uuid4().hex
        job_dir = JOB_ROOT / job_id
        job_dir.mkdir(parents=True)
        input_path = job_dir / "input.pdf"
        output_path = job_dir / "compressed.pdf"

        remaining = content_length
        try:
            with input_path.open("wb") as output:
                while remaining:
                    chunk = self.rfile.read(min(CHUNK_SIZE, remaining))
                    if not chunk:
                        raise ConnectionError("upload ended early")
                    output.write(chunk)
                    remaining -= len(chunk)
        except Exception:
            shutil.rmtree(job_dir, ignore_errors=True)
            self._send_error_json(
                HTTPStatus.BAD_REQUEST,
                "文件上传未完成，请重试。",
            )
            return

        with input_path.open("rb") as handle:
            header = handle.read(1024)
        if b"%PDF-" not in header:
            shutil.rmtree(job_dir, ignore_errors=True)
            self._send_error_json(
                HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                "所选文件不是有效的 PDF。",
            )
            return

        job = Job(
            job_id=job_id,
            original_name=original_name,
            input_path=input_path,
            output_path=output_path,
            download_name=_download_name(original_name),
            preset=preset,
            target_size=estimate_target_bytes(content_length, preset),
        )
        JOBS.add(job)
        EXECUTOR.submit(_run_job, job)
        self._send_json(job.public_payload(), HTTPStatus.ACCEPTED)

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        parsed = urlparse(self.path)
        parts = [part for part in parsed.path.split("/") if part]

        if parsed.path == "/api/health":
            self._send_json(
                {
                    "ok": True,
                    "presets": {
                        key: {
                            "label": value.label,
                            "ratio": value.ratio,
                            "max_bytes": value.max_bytes,
                        }
                        for key, value in PRESETS.items()
                    },
                }
            )
            return

        if len(parts) >= 3 and parts[:2] == ["api", "jobs"]:
            job = JOBS.get(parts[2])
            if not job:
                self._send_error_json(HTTPStatus.NOT_FOUND, "任务不存在或已过期。")
                return
            if len(parts) == 3:
                self._send_json(job.public_payload())
                return
            if len(parts) == 4 and parts[3] == "download":
                self._send_download(job)
                return

        query = parse_qs(parsed.query)
        desktop_mode = query.get("desktop", [""])[0] == "1"
        self._send_static(parsed.path, desktop_mode=desktop_mode)

    def _send_download(self, job: Job) -> None:
        if job.status != "done" or not job.output_path.is_file():
            self._send_error_json(HTTPStatus.CONFLICT, "文件尚未压缩完成。")
            return

        size = job.output_path.stat().st_size
        encoded_name = quote(job.download_name, safe="")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/pdf")
        self.send_header("Content-Length", str(size))
        self.send_header(
            "Content-Disposition",
            f"attachment; filename=compressed.pdf; filename*=UTF-8''{encoded_name}",
        )
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        with job.output_path.open("rb") as handle:
            shutil.copyfileobj(handle, self.wfile, length=CHUNK_SIZE)

    def _send_static(
        self,
        request_path: str,
        *,
        desktop_mode: bool = False,
    ) -> None:
        relative = "index.html" if request_path in {"", "/"} else unquote(
            request_path.lstrip("/")
        )
        candidate = (STATIC_ROOT / relative).resolve()
        try:
            candidate.relative_to(STATIC_ROOT.resolve())
        except ValueError:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        if not candidate.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return

        body = candidate.read_bytes()
        mime_type, _ = mimetypes.guess_type(candidate.name)
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", f"{mime_type or 'application/octet-stream'}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            _content_security_policy(desktop_mode=desktop_mode),
        )
        self.end_headers()
        self.wfile.write(body)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="本地 PDF 压缩工具")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址")
    parser.add_argument("--port", type=int, default=8765, help="监听端口")
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="启动后不自动打开浏览器",
    )
    return parser.parse_args()


def create_server(
    host: str = "127.0.0.1",
    port: int = 8765,
) -> ThreadingHTTPServer:
    """Create the local HTTP server for browser or desktop-window use."""
    JOB_ROOT.mkdir(parents=True, exist_ok=True)
    return ThreadingHTTPServer((host, port), PdfCompressorHandler)


def main() -> None:
    args = parse_args()
    server = create_server(args.host, args.port)
    url = f"http://{args.host}:{args.port}"
    if sys.stdout is not None:
        print(f"轻压 PDF 已启动：{url}")
        print("按 Ctrl+C 停止。文件只在本机处理。")
    if not args.no_browser:
        timer = threading.Timer(0.6, lambda: webbrowser.open(url))
        timer.daemon = True
        timer.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        if sys.stdout is not None:
            print("\n正在停止…")
    finally:
        server.server_close()
        EXECUTOR.shutdown(wait=True, cancel_futures=True)
        shutil.rmtree(JOB_ROOT, ignore_errors=True)


if __name__ == "__main__":
    main()
