import httpx
import pytest

from jiuwenswarm.common.uag_audit import audit_binding
from jiuwenswarm.common.uag_identity import _offers_uat_mcp_version


TENANT = "de68909f-a11a-472d-9a88-d7ea5293d216"


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv("JIUWENSWARM_WORKSWARM_UAT_AUDIT", "1")
    monkeypatch.setenv("JIUWENSWARM_UAG_ORIGINS", "https://gateway.example.test,https://other.example.test")
    monkeypatch.setenv("JIUWENSWARM_UAG_AUDIT_ORIGIN", "https://gateway.example.test")
    monkeypatch.setenv("JIUWENSWARM_UAG_AUDIT_TENANT", TENANT.upper())


def test_receipts_use_the_configured_origin_and_tenant(configured):
    binding = audit_binding()
    assert binding is not None
    assert str(binding.reader) == "https://gateway.example.test/workswarm/audit/receipts"
    assert binding.owns(httpx.URL(f"https://gateway.example.test/gateway/{TENANT}/customers/mcp"))
    assert not binding.owns(httpx.URL(f"https://other.example.test/gateway/{TENANT}/customers/mcp"))
    assert not binding.owns(httpx.URL(f"https://gateway.example.test/gateway/{TENANT}0/customers/mcp"))
    assert not binding.owns(httpx.URL(f"https://gateway.example.test:24443/gateway/{TENANT}/customers/mcp"))


@pytest.mark.parametrize("origin", [
    "https://unknown.example.test", "http://gateway.example.test",
    "https://gateway.example.test/other", "https://gateway.example.test/?x=1",
])
def test_bad_reader_origin_does_not_enable_audit(configured, monkeypatch, origin):
    monkeypatch.setenv("JIUWENSWARM_UAG_AUDIT_ORIGIN", origin)
    assert audit_binding() is None


def test_mcp_revision_override_requires_explicit_path_and_gateway(configured, monkeypatch):
    path = f"/gateway/{TENANT}/customers/mcp"
    url = httpx.URL(f"https://gateway.example.test{path}")
    monkeypatch.delenv("JIUWENSWARM_UAG_MCP_20250326_PATHS", raising=False)
    assert not _offers_uat_mcp_version(url)
    monkeypatch.setenv("JIUWENSWARM_UAG_MCP_20250326_PATHS", path)
    assert _offers_uat_mcp_version(url)
    assert not _offers_uat_mcp_version(httpx.URL(f"https://other.example.test{path}"))
