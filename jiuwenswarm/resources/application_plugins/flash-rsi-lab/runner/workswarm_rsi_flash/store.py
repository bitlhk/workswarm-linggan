"""Append-only run events and atomic final records (T07)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from ._platform_compat import platform_fs as _platform_fs
from .contracts import InputError, make_event

REDACTED = "[REDACTED]"


class RunStore:
    def __init__(self, root: Path, *, secret_values: tuple[str, ...] = ()) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        for name in ("calls", "artifacts", "exports"):
            (self.root / name).mkdir(exist_ok=True)
        self.events_path = self.root / "events.jsonl"
        self.final_path = self.root / "final.json"
        self._secrets = tuple(secret for secret in secret_values if secret)
        self._seq = self._count_complete_events()
        self._plan: dict[str, Any] | None = None

    def write_plan(self, plan: dict[str, Any]) -> None:
        if not isinstance(plan, dict):
            raise InputError("PLAN_INVALID", "plan 必须是对象")
        for key in ("task_id", "experiment_id", "run_id"):
            if not isinstance(plan.get(key), str) or not plan[key]:
                raise InputError("PLAN_INVALID", f"plan 缺少 {key}")
        self._plan = dict(plan)
        self._atomic_write(self.root / "plan.json", plan)

    def plan(self) -> dict[str, Any]:
        if self._plan is None:
            path = self.root / "plan.json"
            if not path.is_file():
                raise InputError("PLAN_INVALID", "运行目录缺少 plan.json")
            self._plan = json.loads(path.read_text(encoding="utf-8"))
        return self._plan

    def append_event(
        self,
        event_type: str,
        *,
        payload: dict[str, Any],
        stage: str | None = None,
        call_id: str | None = None,
        version_ref: str | None = None,
        artifact_refs: tuple[str, ...] = (),
        seq: int | None = None,
    ) -> dict[str, Any]:
        plan = self.plan()
        next_seq = self._seq + 1
        if seq is not None and seq != next_seq:
            raise InputError(
                "SEQUENCE_CONFLICT", f"期望 seq={next_seq}，收到 {seq}"
            )
        event = make_event(
            task_id=plan["task_id"],
            experiment_id=plan["experiment_id"],
            run_id=plan["run_id"],
            seq=next_seq,
            event_type=event_type,
            stage=stage or payload.get("stage") or "baseline",
            payload=payload,
            call_id=call_id,
            version_ref=version_ref,
            artifact_refs=artifact_refs,
        )
        event = self._redact(event)
        self._trim_incomplete_tail()
        line = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
        with self.events_path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(line + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        self._seq = next_seq
        return event

    def read_events(self, after_seq: int = 0, limit: int | None = None) -> dict[str, Any]:
        events, incomplete = self._load_events()
        selected = [event for event in events if event["seq"] > after_seq]
        if limit is not None:
            selected = selected[:limit]
        next_seq = selected[-1]["seq"] if selected else after_seq
        return {
            "events": selected,
            "next_seq": next_seq,
            "has_more": bool(limit is not None and len(selected) == limit
                             and self._seq > next_seq),
            "incomplete_tail": incomplete,
        }

    def write_final(self, record: dict[str, Any]) -> None:
        if not isinstance(record, dict):
            raise InputError("FINAL_INVALID", "final 必须是对象")
        self._atomic_write(self.final_path, self._redact(record))

    def read_final(self) -> dict[str, Any] | None:
        if not self.final_path.is_file():
            return None
        return json.loads(self.final_path.read_text(encoding="utf-8"))

    def _trim_incomplete_tail(self) -> None:
        if not self.events_path.is_file():
            return
        data = self.events_path.read_bytes()
        if not data or data.endswith(b"\n"):
            return
        keep = data.rfind(b"\n") + 1
        with self.events_path.open("r+b") as stream:
            stream.truncate(keep)

    def _count_complete_events(self) -> int:
        events, _incomplete = self._load_events()
        return events[-1]["seq"] if events else 0

    def _load_events(self) -> tuple[list[dict[str, Any]], bool]:
        if not self.events_path.is_file():
            return [], False
        data = self.events_path.read_bytes()
        incomplete = bool(data) and not data.endswith(b"\n")
        lines = data.splitlines()
        if incomplete:
            lines = lines[:-1]
        events: list[dict[str, Any]] = []
        expected = 1
        for raw in lines:
            if not raw.strip():
                continue
            try:
                event = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise InputError("EVENT_LOG_INVALID", "事件日志包含非法 JSON") from exc
            if event.get("seq") != expected:
                raise InputError(
                    "EVENT_LOG_INVALID",
                    f"事件序号不连续: 期望 {expected}，实际 {event.get('seq')}",
                )
            events.append(event)
            expected += 1
        return events, incomplete

    def _redact(self, value: Any) -> Any:
        if isinstance(value, str):
            redacted = value
            for secret in self._secrets:
                redacted = redacted.replace(secret, REDACTED)
            return redacted
        if isinstance(value, dict):
            return {key: self._redact(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self._redact(item) for item in value]
        if isinstance(value, tuple):
            return [self._redact(item) for item in value]
        return value

    def _atomic_write(self, path: Path, payload: dict[str, Any]) -> None:
        temporary = path.with_name(path.name + ".tmp")
        _platform_fs.write_utf8_lf(
            temporary,
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
        )
        _platform_fs._replace_with_retry(temporary, path)
