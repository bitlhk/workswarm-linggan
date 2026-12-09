import os
import ssl
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
import runpy
import subprocess
import tempfile
from pathlib import Path

from jiuwenswarm.common.desktop_tls import configure_macos_tls


class DesktopTlsTests(unittest.TestCase):
    def setUp(self):
        self.original_path = os.environ.get('PATH', '')
        self.inject = Mock()
        self.modules = patch.dict(sys.modules, {"truststore": SimpleNamespace(inject_into_ssl=self.inject)})
        self.modules.start()
        self.env = patch.dict(os.environ, {}, clear=True)
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.modules.stop()

    def test_valid_bundle_enables_native_trust(self):
        configure_macos_tls()
        self.inject.assert_called_once_with()

    def test_invalid_override_fails_closed(self):
        for name in ("SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"):
            with self.subTest(name=name), patch.dict(os.environ, {name: "/nonexistent/ca"}):
                with self.assertRaisesRegex(RuntimeError, name):
                    configure_macos_tls()
        self.inject.assert_not_called()

    def test_explicit_valid_ca_preserved(self):
        import certifi
        with patch.dict(os.environ, {"SSL_CERT_FILE": certifi.where()}):
            configure_macos_tls()
            self.assertEqual(os.environ["SSL_CERT_FILE"], certifi.where())

    def test_broken_bundle_fails_closed(self):
        with patch('certifi.where', return_value='/nonexistent/bundle'):
            with self.assertRaisesRegex(RuntimeError, 'TLS_BUNDLED_CA_INVALID'):
                configure_macos_tls()
        self.inject.assert_not_called()

    def test_native_certificate_errors_not_matched_by_english_message(self):
        import httpx
        probe = runpy.run_path(str(Path(__file__).resolve().parents[2] / 'scripts/verify_desktop_tls_bundle.py'))
        certificate_error = ssl.SSLCertVerificationError('Native localized rejection')
        wrapped = httpx.ConnectError('Connection failed')
        wrapped.__cause__ = certificate_error
        self.assertTrue(probe['is_certificate_rejection'](wrapped))
        self.assertFalse(probe['is_certificate_rejection'](httpx.ConnectError('Connection refused')))

    def test_tls_fixture_has_separate_ca_and_server_auth_leaf(self):
        probe = runpy.run_path(str(Path(__file__).resolve().parents[2] / 'scripts/verify_desktop_tls_bundle.py'))
        with patch.dict(os.environ, {'PATH': self.original_path}), tempfile.TemporaryDirectory() as tmp:
            ca, cert, _ = probe['create_tls_fixture'](tmp)
            self.assertNotEqual(ca.read_bytes(), cert.read_bytes())
            details = subprocess.check_output(
                [probe['fixture_openssl'](), 'x509', '-in', str(cert), '-noout', '-text'], text=True)
            self.assertIn('CA:FALSE', details)
            self.assertIn('TLS Web Server Authentication', details)
            self.assertIn('DNS:localhost', details)


if __name__ == '__main__':
    unittest.main()
