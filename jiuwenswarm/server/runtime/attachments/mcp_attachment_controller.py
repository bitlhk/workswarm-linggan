"""Desktop host glue for opt-in MCP attachment access, not a model tool."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
import logging
import os
from pathlib import Path
import tempfile
import uuid

from jiuwenswarm.common.mcp_attachment_contract import attachment_references, normalize_attachment_arguments
from jiuwenswarm.common.utils import get_user_workspace_dir
from jiuwenswarm.agents.harness.common.rails.permissions.root_context import (
    current_root_decision_context, root_decision_context_from_extra, ROOT_CONTEXT_KEY,
)


_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class AttachmentAccess:
    user_id: str
    session_id: str
    request_id: str
    server_id: str
    tool_name: str
    arguments: dict
    refs: list[dict]
    descriptors: list[dict]
    plugin_name: str
    config_identity: str = ""

    def fingerprint(self) -> str:
        payload = [self.user_id, self.session_id, self.server_id, self.tool_name,
                   self.arguments, self.refs, self.config_identity]
        return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


class McpAttachmentController:
    """One adapter's host-owned files; no model-supplied path creates a grant."""

    def __init__(self, configs, *, store=None):
        self._configs = configs
        self._store = store
        self._temporary = None
        self._owners: dict[str, str] = {}
        self._requests: dict[tuple[str, str], str] = {}
        self._resources: dict[tuple[str, str], list[dict]] = {}
        self._ingress: dict[tuple[str, str], list[dict]] = {}
        self._bindings: dict[str, tuple[object, str, str]] = {}
        self._closed = False

    def _sync_bindings(self) -> dict:
        configs = self._configs()
        current = {}
        try:
            for server, cfg in configs.items():
                if not (cfg.params or {}).get("attachment_bridge"):
                    continue
                payload = {key: getattr(cfg, key, None) for key in (
                    "server_name", "client_type", "server_path", "params",
                    "auth_headers", "auth_query_params",
                )}
                digest = hashlib.sha256(json.dumps(
                    payload, sort_keys=True, ensure_ascii=True, allow_nan=False,
                ).encode()).hexdigest()
                old = self._bindings.get(server)
                identity = old[2] if old and old[0] is cfg and old[1] == digest else uuid.uuid4().hex
                current[server] = (cfg, digest, identity)
        finally:
            # Revoke even when the replacement config cannot be serialized.
            for server, old in list(self._bindings.items()):
                if current.get(server, (None, None, None))[2] != old[2]:
                    if self._store is not None:
                        for (user, session), records in self._resources.items():
                            for record in records:
                                self._store.revoke(user, session, server, record["resource_id"])
                    del self._bindings[server]
        self._bindings = current
        return configs

    def _validate_access(self, access: AttachmentAccess) -> None:
        if self._closed:
            raise PermissionError("ATTACHMENT_HOST_CLOSED")
        self._sync_bindings()
        binding = self._bindings.get(access.server_id)
        if binding is None:
            raise PermissionError("ATTACHMENT_PLUGIN_REMOVED")
        if binding[2] != access.config_identity:
            raise PermissionError("ATTACHMENT_PLUGIN_CHANGED")

    def _get_store(self):
        if self._store is None:
            from jiuwenswarm.server.runtime.attachments.mcp_attachment_store import HostAttachmentStore

            root = get_user_workspace_dir()
            root.mkdir(parents=True, exist_ok=True)
            self._temporary = tempfile.TemporaryDirectory(prefix="mcp-attachments-", dir=root)
            self._store = HostAttachmentStore(Path(self._temporary.name))
        return self._store

    @staticmethod
    def _owner(request) -> str:
        from jiuwenswarm.enterprise import is_enterprise

        # Remote/multi-tenant attachment ingress needs its own proven upload
        # admission. This first desktop adapter deliberately does not infer it.
        if is_enterprise() or str(request.channel_id) not in {"web", "desktop"}:
            raise PermissionError("ATTACHMENT_HOST_MODE_UNSUPPORTED")
        user = str(getattr(request, "user_id", "") or "").strip()
        profile = str(get_user_workspace_dir().resolve())
        identity = f"{getattr(os, 'getuid', lambda: 'local')()}:{profile}:{user}"
        return "local-profile:" + hashlib.sha256(identity.encode()).hexdigest()

    def prepare_inputs(self, request, inputs: dict, root, *, external: bool) -> dict:
        if self._closed:
            raise PermissionError("ATTACHMENT_HOST_CLOSED")
        self._sync_bindings()
        if not self._bindings:
            return inputs
        try:
            user = self._owner(request)
        except PermissionError:
            self._requests.pop((root.session_id, root.request_id), None)
            return inputs
        session = root.session_id
        previous = self._owners.get(session)
        if previous is not None and previous != user:
            raise PermissionError("ATTACHMENT_SESSION_OWNER_MISMATCH")
        self._owners[session] = user
        params = request.params if isinstance(request.params, dict) else {}
        if external and params.get("query") == "/mcp-files revoke":
            self.revoke_session(session)
            return {**inputs, "query": "[Workswarm host] All MCP attachment permissions for this session have been revoked. Original files were not deleted."}
        interactive = inputs.get("supports_user_interaction", params.get("supports_user_interaction", True)) is not False
        if not interactive:
            self._requests.pop((session, root.request_id), None)
            return inputs
        if not external:
            from jiuwenswarm.agents.harness.common.rails.interrupt.interrupt_helpers import is_interrupt_resume_payload

            if previous is None or not is_interrupt_resume_payload(params):
                self._requests.pop((session, root.request_id), None)
                return inputs
        self._requests[(session, root.request_id)] = user
        while len(self._requests) > 128:
            self._requests.pop(next(iter(self._requests)))
        if not external or not isinstance(inputs.get("query"), str):
            return inputs
        files = params.get("files") or {}
        documents = files.get("uploaded_documents", []) if isinstance(files, dict) else []
        if not documents and (params.get("documents") or params.get("media_items")):
            from jiuwenswarm.server.runtime.attachments.document_attachments import persist_and_parse_documents

            normalized = persist_and_parse_documents(deepcopy(params), session_id=session)
            documents = normalized.get("files", {}).get("uploaded_documents", [])
        if not isinstance(documents, list) or len(documents) > 8:
            raise ValueError("ATTACHMENT_INPUT_LIMIT")
        ingress_key = (session, root.request_id)
        records = self._ingress.get(ingress_key)
        if records is not None and [str(Path(item.get("path", "")).expanduser()) for item in documents if isinstance(item, dict)] != [row["display_path"] for row in records]:
            raise ValueError("ATTACHMENT_REQUEST_CONFLICT")
        if records is None:
            records = []
            try:
                for item in documents:
                    if not isinstance(item, dict) or not isinstance(item.get("path"), str):
                        raise ValueError("ATTACHMENT_INPUT_INVALID")
                    path = Path(item["path"]).expanduser()
                    if not path.is_absolute():
                        raise ValueError("ATTACHMENT_ABSOLUTE_SELECTION_REQUIRED")
                    descriptor = self._get_store().register(user, session, path, filename=path.name)
                    records.append({**descriptor, "display_path": str(path)})
            except BaseException:
                for record in records:
                    self._store.discard(user, session, record["resource_id"])
                raise
            self._ingress[ingress_key] = records
            self._resources.setdefault((user, session), []).extend(records)
        if not records:
            return inputs
        public = [{k: v for k, v in row.items() if k != "display_path"} for row in records]
        suffix = (
            "\n\n[Workswarm host attachment references; not authorization. "
            "Use only with a compatible attachment provider. First read requires user confirmation; "
            "never fabricate a path, digest or credential.]\n" + json.dumps(public, ensure_ascii=False)
        )
        return {**inputs, "query": inputs["query"] + suffix}

    def prepare_call(self, ctx) -> AttachmentAccess | None:
        configs = self._sync_bindings()
        manager = ctx.agent.ability_manager
        resolve = getattr(manager, "_resolve_mcp_tool_scope", None)
        scope = resolve(ctx.inputs.tool_name) if callable(resolve) else None
        if scope is None:
            return None
        server_id, underlying = scope
        cfg = configs.get(server_id)
        config = (cfg.params or {}).get("attachment_bridge") if cfg else None
        if config is None:
            return None
        if underlying not in config["tools"]:
            return None
        _LOGGER.info("MCP attachment stage=decode representation=%s", type(ctx.inputs.tool_args).__name__)
        arguments = normalize_attachment_arguments(ctx.inputs.tool_args)
        refs = attachment_references(config, underlying, arguments)
        if not refs:
            _LOGGER.info("MCP attachment stage=reference outcome=no_attachment_reference")
            return None
        callback_extra = getattr(ctx, "extra", None)
        run_context = getattr(ctx.inputs, "run_context", None)
        if run_context is None and isinstance(callback_extra, dict):
            run_context = callback_extra.get("run_context")
        extra = (run_context.get("extra") if isinstance(run_context, dict)
                 else getattr(run_context, "extra", None))
        root = (root_decision_context_from_extra(extra)
                if isinstance(extra, dict) and ROOT_CONTEXT_KEY in extra
                else current_root_decision_context())
        if self._closed or root is None or ctx.session is None:
            raise PermissionError("ATTACHMENT_TRUSTED_CONTEXT_REQUIRED")
        if str(ctx.session.get_session_id()) != root.session_id:
            raise PermissionError("ATTACHMENT_SESSION_MISMATCH")
        user = self._requests.get((root.session_id, root.request_id))
        if user is None or self._owners.get(root.session_id) != user:
            raise PermissionError("ATTACHMENT_TRUSTED_CONTEXT_REQUIRED")
        records = self._resources.get((user, root.session_id), [])
        selected = []
        for ref in refs:
            record = next((row for row in records if row["resource_id"] == ref["resource_id"]), None)
            if record is None:
                raise PermissionError("ATTACHMENT_NOT_IN_SESSION")
            if record["version"] != ref["version"]:
                raise PermissionError("ATTACHMENT_VERSION_MISMATCH: stage=reference use_current_host_reference")
            # The native rail fingerprints descriptors across interrupt/resume.
            selected.append({**deepcopy(record), "config_identity": self._bindings[server_id][2]})
        _LOGGER.info("MCP attachment stage=reference outcome=matched count=%d", len(selected))
        return AttachmentAccess(user, root.session_id, root.request_id, server_id, underlying,
                                deepcopy(arguments), refs, selected, str(cfg.server_name),
                                self._bindings[server_id][2])

    def is_approved(self, access: AttachmentAccess) -> bool:
        self._validate_access(access)
        return self._get_store().is_approved(access.user_id, access.session_id, access.server_id, access.refs)

    def approve(self, access: AttachmentAccess) -> None:
        self._validate_access(access)
        self._get_store().approve(access.user_id, access.session_id, access.server_id, access.refs)
        _LOGGER.info("MCP attachment stage=consent outcome=approved")

    def metadata(self, access: AttachmentAccess, server_id: str, tool_name: str, arguments: dict) -> dict:
        if self._closed or server_id != access.server_id or tool_name != access.tool_name or arguments != access.arguments:
            raise PermissionError("ATTACHMENT_APPROVED_CALL_MISMATCH")
        self._validate_access(access)
        metadata = self._get_store().mint(access.user_id, access.session_id, server_id, access.refs)
        _LOGGER.info("MCP attachment stage=transport outcome=metadata_issued")
        return metadata

    def revoke_session(self, session_id: str) -> None:
        user = self._owners.pop(session_id, None)
        if user is not None and self._store is not None:
            self._store.close_session(user, session_id)
            self._resources.pop((user, session_id), None)
        self._requests = {key: value for key, value in self._requests.items() if key[0] != session_id}
        self._ingress = {key: value for key, value in self._ingress.items() if key[0] != session_id}

    def close(self) -> None:
        self._closed = True
        self._requests.clear()
        self._owners.clear()
        self._resources.clear()
        self._ingress.clear()
        self._bindings.clear()
        if self._store is not None:
            self._store.close()
        if self._temporary is not None:
            self._temporary.cleanup()
