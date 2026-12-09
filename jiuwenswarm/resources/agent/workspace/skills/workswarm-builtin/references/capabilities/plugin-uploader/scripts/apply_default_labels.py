#!/usr/bin/env python3
"""Apply the default catalog label to a published package without republishing."""

import argparse
import asyncio
import json
import os

from jiuwenswarm.common.uag_identity import get_linggan_account_profile
from jiuwenswarm.server.runtime.marketplace.linggan_catalog_labels import ensure_development_label


async def apply(package_name: str) -> dict:
    profile = await get_linggan_account_profile()
    if not profile:
        raise ValueError("Sign in to Linggan before applying catalog labels")
    labels = await ensure_development_label(profile["id"], package_name)
    return {"status": "labels-applied", "packageName": package_name, "catalogLabels": labels}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package_name")
    args = parser.parse_args()
    try:
        result = asyncio.run(apply(args.package_name))
    except Exception as exc:
        message = str(exc) if isinstance(exc, ValueError) else "Catalog labels could not be applied"
        result = {"status": "error", "message": message}
    os.write(1, (json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8"))
    return 0 if result["status"] == "labels-applied" else 1


if __name__ == "__main__":
    raise SystemExit(main())
