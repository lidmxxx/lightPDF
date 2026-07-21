from __future__ import annotations

import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path

import app


class StaticSecurityHeadersTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        self._original_job_root = app.JOB_ROOT
        app.JOB_ROOT = Path(self._temporary_directory.name) / "jobs"
        self._server = app.create_server("127.0.0.1", 0)
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            daemon=True,
        )
        self._thread.start()
        self._port = self._server.server_address[1]

    def tearDown(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=3)
        app.JOB_ROOT = self._original_job_root
        self._temporary_directory.cleanup()

    def _content_security_policy(self, path: str) -> str:
        connection = HTTPConnection("127.0.0.1", self._port, timeout=5)
        try:
            connection.request("GET", path)
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            return response.getheader("Content-Security-Policy", "")
        finally:
            connection.close()

    def test_browser_page_keeps_strict_script_policy(self) -> None:
        policy = self._content_security_policy("/")

        self.assertIn("script-src 'self';", policy)
        self.assertNotIn("'unsafe-eval'", policy)

    def test_desktop_page_allows_pywebview_api_creation(self) -> None:
        policy = self._content_security_policy("/?desktop=1")

        self.assertIn("script-src 'self' 'unsafe-eval';", policy)
        self.assertIn("object-src 'none'", policy)


if __name__ == "__main__":
    unittest.main()
