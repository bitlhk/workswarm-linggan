"""Run with the frozen backend: real HTTPX TLS acceptance and rejection checks."""

import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import certifi
import httpx


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"tls-ok")

    def log_message(self, *args):
        pass


def main():
    assert getattr(sys, "frozen", False), "Must test the distributed Python executable"
    assert ssl.SSLContext.__module__.startswith("truststore"), "Native TLS initialization missing"
    assert Path(certifi.where()).is_file(), "Bundled CA missing"
    results = {"frozen": True, "tls_backend": ssl.SSLContext.__module__}
    with tempfile.TemporaryDirectory() as tmp:
        cert, key = Path(tmp, "cert.pem"), Path(tmp, "key.pem")
        config = Path(tmp, "openssl.cnf")
        config.write_text(
            "[req]\nprompt=no\ndistinguished_name=dn\nx509_extensions=ext\n"
            "[dn]\nCN=localhost\n[ext]\nsubjectAltName=DNS:localhost\n"
            "basicConstraints=critical,CA:TRUE\n", encoding="utf-8"
        )
        subprocess.run([
            "/usr/bin/openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-keyout", str(key), "-out", str(cert), "-days", "1",
            "-config", str(config),
        ], check=True, capture_output=True, timeout=30)
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(str(cert), str(key))
        server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_port
        try:
            trusted = ssl.create_default_context(cafile=str(cert))
            with httpx.Client(verify=trusted, trust_env=False, timeout=5) as client:
                assert client.get(f"https://localhost:{port}").text == "tls-ok"
            results["explicit_trusted_ca"] = "PASS"
            for label, host, ctx in (
                ("unknown_ca_rejected", "localhost", ssl.create_default_context()),
                ("wrong_hostname_rejected", "127.0.0.1", trusted),
            ):
                try:
                    with httpx.Client(verify=ctx, trust_env=False, timeout=5) as client:
                        client.get(f"https://{host}:{port}")
                except httpx.ConnectError as exc:
                    assert "CERTIFICATE_VERIFY_FAILED" in str(exc), str(exc)
                    results[label] = "PASS"
                else:
                    raise AssertionError(f"{label}: unsafe certificate accepted")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
    # Optional credential-free endpoint probe, configured only by the build job.
    url = os.environ.get("WORKSWARM_TLS_PROBE_URL")
    if url:
        assert url.startswith("https://")
        with httpx.Client(timeout=20, follow_redirects=False) as client:
            response = client.get(url)
            results["public_https_status"] = response.status_code
    print(json.dumps(results, sort_keys=True))


if __name__ == "__main__":
    main()
