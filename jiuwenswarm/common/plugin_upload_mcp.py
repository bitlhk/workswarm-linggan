# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.
"""Read-only checks for existing plugin MCP declarations before publication."""

from pathlib import Path
from urllib.parse import urlsplit


def check_mcp_declarations(manifest: dict) -> None:
    """Reject ambiguous references before the loader can silently ignore fields."""
    entries = manifest.get("mcps", [])
    if not isinstance(entries, list):
        raise ValueError("manifest.json: mcps 必须是数组")
    for index, entry in enumerate(entries):
        field = f"manifest.json: mcps[{index}]"
        if not isinstance(entry, dict):
            raise ValueError(f"{field} 必须是对象")
        for key in ("connector", "file", "dir"):
            if key in entry:
                value = entry[key]
                if set(entry) != {key} or not isinstance(value, str) or not value.strip():
                    raise ValueError(f"{field} 应只包含非空字符串 {key}")
                break
        else:
            if not any(isinstance(entry.get(key), str) and entry[key].strip() for key in ("url", "command")):
                raise ValueError(f"{field} 缺少服务地址 url 或启动命令 command")
            protocol = entry.get("transport", entry.get("type", "stdio"))
            if not isinstance(protocol, str) or protocol.strip().lower() not in (
                "stdio", "http", "sse", "streamable-http", "streamable_http",
            ):
                raise ValueError(f"{field} 的 transport / type 不受支持")
            if not isinstance(entry.get("server_name") or entry.get("name"), str):
                raise ValueError(f"{field} 缺少服务名 name 或 server_name")


def validate_upload_mcps(root: Path, manifest: dict) -> None:
    """Parse the packaged configuration without connecting to servers or starting commands."""
    check_mcp_declarations(manifest)
    entries = manifest.get("mcps")
    if not entries:
        return

    from openjiuwen.harness.resources import load_plugin_package, normalize_package_mcps

    try:
        # First enforce package containment with the native loader. A multi-server
        # file must not hide another reference that resolved to zero services.
        servers = load_plugin_package(root / "manifest.json").mcps
        empty_refs = [
            index for index, item in enumerate(entries)
            if ("file" in item or "dir" in item) and not normalize_package_mcps([item], root)
        ]
    except FileNotFoundError:
        raise ValueError("mcps 引用的文件或目录在归档中不存在，请检查 file / dir 路径") from None
    except Exception:
        # Loader errors may include headers or the complete server configuration.
        raise ValueError("无法加载插件的 mcps，请检查协议、字段类型及包内引用文件") from None

    if empty_refs:
        raise ValueError(f"mcps[{empty_refs[0]}] 未解析到服务，请检查引用文件")

    names = set()
    server_ids = set()
    for server in servers:
        if not server.server_name or server.server_name in names:
            raise ValueError("mcps 中的服务名 name 或 server_name 必须非空且唯一")
        names.add(server.server_name)
        if server.server_id:
            if server.server_id in server_ids:
                raise ValueError("mcps 中的 server_id 重复")
            server_ids.add(server.server_id)
        if server.type == "stdio":
            if not server.command.strip():
                raise ValueError("mcps 的 stdio 服务缺少启动命令 command")
        else:
            try:
                url = urlsplit(server.url or "")
                valid = (url.scheme in {"http", "https"} and url.hostname and url.username is None
                         and not any(ch.isspace() for ch in server.url) and url.port != 0)
            except ValueError:
                valid = False
            if not valid:
                raise ValueError("mcps 的远程服务需要有效的 HTTP(S) 地址 url")
