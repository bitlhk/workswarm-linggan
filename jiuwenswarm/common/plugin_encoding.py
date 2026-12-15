# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.
"""Check or prepare the text files included in a WorkSwarm plugin archive."""

import codecs
from contextlib import ExitStack
from pathlib import Path
import re
import shutil
import tempfile

from jiuwenswarm.common.safe_archive import ALLOWED_ENV_TEMPLATES, collect_archive_files


_TEXT_SUFFIXES = frozenset("""
    .md .markdown .mdx .rst .txt .json .jsonl .jsonc .yaml .yml .toml .ini .cfg .conf .xml .csv .tsv
    .py .pyi .js .jsx .mjs .cjs .ts .tsx .html .htm .css .scss .less .vue .svg .sql .sh .bash .zsh
    .ps1 .psm1 .bat .cmd .properties .jinja .jinja2 .j2 .tmpl .go .rs .java .c .cpp .h .hpp .cs
""".split())
_TEXT_NAMES = {"readme", "license", "dockerfile", "makefile", ".gitignore", *ALLOWED_ENV_TEMPLATES}
_PYTHON_COOKIE = re.compile(r"^([ \t\f]*#.*?coding[:=][ \t]*)(gbk|gb2312|cp936)\b", re.IGNORECASE)
_UTF8_CJK_RUN = re.compile(rb"(?:[\xe4-\xe9][\x80-\xbf]{2}){2}")


def _decode_gbk(data: bytes) -> str:
    """Require positive evidence of Chinese text, not just a successful legacy decode."""
    text = data.decode("gbk")
    if data != text.encode("gbk") or _UTF8_CJK_RUN.search(data):
        raise ValueError
    # GBK can also decode truncated UTF-8 and many Shift-JIS byte sequences.
    # Require two Chinese characters from its GB2312 subset before rewriting.
    count = 0
    for char in text:
        if not "\u4e00" <= char <= "\u9fff":
            continue
        lead, trail = char.encode("gbk")
        if 0xB0 <= lead <= 0xF7 and trail >= 0xA1:
            count += 1
            if count == 2:
                return text
    raise ValueError


def decode_plugin_text(data: bytes, relative: str) -> tuple[str, str]:
    """Return text and its original encoding without substituting undecodable characters."""
    try:
        if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
            raise ValueError
        if data.startswith(codecs.BOM_UTF8):
            text, encoding = data.decode("utf-8-sig"), "UTF-8 BOM"
        elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            encoding = "UTF-16 LE" if data.startswith(codecs.BOM_UTF16_LE) else "UTF-16 BE"
            text = data.decode("utf-16")
        else:
            try:
                text, encoding = data.decode("utf-8"), "UTF-8"
            except UnicodeDecodeError:
                text, encoding = _decode_gbk(data), "GBK"
        if text.startswith("\ufeff"):
            raise ValueError
    except ValueError:
        raise ValueError(f"{relative}: 无法可靠识别文本编码，请核对原文件并保存为 UTF-8（无 BOM）") from None
    # Bundled scripts can contain literal control characters as parser tokens.
    if "\x00" in text:
        raise ValueError(f"{relative}: 插件文本含有空字符（NUL），请检查文件内容或编码")
    if encoding == "GBK" and Path(relative).suffix.lower() in {".py", ".pyi"}:
        # Python honors an encoding declaration on either of the first two lines.
        lines = text.splitlines(keepends=True)
        for index in range(min(2, len(lines))):
            lines[index] = _PYTHON_COOKIE.sub(r"\1utf-8", lines[index])
        text = "".join(lines)
    return text, encoding


def check_plugin_encoding(root: Path, *, normalize: bool = False) -> dict[str, str]:
    """Check publishable text, optionally staging UTF-8 replacements on an editable target.

    Returns:
        Original encodings keyed by the relative paths actually converted.
    """
    files, _ = collect_archive_files(root)
    changes: dict[str, str] = {}
    with ExitStack() as stack:
        staged = []
        for path in files:
            if path.suffix.lower() not in _TEXT_SUFFIXES and path.name.lower() not in _TEXT_NAMES:
                continue
            relative = path.relative_to(root).as_posix()
            before = path.stat() if normalize else None
            text, encoding = decode_plugin_text(path.read_bytes(), relative)
            if encoding == "UTF-8":
                continue
            changes[relative] = encoding
            if before is not None:
                with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
                    temporary = Path(output.name)
                    stack.callback(temporary.unlink, missing_ok=True)
                    output.write(text.encode("utf-8"))
                shutil.copymode(path, temporary)
                staged.append((path, temporary, before))

        if changes and not normalize:
            details = ", ".join(f"{name} ({enc})" for name, enc in changes.items())
            raise ValueError(f"插件文本需要 UTF-8（无 BOM）: {details}。请在插件准备阶段执行 --normalize-encoding")
        # A later undecodable file must not leave earlier files partially converted.
        for path, temporary, before in staged:
            current = path.lstat()
            if (current.st_ino, current.st_size, current.st_mtime_ns) != (
                before.st_ino, before.st_size, before.st_mtime_ns,
            ):
                raise ValueError(f"{path.relative_to(root)}: 文件在编码转换期间发生变化，请重试")
            temporary.replace(path)
    return changes
