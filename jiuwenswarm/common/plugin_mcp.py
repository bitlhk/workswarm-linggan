# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.
"""Shared offline validation of native plugin MCP declarations."""

from collections.abc import Iterable, Iterator
import json
from pathlib import Path
from urllib.parse import urlsplit

import yaml


_DIR_FILES = ("mcp.json", "mcps.json", "mcps.yaml")
_TRANSPORTS = {"stdio", "http", "sse", "streamable-http", "streamable_http"}


def _reference_path(root: Path, entry: dict, key: str, field: str) -> Path:
    value = entry[key]
    if not isinstance(value, str) or not value.strip() or Path(value).is_absolute():
        raise ValueError(f"{field}.{key} 必须是包内相对路径")
    try:
        path = (root / value).resolve(strict=True)
        if not path.is_relative_to(root):
            raise ValueError(f"{field}.{key} 超出插件目录")
        if key == "dir" and path.is_dir():
            path = next((path / name for name in _DIR_FILES if (path / name).is_file()), path)
            path = path.resolve(strict=True)
        elif key == "dir":
            raise ValueError(f"{field}.dir 必须指向目录")
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError(f"{field}.{key} 找不到包内 MCP 配置文件")
        return path
    except (OSError, RuntimeError):
        raise ValueError(f"{field}.{key} 无法读取包内引用") from None


class _DuplicateKey(ValueError):
    """Keep duplicate field names separate from parser errors containing raw data."""


def _unique_mapping(pairs: Iterable[tuple[object, object]]) -> dict:
    mapping = {}
    for key, value in pairs:
        if key in mapping:
            raise _DuplicateKey(key)
        mapping[key] = value
    return mapping


class _ReferenceLoader(yaml.SafeLoader):
    """Check explicit YAML keys before SafeLoader expands merge defaults."""

    def compose_mapping_node(self, anchor: str | None) -> yaml.MappingNode:
        # Merge sources can be flattened without ever reaching construct_mapping.
        node = super().compose_mapping_node(anchor)
        _unique_mapping(
            (self.construct_object(key), None)
            for key, _ in node.value if key.tag != "tag:yaml.org,2002:merge"
        )
        return node


def _reference_entries(path: Path, field: str) -> Iterator[tuple[str, dict]]:
    try:
        text = path.read_text(encoding="utf-8")
        if path.suffix.lower() == ".json":
            data = json.loads(text, object_pairs_hook=_unique_mapping)
        else:
            data = yaml.load(text, Loader=_ReferenceLoader)
    except _DuplicateKey as exc:
        key = exc.args[0]
        label = repr(key[:100]) if isinstance(key, str) else type(key).__name__
        raise ValueError(f"{field} 配置键重复: {label}") from None
    except (ValueError, TypeError, OSError, yaml.YAMLError):
        raise ValueError(f"{field} 无法读取配置，请检查格式和编码") from None
    if isinstance(data, dict):
        keys = [key for key in ("mcpServers", "servers", "mcps") if key in data]
        if len(keys) != 1:
            raise ValueError(f"{field} 需要一组 mcpServers、servers 或 mcps")
        key = keys[0]
        field += "." + key
        data = data[key]
        if key == "mcpServers":
            if not isinstance(data, dict) or not data:
                raise ValueError(f"{field} 必须是非空对象")
            for index, (name, item) in enumerate(data.items()):
                location = f"{field}[{index}]"
                if not isinstance(name, str) or not name.strip() or not isinstance(item, dict):
                    raise ValueError(f"{location} 需要有效的服务名和服务配置对象")
                yield location, {"name": name, **item}
            return
        if isinstance(data, dict):
            data = [data]
    if not isinstance(data, list) or not data:
        raise ValueError(f"{field} 应包含至少一个服务")
    for index, item in enumerate(data):
        yield f"{field}[{index}]", item


def _check_args(args: object, field: str) -> None:
    if not isinstance(args, list) or not all(isinstance(arg, str) for arg in args):
        raise ValueError(f"{field} 必须是字符串数组")


def _check_string_mapping(mapping: object, field: str) -> None:
    if not isinstance(mapping, dict) or not all(isinstance(k, str) for k in mapping):
        raise ValueError(f"{field} 必须是对象")
    if not all(isinstance(value, str) for value in mapping.values()):
        raise ValueError(f"{field} 的值必须为字符串")


def _check_stdio_params(config: dict, field: str, *, overrides: bool = False) -> None:
    """Validate declared launch fields before Harness applies overrides."""
    for key in ("command", "cwd"):
        if key not in config:
            continue
        value = config[key]
        if overrides and key == "cwd" and value is None:
            continue
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field}.{key} 必须是非空字符串")
    if "args" in config:
        _check_args(config["args"], f"{field}.args")
    if "env" in config and not (overrides and config["env"] is None):
        _check_string_mapping(config["env"], f"{field}.env")


def _server_name(item: dict, field: str) -> str:
    if not isinstance(item, dict) or {"connector", "file", "dir"}.intersection(item):
        raise ValueError(f"{field} 必须是服务配置对象")
    for key in ("transport", "type", "name", "server_name", "server_id", "url"):
        if key in item and (not isinstance(item[key], str) or not item[key].strip()):
            raise ValueError(f"{field}.{key} 必须是非空字符串")
    if "enabled" in item and item["enabled"] is not True:
        raise ValueError(f"{field}.enabled 必须为 true")
    protocol = item.get("transport", item.get("type", "stdio")).strip().lower()
    if protocol not in _TRANSPORTS:
        raise ValueError(f"{field}.transport / type 不受支持")
    _check_stdio_params(item, field)
    for key in ("headers", "auth_headers", "auth_query_params"):
        if key in item:
            _check_string_mapping(item[key], f"{field}.{key}")
    params = item.get("params", {})
    if not isinstance(params, dict) or not all(isinstance(k, str) for k in params):
        raise ValueError(f"{field}.params 必须是对象")
    if "timeout_s" in item and (type(item["timeout_s"]) is not int or item["timeout_s"] <= 0):
        raise ValueError(f"{field}.timeout_s 必须是正整数")
    if protocol == "stdio":
        _check_stdio_params(params, f"{field}.params", overrides=True)
        if not item.get("command"):
            raise ValueError(f"{field}.command 缺少启动命令")
    else:
        try:
            url = urlsplit(item.get("url", ""))
            valid = (url.scheme in {"http", "https"} and url.hostname and url.username is None
                     and not any(ch.isspace() for ch in item["url"]) and url.port != 0)
        except ValueError:
            valid = False
        if not valid:
            raise ValueError(f"{field}.url 需要有效的 HTTP(S) 地址")
    # Mirror Harness resolution, including unnamed stdio commands.
    return (item.get("server_name") or item.get("name") or "").strip() or item.get("command") or "mcp_server"


def check_mcp_declarations(root: Path, manifest: dict) -> set[str]:
    """Validate raw entries before Harness can coerce fields or drop malformed siblings."""
    entries = manifest.get("mcps", [])
    if not isinstance(entries, list):
        raise ValueError("manifest.json: mcps 必须是数组")
    root = root.resolve()
    names, server_ids, connectors = set(), set(), set()
    for index, entry in enumerate(entries):
        field = f"manifest.json: mcps[{index}]"
        if not isinstance(entry, dict):
            raise ValueError(f"{field} 必须是对象")
        if "connector" in entry:
            value = entry["connector"]
            if set(entry) != {"connector"} or not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field}.connector 应单独声明非空连接器名称")
            if value.strip() in connectors:
                raise ValueError(f"{field}.connector 重复")
            connectors.add(value.strip())
            continue
        if "file" in entry or "dir" in entry:
            key = "file" if "file" in entry else "dir"
            if set(entry) - {key, "description"} or not isinstance(entry.get("description", ""), str):
                raise ValueError(f"{field}.{key} 引用应独立声明，可附带 description")
            path = _reference_path(root, entry, key, field)
            items = _reference_entries(path, f"{field} → {path.relative_to(root).as_posix()}")
        else:
            items = [(field, entry)]
        for location, item in items:
            name = _server_name(item, location)
            if name in names:
                raise ValueError(f"{location} 服务名重复")
            names.add(name)
            server_id = item.get("server_id", "").strip()
            if server_id and server_id in server_ids:
                raise ValueError(f"{location}.server_id 重复")
            if server_id:
                server_ids.add(server_id)
    return names


def validate_plugin_mcps(root: Path, manifest: dict) -> set[str]:
    """Resolve the exact snapshot offline and verify no declaration was lost."""
    expected = check_mcp_declarations(root, manifest)
    if not manifest.get("mcps"):
        return set()
    from openjiuwen.harness.resources import load_plugin_package

    try:
        services = load_plugin_package(root / "manifest.json").mcps
    except Exception:
        # Loader exceptions may contain headers or the full configuration.
        raise ValueError("manifest.json: mcps 无法加载，请检查包内路径和服务配置") from None
    resolved = {server.server_name or server.command or "mcp_server" for server in services}
    if len(services) != len(expected) or resolved != expected:
        raise ValueError("manifest.json: mcps 解析结果与声明不一致")
    return resolved
