"""Run with the frozen backend: real HTTPX TLS acceptance and rejection checks."""

import json
import os
from pathlib import Path
import ssl
import socket
import subprocess
import sys
import tempfile
import time
import traceback

import certifi
import httpx


def fixture_openssl():
    # Apple's /usr/bin/openssl is LibreSSL and cannot bind s_server to a
    # loopback address. Use the build worker's OpenSSL 3, never a public bind.
    if sys.platform == 'darwin':
        for prefix in ('/opt/homebrew', '/usr/local'):
            candidate = Path(prefix, 'opt/openssl@3/bin/openssl')
            if candidate.is_file():
                return str(candidate)
        raise RuntimeError('TLS test fixture requires Homebrew openssl@3 on the build worker')
    if sys.platform == 'win32':
        import shutil

        git = shutil.which('git')
        if git is not None:
            executable = Path(git).resolve().parents[1] / 'usr/bin/openssl.exe'
            if executable.is_file():
                return str(executable)
        executable = shutil.which('openssl')
        if executable is None:
            raise RuntimeError('TLS test fixture requires OpenSSL on PATH')
        return executable
    return '/usr/bin/openssl'


def is_certificate_rejection(error):
    """Native macOS errors are localized; inspect the typed exception chain."""
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        if isinstance(error, ssl.SSLCertVerificationError):
            return True
        error = error.__cause__ or error.__context__
    return False


def create_tls_fixture(directory):
    """Separate CA and TLS leaf roles to satisfy native macOS SSL policy."""
    root = Path(directory)
    ca, ca_key = root / "ca.pem", root / "ca-key.pem"
    cert, key, csr = root / "server.pem", root / "server-key.pem", root / "server.csr"
    config = root / "openssl.cnf"
    config.write_text(
        "[req]\nprompt=no\ndistinguished_name=dn\n"
        "[dn]\nCN=Workswarm temporary test CA\n"
        "[ca_ext]\nbasicConstraints=critical,CA:TRUE\n"
        "keyUsage=critical,keyCertSign,cRLSign\nsubjectKeyIdentifier=hash\n"
        "[server_ext]\nbasicConstraints=critical,CA:FALSE\n"
        "keyUsage=critical,digitalSignature,keyEncipherment\n"
        "extendedKeyUsage=serverAuth\nsubjectAltName=DNS:localhost\n"
        "subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n",
        encoding="utf-8",
    )
    commands = [
        ["req", "-x509", "-newkey", "rsa:2048", "-nodes", "-sha256",
         "-keyout", str(ca_key), "-out", str(ca), "-days", "1",
         "-config", str(config), "-extensions", "ca_ext"],
        ["req", "-new", "-newkey", "rsa:2048", "-nodes", "-sha256",
         "-keyout", str(key), "-out", str(csr), "-subj", "/CN=localhost"],
        ["x509", "-req", "-in", str(csr), "-CA", str(ca), "-CAkey", str(ca_key),
         "-set_serial", "2", "-out", str(cert), "-days", "1", "-sha256",
         "-extfile", str(config), "-extensions", "server_ext"],
        ["verify", "-purpose", "sslserver", "-CAfile", str(ca), str(cert)],
    ]
    for command in commands:
        subprocess.run([fixture_openssl(), *command], check=True,
                       capture_output=True, timeout=30)
    return ca, cert, key


def main():
    frozen = bool(getattr(sys, "frozen", False))
    if not frozen:
        assert sys.platform == 'darwin' and '--source-check' in sys.argv
        from jiuwenswarm.common.desktop_tls import configure_macos_tls
        configure_macos_tls()
    assert ssl.SSLContext.__module__.startswith("truststore"), "Native TLS initialization missing"
    assert Path(certifi.where()).is_file(), "Bundled CA missing"
    results = {"frozen": frozen, "tls_backend": ssl.SSLContext.__module__,
               "fixture_openssl": subprocess.check_output([fixture_openssl(), 'version'], text=True).strip()}
    with tempfile.TemporaryDirectory() as tmp:
        ca, cert, key = create_tls_fixture(tmp)
        # Keep the fixture server independent of application-wide client TLS
        # injection: truststore is a client trust implementation on macOS.
        with socket.socket() as reservation:
            reservation.bind(('127.0.0.1', 0))
            port = reservation.getsockname()[1]
        server = subprocess.Popen(
            [fixture_openssl(), 's_server', '-accept', f'127.0.0.1:{port}',
             '-cert', str(cert), '-key', str(key), '-www', '-quiet'],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )
        try:
            deadline = time.monotonic() + 5
            while True:
                if server.poll() is not None:
                    raise RuntimeError(server.stderr.read().decode(errors='replace'))
                try:
                    with socket.create_connection(('127.0.0.1', port), timeout=.2):
                        break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise RuntimeError('TLS fixture server startup timed out')
                    time.sleep(.05)
            trusted = ssl.create_default_context(cafile=str(ca))
            with httpx.Client(verify=trusted, trust_env=False, timeout=5) as client:
                response = client.get(f"https://localhost:{port}")
                assert response.status_code == 200 and 's_server' in response.text
            results["explicit_trusted_ca"] = "PASS"
            for label, host, ctx in (
                ("unknown_ca_rejected", "localhost", ssl.create_default_context()),
                ("wrong_hostname_rejected", "127.0.0.1", trusted),
            ):
                try:
                    with httpx.Client(verify=ctx, trust_env=False, timeout=5) as client:
                        client.get(f"https://{host}:{port}")
                except httpx.ConnectError as exc:
                    assert is_certificate_rejection(exc), str(exc)
                    results[label] = "PASS"
                else:
                    raise AssertionError(f"{label}: unsafe certificate accepted")
        finally:
            server.terminate()
            try:
                server.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.communicate(timeout=5)
    # Optional credential-free endpoint probe, configured only by the build job.
    url = os.environ.get("WORKSWARM_TLS_PROBE_URL")
    if url:
        assert url.startswith("https://")
        with httpx.Client(timeout=20, follow_redirects=False) as client:
            response = client.get(url)
            results["public_https_status"] = response.status_code
    print(json.dumps(results, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # Windowed backend otherwise records the error only in a local file.
        traceback.print_exc()
        raise
