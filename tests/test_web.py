"""网页文件和本地 HTTP 服务。"""
import threading
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from attune.server import make_handler


WEB = Path(__file__).resolve().parents[1] / "attune" / "web"


def test_web_files():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert '<link rel="stylesheet" href="/web/app.css">' in html
    assert '<script src="/web/app.js"></script>' in html
    assert 'href="/web/icon.svg"' in html
    for name in ("app.css", "app.js", "icon.svg"):
        assert (WEB / name).read_bytes().strip()


def _get(server, path):
    # 直接发送原始路径，避免客户端先把 .. 消掉。
    conn = HTTPConnection(*server.server_address, timeout=5)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        return response.status, response.headers, response.read()
    finally:
        conn.close()


def test_web_http(tmp):
    with ThreadingHTTPServer(("127.0.0.1", 0), make_handler(object())) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            for path, name, mime in [
                ("/", "index.html", "text/html"),
                ("/web/index.html", "index.html", "text/html"),
                ("/web/app.css", "app.css", "text/css"),
                ("/web/app.js", "app.js", "text/javascript"),
                ("/web/icon.svg", "icon.svg", "image/svg+xml"),
            ]:
                status, headers, body = _get(server, path)
                assert status == 200, path
                assert headers["Content-Type"] == mime + "; charset=utf-8"
                assert headers["Cache-Control"] == "no-cache"
                assert body == (WEB / name).read_bytes()

            for path in ("/web/../server.py", "/web/%2e%2e/server.py", "/web/missing.js"):
                assert _get(server, path)[0] in (403, 404), path

            # 用临时文件验证每次请求都重新读取，且同类型文件也不能越界。
            web = tmp / "web"
            web.mkdir()
            (tmp / "outside.css").write_bytes(b"body {}")
            with patch("attune.server._WEB_DIR", web):
                for css in (b"body {}", b"main {}"):
                    (web / "app.css").write_bytes(css)
                    assert _get(server, "/web/app.css")[2] == css
                for path in ("/web/../outside.css", "/web/%2e%2e%2foutside.css", "/web/..%5coutside.css"):
                    assert _get(server, path)[0] in (403, 404), path
        finally:
            server.shutdown()
            thread.join()
