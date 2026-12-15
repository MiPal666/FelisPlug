# SPDX-License-Identifier: GPL-3.0-or-later
"""Loopback-only HTTPS integration tests. Requires the host openssl CLI."""
import http.server
import os
from pathlib import Path
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.error

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "qml" / "python"))
import felisplug_backend as backend


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.paths.append(self.path)
        if self.path.startswith("/redirect"):
            targets = {
                "/redirect-same": "/target",
                "/redirect-http": "http://127.0.0.1:{}/target".format(self.server.server_port),
                "/redirect-cross": "https://127.0.0.1:{}/target".format(self.server.server_port),
            }
            self.send_response(302)
            self.send_header("Location", targets[self.path])
            self.end_headers()
        else:
            body = b'{"meta":{"code":200}}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)


@unittest.skipUnless(shutil.which("openssl"), "openssl CLI not installed")
class TLSIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.cert = Path(tmp.name) / "cert.pem"
        key = Path(tmp.name) / "key.pem"
        cls.empty_ca = Path(tmp.name) / "empty-ca"
        cls.empty_ca.mkdir()
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                        "-days", "1", "-subj", "/CN=localhost",
                        "-addext", "subjectAltName=DNS:localhost",
                        "-addext", "basicConstraints=critical,CA:TRUE",
                        "-keyout", str(key), "-out", str(cls.cert)],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.addClassCleanup(server.server_close)
        server.paths = []
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(str(cls.cert), str(key))
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
        cls.server = server
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join, 5)
        cls.addClassCleanup(server.shutdown)

    def setUp(self):
        self.server.paths.clear()
        # Isolate test trust and bypass host proxy settings. No system
        # certificate configuration or external network is changed.
        env = patch.dict(os.environ, {"SSL_CERT_FILE": str(self.cert),
                                     "SSL_CERT_DIR": str(self.empty_ca),
                                     "NO_PROXY": "localhost,127.0.0.1",
                                     "no_proxy": "localhost,127.0.0.1"})
        env.start()
        self.addCleanup(env.stop)

    def url(self, host="localhost", path="/ok"):
        return "https://{}:{}{}".format(host, self.server.server_port, path)

    def test_trusted_local_certificate(self):
        with backend._make_opener().open(self.url(), timeout=5) as response:
            self.assertEqual(backend._json_from_response(response), {"meta": {"code": 200}})

    def test_untrusted_certificate_rejected(self):
        with patch.dict(os.environ, {"SSL_CERT_FILE": str(self.empty_ca / "missing.pem")}):
            with self.assertRaises(urllib.error.URLError) as error:
                backend._make_opener().open(self.url(), timeout=5)
        self.assertIsInstance(error.exception.reason, ssl.SSLCertVerificationError)
        self.assertEqual(self.server.paths, [])

    def test_wrong_hostname_rejected(self):
        with self.assertRaises(urllib.error.URLError) as error:
            backend._make_opener().open(self.url(host="127.0.0.1"), timeout=5)
        self.assertIsInstance(error.exception.reason, ssl.SSLCertVerificationError)
        self.assertEqual(self.server.paths, [])

    def test_redirects_not_followed_over_actual_https(self):
        for path in ("/redirect-same", "/redirect-http", "/redirect-cross"):
            with self.subTest(path=path):
                self.server.paths.clear()
                with self.assertRaises(urllib.error.HTTPError) as error:
                    backend._make_opener().open(self.url(path=path), timeout=5)
                try:
                    self.assertEqual(error.exception.code, 302)
                    self.assertEqual(self.server.paths, [path])
                finally:
                    error.exception.close()


if __name__ == "__main__":
    unittest.main()
