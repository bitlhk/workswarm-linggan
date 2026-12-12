#!/usr/bin/env python3
"""Preview or upload a prepared native WorkSwarm plugin to Linggan Square."""

import argparse
import asyncio
import json
import os

from jiuwenswarm.server.runtime.marketplace.linggan_plugin_publish import upload_plugin


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plugin_id")
    parser.add_argument(
        "--label", action="append", dest="catalog_labels", metavar="ID",
        help="Submit only the specified labels (repeat for multiple IDs). "
             "If omitted, retain existing labels and include course-development.",
    )
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    try:
        result = asyncio.run(upload_plugin(args.plugin_id, publish=args.publish, catalog_labels=args.catalog_labels))
    except Exception as exc:
        message = str(exc) if isinstance(exc, ValueError) else "Upload could not complete; check login, package and registry connectivity"
        result = {"status": "error", "message": message}
    os.write(1, (json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8"))
    return 0 if result["status"] in {"preview", "published"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
