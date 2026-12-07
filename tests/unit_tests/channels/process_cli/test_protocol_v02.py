"""Unit tests for Process CLI schema_version 0.2 equipment selection and 0.1 compatibility."""

from __future__ import annotations

import io
import json
import pytest
from jsonschema import Draft202012Validator

from jiuwenswarm.channels.process_cli.duplex_protocol import DuplexControl, decode_control
from jiuwenswarm.channels.process_cli.machine_io import OneShotWriter, read_run_input
from jiuwenswarm.channels.process_cli.protocol.capabilities import protocol_capabilities
from jiuwenswarm.channels.process_cli.protocol.model import (
    AgentSpec,
    OneShotRunInput,
    OneShotRunResult,
)
from jiuwenswarm.channels.process_cli.protocol.query import OneShotQueryInput
from jiuwenswarm.channels.process_cli.protocol.schema import protocol_schema
from jiuwenswarm.channels.process_cli.protocol.version import (
    CURRENT_SCHEMA_VERSION,
    SUPPORTED_SCHEMA_VERSIONS,
    is_schema_version_supported,
)
from jiuwenswarm.runtime.events import RuntimeEvent


def _validate(def_name: str, instance: dict) -> list[str]:
    schema = protocol_schema()
    validator = Draft202012Validator({"$ref": f"#/$defs/{def_name}", "$defs": schema["$defs"]})
    return [error.message for error in validator.iter_errors(instance)]


def test_version_supports_01_and_02() -> None:
    assert CURRENT_SCHEMA_VERSION == "0.1"
    assert SUPPORTED_SCHEMA_VERSIONS == ("0.1", "0.2")
    assert is_schema_version_supported("0.1") is True
    assert is_schema_version_supported("0.2") is True
    assert is_schema_version_supported("0.3") is False


def test_run_input_v01_backward_compat_and_rejects_equipment() -> None:
    req = OneShotRunInput.from_dict({"schema_version": "0.1", "type": "run", "input": "hello"})
    assert req.schema_version == "0.1"
    assert "plugin_names" not in req.to_dict()
    assert "agent_template_name" not in req.to_dict()
    assert _validate("run", req.to_dict()) == []

    with pytest.raises(ValueError, match="schema_version 0.2"):
        OneShotRunInput.from_dict(
            {
                "schema_version": "0.1",
                "type": "run",
                "input": "hello",
                "plugin_names": ["demo-plugin"],
            }
        )

    assert _validate(
        "run",
        {
            "schema_version": "0.1",
            "type": "run",
            "input": "hello",
            "plugin_names": ["demo-plugin"],
        },
    )


def test_run_input_v02_accepts_equipment_and_enforces_mutual_exclusion() -> None:
    req = OneShotRunInput.from_dict(
        {
            "schema_version": "0.2",
            "type": "run",
            "input": "run task",
            "plugin_names": ["cmb-profile", "bank_mgr.v2"],
            "agent_template_name": "sales-assistant",
        }
    )
    assert req.schema_version == "0.2"
    assert req.plugin_names == ("cmb-profile", "bank_mgr.v2")
    assert req.agent_template_name == "sales-assistant"
    encoded = req.to_dict()
    assert encoded["plugin_names"] == ["cmb-profile", "bank_mgr.v2"]
    assert encoded["agent_template_name"] == "sales-assistant"
    assert _validate("run", encoded) == []

    # Invalid equipment ID rejected
    with pytest.raises(ValueError, match="equipment identifier"):
        OneShotRunInput(schema_version="0.2", input="hi", plugin_names=("../escape",))

    # agent and non-empty agent_template_name mutually exclusive
    with pytest.raises(ValueError, match="cannot both select an agent"):
        OneShotRunInput(
            schema_version="0.2",
            input="hi",
            agent=AgentSpec(name="custom_agent", instructions="do work"),
            agent_template_name="sales-assistant",
        )


def test_capabilities_and_query_preserve_v01_and_advertise_v02() -> None:
    caps = protocol_capabilities()
    assert _validate("capabilities", caps) == []
    assert caps["supported_schema_versions"] == ["0.1"]
    assert caps["schema_versions_by_operation"]["run"] == ["0.1", "0.2"]
    assert "plugin_names" not in caps["run_fields"]
    assert "plugin_names" in caps["run_fields_by_schema"]["0.2"]
    assert "agent_template_name" in caps["run_fields_by_schema"]["0.2"]

    with pytest.raises(ValueError, match="0.1 only"):
        OneShotQueryInput.from_dict(
            {
                "schema_version": "0.2",
                "type": "query",
                "operation": "protocol.capabilities",
            }
        )


def test_writer_and_duplex_control_propagate_v02() -> None:
    buf = io.StringIO()
    writer = OneShotWriter(buf, request_id="req-1")
    writer.schema_version = "0.2"
    writer.session_id = "sess-1"
    writer.write_event(
        RuntimeEvent(
            request_id="req-1",
            channel_id="process_cli",
            session_id="sess-1",
            payload={"event_type": "chat.delta", "content": "hi"},
        )
    )
    writer.write_result(
        OneShotRunResult(
            sequence=1,
            request_id="req-1",
            session_id="sess-1",
            status="completed",
            exit_code=0,
            output="hi",
        )
    )
    lines = [json.loads(line) for line in buf.getvalue().splitlines()]
    assert len(lines) == 2
    assert lines[0]["schema_version"] == "0.2"
    assert lines[1]["schema_version"] == "0.2"
    assert _validate("event", lines[0]) == []
    assert _validate("result", lines[1]) == []

    ctrl = decode_control(
        json.dumps(
            {
                "schema_version": "0.2",
                "type": "cancel",
                "request_id": "req-1",
                "session_id": "sess-1",
            }
        ).encode("utf-8")
    )
    assert isinstance(ctrl, DuplexControl)
    assert ctrl.schema_version == "0.2"
    assert _validate("cancel", ctrl.to_dict()) == []

    # read_run_input parses 0.2 from stdin bytes
    parsed = read_run_input(
        "-",
        stdin=io.BytesIO(
            json.dumps(
                {
                    "schema_version": "0.2",
                    "type": "run",
                    "input": "hello",
                    "plugin_names": ["my-plugin"],
                }
            ).encode("utf-8")
        ),
    )
    assert parsed.plugin_names == ("my-plugin",)
