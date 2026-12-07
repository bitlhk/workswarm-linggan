"""Effective execution configuration (T03)."""

from __future__ import annotations

import copy
import math
from typing import Any, Mapping

from .contracts import CHECK_NAMES, InputError

ENGINE_REF = "flashrsi-process-v1"
LEGACY_PATCH_ALGORITHM_REF = "flashrsi_task_patch_v1"
SHARED_BEAM_ALGORITHM_REF = "flashrsi_shared_beam_v1"
SUPPORTED_OPERATORS: tuple[str, ...] = (
    "gepa",
    "opro",
    "ace",
    "evoprompt",
    "skilladam",
    "skillopt",
)
DEFAULT_OPERATORS: tuple[str, ...] = ("gepa", "opro", "ace")
SUPPORTED_ENDPOINT_PROFILES = ("openai_compatible",)
_SUPPORTED_VERSIONS = {
    "executions_per_version": 1,
    "judgments_per_version": 1,
}


def shared_beam_algorithm_spec() -> dict[str, Any]:
    """Canonical catalog specification for flashrsi_shared_beam_v1."""
    return {
        "available": True,
        "parameters": {
            "max_rounds": {"type": "int", "min": 1, "max": 3, "default": 2},
            "candidates_per_round": {"const": 3},
            "beam_width": {"type": "int", "min": 1, "max": 3, "default": 1},
            "elitism": {"const": True},
            "operators": {
                "subset_of": list(SUPPORTED_OPERATORS),
                "min_items": 1,
                "max_items": 3,
                "default": list(DEFAULT_OPERATORS),
            },
            "edit_budget": {"type": "int", "min": 1, "max": 5, "default": 3},
            "max_parallel_arms": {"type": "int", "min": 1, "max": 3, "default": 3},
        },
        "verification": {
            "executions_per_version": {"const": 1},
            "judgments_per_version": {"const": 1},
        },
    }
_BUDGET_KEYS = (
    "max_wall_seconds",
    "per_call_timeout_seconds",
    "target_max_turns",
    "optimizer_max_turns",
    "judge_max_turns",
)
_TURN_KEYS = ("target_max_turns", "optimizer_max_turns", "judge_max_turns")


def resolve_effective_config(request: dict, local_defaults: dict, catalog: dict) -> dict:
    if not isinstance(request, Mapping):
        raise InputError("UNSUPPORTED_PARAMETER", "request 必须是对象")
    if not isinstance(local_defaults, Mapping) or not isinstance(catalog, Mapping):
        raise InputError("UNSUPPORTED_PARAMETER", "defaults/catalog 必须是对象")

    models_catalog = _mapping(catalog.get("models"), "catalog.models")
    algorithms = _mapping(catalog.get("algorithms"), "catalog.algorithms")
    sources: dict[str, str] = {}

    model_refs = _resolve_models(request, local_defaults, models_catalog, sources)

    requested_algorithm = request.get("algorithm_ref")
    algorithm_ref = requested_algorithm or local_defaults.get("algorithm_ref")
    if algorithm_ref is None:
        raise InputError("ALGORITHM_UNAVAILABLE", "缺少 algorithm_ref")
    sources["algorithm_ref"] = "request" if requested_algorithm else "local"
    algorithm = algorithms.get(algorithm_ref)
    if not isinstance(algorithm, Mapping) or not algorithm.get("available"):
        raise InputError("ALGORITHM_UNAVAILABLE", f"算法不可用: {algorithm_ref!r}")

    algorithm_params = _resolve_param_section(
        "algorithm_params",
        request,
        local_defaults,
        algorithm.get("parameters"),
        sources,
    )
    verification = _resolve_param_section(
        "verification",
        request,
        local_defaults,
        algorithm.get("verification"),
        sources,
        supported=_SUPPORTED_VERSIONS,
    )

    budget = _resolve_budget(request, local_defaults, sources)
    sampling = _resolve_sampling(request, local_defaults, sources)

    effective = {
        "engine_ref": ENGINE_REF,
        "model_refs": model_refs,
        "algorithm_ref": algorithm_ref,
        "algorithm_params": algorithm_params,
        "verification": verification,
        "budget": budget,
        "sampling": sampling,
    }
    sources["engine_ref"] = "catalog"
    capabilities = catalog.get("capabilities")
    result = {
        "requested_config": copy.deepcopy(dict(request)),
        "effective_config": effective,
        "field_sources": sources,
        "capabilities": copy.deepcopy(capabilities) if isinstance(capabilities, Mapping) else {},
        "checks": list(CHECK_NAMES),
    }
    return result


def _resolve_models(
    request: Mapping[str, Any],
    local_defaults: Mapping[str, Any],
    models_catalog: Mapping[str, Any],
    sources: dict[str, str],
) -> dict[str, str]:
    requested = _mapping(request.get("model_refs", {}), "model_refs")
    defaults = _mapping(local_defaults.get("model_refs", {}), "model_refs")
    resolved: dict[str, str] = {}
    for role in ("target", "optimizer", "judge"):
        value = requested.get(role)
        source = "request"
        if value is None:
            value = defaults.get(role)
            source = "local"
        if not isinstance(value, str) or not value:
            raise InputError("MODEL_REQUIRED", f"缺少角色模型引用: {role}")
        entry = models_catalog.get(value)
        if not isinstance(entry, Mapping) or not entry.get("configured"):
            raise InputError("MODEL_REQUIRED", f"模型未配置: {role}={value!r}")
        profile = entry.get("endpoint_profile")
        if profile not in SUPPORTED_ENDPOINT_PROFILES:
            raise InputError(
                "MODEL_BACKEND_UNSUPPORTED",
                f"{role}={value!r} 的 endpoint_profile 不支持: {profile!r}",
            )
        resolved[role] = value
        sources[f"model_refs.{role}"] = source
    extras = set(requested) - {"target", "optimizer", "judge"}
    if extras:
        raise InputError("UNSUPPORTED_PARAMETER", f"未知模型角色: {sorted(extras)}")
    return resolved


def _resolve_param_section(
    name: str,
    request: Mapping[str, Any],
    local_defaults: Mapping[str, Any],
    spec: Any,
    sources: dict[str, str],
    supported: Mapping[str, int] | None = None,
) -> dict[str, Any]:
    requested = _mapping(request.get(name, {}), name)
    defaults = _mapping(local_defaults.get(name, {}), name)
    if not isinstance(spec, Mapping):
        raise InputError("UNSUPPORTED_PARAMETER", f"{name} 缺少算法声明")
    allowed = set(spec)
    unknown = set(requested) - allowed
    if unknown:
        raise InputError("UNSUPPORTED_PARAMETER", f"{name} 含未知参数: {sorted(unknown)}")
    resolved: dict[str, Any] = {}
    for key, rule in spec.items():
        if not isinstance(rule, Mapping):
            raise InputError("UNSUPPORTED_PARAMETER", f"{name}.{key} 规则声明无效")
        if supported is not None:
            expected = supported.get(key)
            if isinstance(expected, bool) or not isinstance(expected, int):
                raise InputError("UNSUPPORTED_PARAMETER", f"{name}.{key} 没有可用固定值")
            value, source = _pick_value(key, requested, defaults, expected)
            if isinstance(value, bool) or not isinstance(value, int) or value != expected:
                raise InputError(
                    "UNSUPPORTED_PARAMETER",
                    f"{name}.{key} 只支持 {expected}，收到 {value!r}",
                )
            resolved[key] = expected
            sources[f"{name}.{key}"] = source
            continue

        if "const" in rule:
            expected = rule["const"]
            value, source = _pick_value(key, requested, defaults, expected)
            if type(value) is not type(expected) or value != expected:
                raise InputError(
                    "UNSUPPORTED_PARAMETER",
                    f"{name}.{key} 只支持 {expected!r}，收到 {value!r}",
                )
            resolved[key] = expected
            sources[f"{name}.{key}"] = source
            continue

        if "subset_of" in rule:
            allowed_items = rule["subset_of"]
            if not isinstance(allowed_items, (list, tuple)) or not allowed_items:
                raise InputError("UNSUPPORTED_PARAMETER", f"{name}.{key} 缺少合法枚举集")
            default_val = rule.get("default")
            if default_val is None:
                raise InputError("UNSUPPORTED_PARAMETER", f"{name}.{key} 缺少默认值")
            value, source = _pick_value(key, requested, defaults, list(default_val))
            if not isinstance(value, (list, tuple)):
                raise InputError("UNSUPPORTED_PARAMETER", f"{name}.{key} 必须是列表")
            items = list(value)
            min_items = int(rule.get("min_items", 1))
            max_items = int(rule.get("max_items", len(allowed_items)))
            if len(items) < min_items or len(items) > max_items:
                raise InputError(
                    "UNSUPPORTED_PARAMETER",
                    f"{name}.{key} 数量必须在 {min_items}..{max_items} 之间，收到 {len(items)}",
                )
            if any(not isinstance(item, str) or item not in allowed_items for item in items):
                raise InputError(
                    "UNSUPPORTED_PARAMETER",
                    f"{name}.{key} 包含不支持的选项: {items!r}",
                )
            if len(set(items)) != len(items):
                raise InputError("UNSUPPORTED_PARAMETER", f"{name}.{key} 不能包含重复项")
            resolved[key] = items
            sources[f"{name}.{key}"] = source
            continue

        if "enum" in rule:
            choices = rule["enum"]
            if not isinstance(choices, (list, tuple)) or not choices:
                raise InputError("UNSUPPORTED_PARAMETER", f"{name}.{key} 缺少 enum 列表")
            default_val = rule.get("default", choices[0])
            value, source = _pick_value(key, requested, defaults, default_val)
            if value not in choices:
                raise InputError(
                    "UNSUPPORTED_PARAMETER",
                    f"{name}.{key} 只支持 {list(choices)!r}，收到 {value!r}",
                )
            resolved[key] = value
            sources[f"{name}.{key}"] = source
            continue

        if "min" in rule or "max" in rule or rule.get("type") == "int":
            if "default" not in rule:
                raise InputError("UNSUPPORTED_PARAMETER", f"{name}.{key} 缺少默认值")
            default_val = rule["default"]
            value, source = _pick_value(key, requested, defaults, default_val)
            if isinstance(value, bool) or not isinstance(value, int):
                raise InputError("UNSUPPORTED_PARAMETER", f"{name}.{key} 必须是整数")
            low = rule.get("min")
            high = rule.get("max")
            if low is not None and value < low:
                raise InputError(
                    "UNSUPPORTED_PARAMETER",
                    f"{name}.{key} 不能小于 {low}，收到 {value!r}",
                )
            if high is not None and value > high:
                raise InputError(
                    "UNSUPPORTED_PARAMETER",
                    f"{name}.{key} 不能大于 {high}，收到 {value!r}",
                )
            resolved[key] = value
            sources[f"{name}.{key}"] = source
            continue

        raise InputError("UNSUPPORTED_PARAMETER", f"{name}.{key} 没有可用参数约束")
    return resolved


def _pick_value(
    key: str,
    requested: Mapping[str, Any],
    defaults: Mapping[str, Any],
    catalog_default: Any,
) -> tuple[Any, str]:
    if key in requested:
        return requested[key], "request"
    if key in defaults:
        return defaults[key], "local"
    return copy.deepcopy(catalog_default), "catalog"


def _resolve_budget(
    request: Mapping[str, Any], local_defaults: Mapping[str, Any], sources: dict[str, str]
) -> dict[str, int]:
    requested = _mapping(request.get("budget", {}), "budget")
    defaults = _mapping(local_defaults.get("budget", {}), "budget")
    unknown = set(requested) - set(_BUDGET_KEYS)
    if unknown:
        raise InputError("BUDGET_INVALID", f"未知预算字段: {sorted(unknown)}")
    budget: dict[str, int] = {}
    for key in _BUDGET_KEYS:
        if key in requested:
            value, source = requested[key], "request"
        elif key in defaults:
            value, source = defaults[key], "local"
        else:
            raise InputError("BUDGET_INVALID", f"缺少预算字段: {key}")
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise InputError("BUDGET_INVALID", f"{key} 必须是正整数")
        budget[key] = value
        sources[f"budget.{key}"] = source
    if budget["per_call_timeout_seconds"] > budget["max_wall_seconds"]:
        raise InputError("BUDGET_INVALID", "单次超时不能大于总预算")
    return budget


def _resolve_sampling(
    request: Mapping[str, Any], local_defaults: Mapping[str, Any], sources: dict[str, str]
) -> dict[str, Any]:
    requested = _mapping(request.get("sampling", {}), "sampling")
    defaults = _mapping(local_defaults.get("sampling", {}), "sampling")
    resolved: dict[str, Any] = {}
    for role in ("target", "optimizer", "judge"):
        value = requested.get(role, defaults.get(role, {}))
        source = "request" if role in requested else ("local" if role in defaults else "catalog")
        if not isinstance(value, Mapping):
            raise InputError("UNSUPPORTED_PARAMETER", f"sampling.{role} 必须是对象")
        resolved[role] = copy.deepcopy(dict(value))
        sources[f"sampling.{role}"] = source
    return resolved


def _mapping(value: Any, field: str) -> Mapping[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise InputError("UNSUPPORTED_PARAMETER", f"{field} 必须是对象")
    return value
