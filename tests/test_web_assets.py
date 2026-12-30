"""本地首页与静态资源的 HTTP 测试，无需配置联盟账号。"""

import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import HTTPServer
from pathlib import Path
from unittest.mock import patch

import web


class WebAssetsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), web.Handler)
        cls.addClassCleanup(cls.server.server_close)
        thread = threading.Thread(target=cls.server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(cls.server.shutdown)

    def get(self, path):
        conn = HTTPConnection(*self.server.server_address, timeout=5)
        try:
            conn.request("GET", path)
            response = conn.getresponse()
            return response.status, response.headers, response.read()
        finally:
            conn.close()

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.assets = self.root / "assets"
        self.assets.mkdir()
        base = patch.object(web, "BASE_DIR", self.root)
        base.start()
        self.addCleanup(base.stop)

    def test_assets_are_served_with_their_content_types(self):
        for name, mime in [("shop.css", "text/css"), ("bag.svg", "image/svg+xml"),
                           ("hero-2.webp", "image/webp")]:
            with self.subTest(name=name):
                body = b"asset\x00\xff"
                (self.assets / name).write_bytes(body)
                status, headers, result = self.get("/assets/" + name + "?v=2")
                self.assertEqual(status, 200)
                self.assertEqual(headers.get_content_type(), mime)
                self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
                self.assertEqual(result, body)

    def test_hidden_nested_and_unsupported_paths_are_not_served(self):
        (self.root / "outside.css").write_bytes(b"private")
        (self.assets / "sub").mkdir()
        (self.assets / "sub" / "inside.css").write_bytes(b"private")
        (self.assets / "file.json").write_bytes(b"private")
        (self.assets / ".hidden.svg").write_bytes(b"private")
        (self.assets / "folder.svg").mkdir()
        for name in ["../outside.css", r"..\outside.css", "%2e%2e%2foutside.css",
                     "sub/inside.css", ".hidden.svg", "folder.svg", "file.json", "missing.css"]:
            with self.subTest(name=name):
                self.assertEqual(self.get("/assets/" + name)[0], 404)

    def test_rejects_files_resolving_elsewhere(self):
        # 模拟链接解析结果，兼容没有创建符号链接权限的 Windows 环境。
        (self.assets / "alias.css").write_bytes(b"private")
        with patch.object(Path, "resolve", return_value=self.root / "outside.css"):
            self.assertEqual(self.get("/assets/alias.css")[0], 404)

    def test_home_and_live_routes(self):
        for route, filename in [("/", "index.html"), ("/live", "web.html")]:
            with self.subTest(route=route):
                status, headers, body = self.get(route)
                self.assertEqual(status, 200)
                self.assertEqual(headers.get_content_type(), "text/html")
                page = Path(web.__file__).with_name(filename).read_text(encoding="utf-8")
                self.assertEqual(body.decode().replace("<body data-local-api>", "<body>", 1), page)

    def test_watchlist_reports_editing_availability(self):
        for flag in (True, False):
            with patch.object(web, "read_only", return_value=flag), patch.object(web, "_read_watchlist", return_value=[]):
                self.assertIs(web.api_watchlist()["data"]["read_only"], flag)

    def test_launcher_opens_home(self):
        with patch.object(web, "ThreadingHTTPServer"), patch.object(web.webbrowser, "open") as browser:
            web.main(["--host", "127.0.0.1", "--port", "8123"])
            browser.assert_called_once_with("http://127.0.0.1:8123/")
