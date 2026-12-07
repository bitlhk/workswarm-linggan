"""TLS initialization for the frozen macOS application, not library consumers."""

import os
import ssl
from pathlib import Path


def configure_macos_tls():
    import certifi
    import truststore

    # Fail closed on broken overrides rather than silently bypassing IT policy.
    for name in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"):
        value = os.environ.get(name)
        if value is not None:
            if not value or not Path(value).is_file():
                raise RuntimeError(f"TLS_CA_CONFIG_INVALID: {name} is not a readable CA file")
            try:
                ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT).load_verify_locations(cafile=value)
            except (OSError, ssl.SSLError) as exc:
                raise RuntimeError(f"TLS_CA_CONFIG_INVALID: {name} cannot be loaded") from exc
    directory = os.environ.get("SSL_CERT_DIR")
    if directory is not None and (not directory or not Path(directory).is_dir()):
        raise RuntimeError("TLS_CA_CONFIG_INVALID: SSL_CERT_DIR is not a directory")
    try:
        ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT).load_verify_locations(cafile=certifi.where())
    except (OSError, ssl.SSLError) as exc:
        raise RuntimeError("TLS_BUNDLED_CA_INVALID: bundled certifi cannot be loaded") from exc
    truststore.inject_into_ssl()
