"""Optional Linggan release policy composed around the upstream updater."""

from __future__ import annotations

import threading
import time
from dataclasses import asdict, dataclass
from typing import Any

from jiuwenswarm.common.linggan_release import (
    NoLatestReleaseError,
    ReleaseRateLimitedError,
    fetch_latest_release,
    release_identity,
    version_key,
)
from jiuwenswarm.common.updater import UpdateStatus, UpdaterService as UpstreamUpdaterService


@dataclass
class LingganUpdateStatus(UpdateStatus):
    retry_at: float = 0.0
    check_unavailable_reason: str = ""


class UpdaterService(UpstreamUpdaterService):
    """Keep private GitCode downloads in the user's authenticated browser."""

    def __init__(self) -> None:
        super().__init__()
        self._status = LingganUpdateStatus(**asdict(self._status))
        self._release_check_lock = threading.Lock()
        self._release_failures = 0

    def get_status(self) -> dict[str, Any]:
        return {**super().get_status(), **release_identity()}

    def get_runtime_config(self) -> dict[str, Any]:
        identity = release_identity()
        if not identity:
            return super().get_runtime_config()
        return {**identity, "release_api_type": "gitcode", "release_api_url": identity["release_page_url"]}

    def check(self, manual: bool = False) -> dict[str, Any]:
        identity = release_identity()
        if not identity:
            return super().check(manual=manual)
        if not self._release_check_lock.acquire(blocking=False):
            return self.get_status()
        try:
            if time.time() < self.get_status()["retry_at"]:
                return self.get_status()
            self._update_status(state="checking", error="")
            try:
                latest = fetch_latest_release()
                newer = version_key(latest["latest_version"]) > version_key(identity["release_version"])
                self._release_failures = 0
                self._update_status(
                    **latest, has_update=newer,
                    state="update_available" if newer else "up_to_date",
                    error="", checked_at=time.time(), retry_at=time.time() + 10,
                    check_unavailable_reason="",
                )
            except Exception as exc:
                self._release_failures += 1
                delay = (60, 300, 900)[min(self._release_failures - 1, 2)]
                reason = "unavailable"
                state = "check_unavailable"
                if isinstance(exc, ReleaseRateLimitedError):
                    reason = "rate_limited"
                    if exc.retry_after is not None:
                        delay = max(10, exc.retry_after)
                elif isinstance(exc, PermissionError):
                    reason, state = "access", "browser_required"
                elif isinstance(exc, NoLatestReleaseError):
                    reason, state = "no_release", "no_release"
                self._update_status(
                    state=state, check_unavailable_reason=reason, error="", has_update=False,
                    latest_version="", published_at="", release_notes="",
                    checked_at=time.time(), retry_at=time.time() + delay,
                )
        finally:
            self._release_check_lock.release()
        return self.get_status()

    def start_download(self) -> dict[str, Any]:
        if not release_identity():
            return super().start_download()
        self._update_status(state="browser_required", error="")
        return self.get_status()

    def start_upgrade(self) -> dict[str, Any]:
        if not release_identity():
            return super().start_upgrade()
        self._update_status(state="browser_required", error="")
        return self.get_status()
