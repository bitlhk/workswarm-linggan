"""Bounded host-side reads of bound frozen evidence files."""
from __future__ import annotations

import hashlib
import os
import re
import stat
from pathlib import Path
from collections.abc import Mapping

from ._platform_compat import platform_fs


class EvidenceReadError(ValueError):
    """The requested evidence cannot be safely provided."""


class EvidenceReader:
    _FILES = {
        'report': ('report.html', 'delivery.json', 'delivery.md', 'delivery.txt'),
        'rubric': ('rubric.md',),
        'benchmark': ('benchmark.md',),
        'trace': ('trace.json',),
    }
    _REQUIRED_KINDS = frozenset({'report', 'rubric'})
    _ALLOWED_KINDS = frozenset(_FILES)
    _LIMIT = 16 * 1024 * 1024

    def __init__(self, root: Path, expected: dict[str, str]):
        if (not isinstance(expected, Mapping)
                or not self._REQUIRED_KINDS.issubset(set(expected))
                or not set(expected).issubset(self._ALLOWED_KINDS)):
            raise EvidenceReadError('expected file identities required')
        if any(not isinstance(v, str) or not re.fullmatch(r'[0-9a-f]{64}', v) for v in expected.values()):
            raise EvidenceReadError('invalid expected digest')
        self._fd: int | None = None
        self._root: Path | None = None
        if not platform_fs.is_windows() and hasattr(os, 'O_DIRECTORY') and hasattr(os, 'O_NOFOLLOW'):
            try:
                self._fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            except OSError:
                raise EvidenceReadError('evidence directory unavailable') from None
        else:
            candidate = Path(root)
            try:
                if candidate.is_symlink() or not candidate.is_dir():
                    raise EvidenceReadError('evidence directory unavailable')
                self._root = candidate.resolve(strict=True)
            except OSError:
                raise EvidenceReadError('evidence directory unavailable') from None
        self._expected = dict(expected)
        self._receipts = []

    def close(self):
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None

    def __del__(self):
        if getattr(self, '_fd', None) is not None:
            self.close()

    def _open_kind_fd(self, kind: str) -> int:
        candidates = self._FILES[kind]
        last_error: OSError | None = None
        if self._fd is not None:
            for filename in candidates:
                try:
                    return os.open(filename, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=self._fd)
                except FileNotFoundError as exc:
                    last_error = exc
                    continue
            raise last_error or FileNotFoundError(candidates[0])
        assert self._root is not None
        for filename in candidates:
            target = self._root / filename
            try:
                return platform_fs.open_nofollow_read(target, root=self._root)
            except FileNotFoundError as exc:
                last_error = exc
                continue
            except ValueError as exc:
                raise EvidenceReadError('invalid evidence file') from exc
        raise last_error or FileNotFoundError(candidates[0])

    def read(self, arguments):
        if (not isinstance(arguments, dict) or set(arguments) != {'kind'}
                or not isinstance(arguments['kind'], str)
                or arguments['kind'] not in self._expected):
            raise EvidenceReadError('only bound evidence may be read')
        kind = arguments['kind']
        try:
            fd = self._open_kind_fd(kind)
            try:
                before = os.fstat(fd)
                if not stat.S_ISREG(before.st_mode) or before.st_size > self._LIMIT:
                    raise EvidenceReadError('invalid evidence file')
                with os.fdopen(fd, 'rb', closefd=False) as stream:
                    data = stream.read(self._LIMIT + 1)
                after = os.fstat(fd)
                if len(data) > self._LIMIT or (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns):
                    raise EvidenceReadError('evidence file changed')
            finally:
                os.close(fd)
            digest = hashlib.sha256(data).hexdigest()
            if digest != self._expected[kind]:
                raise EvidenceReadError('evidence digest mismatch')
            content = data.decode('utf-8')
        except (OSError, UnicodeDecodeError):
            raise EvidenceReadError('evidence unavailable') from None
        self._receipts.append({'kind': kind, 'sha256': digest, 'bytes': len(data)})
        return {'kind': kind, 'content': content, 'sha256': digest}

    def receipts(self):
        return [dict(row) for row in self._receipts]

    def complete(self):
        return {row['kind'] for row in self._receipts} == set(self._expected)
