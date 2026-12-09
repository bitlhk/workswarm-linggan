#!/usr/bin/env python3
"""Prepare the creator's editing target without publishing or registering it."""

import argparse
import asyncio
import json
import os

from jiuwenswarm.server.runtime.marketplace.plugin_editing import prepare_plugin_edit


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plugin_id")
    parser.add_argument("--mode", choices=["create", "update"], default="update")
    parser.add_argument("--new-id")
    args = parser.parse_args()
    try:
        result = asyncio.run(prepare_plugin_edit(args.plugin_id, mode=args.mode, new_id=args.new_id))
    except Exception as exc:
        # Do not expose HTTP bodies, headers, credentials, or arbitrary exception text.
        message = str(exc) if isinstance(exc, ValueError) else "Plugin preparation failed; check source metadata and login"
        os.write(1, (json.dumps({"ok": False, "error": message}, ensure_ascii=False) + "\n").encode("utf-8"))
        return 1
    os.write(1, (json.dumps({"ok": True, **result}, ensure_ascii=False) + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
