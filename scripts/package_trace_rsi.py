# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Package the trace RSI extension for the Swarm native plugin importer."""

from __future__ import annotations

import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

SOURCE = Path(__file__).resolve().parents[1] / "jiuwenswarm" / "extensions" / "trace_rsi"
FILES = (
    "README.md", "manifest.json", "optimizer.py", "trial.py",
    "skills/trace-rsi/SKILL.md",
)


def package_trace_rsi(output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, "w") as archive:
        for name in FILES:
            entry = ZipInfo(name)
            entry.compress_type = ZIP_DEFLATED
            archive.writestr(entry, (SOURCE / name).read_bytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("dist/plugins/trace-rsi/workswarm.zip"))
    output = parser.parse_args().output
    package_trace_rsi(output)
    print(output.resolve())
