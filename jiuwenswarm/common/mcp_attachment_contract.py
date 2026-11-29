"""Opt-in, host-configured attachment argument paths for local MCP tools."""

from copy import deepcopy
import json


def normalize_attachment_arguments(value: object) -> dict:
    """Decode the Runtime envelope without repairing or unwrapping model input."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (ValueError, RecursionError):
            raise ValueError("ATTACHMENT_ARGUMENTS_INVALID: stage=decode field=$ expected=JSON_object") from None
    if not isinstance(value, dict):
        raise ValueError("ATTACHMENT_ARGUMENTS_INVALID: stage=decode field=$ expected=object")
    return deepcopy(value)


def validate_attachment_bridge(value: object) -> dict:
    if not isinstance(value, dict) or set(value) != {"version", "tools"} or type(value["version"]) is not int or value["version"] != 1:
        raise ValueError("ATTACHMENT_BRIDGE_CONFIG_INVALID")
    tools = value["tools"]
    if not isinstance(tools, dict) or not 1 <= len(tools) <= 32:
        raise ValueError("ATTACHMENT_BRIDGE_CONFIG_INVALID")
    for name, paths in tools.items():
        if not isinstance(name, str) or not name or len(name) > 128:
            raise ValueError("ATTACHMENT_BRIDGE_CONFIG_INVALID")
        if not isinstance(paths, dict) or set(paths) != {"id_path", "version_path"}:
            raise ValueError("ATTACHMENT_BRIDGE_CONFIG_INVALID")
        for path in paths.values():
            if not isinstance(path, list) or not 1 <= len(path) <= 8 or any(
                not isinstance(key, str) or not key or len(key) > 128 for key in path
            ):
                raise ValueError("ATTACHMENT_BRIDGE_CONFIG_INVALID")
        if paths["id_path"] == paths["version_path"]:
            raise ValueError("ATTACHMENT_BRIDGE_CONFIG_INVALID")
    return deepcopy(value)


def attachment_references(config: dict, tool_name: str, arguments: dict) -> list[dict]:
    paths = config["tools"].get(tool_name)
    if paths is None:
        return []

    def read(path):
        current = arguments
        for key in path:
            if not isinstance(current, dict) or key not in current:
                return None
            current = current[key]
        return current

    resource_id, version = read(paths["id_path"]), read(paths["version_path"])
    if resource_id is None and version is None:
        return []
    if not isinstance(resource_id, str) or len(resource_id) != 32 or any(c not in "0123456789abcdef" for c in resource_id):
        raise ValueError("ATTACHMENT_REFERENCE_INVALID: stage=reference field=" + ".".join(paths["id_path"]) + " expected=host_resource_id")
    if not isinstance(version, str) or len(version) != 71 or not version.startswith("sha256:") or any(c not in "0123456789abcdef" for c in version[7:]):
        raise ValueError("ATTACHMENT_REFERENCE_INVALID: stage=reference field=" + ".".join(paths["version_path"]) + " expected=host_sha256_version")
    return [{"resource_id": resource_id, "version": version}]
