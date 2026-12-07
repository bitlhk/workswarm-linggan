"""Resolve the three model roles to non-sensitive references (T08)."""

from __future__ import annotations

from typing import Any, Mapping

ROLES = ("target", "optimizer", "judge")
SUPPORTED_ENDPOINT_PROFILES = ("openai_compatible",)
_SENSITIVE_KEYS = frozenset(
    {"api_key", "apikey", "secret", "token", "password", "credential", "authorization"}
)


class LabError(Exception):
    def __init__(self, code: str, message: str = "") -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}" if message else code)


def resolve_models(
    model_refs: Mapping[str, Any], catalog: Mapping[str, Any]
) -> dict[str, Any]:
    if not isinstance(model_refs, Mapping):
        raise LabError("MODEL_REQUIRED", "model_refs 必须是对象")
    if not isinstance(catalog, Mapping):
        raise LabError("MODEL_REQUIRED", "模型目录不可用")

    extras = set(model_refs) - set(ROLES)
    if extras:
        raise LabError("UNSUPPORTED_PARAMETER", f"未知模型角色: {sorted(extras)}")

    resolved: dict[str, dict[str, Any]] = {}
    for role in ROLES:
        reference = model_refs.get(role)
        if not isinstance(reference, str) or not reference:
            raise LabError("MODEL_REQUIRED", f"缺少角色模型引用: {role}")
        entry = catalog.get(reference)
        if not isinstance(entry, Mapping) or not entry.get("configured"):
            raise LabError("MODEL_REQUIRED", f"模型未配置: {role}={reference!r}")
        profile = entry.get("endpoint_profile")
        if profile not in SUPPORTED_ENDPOINT_PROFILES:
            raise LabError(
                "MODEL_BACKEND_UNSUPPORTED",
                f"{role}={reference!r} 的 endpoint_profile 不支持: {profile!r}",
            )
        resolved[role] = {
            "reference": reference,
            "endpoint_profile": profile,
            "display_name": _public(entry.get("display_name")),
            "session_scope": "independent",
        }

    references = {item["reference"] for item in resolved.values()}
    return {
        "roles": resolved,
        "same_model": len(references) == 1,
        "non_sensitive": True,
    }


def _public(value: Any) -> str | None:
    if isinstance(value, Mapping):
        for key, text in value.items():
            if str(key).lower() in _SENSITIVE_KEYS:
                continue
            if isinstance(text, str):
                return text
        return None
    return value if isinstance(value, str) else None
