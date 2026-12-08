"""Downstream release metadata; downloads remain in the user's GitCode browser."""

from __future__ import annotations

import json
import os
import re
import time
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from jiuwenswarm.common import _build_config as build


class NoLatestReleaseError(LookupError):
    """The server explicitly reported that no stable release is visible."""


class ReleaseRateLimitedError(RuntimeError):
    """A release request must wait before it can be retried."""

    def __init__(self, retry_after: float | None = None) -> None:
        super().__init__("GitCode release checks are temporarily rate limited.")
        self.retry_after = retry_after


def _retry_after(value: str) -> float | None:
    try:
        if value.strip().isdigit():
            return float(value)
        return max(0.0, parsedate_to_datetime(value).timestamp() - time.time())
    except (ValueError, TypeError, OverflowError):
        return None


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


urlopen = build_opener(_NoRedirect).open


def release_identity() -> dict[str, str]:
    """Expose public build identity without any credentials."""
    if getattr(build, "EDITION", "") != "linggan":
        return {}
    return {
        "edition": build.EDITION,
        "edition_version": build.EDITION_VERSION,
        "upstream_version": build.VERSION,
        "release_version": build.RELEASE_VERSION,
        "release_page_url": build.RELEASE_PAGE_URL,
        "update_mode": "browser",
    }


def version_key(value: str) -> tuple[int, ...]:
    """Compare upstream and downstream numeric versions without truncation."""
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)-linggan-(\d+)\.(\d+)\.(\d+)", value)
    if not match:
        raise ValueError("Release tag must be major.minor.patch-linggan-major.minor.patch")
    return tuple(int(part) for part in match.groups())


def fetch_latest_release(timeout: int = 20) -> dict[str, str]:
    """Read the private repository only with explicitly configured credentials."""
    url = (
        f"https://api.gitcode.com/api/v5/repos/{build.RELEASE_REPO_OWNER}/"
        f"{build.RELEASE_REPO_NAME}/releases/latest?type=latest"
    )
    headers = {"Accept": "application/json", "User-Agent": "WorkSwarm-Linggan-Updater"}
    token = os.getenv("GITCODE_RELEASE_READ_TOKEN", "").strip()
    if token:
        headers["PRIVATE-TOKEN"] = token
    try:
        with urlopen(Request(url, headers=headers), timeout=timeout) as response:
            data = json.load(response)
    except HTTPError as exc:
        if exc.code == 429:
            raise ReleaseRateLimitedError(_retry_after((exc.headers or {}).get("Retry-After", ""))) from None
        if exc.code == 400:
            try:
                failure = json.loads(exc.read(4096))
            except (ValueError, OSError):
                failure = {}
            if isinstance(failure, dict) and failure.get("error_message") == "No latest release found":
                raise NoLatestReleaseError("No latest GitCode release is visible to this client.") from None
        if exc.code in {401, 403, 404}:
            raise PermissionError("GitCode release is unavailable to this client; open GitCode to sign in.") from None
        raise RuntimeError(f"GitCode release request failed (HTTP {exc.code}).") from None
    except (URLError, TimeoutError, ValueError):
        raise RuntimeError("Could not read GitCode release metadata.") from None
    if not isinstance(data, dict):
        raise ValueError("Unexpected GitCode release response")
    tag = str(data.get("tag_name", ""))
    version_key(tag)
    if data.get("prerelease") or data.get("release_status") == "pre" or data.get("draft"):
        raise ValueError("GitCode has not provided a stable Linggan release")
    return {
        "latest_version": tag,
        "release_notes": str(data.get("body") or ""),
        "published_at": str(data.get("published_at") or data.get("created_at") or ""),
    }
