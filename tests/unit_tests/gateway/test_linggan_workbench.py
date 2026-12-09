"""Native application-extension loading and the preserved desktop audit boundary."""

import logging
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import urlparse

import pytest
from agent_gateway.extensions.loader import ExtensionLoader
from agent_gateway.extensions.registry import ExtensionRegistry

from jiuwenswarm.common import _build_config, uag_audit
from jiuwenswarm.extensions.linggan import extension, web


@pytest.mark.asyncio
async def test_native_loader_registers_an_application_not_an_installed_system_plugin(monkeypatch):
    monkeypatch.setattr(_build_config, "EDITION", "linggan")
    monkeypatch.setattr("jiuwenswarm.common.agentos_runtime.is_agentos_runtime", lambda: False)
    registry = ExtensionRegistry(Mock(), {}, logging.getLogger(__name__))
    loader = ExtensionLoader(registry)
    (plugin,) = await loader.load_extension(Path(extension.__file__).parent)
    assert plugin is registry.get_application_plugin("linggan-workbench")
    assert plugin.is_enabled()
    contribution, = plugin.frontend_contributions()
    assert contribution.render_mode == "none"
    assert contribution.id == plugin.plugin_id
    assert plugin.metadata.version == "1.0.0"
    await plugin.shutdown()


@pytest.mark.parametrize("edition,agentos,expected", [
    ("linggan", False, True), ("community", False, False), ("", False, False), ("linggan", True, False),
])
def test_workbench_respects_the_host_edition(monkeypatch, edition, agentos, expected):
    monkeypatch.setattr(_build_config, "EDITION", edition)
    monkeypatch.setattr("jiuwenswarm.common.agentos_runtime.is_agentos_runtime", lambda: agentos)
    assert extension.LingganWorkbenchPlugin().is_enabled() is expected


def handler(headers=None, desktop_token="synthetic", denied=False):
    responses = []
    request = SimpleNamespace(
        desktop_token=desktop_token, headers=headers or {},
        _check_desktop_access=lambda: denied,
        _write_json=lambda status, payload, no_store=False: responses.append((status, payload, no_store)),
    )
    return request, responses


@pytest.mark.parametrize("headers,token,status", [
    ({"Sec-Fetch-Site": "same-origin"}, "", 404),
    ({"Sec-Fetch-Site": "cross-site"}, "synthetic", 403),
    ({}, "synthetic", 403),
])
def test_audit_adapter_rejects_non_desktop_or_cross_site_requests(monkeypatch, headers, token, status):
    binding = Mock(side_effect=AssertionError("must reject before reading audit configuration"))
    monkeypatch.setattr(uag_audit, "audit_binding", binding)
    request, responses = handler(headers, token)
    web.handle_audit_request(request, urlparse("/api/uag/audit/config"))
    assert responses[0][0] == status
    assert responses[0][2] is True
    binding.assert_not_called()


def test_desktop_access_rejection_is_not_bypassed(monkeypatch):
    binding = Mock(side_effect=AssertionError("desktop access was rejected"))
    monkeypatch.setattr(uag_audit, "audit_binding", binding)
    request, responses = handler({"Sec-Fetch-Site": "same-origin"}, denied=True)
    web.handle_audit_request(request, urlparse("/api/uag/audit/config"))
    assert not responses
    binding.assert_not_called()


def test_host_bridge_returns_only_the_requested_conversation(monkeypatch):
    from jiuwenswarm.channels.web.app_web import _SpaStaticHandler

    observed = []

    async def read(session_id):
        observed.append(session_id)
        return [{"callId": "synthetic-call"}]

    monkeypatch.setattr(uag_audit, "audit_binding", lambda: object())
    monkeypatch.setattr(uag_audit, "read_conversation", read)
    request, responses = handler({"Sec-Fetch-Site": "same-origin"})
    _SpaStaticHandler._handle_uag_audit(request, urlparse("/api/uag/audit/receipts?session=web_firsttask"))
    assert observed == ["web_firsttask"]
    assert responses == [(200, {"rows": [{"callId": "synthetic-call"}]}, True)]


@pytest.mark.parametrize("query", ["", "?session=x&session=y", "?session=x&extra=y"])
def test_audit_adapter_rejects_ambiguous_queries(monkeypatch, query):
    monkeypatch.setattr(uag_audit, "audit_binding", lambda: object())
    request, responses = handler({"Sec-Fetch-Site": "same-origin"})
    web.handle_audit_request(request, urlparse("/api/uag/audit/receipts" + query))
    assert responses == [(400, {"code": "AUDIT_REQUEST_INVALID"}, True)]


def test_audit_adapter_does_not_expose_service_errors(monkeypatch):
    async def fail(_session_id):
        raise RuntimeError("private upstream details")

    monkeypatch.setattr(uag_audit, "audit_binding", lambda: object())
    monkeypatch.setattr(uag_audit, "read_conversation", fail)
    request, responses = handler({"Sec-Fetch-Site": "same-origin"})
    web.handle_audit_request(request, urlparse("/api/uag/audit/receipts?session=web_firsttask"))
    assert responses == [(503, {"code": "AUDIT_UNAVAILABLE"}, True)]
