"""Five-call single-candidate engine (T07)."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import os
import shutil
import stat
import tempfile
import time
from collections.abc import Mapping
from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from .contracts import (
    CHECK_NAMES,
    InputError,
    NativeCall,
    NativeResult,
    SelectionDecision,
    new_call_id,
)
from .evidence import collect_evidence, read_native_events
from .identity import canonical_digest
from .operators import _format_task_description, extract_proposal
from .rubric import (
    _invalid_score,
    build_redacted_trace_summary,
    load_rubric,
    parse_a2_judgment,
    parse_judgment,
    requires_independent_benchmark,
    resolve_applicable_dimensions,
    run_programmatic_checks,
    scan_forbidden_terms,
)
from .selection import choose_patch_candidate, select_global_winner
from .snapshots import _manifest, apply_candidate, compute_patch_diffs, freeze_source
from .store import RunStore

REPORT_SCHEMA = "workswarm.runtime.native-result.v1"


class _JudgeInputsPreparationFailed(Exception):
    def __init__(self, *, stage, call_id, calls, rubric_digest):
        self.stage, self.call_id, self.calls, self.rubric_digest = stage, call_id, calls, rubric_digest
        super().__init__("judge input preparation failed")


class _RubricLoadingFailed(Exception):
    """Rubric cannot be read or interpreted; details are not persisted."""


class _BenchmarkPreparationFailed(Exception):
    def __init__(self, *, calls, rubric_digest):
        self.calls,self.rubric_digest=calls,rubric_digest


class _NativeCallFailed(Exception):
    def __init__(self, *, calls, stage, rubric_digest):
        self.calls = calls
        self.stage = stage
        self.rubric_digest = rubric_digest
        super().__init__("native execution failed")


class _ReportEncodingFailed(Exception):
    def __init__(self, *, calls, stage, rubric_digest, data):
        self.calls, self.stage, self.rubric_digest = calls, stage, rubric_digest
        self.report_sha256 = hashlib.sha256(data).hexdigest()
        super().__init__("report is not UTF-8")


class _ReportBindingFailed(Exception):
    def __init__(self, *, calls, stage, rubric_digest):
        self.calls, self.stage, self.rubric_digest = calls, stage, rubric_digest
        super().__init__("captured report identity is unavailable or changed")


async def run_plan(plan: dict[str, Any], *, native, store: RunStore, research=None) -> dict[str, Any]:
    try:
        return await _run_plan(plan, native=native, store=store, research=research)
    except _RubricLoadingFailed:
        store.append_event("run.failed", stage="baseline", payload={"code":"RUBRIC_INVALID"})
        final = _final_record(
            plan, rubric_digest=None, selected_ref=None, accepted=False,
            reasons=("RUBRIC_INVALID",), outcome="invalid", versions=[], comparison={},
            checks={}, evidence={"complete": False, "facts": []}, calls=[],
            limitations=["评价标准不可读取或格式无效；未启动模型，也未采纳候选。"],
        )
        final["execution_failed"] = True
        final["failure"] = {"code":"RUBRIC_INVALID", "native_started":False}
        store.write_final(final)
        raise InputError("RUBRIC_INVALID", "评价标准不可读取或格式无效") from None
    except _JudgeInputsPreparationFailed as error:
        store.append_event("run.failed", stage=error.stage, call_id=error.call_id,
                           payload={"code":"JUDGE_INPUT_PREPARATION_FAILED", "role":"judge", "native_started":False})
        final = _final_record(
            plan, rubric_digest=error.rubric_digest, selected_ref=None, accepted=False,
            reasons=("JUDGE_INPUT_PREPARATION_FAILED",), outcome="inconclusive",
            versions=[], comparison={}, checks={}, evidence={"complete":False,"facts":[]},
            calls=error.calls, limitations=["无法准备评分材料，评分模型未启动；未采纳候选。"],
        )
        final["execution_failed"] = True
        final["failure"] = {"code":"JUDGE_INPUT_PREPARATION_FAILED", "role":"judge", "stage":error.stage,
                            "call_id":error.call_id, "native_started":False}
        store.write_final(final)
        return final
    except _BenchmarkPreparationFailed as error:
        store.append_event('run.failed',stage='baseline',payload={'code':'BENCHMARK_INVALID'})
        final=_final_record(plan,rubric_digest=error.rubric_digest,selected_ref=None,accepted=False,
            reasons=('BENCHMARK_INVALID',),outcome='invalid',versions=[],comparison={},checks={},
            evidence={'complete':False,'facts':[]},calls=error.calls,
            limitations=['基准候选与冻结任务、量表或原件不匹配；评分模型未启动。'])
        final['execution_failed']=True
        final['failure']={'code':'BENCHMARK_INVALID','role':'judge','native_started':False}
        store.write_final(final)
        return final
    except _NativeCallFailed as error:
        failed = error.calls[-1]
        store.append_event(
            "run.failed", stage=error.stage, call_id=failed["call_id"],
            payload={"code": "NATIVE_EXECUTION_FAILED", "role": failed["role"],
                     "error": failed["result"].get("error")},
        )
        final = _final_record(
            plan, rubric_digest=error.rubric_digest, selected_ref=None, accepted=False,
            reasons=("NATIVE_EXECUTION_FAILED",), outcome="inconclusive",
            versions=[], comparison={}, checks={}, evidence={"complete": False, "facts": []},
            calls=error.calls, limitations=["原生调用执行失败，未完成可比较的优化闭环。"],
        )
        final["execution_failed"] = True
        final["failure"] = {"call_id": failed["call_id"], "role": failed["role"],
                            "error": failed["result"].get("error"),
                            "exit_confirmed": failed["result"].get("exit_confirmed") is True}
        store.write_final(final)
        return final
    except _ReportEncodingFailed as error:
        store.append_event("run.failed", stage=error.stage,
            payload={"code":"REPORT_INVALID_ENCODING", "report_sha256":error.report_sha256})
        final = _final_record(
            plan, rubric_digest=error.rubric_digest, selected_ref=None, accepted=False,
            reasons=("REPORT_INVALID_ENCODING",), outcome="invalid",
            versions=[], comparison={}, checks={}, evidence={"complete": False, "facts": []},
            calls=error.calls, limitations=["报告不是有效 UTF-8，未对该报告评分，也未采纳候选。"],
        )
        final["execution_failed"] = True
        final["failure"] = {"code":"REPORT_INVALID_ENCODING", "report_sha256":error.report_sha256,
                            "exit_confirmed":True}
        store.write_final(final)
        return final
    except _ReportBindingFailed as error:
        store.append_event("run.failed", stage=error.stage,
                           payload={"code": "REPORT_BINDING_INVALID"})
        final = _final_record(
            plan, rubric_digest=error.rubric_digest, selected_ref=None, accepted=False,
            reasons=("REPORT_BINDING_INVALID",), outcome="invalid",
            versions=[], comparison={}, checks={}, evidence={"complete": False, "facts": []},
            calls=error.calls, limitations=["已保存的报告不可读取或摘要不匹配，未对该报告评分。"],
        )
        final["execution_failed"] = True
        final["failure"] = {"code": "REPORT_BINDING_INVALID", "exit_confirmed": True}
        store.write_final(final)
        return final


async def _run_plan(plan: dict[str, Any], *, native, store: RunStore, research=None) -> dict[str, Any]:
    if not isinstance(plan, dict):
        raise TypeError("plan must be a mapping")
    algorithm_ref = (plan.get("effective_config") or {}).get("algorithm_ref")
    if algorithm_ref == "flashrsi_shared_beam_v1":
        from .beam_engine import run_shared_beam_plan

        return await run_shared_beam_plan(plan, native=native, store=store, research=research)
    from .beam_engine import (
        _build_a2_judge_prompt,
        _capture_delivery,
        _resolve_raw_rubric_markdown,
        _rubric_ir_dict,
        _summarize_delivery_for_optimizer,
        resolve_adaptive_budget,
    )
    from .live_telemetry import collect_call_live_activity

    store.write_plan(plan)
    task = plan.get("task_input") or {}
    output = task.get("output") or {}
    delivery_mode = str(output.get("mode") or "file")
    if delivery_mode not in ("file", "chat_response"):
        raise ValueError(f"unsupported task_input.output.mode: {delivery_mode!r}")
    report_relative: str | None = None
    if delivery_mode == "file":
        report_relative = output.get("relative_path")
        if not isinstance(report_relative, str) or not report_relative:
            raise ValueError("task_input.output.relative_path is required")
        _safe_relative(report_relative)

    turns_raw = task.get("turns")
    if isinstance(turns_raw, list) and turns_raw:
        turn_prompts = tuple(
            str(t.get("prompt", "")) if isinstance(t, Mapping) else str(t)
            for t in turns_raw
        )
    else:
        turn_prompts = (str(task.get("prompt", "")),)

    if delivery_mode == "file":
        target_prompt = (
            turn_prompts[0]
            + "\n冻结输出契约：在本次工作目录 workspace 内，按以下相对路径写入一个完整报告文件。"
            + "不得只在最终回复中给出报告，也不得修改源材料。\n"
            + json.dumps({"relative_path": report_relative, "kind": output.get("kind", "text")},
                         ensure_ascii=False)
        )
        call_turns = None
    else:
        target_prompt = turn_prompts[0]
        call_turns = turn_prompts if len(turn_prompts) > 1 or isinstance(turns_raw, list) else None

    requirements = tuple(task.get("evidence_requirements") or (
        "native_trace",
        "artifact_binding",
    ))
    try:
        judge_source, judge_source_kind = _plan_rubric_source(plan)
        judge_source = copy.deepcopy(judge_source)
        rubric = load_rubric(judge_source, format=plan.get("rubric_format", "json"))
        rubric = replace(rubric, source_kind=judge_source_kind)
    except (InputError, OSError, UnicodeError):
        raise _RubricLoadingFailed() from None

    raw_bm = plan.get("benchmark_mode")
    benchmark_mode = (
        str(raw_bm).strip()
        if isinstance(raw_bm, str) and raw_bm.strip()
        else ("optional_reference" if rubric.schema_version == "workswarm.task-rubric.v2" else "strict")
    )
    use_a2_judge = (rubric.schema_version == "workswarm.task-rubric.v2") or (benchmark_mode == "optional_reference")
    raw_rubric_md = _resolve_raw_rubric_markdown(plan, store.root, rubric) if use_a2_judge else None
    rubric_ir_payload = _rubric_ir_dict(rubric) if use_a2_judge else None

    explicit_mask = plan.get("applicable_dimension_ids")
    if isinstance(explicit_mask, list) and explicit_mask:
        valid_ids = {d.id for d in rubric.dimensions}
        applicable_ids = tuple(str(x) for x in explicit_mask if str(x) in valid_ids)
    else:
        target_skills = plan.get("target_skills") or task.get("target_skills") or ()
        applicable_ids = resolve_applicable_dimensions(
            rubric,
            output_mode=delivery_mode,
            target_skills=tuple(target_skills),
            has_requirement_attachment=bool(task.get("has_requirement_attachment", True)),
        )

    source_root = Path(plan["source_root"])
    editable = tuple(plan.get("editable_paths") or ())
    effective = plan.get("effective_config") or {}
    algo_params = effective.get("algorithm_params") or {}
    edit_budget = int(algo_params.get("edit_budget", plan.get("edit_budget", 1)))
    budget = resolve_adaptive_budget(plan, store.root) if use_a2_judge else (effective.get("budget") or {})
    models = effective.get("model_refs") or {}
    timeout = float(budget.get("per_call_timeout_seconds", 120))
    source_manifest_before = freeze_source(source_root, store.root / "source-before")
    frozen_source = Path(source_manifest_before.root_ref)
    environment_ref = plan.get("execution_environment_ref")
    if plan.get("baseline_strategy") == "fresh_pair" and environment_ref is None:
        raise InputError("EXECUTION_ENVIRONMENT_INVALID", "同批次执行环境缺失")
    if environment_ref is not None:
        from .task_environment import verify_environment
        verify_environment(store.root, environment_ref, source_manifest_before, model_ref=models.get("target"))
    judge_config = {
        "model_ref": models.get("judge"),
        "sampling": (effective.get("sampling") or {}).get("judge", {}),
    }

    store.append_event(
        "run.started", stage="baseline",
        payload={
            "engine_ref": effective.get("engine_ref"),
            "algorithm_ref": "flashrsi_task_patch_v1",
            "applicable_dimension_ids": list(applicable_ids),
            "benchmark_mode": benchmark_mode,
            "raw_rubric_preserved": bool(raw_rubric_md),
        },
    )
    calls: list[dict[str, Any]] = []
    reports: dict[str, str] = {}
    native_events: dict[str, list[dict]] = {}
    technical_errors: list[dict[str, Any]] = []
    secrets = getattr(store, "_secrets", ())

    known_sample = None
    benchmark_bytes: bytes | None = None
    benchmark_sha256: str | None = None
    benchmark_reference: dict[str, Any] = {
        "status": "unavailable",
        "source_count": 0,
        "pending_count": 0,
        "blocking": benchmark_mode != "optional_reference",
    }
    if benchmark_mode == "optional_reference":
        if research is not None and requires_independent_benchmark(rubric):
            try:
                from .fresh_research import _local_timezone

                task_started_at = datetime.now(timezone.utc).isoformat()
                task_timezone = _local_timezone()
                store.append_event(
                    "benchmark.started",
                    stage="baseline",
                    payload={"task_started_at_utc": task_started_at, "task_timezone": task_timezone},
                )
                sample = await research.prepare(
                    run_id=plan["run_id"],
                    task_prompt=str(task.get("prompt", "")),
                    rubric_text=judge_source if isinstance(judge_source, str) else json.dumps(judge_source, ensure_ascii=False),
                    store=store,
                    timeout=timeout,
                    task_started_at=task_started_at,
                    task_timezone=task_timezone,
                )
                if isinstance(sample, dict) and isinstance(sample.get("benchmark"), bytes) and sample["benchmark"]:
                    benchmark_bytes = sample["benchmark"]
                    benchmark_sha256 = str(sample.get("benchmark_sha256") or hashlib.sha256(benchmark_bytes).hexdigest())
                    pending_cnt = int(sample.get("pending_count", 0))
                    denom = int(sample.get("denominator", 0))
                    benchmark_reference = {
                        "status": "verified" if pending_cnt == 0 else "collected_unverified",
                        "source_count": denom,
                        "pending_count": pending_cnt,
                        "blocking": False,
                    }
                    store.append_event(
                        "benchmark.prepared",
                        stage="baseline",
                        payload={
                            "benchmark_sha256": benchmark_sha256,
                            "denominator": denom,
                            "pending_count": pending_cnt,
                            "task_started_at_utc": task_started_at,
                            "task_timezone": task_timezone,
                        },
                    )
            except Exception as exc:
                technical_errors.append({"stage": "baseline", "code": "BENCHMARK_DEGRADED", "detail": str(exc)[:200]})
                benchmark_reference = {"status": "unavailable", "source_count": 0, "pending_count": 0, "blocking": False}
    elif plan.get("baseline_strategy") == "fresh_pair" and requires_independent_benchmark(rubric) and research is not None:
        try:
            from .fresh_research import _local_timezone
            task_started_at = datetime.now(timezone.utc).isoformat()
            task_timezone = _local_timezone()
            if not isinstance(judge_source, str):
                raise ValueError("research requires original rubric text")
            store.append_event(
                "benchmark.started",
                stage="baseline",
                payload={"task_started_at_utc": task_started_at, "task_timezone": task_timezone},
            )
            known_sample = await research.prepare(
                run_id=plan["run_id"],
                task_prompt=str(task.get("prompt", "")),
                rubric_text=judge_source,
                store=store,
                timeout=timeout,
                task_started_at=task_started_at,
                task_timezone=task_timezone,
            )
            if (
                not isinstance(known_sample, dict)
                or not isinstance(known_sample.get("benchmark"), bytes)
                or not known_sample["benchmark"]
                or hashlib.sha256(known_sample["benchmark"]).hexdigest() != known_sample.get("benchmark_sha256")
                or type(known_sample.get("denominator")) is not int
                or known_sample["denominator"] < 1
                or type(known_sample.get("pending_count")) is not int
                or known_sample["pending_count"] < 0
            ):
                raise ValueError("invalid frozen sample")
            store.append_event(
                "benchmark.prepared",
                stage="baseline",
                payload={
                    "benchmark_sha256": known_sample["benchmark_sha256"],
                    "denominator": known_sample["denominator"],
                    "pending_count": known_sample["pending_count"],
                    "task_started_at_utc": task_started_at,
                    "task_timezone": task_timezone,
                },
            )
        except (ValueError, OSError, KeyError, TypeError):
            raise _BenchmarkPreparationFailed(calls=calls, rubric_digest=rubric.digest) from None

    def cancelled() -> bool:
        event = getattr(native, "cancel", None)
        return bool(event is not None and event.is_set())

    def stop_cancelled() -> None:
        store.append_event(
            "run.terminated", stage="selection",
            payload={"exit_confirmed": True, "reason": "cancelled"},
        )
        store.write_final(
            _final_record(
                plan, rubric_digest=rubric.digest, selected_ref=None,
                accepted=False, reasons=("CANCELLED",), outcome="inconclusive",
                versions=[], comparison={}, checks={}, evidence={"facts": []},
                calls=calls, limitations=["运行被取消，未完成比较。"],
                rubric_ir=rubric_ir_payload, benchmark_reference=benchmark_reference,
                technical_errors=technical_errors,
            )
        )
        raise asyncio.CancelledError()

    async def perform(
        role: str,
        prompt: str,
        snapshot: Path,
        *,
        stage: str,
        permissions: tuple[str, ...],
        report: str | None = None,
        judge_inputs: dict | None = None,
        version_id: str | None = None,
        turns: tuple[str, ...] | None = None,
    ) -> dict[str, Any]:
        if cancelled():
            stop_cancelled()
        call_id = new_call_id(role)
        call_root = store.root / "calls" / call_id
        workspace = call_root / "workspace"
        if judge_inputs is not None:
            if role != "judge":
                raise InputError("JUDGE_INPUT_INVALID", "仅评分器可读取评价材料")
            try:
                call_root.mkdir(mode=0o700, parents=True)
                workspace.mkdir(mode=0o700)
                evidence_dir = workspace / ".rsi-judge"
                evidence_dir.mkdir(mode=0o700)
                report_file = "report.html" if delivery_mode == "file" else "delivery.json"
                kinds = [("report", report_file), ("rubric", "rubric.md")]
                if "benchmark" in judge_inputs:
                    kinds.append(("benchmark", "benchmark.md"))
                if "trace" in judge_inputs:
                    kinds.append(("trace", "trace.json"))
                for kind, name in kinds:
                    with (evidence_dir / name).open("xb") as stream:
                        stream.write(judge_inputs[kind])
            except OSError:
                raise _JudgeInputsPreparationFailed(stage=stage, call_id=call_id, calls=calls, rubric_digest=rubric.digest) from None
        elif report is None:
            call_root.mkdir(mode=0o700, parents=True)
            freeze_source(snapshot, workspace)
        else:
            call_root.mkdir(mode=0o700, parents=True)
            shutil.copytree(snapshot, workspace)
            if report_relative is not None:
                _write_report(workspace, report_relative, report)
        experimental_plugin = None
        skill_evidence = None
        manual_permission = None
        system_input = None
        permission_disabled = None
        task_environment = None
        task_plugin = None
        if role == "target" and environment_ref is not None:
            task_environment = verify_environment(store.root, environment_ref, source_manifest_before, model_ref=models.get("target"))
            actual = _manifest(snapshot)
            if stage == "baseline":
                if actual.digest != source_manifest_before.digest:
                    raise InputError("EXECUTION_ENVIRONMENT_INVALID", "基线执行源发生变化")
            elif stage == "verification":
                if candidate_manifest is None or actual.digest != candidate_manifest.digest:
                    raise InputError("EXECUTION_ENVIRONMENT_INVALID", "候选执行源发生变化")
                before = source_manifest_before.by_path
                after = actual.by_path
                if set(before) != set(after) or any(
                    (before[p].sha256, before[p].executable) != (after[p].sha256, after[p].executable)
                    for p in before
                    if p not in editable
                ):
                    raise InputError("EXECUTION_ENVIRONMENT_INVALID", "候选改变了授权范围外的环境")
            else:
                raise InputError("EXECUTION_ENVIRONMENT_INVALID", "执行阶段无效")
            from .task_plugin import materialize_task_plugin
            current = source_manifest_before if stage == "baseline" else candidate_manifest
            task_plugin = materialize_task_plugin(
                task_environment, source_manifest_before, current, call_root / "task-plugin", editable=editable
            )
        replay = plan.get("experimental_candidate_plugin")
        if role == "target" and stage == "verification" and replay is not None:
            if (
                os.environ.get("FLASHRSI_ISOLATED_EQUIPMENT_POC") != "1"
                or not store.root.resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())
                or not isinstance(replay, dict)
                or set(replay) != {"source_session_id", "source_request_id", "snapshot_sha256"}
                or not isinstance(plan.get("component_mapping"), dict)
                or plan["component_mapping"].get("runtime_path") not in editable
            ):
                raise InputError("EXPERIMENTAL_PLUGIN_INVALID", "候选插件实验配置不可验证")
            from .candidate_plugin import materialize_candidate_plugin
            from ._platform_compat import platform_fs as _pfs
            prepared = materialize_candidate_plugin(
                candidate_parent_manifest,
                candidate_manifest,
                patch_text,
                plan["component_mapping"],
                call_root / "candidate-plugin",
                expected_snapshot_sha256=replay["snapshot_sha256"],
            )
            fd = _pfs.open_private_create_excl(call_root / "candidate-patch.json")
            with os.fdopen(fd, "wb") as stream:
                stream.write(patch_text.encode("utf-8"))
            experimental_plugin = prepared["experimental_frozen_plugin"]
            skill_evidence = {
                "source_session_id": replay["source_session_id"],
                "source_request_id": replay["source_request_id"],
                "snapshot_sha256": prepared["source_snapshot_sha256"],
                "authorized_patch_sha256": prepared["authorized_patch_sha256"],
                "skill_name": Path(plan["component_mapping"]["runtime_path"]).parent.name,
                "skill_sha256": prepared["skill_sha256"],
            }
            if historical is not None:
                import re
                from .equivalence import load_disabled_permission, load_manual_admission, load_system_input
                material_id = plan.get("material_submission_id")
                source_task = task.get("source_task") or {}
                if (
                    not isinstance(material_id, str)
                    or not re.fullmatch(r"material_[A-Za-z0-9_-]+", material_id)
                    or source_task.get("session_id") != replay["source_session_id"]
                    or source_task.get("request_id") != replay["source_request_id"]
                ):
                    raise InputError("EXPERIMENTAL_PERMISSION_INVALID", "权限材料与原任务不匹配")
                material = store.root.parent.parent / "material-submissions" / material_id
                manual_permission = load_manual_admission(
                    material, session_id=source_task["session_id"], request_id=source_task["request_id"]
                )
                disabled = load_disabled_permission(
                    material, session_id=source_task["session_id"], request_id=source_task["request_id"]
                )
                if (manual_permission is None) == (not disabled):
                    raise InputError("EXPERIMENTAL_PERMISSION_INVALID", "任务运行权限快照不可用或已变化")
                if disabled:
                    permission_disabled = True
                system_input = load_system_input(
                    material, session_id=source_task["session_id"], request_id=source_task["request_id"]
                )
                if system_input is None:
                    raise InputError("EXPERIMENTAL_SYSTEM_INVALID", "任务系统提示快照不可用或已变化")
        turn_mult = len(turns) if turns else 1
        call = NativeCall(
            role=role,
            prompt=prompt,
            snapshot_root=str(snapshot),
            workspace=str(workspace),
            call_root=str(call_root),
            model_ref=models.get(role),
            timeout_seconds=timeout * turn_mult,
            max_turns=int(budget.get(f"{role}_max_turns", 8)),
            permissions=permissions,
            judge_evidence=judge_inputs["hashes"] if judge_inputs is not None else None,
            task_environment=task_environment,
            task_plugin=task_plugin,
            experimental_frozen_plugin=experimental_plugin,
            experimental_manual_permission=manual_permission,
            experimental_system_input=system_input,
            experimental_permission_disabled=permission_disabled,
            skill_load_evidence=skill_evidence,
            turns=turns,
        )
        started_ts = time.time()
        store.append_event(
            "call.started",
            stage=stage,
            call_id=call_id,
            payload={
                "role": role,
                "workspace": str(workspace),
                "version_id": version_id,
                "round_index": 0 if version_id == "b0" else (1 if version_id == "c1" else None),
                "slot_index": 0 if version_id == "c1" else None,
                "started_at": datetime.fromtimestamp(started_ts, tz=timezone.utc).isoformat().replace("+00:00", "Z"),
                "step_budget": call.max_turns,
            },
            version_ref=None,
        )
        raw_interval = plan.get("_progress_interval_seconds")
        progress_interval = (
            max(0.02, float(raw_interval))
            if isinstance(raw_interval, (int, float)) and not isinstance(raw_interval, bool) and raw_interval > 0
            else 10.0
        )
        hb_stop = asyncio.Event()

        async def _heartbeat() -> None:
            while not hb_stop.is_set():
                try:
                    await asyncio.wait_for(hb_stop.wait(), timeout=progress_interval)
                    return
                except asyncio.TimeoutError:
                    pass
                try:
                    activity = collect_call_live_activity(
                        call_root=call_root,
                        workspace=workspace,
                        started_ts=started_ts,
                        step_budget=call.max_turns,
                    )
                    store.append_event(
                        "call.progress",
                        stage=stage,
                        call_id=call_id,
                        payload={
                            "role": role,
                            "version_id": version_id,
                            "round_index": 0 if version_id == "b0" else (1 if version_id == "c1" else None),
                            "slot_index": 0 if version_id == "c1" else None,
                            **activity,
                        },
                    )
                except Exception:
                    pass

        hb_task = asyncio.create_task(_heartbeat())
        try:
            result: NativeResult = await native.run(call)
        except asyncio.CancelledError:
            hb_stop.set()
            hb_task.cancel()
            try:
                await hb_task
            except (asyncio.CancelledError, Exception):
                pass
            store.append_event(
                "call.failed", stage=stage, call_id=call_id,
                payload={"role": role, "error": "CANCELLED"},
            )
            if not (store.root / "final.json").is_file():
                stop_cancelled()
            raise
        except Exception:
            # The adapter may fail before it can return a NativeResult. Do not
            # infer that its process exited or persist arbitrary exception text.
            result = NativeResult(status="failed", error="NATIVE_CALL_EXCEPTION",
                                  exit_confirmed=False)
        finally:
            hb_stop.set()
            if not hb_task.done():
                hb_task.cancel()
                try:
                    await hb_task
                except (asyncio.CancelledError, Exception):
                    pass
        record: dict[str, Any] = {
            "call_id": call_id,
            "role": role,
            "workspace": str(workspace),
            "status": result.status,
            "result": asdict(result),
            "model_ref": call.model_ref,
            "max_turns": call.max_turns,
            "version_id": version_id,
        }
        if task_environment is not None:
            from .task_environment import verify_target_receipt
            restored = verify_target_receipt(call_root, result, task_environment, task_plugin)
            if restored is None and result.status == "completed":
                result = replace(result, status="failed", error="TASK_ENVIRONMENT_UNPROVEN")
                record["status"] = result.status
                record["result"] = asdict(result)
            record["environment_receipt"] = restored
        events, trace = read_native_events(
            result.event_refs, call_root=call_root, run_root=store.root,
            session_ref=result.session_ref,
        )
        native_events[call_id] = events
        if judge_inputs is not None:
            from .judge_inputs import verify_judge_receipt
            receipt_path = call_root / "judge-read-receipt.json"
            try:
                if receipt_path.is_symlink() or str(receipt_path.resolve(strict=True)) not in result.artifact_refs:
                    raise ValueError("missing trusted receipt")
                receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
                verified = verify_judge_receipt(receipt, events, judge_inputs["hashes"])
            except (OSError, ValueError, TypeError):
                verified = False
            if not verified and result.status == "completed":
                result = replace(result, status="failed", error="JUDGE_EVIDENCE_NOT_READ")
                record["status"] = result.status
                record["result"] = asdict(result)
            record["judge_read_verified"] = verified
            record["judge_evidence_source_kind"] = judge_inputs["source_kind"]
            record["judge_evidence_sha256"] = dict(judge_inputs["hashes"])
        record["native_trace"] = trace
        artifact_refs: list[str] = []
        if role == "target":
            if delivery_mode == "file" and report_relative is not None:
                report_path = _report_path(workspace, report_relative)
                if report_path is not None:
                    report_bytes = report_path.read_bytes()
                    artifact_id = f"{call_id}-report"
                    target = store.root / "artifacts" / artifact_id
                    target.write_bytes(report_bytes)
                    digest = hashlib.sha256(report_bytes).hexdigest()
                    record["report_sha256"] = digest
                    artifact_refs.append(artifact_id)
                    ext = Path(report_relative).suffix.lower()
                    media = "text/html" if ext in (".html", ".htm") else ("text/markdown" if ext == ".md" else "text/plain")
                    record["deliverables"] = [
                        {
                            "mode": "file",
                            "artifact_id": artifact_id,
                            "relative_path": report_relative,
                            "media_type": media,
                            "sha256": digest,
                            "turn_outputs": [],
                        }
                    ]
                    record["turn_outputs"] = []
            elif delivery_mode == "chat_response" and result.status == "completed" and result.exit_confirmed is True:
                try:
                    _text, _sha, delivs, t_outputs = _capture_delivery(
                        store=store,
                        call_record=record,
                        result=result,
                        workspace=workspace,
                        delivery_mode="chat_response",
                        report_relative=None,
                        turns_prompts=turn_prompts,
                    )
                    artifact_refs = list(record.get("artifact_refs") or ())
                    record["deliverables"] = delivs
                    record["turn_outputs"] = t_outputs
                    for t_item in t_outputs:
                        store.append_event(
                            "turn.completed",
                            stage=stage,
                            call_id=call_id,
                            payload={
                                "call_id": call_id,
                                "version_id": version_id,
                                "turn_index": t_item["turn_index"],
                                "total_turns": len(t_outputs),
                            },
                        )
                except Exception:
                    artifact_refs = list(record.get("artifact_refs") or ())
        record["artifact_refs"] = artifact_refs
        (call_root / "result.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        store.append_event(
            "call.completed" if result.status == "completed" else "call.failed",
            stage=stage, call_id=call_id,
            payload={"role": role, "status": result.status, "version_id": version_id},
            artifact_refs=tuple(artifact_refs),
        )
        calls.append(record)
        if result.status != "completed" or result.exit_confirmed is not True:
            raise _NativeCallFailed(calls=calls, stage=stage, rubric_digest=rubric.digest)
        return record

    async def _judge_a2(
        *,
        version_id: str,
        target_call: dict[str, Any],
        delivery_text: str,
        snapshot: Path,
        stage: str,
    ) -> tuple[Any, dict[str, Any], str]:
        from .judge_inputs import freeze_judge_inputs

        trace_summary = build_redacted_trace_summary(
            native_events.get(target_call["call_id"], ()),
            secret_values=secrets,
        )
        needs_trace = any(d.requires_trace for d in rubric.dimensions) or bool(trace_summary["tool_calls"])
        trace_bytes = (
            json.dumps(trace_summary, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
            if needs_trace
            else None
        )
        trace_sha = hashlib.sha256(trace_bytes).hexdigest() if trace_bytes is not None else None
        turn_outputs = list(target_call.get("turn_outputs") or ())
        prog_checks = run_programmatic_checks(delivery_text, rubric, turn_outputs=turn_outputs)
        redline_findings = scan_forbidden_terms(delivery_text, rubric)

        j_inputs = freeze_judge_inputs(
            rubric,
            delivery_text,
            source=judge_source,
            source_format=plan.get("rubric_format", "json"),
            raw_document=raw_rubric_md,
            benchmark=benchmark_bytes,
            benchmark_sha256=benchmark_sha256,
            trace=trace_bytes,
            trace_sha256=trace_sha,
        )
        if j_inputs.get("source_kind") != "raw_markdown_with_ir":
            j_inputs["source_kind"] = judge_source_kind
        j_prompt = _build_a2_judge_prompt(
            rubric,
            applicable_ids,
            has_benchmark=benchmark_bytes is not None,
            has_trace=trace_bytes is not None,
            programmatic_checks=prog_checks,
            redline_findings=redline_findings,
        )
        judged = await perform(
            "judge",
            j_prompt,
            snapshot,
            stage=stage,
            permissions=("read_only",),
            judge_inputs=j_inputs,
            version_id=version_id,
        )
        if judged.get("judge_read_verified") is not True:
            raise InputError("JUDGE_EVIDENCE_NOT_READ", "评分器未证明读取冻结材料")
        reply_text = str(judged["result"].get("output") or "")
        delivery_sha = str(target_call.get("report_sha256") or hashlib.sha256(delivery_text.encode("utf-8")).hexdigest())
        parsed = parse_a2_judgment(
            reply_text,
            rubric,
            report_sha256=delivery_sha,
            applicable_dimension_ids=applicable_ids,
            programmatic_checks=prog_checks,
            redline_findings=redline_findings,
        )
        if not parsed.valid and "A2_JUDGMENT_INVALID_JSON" in parsed.errors and "|" in reply_text:
            md_parsed = parse_judgment(
                reply_text,
                rubric,
                report_sha256=delivery_sha,
                benchmark_mode=benchmark_mode,
                applicable_dimension_ids=applicable_ids,
            )
            parsed = replace(
                md_parsed,
                programmatic_checks=tuple(prog_checks),
                redline_findings=tuple(redline_findings),
            )
        final_score = replace(
            parsed,
            raw_reply_ref=judged["call_id"],
            judge_config_digest=canonical_digest(judge_config),
            prompt_revision="task-rubric-judge-a2-v1",
            benchmark_reference=benchmark_reference,
        )
        store.append_event(
            "gate.evaluated",
            stage=stage,
            call_id=target_call["call_id"],
            payload={
                "version_id": version_id,
                "gates": list(final_score.gates),
                "programmatic_checks": list(final_score.programmatic_checks),
            },
        )
        return final_score, trace_summary, reply_text

    historical = plan.get("baseline_input")
    if historical is not None:
        if not isinstance(historical, dict) or set(historical) != {"relative_path", "sha256"}:
            raise InputError("BASELINE_INVALID", "历史报告引用无效")
        relative = historical.get("relative_path")
        if not isinstance(relative, str) or not relative:
            raise InputError("BASELINE_INVALID", "历史报告路径无效")
        path = _report_path(frozen_source, relative)
        if path is None:
            raise InputError("BASELINE_INVALID", "历史报告不在冻结源材料中")
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest != historical.get("sha256"):
            raise InputError("BASELINE_CHANGED", "历史报告与冻结摘要不一致")
        artifact_id = "historical-baseline-report"
        (store.root / "artifacts" / artifact_id).write_bytes(data)
        baseline = {
            "call_id": "historical-baseline",
            "status": "historical",
            "report_sha256": digest,
            "artifact_refs": [artifact_id],
            "deliverables": [
                {
                    "mode": "file",
                    "artifact_id": artifact_id,
                    "relative_path": relative,
                    "media_type": "text/plain",
                    "sha256": digest,
                    "turn_outputs": [],
                }
            ],
            "turn_outputs": [],
        }
        try:
            baseline_report = _read_captured_report(store, baseline, calls, "baseline", rubric.digest)
        except UnicodeDecodeError as error:
            raise _ReportEncodingFailed(calls=calls, stage="baseline", rubric_digest=rubric.digest, data=error.object) from None
    else:
        baseline = await perform(
            "target", target_prompt, frozen_source,
            stage="baseline", permissions=("read_source",),
            version_id="b0", turns=call_turns,
        )
        try:
            baseline_report = _read_captured_report(store, baseline, calls, "baseline", rubric.digest)
        except UnicodeDecodeError as error:
            raise _ReportEncodingFailed(calls=calls, stage="baseline", rubric_digest=rubric.digest, data=error.object) from None
    reports["baseline"] = baseline_report
    if plan.get("benchmark_ref") is not None:
        try:
            _prepare_provisional_benchmark(plan, store, rubric, baseline_report)
        except InputError:
            raise _BenchmarkPreparationFailed(calls=calls, rubric_digest=rubric.digest) from None
    verified_benchmark = None
    if plan.get("verified_benchmark_ref") is not None:
        try:
            verified_benchmark = _prepare_verified_benchmark(plan, store, rubric, baseline_report)
        except InputError:
            raise _BenchmarkPreparationFailed(calls=calls, rubric_digest=rubric.digest) from None

    benchmark_missing = (
        benchmark_mode != "optional_reference"
        and requires_independent_benchmark(rubric)
        and verified_benchmark is None
        and known_sample is None
    )
    baseline_trace: dict[str, Any] | None = None
    baseline_judge_reply = ""
    if benchmark_missing:
        baseline_score = _invalid_score(
            rubric,
            hashlib.sha256(baseline_report.encode("utf-8")).hexdigest(),
            ("INDEPENDENT_BENCHMARK_REQUIRED",),
        )
    elif verified_benchmark is not None:
        baseline_score = await _judge_known_sample_partial(
            rubric, baseline_report, perform, frozen_source, judge_config, "baseline",
            source=judge_source, source_kind=judge_source_kind, source_format=plan.get("rubric_format", "json"),
            benchmark=verified_benchmark["benchmark"], benchmark_sha256=verified_benchmark["benchmark_sha256"],
        )
    elif known_sample is not None:
        baseline_score = await _judge(
            rubric, baseline_report, perform, frozen_source, judge_config, "baseline",
            source=judge_source, source_kind=judge_source_kind, source_format=plan.get("rubric_format", "json"),
            benchmark=known_sample["benchmark"], benchmark_sha256=known_sample["benchmark_sha256"],
            structured_subitems=True,
        )
        if known_sample["pending_count"]:
            baseline_score = replace(
                baseline_score,
                valid=False,
                total=None,
                errors=tuple(dict.fromkeys((*baseline_score.errors, "INDEPENDENT_SAMPLE_PENDING"))),
            )
    elif use_a2_judge:
        baseline_score, baseline_trace, baseline_judge_reply = await _judge_a2(
            version_id="b0",
            target_call=baseline,
            delivery_text=baseline_report,
            snapshot=frozen_source,
            stage="baseline",
        )
    else:
        baseline_score = await _judge(
            rubric, baseline_report, perform, frozen_source, judge_config, "baseline",
            source=judge_source, source_kind=judge_source_kind,
            source_format=plan.get("rubric_format", "json"),
        )
        baseline_judge_reply = str(calls[-1]["result"].get("output") or "") if calls else ""
    store.append_event(
        "evaluation.blocked" if benchmark_missing else "evaluation.partial" if verified_benchmark is not None else "evaluation.completed",
        stage="baseline",
        payload={
            "version": "baseline",
            "version_id": "b0",
            "valid": baseline_score.valid,
            "total": baseline_score.total,
            "major_error": baseline_score.major_error,
            "score_summary": {"total": baseline_score.total, "gate_status": baseline_score.gate_status},
            **({"reason_code": "INDEPENDENT_BENCHMARK_REQUIRED"} if benchmark_missing else {}),
        },
    )
    baseline_ver = _version(
        "baseline",
        baseline,
        baseline_score,
        version_id="b0",
        round_num=0,
        operator="baseline",
        parent_version_id=None,
        parent_snapshot_sha256=None,
        edge_kind="baseline_compare",
        round_status="accepted",
        patch_info=None,
        candidate_workspace=None,
        trace_summary=baseline_trace,
        delivery_mode=delivery_mode,
    )
    if not baseline_score.valid or baseline_score.total is None:
        if "INDEPENDENT_BENCHMARK_REQUIRED" in baseline_score.errors:
            limitation = "评价标准要求独立事实或情报基准；目前尚未验证该基准，不能输出正式总分或启动候选。"
        elif "SUBITEMS_NOT_FULLY_EVALUABLE" in baseline_score.errors:
            limitation = "评价标准存在子项待核或不适用，不能输出正式总分；未启动候选。"
        else:
            limitation = "原版评分无效，未启动候选。"
        return _finish(
            plan, store, rubric_digest=rubric.digest, calls=calls,
            decision=SelectionDecision(
                selected_ref=None, accepted=False,
                reason_codes=("INVALID_SCORE",),
                decision_owner="flashrsi_task_patch_v1",
                algorithm_ref="flashrsi_task_patch_v1",
            ),
            versions=[baseline_ver],
            comparison={}, checks={}, evidence={"facts": []},
            outcome="invalid", reports=reports,
            limitations=[limitation],
            rubric_ir=rubric_ir_payload,
            benchmark_reference=benchmark_reference if use_a2_judge else None,
            technical_errors=technical_errors,
        )

    opt_report_text = (
        _summarize_delivery_for_optimizer(baseline_report, delivery_mode=delivery_mode)
        if use_a2_judge
        else baseline_report
    )
    diagnosis = await perform(
        "optimizer",
        _optimizer_prompt(
            task,
            opt_report_text,
            baseline_score,
            rubric,
            baseline_judge_reply or str(calls[-1]["result"].get("output") or ""),
            _editable_materials(frozen_source, editable),
            edit_budget=edit_budget,
        ),
        frozen_source,
        stage="diagnosis",
        permissions=("read_source",),
        version_id="c1",
    )
    opt_output = str(diagnosis["result"].get("output") or "")
    patch_text, prop_meta = extract_proposal(opt_output)
    if patch_text is None:
        patch_text = _extract_patch(opt_output)
        prop_meta = {"proposal_summary": "", "expected_impact": ""}
    candidate_manifest = None
    candidate_parent_manifest = source_manifest_before
    patch_ok = patch_text is not None
    patch_diffs: list[dict[str, Any]] = []
    if patch_ok:
        candidate_workspace = store.root / "calls" / "candidate-workspace"
        try:
            candidate_source = frozen_source
            if historical is not None:
                # The historical report belongs to the evaluator, not to the
                # candidate task's input tree. Remove byte-identical copies as
                # well as the named file from the target's snapshot.
                candidate_source = store.root / "target-source"
                filtered = freeze_source(frozen_source, candidate_source)
                for item in filtered.files:
                    if item.sha256 == historical["sha256"]:
                        if item.path in editable:
                            raise InputError("BASELINE_INVALID", "历史报告与可编辑文件冲突")
                        (candidate_source / item.path).unlink()
                candidate_parent_manifest = _manifest(candidate_source)
            candidate_manifest = apply_candidate(
                candidate_source, candidate_workspace, patch_text,
                editable_paths=editable, edit_budget=edit_budget,
            )
            patch_diffs = compute_patch_diffs(candidate_parent_manifest, candidate_manifest)
        except Exception:
            patch_ok = False
            from ._platform_compat import platform_fs as _pfs

            _pfs.rmtree_robust(candidate_workspace, ignore_errors=True)
    if not patch_ok:
        return _finish(
            plan, store, rubric_digest=rubric.digest, calls=calls,
            decision=SelectionDecision(
                selected_ref=baseline["call_id"], accepted=False,
                reason_codes=("PATCH_INVALID",),
                decision_owner="flashrsi_task_patch_v1",
                algorithm_ref="flashrsi_task_patch_v1",
            ),
            versions=[baseline_ver],
            comparison={}, checks={}, evidence={"facts": []},
            outcome="invalid", reports=reports,
            limitations=["优化输出不是可应用的合法补丁。"],
            rubric_ir=rubric_ir_payload,
            benchmark_reference=benchmark_reference if use_a2_judge else None,
            technical_errors=technical_errors,
        )

    patch_info = {
        "applied": True,
        "proposal_summary": prop_meta.get("proposal_summary") or "单轮定向补丁优化",
        "expected_impact": prop_meta.get("expected_impact") or "",
        "candidate_snapshot_sha256": candidate_manifest.digest,
        "files": patch_diffs,
    }
    store.append_event(
        "candidate.created", stage="optimization",
        payload={
            "version_id": "c1",
            "version_ref": candidate_manifest.digest,
            "parent_version_id": "b0",
            "operator": "task_patch",
            "files": [item.path for item in candidate_manifest.files],
        },
        version_ref=candidate_manifest.digest,
    )
    candidate_call = await perform(
        "target", target_prompt,
        Path(candidate_manifest.root_ref), stage="verification",
        permissions=("read_source",),
        version_id="c1", turns=call_turns,
    )
    try:
        candidate_report = _read_captured_report(store, candidate_call, calls, "verification", rubric.digest)
    except UnicodeDecodeError as error:
        raise _ReportEncodingFailed(calls=calls, stage="verification", rubric_digest=rubric.digest, data=error.object) from None
    reports["candidate"] = candidate_report
    candidate_trace: dict[str, Any] | None = None
    if use_a2_judge and known_sample is None:
        candidate_score, candidate_trace, _ = await _judge_a2(
            version_id="c1",
            target_call=candidate_call,
            delivery_text=candidate_report,
            snapshot=Path(candidate_manifest.root_ref),
            stage="verification",
        )
    else:
        candidate_score = await _judge(
            rubric, candidate_report, perform,
            Path(candidate_manifest.root_ref), judge_config, "verification",
            source=judge_source, source_kind=judge_source_kind,
            source_format=plan.get("rubric_format", "json"),
            **(
                {
                    "benchmark": known_sample["benchmark"],
                    "benchmark_sha256": known_sample["benchmark_sha256"],
                    "structured_subitems": True,
                }
                if known_sample is not None
                else {}
            ),
        )
    store.append_event(
        "evaluation.completed", stage="verification",
        payload={
            "version": "candidate",
            "version_id": "c1",
            "valid": candidate_score.valid,
            "total": candidate_score.total,
            "major_error": candidate_score.major_error,
            "score_summary": {"total": candidate_score.total, "gate_status": candidate_score.gate_status},
        },
    )

    if historical is not None and isinstance(plan.get("material_submission_id"), str):
        import re
        from .equivalence import verify_postrun
        material_id = plan["material_submission_id"]
        task_source = task.get("source_task") if isinstance(task.get("source_task"), dict) else {}
        if re.fullmatch(r"material_[A-Za-z0-9_-]+", material_id):
            material = store.root.parent.parent / "material-submissions" / material_id
            postrun = verify_postrun(
                material,
                session_id=task_source.get("session_id"),
                request_id=task_source.get("request_id"),
                call_root=store.root / "calls" / candidate_call["call_id"],
            )
            store.append_event(
                "environment.checked",
                stage="verification",
                payload={
                    "verified": False,
                    "partial_skill_event_consistent": postrun.get("partial_skill_event_consistent") is True,
                    "partial_manual_permissions_consistent": postrun.get("partial_manual_permissions_consistent") is True,
                    "partial_disabled_permission_consistent": postrun.get("partial_disabled_permission_consistent") is True,
                    "partial_system_input_consistent": postrun.get("partial_system_input_consistent") is True,
                    "tool_registry": postrun.get("tool_registry") or {"status": "unknown"},
                    "missing": postrun.get("missing") or [],
                },
            )

    try:
        source_digest_after_freeze = freeze_source(
            source_root, store.root / "source-after"
        ).digest
    except (OSError, ValueError, InputError):
        source_digest_after_freeze = None
    evidence = _target_evidence(
        baseline, candidate_call, native_events=native_events,
        requirements=requirements, calls=calls,
    )
    environment_comparable = True
    if environment_ref is not None:
        from .task_environment import compare_target_receipts
        environment_comparable = compare_target_receipts(
            baseline.get("environment_receipt"),
            candidate_call.get("environment_receipt"),
            editable=editable,
        )
    checks = _checks(
        calls=calls,
        baseline_score=baseline_score,
        candidate_score=candidate_score,
        baseline_manifest=source_manifest_before,
        candidate_manifest=candidate_manifest,
        source_after_digest=source_digest_after_freeze,
        editable=editable,
        reports=reports,
        evidence=evidence,
        historical=historical is not None,
        environment_comparable=environment_comparable,
    )
    candidate_ver = _version(
        "candidate",
        candidate_call,
        candidate_score,
        version_id="c1",
        round_num=1,
        operator="task_patch",
        parent_version_id="b0",
        parent_snapshot_sha256=source_manifest_before.digest,
        edge_kind="derived",
        round_status="accepted",
        patch_info=patch_info,
        candidate_workspace=str(Path(candidate_manifest.root_ref)),
        trace_summary=candidate_trace,
        delivery_mode=delivery_mode,
    )
    if use_a2_judge:
        decision = select_global_winner(
            baseline_ver,
            [baseline_ver, candidate_ver],
            checks=checks,
            allow_pending_gate=(benchmark_mode == "optional_reference"),
            algorithm_ref="flashrsi_task_patch_v1",
        )
    else:
        decision = choose_patch_candidate(
            baseline_ref=baseline["call_id"], candidate_ref=candidate_call["call_id"],
            baseline=baseline_score, candidate=candidate_score, checks=checks,
        )
    if decision.accepted:
        candidate_ver["round_status"] = "selected"
        candidate_ver["decision_chain"]["selection_rationale"] = (
            f"candidate accepted (total={candidate_score.total} > baseline {baseline_score.total})"
        )
    else:
        reason_str = ",".join(decision.reason_codes) or "NO_IMPROVEMENT"
        candidate_ver["round_status"] = "rejected"
        candidate_ver["rejection_reason"] = reason_str
        candidate_ver["decision_chain"]["rejection_reason"] = reason_str
        candidate_ver["decision_chain"]["selection_rationale"] = f"rejected ({reason_str})"
        baseline_ver["decision_chain"]["selection_rationale"] = f"baseline retained ({reason_str})"
    store.append_event(
        "selection.decided", stage="selection",
        payload={
            "selected_ref": decision.selected_ref,
            "accepted": decision.accepted,
            "reason_codes": list(decision.reason_codes),
        },
        version_ref=decision.selected_ref,
    )
    outcome = "improvement" if decision.accepted else "no_improvement"
    delta_val = (
        round(float(candidate_score.total) - float(baseline_score.total), 4)
        if candidate_score.total is not None and baseline_score.total is not None
        else None
    )
    if isinstance(delta_val, float) and delta_val.is_integer():
        delta_val = int(delta_val)
    return _finish(
        plan, store, rubric_digest=rubric.digest, calls=calls,
        decision=decision,
        versions=[baseline_ver, candidate_ver],
        comparison={
            "baseline_total": baseline_score.total,
            "candidate_total": candidate_score.total,
            "delta": delta_val,
        },
        checks=checks,
        evidence=evidence,
        outcome=outcome,
        reports=reports,
        limitations=(
            [
                "历史报告与候选的执行装备等价性尚未核实，不能自动采纳候选。",
                "候选输入快照排除了历史报告原文；原始文件仍在本机，同用户进程没有操作系统级读取隔离。",
            ]
            if historical is not None
            else []
        ),
        candidate_workspace=Path(candidate_manifest.root_ref),
        rubric_ir=rubric_ir_payload,
        benchmark_reference=benchmark_reference if use_a2_judge else None,
        technical_errors=technical_errors,
    )


async def _judge(rubric, report, perform, snapshot, judge_config, stage, *, source=None, source_format="json", source_kind=None, benchmark=None, benchmark_sha256=None,structured_subitems=False):
    from .judge_inputs import freeze_judge_inputs
    judge_inputs = freeze_judge_inputs(rubric, report, source=source, source_format=source_format,
                                       benchmark=benchmark,benchmark_sha256=benchmark_sha256)
    if source_kind is not None:
        judge_inputs['source_kind'] = source_kind
    gate_instructions = ''
    if rubric.source_document is not None:
        import re
        gate_names = re.findall(r'(?m)^\s*[-*]\s+\*\*([^*\n]*门禁)\*\*', rubric.major_error_rules[0])
        gate_instructions = ('\n依据原始标准和可核验证据，逐行输出以下各门禁的“通过/不通过/待核”：'
            + '、'.join(gate_names) + '。证据不足时必须写待核。另逐行输出“子项可评估性：全部可评分/待核/不适用”；'
            '有子项待核或整项不适用时不得声称全部可评分。不能把报告自身当作独立事实基准；'
            '需要独立核验但没有提供独立依据时必须标记待核。不得编造事实或验证结果。')
    dimension_contract = [{"维度": dimension.name, "满分": dimension.max_score}
                          for dimension in rubric.dimensions]
    prompt = (
        ("先分别调用 read_task_evidence 读取 rubric、report 和 benchmark，再按照所读取的量表评价报告。" if benchmark is not None else
         "先分别调用 read_task_evidence 读取 rubric 和 report，再按照所读取的量表评价报告。")
        + "输出 Markdown 表格，表头必须为 | 维度 | 满分 | 得分 |；"
        "每个维度仅输出一行，维度名和满分严格使用以下清单，不添加其他维度："
        + json.dumps(dimension_contract, ensure_ascii=False, separators=(',', ':'))
        + "。只有证据充分且适用时才能给数字得分；证据不足标记待核，不适用标记不适用，"
        "不得编造分数或把待核、不适用替换为零分，也不得给出正式总分。"
        "逐维说明扣分原因和证据；表格外单独一行输出重大错误：无，"
        "或重大错误：有：具体原因；无法判断时写重大错误：待核。" + gate_instructions
    )
    structured=structured_subitems and benchmark is not None and rubric.source_document is not None
    if structured:
        from .rubric import extract_business_subitems
        import re
        subitems=extract_business_subitems(rubric)
        gate_names=re.findall(r'(?m)^\s*[-*]\s+\*\*([^*\n]*门禁)\*\*',rubric.major_error_rules[0])
        prompt=('先分别调用 read_task_evidence 实际读取 rubric、report 和 benchmark。按原量表逐个子项评价，'
                '仅输出一个 JSON 对象，不使用代码围栏。schema 固定为 workswarm.subitem-judgment.v1。'
                'items 必须逐一覆盖下列 id，每项含 id、status、score、reason、evidence；'
                'status 为 scored、omitted、pending、not_applicable，后两者 score 必须为 null；'
                'evidence 是 {kind,excerpt} 数组，kind 仅 report 或 benchmark，excerpt 必须逐字来自所读取文件；scored 必须引用报告原文。'
                'omitted 表示已检查完整报告但遗漏了有独立依据的适用事实，必须包含 report_scope="full" 与 benchmark 引文；'
                '证据不足时用 pending，不能当作遗漏或零分。gates 必须逐一覆盖给定门禁，'
                '每项含 name、status（passed、failed、pending）和 evidence。'
                'major_error 含 status（none、present、unknown）、reason 和 evidence。'
                '不要输出综合得分或自行判断全部可评；缺项或证据不足必须明确待核。\n'
                '原量表子项：'+json.dumps(subitems,ensure_ascii=False,separators=(',',':'))+'\n'
                '原量表门禁：'+json.dumps(gate_names,ensure_ascii=False,separators=(',',':')))
    judged = await perform(
        "judge", prompt, snapshot, stage=stage, permissions=("read_only",),
        judge_inputs=judge_inputs,
    )
    if judged.get("judge_read_verified") is not True:
        raise InputError("JUDGE_EVIDENCE_NOT_READ", "评分器未证明读取冻结材料")
    text = str(judged["result"].get("output") or "")
    report_sha = hashlib.sha256(report.encode("utf-8")).hexdigest()
    if structured:
        from .rubric import parse_subitem_judgment
        parsed=parse_subitem_judgment(text,rubric,report=report,benchmark=benchmark.decode('utf-8'))
    else:parsed=parse_judgment(text,rubric,report_sha256=report_sha)
    return replace(
        parsed,
        raw_reply_ref=judged["call_id"],
        judge_config_digest=canonical_digest(judge_config),
        prompt_revision="task-rubric-judge-v2",
    )


async def _judge_known_sample_partial(rubric, report, perform, snapshot, judge_config, stage, *, benchmark, benchmark_sha256, source=None, source_format='json', source_kind=None):
    """A known sample can inform diagnostics, not a total with unknown subitems."""
    score=await _judge(rubric,report,perform,snapshot,judge_config,stage,source=source,source_format=source_format,
                       source_kind=source_kind,benchmark=benchmark,benchmark_sha256=benchmark_sha256)
    errors=tuple(dict.fromkeys((*score.errors,'SUBITEMS_NOT_FULLY_EVALUABLE')))
    return replace(score,valid=False,dimensions=(),total=None,major_error='unknown',major_reasons=(),errors=errors,gate_status='pending')


def _rubric_description(rubric):
    result = {
        "schema_version": rubric.schema_version,
        "rubric_id": rubric.rubric_id, "revision": rubric.revision,
        "dimensions": [asdict(dimension) for dimension in rubric.dimensions],
        "major_error_rules": list(rubric.major_error_rules),
        "required_checks": list(rubric.required_checks),
    }
    if rubric.source_document is not None:
        result['source_document'] = rubric.source_document
    return result


def _editable_materials(snapshot, editable):
    files = []
    for relative in editable:
        _safe_relative(relative)
        path = snapshot / relative
        if path.is_symlink() or not path.resolve().is_relative_to(snapshot.resolve()) or not path.is_file():
            raise InputError("PATCH_INVALID", "可编辑文件不存在或超出冻结源材料")
        files.append({"path": relative, "content": path.read_bytes().decode("utf-8")})
    return {"editable_files": files}


def _optimizer_prompt(task, baseline_report, score, rubric, judgment_text, editable_materials, *, edit_budget: int = 1):
    return (
        f"为下面任务提出不超过 {edit_budget} 条精准替换补丁，严格只输出一个 JSON 对象："
        '{"proposal_summary":"一句话概括改法假设","expected_impact":"预期提升维度",'
        '"edits":[{"op":"replace","path":"...","target":"...","content":"..."}]}\n'
        f"任务：{_format_task_description(task)}\n"
        "仅允许修改以下文件，target 必须精确匹配其中唯一原文："
        + json.dumps(editable_materials, ensure_ascii=False) + "\n"
        "完整量表：" + json.dumps(_rubric_description(rubric), ensure_ascii=False) + "\n"
        "原版逐维评分与身份：" + json.dumps(asdict(score), ensure_ascii=False) + "\n"
        f"原始裁判回复引用：{score.raw_reply_ref}\n原始裁判回复：\n{judgment_text}\n"
        f"原版交付产物：\n{baseline_report}"
    )


def _extract_patch(text: str) -> str | None:
    candidates = []
    if "```" in text:
        for block in text.split("```"):
            stripped = block.strip()
            if stripped.startswith("json"):
                stripped = stripped[4:].strip()
            if stripped.startswith("{"):
                candidates.append(stripped)
    stripped = text.strip()
    if stripped.startswith("{"):
        candidates.append(stripped)
    for candidate in candidates:
        try:
            payload = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        edits_val = payload.get("edits") if isinstance(payload, dict) else None
        if isinstance(edits_val, list) or (isinstance(edits_val, dict) and bool(edits_val)):
            return candidate
    return None


def _read_report(workspace: Path, relative: str) -> str:
    path = _report_path(workspace, relative)
    if path is None:
        return ""
    return path.read_bytes().decode("utf-8")


def _read_captured_report(store, call, calls, stage, rubric_digest):
    expected = call.get("report_sha256")
    if expected is None:
        raise _ReportBindingFailed(calls=calls, stage=stage, rubric_digest=rubric_digest)
    allowed_names = (
        ("historical-baseline-report",)
        if call.get("status") == "historical"
        else (call["call_id"] + "-report", call["call_id"] + "-delivery.json")
    )
    refs = call.get("artifact_refs") or []
    if len(refs) != 1 or refs[0] not in allowed_names:
        raise _ReportBindingFailed(calls=calls, stage=stage, rubric_digest=rubric_digest)
    artifact_name = refs[0]
    artifact = store.root / "artifacts" / artifact_name
    try:
        if artifact.is_symlink():
            raise OSError("report artifact is a symlink")
        data = artifact.read_bytes()
    except OSError:
        raise _ReportBindingFailed(calls=calls, stage=stage, rubric_digest=rubric_digest) from None
    if not data or hashlib.sha256(data).hexdigest() != expected:
        raise _ReportBindingFailed(calls=calls, stage=stage, rubric_digest=rubric_digest)
    text = data.decode("utf-8")
    if not text.strip():
        raise _ReportBindingFailed(calls=calls, stage=stage, rubric_digest=rubric_digest)
    return text


def _prepare_verified_benchmark(plan,store,rubric,report):
    """Read host-staged sample and receipt for partial diagnostics only."""
    from .sample_manifest import prepare_verified_sample_read
    ref=plan['verified_benchmark_ref']
    fields={'sample_relative_path','sample_sha256','receipt_relative_path','receipt_sha256'}
    if (not isinstance(ref,dict) or set(ref)!=fields or ref['sample_relative_path']!='inputs/verified-sample.json'
            or ref['receipt_relative_path']!='inputs/verified-receipt.json'):
        raise InputError('BENCHMARK_INVALID','已核样本引用无效')
    from ._platform_compat import platform_fs as _pfs
    def read(path_key,hash_key):
        path=_report_path(store.root,ref[path_key])
        if path is None:raise ValueError('missing evidence')
        fd=_pfs.open_nofollow_read(path, root=store.root)
        try:
            before=os.fstat(fd)
            if not stat.S_ISREG(before.st_mode) or before.st_size>4*1024*1024:raise ValueError('invalid evidence')
            with os.fdopen(fd,'rb',closefd=False) as f:data=f.read(4*1024*1024+1)
            after=os.fstat(fd)
            if (before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns)!=(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns):raise ValueError('evidence changed')
        finally:os.close(fd)
        if len(data)>4*1024*1024 or hashlib.sha256(data).hexdigest()!=ref[hash_key]:raise ValueError('digest mismatch')
        return data
    try:
        sample=read('sample_relative_path','sample_sha256');receipt=read('receipt_relative_path','receipt_sha256')
        return prepare_verified_sample_read(sample,receipt,task_sha256=hashlib.sha256(plan['task_input']['prompt'].encode()).hexdigest(),
            rubric_sha256=rubric.raw_source_sha256,report_sha256=hashlib.sha256(report.encode()).hexdigest())
    except (ValueError,TypeError,KeyError,UnicodeError,OSError):
        raise InputError('BENCHMARK_INVALID','已核样本与任务、量表或报告不匹配') from None


def _prepare_provisional_benchmark(plan,store,rubric,report):
    """Bind a host-staged draft without authenticating it or unlocking scoring."""
    from .sample_manifest import prepare_sample_read
    from ._platform_compat import platform_fs as _pfs
    ref=plan['benchmark_ref']
    if not isinstance(ref,dict) or set(ref)!={'relative_path','sha256'} or ref['relative_path']!='inputs/known-sample.json':
        raise InputError('BENCHMARK_INVALID','基准候选引用无效')
    path=_report_path(store.root,ref['relative_path'])
    if path is None:raise InputError('BENCHMARK_INVALID','基准候选不可读取')
    try:
        fd=_pfs.open_nofollow_read(path, root=store.root)
        try:
            before=os.fstat(fd)
            if not stat.S_ISREG(before.st_mode) or before.st_size>4*1024*1024:raise ValueError('invalid file')
            with os.fdopen(fd,'rb',closefd=False) as f:data=f.read(4*1024*1024+1)
            after=os.fstat(fd)
            if (before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns)!=(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns):
                raise ValueError('file changed')
        finally:os.close(fd)
        if len(data)>4*1024*1024 or hashlib.sha256(data).hexdigest()!=ref['sha256']:raise ValueError('hash mismatch')
        sample=json.loads(data)
        prepared=prepare_sample_read(sample,task_sha256=hashlib.sha256(plan['task_input']['prompt'].encode()).hexdigest(),
                  rubric_sha256=rubric.raw_source_sha256,report_sha256=hashlib.sha256(report.encode()).hexdigest())
    except (ValueError,TypeError,KeyError,UnicodeError,OSError):
        raise InputError('BENCHMARK_INVALID','基准候选与冻结任务、量表或原件不匹配') from None
    artifact=store.root/'artifacts'/'provisional-benchmark.md'
    try:
        fd=_pfs.open_private_create_excl(artifact)
        with os.fdopen(fd,'wb') as stream:stream.write(prepared['benchmark'])
    except OSError:raise InputError('BENCHMARK_INVALID','基准候选无法冻结') from None
    store.append_event('benchmark.prepared',stage='baseline',artifact_refs=('provisional-benchmark.md',),
       payload={'sample_sha256':sample['sha256'],'benchmark_sha256':prepared['benchmark_sha256'],
                'report_sha256':prepared['report_sha256'],'denominator':sample['denominator'],
                'denominator_status':sample['denominator_status'],'independence_status':sample['independence_status'],
                'source_authenticity_status':sample['source_authenticity_status'],'official_ready':False})


def _report_path(workspace: Path, relative: str) -> Path | None:
    _safe_relative(relative)
    try:
        root = workspace.resolve(strict=True)
        path = workspace / relative
        current = workspace
        for part in PurePosixPath(relative).parts:
            current = current / part
            if current.is_symlink():
                return None
        resolved = path.resolve(strict=True)
        if not resolved.is_relative_to(root) or not resolved.is_file():
            return None
        return resolved
    except (OSError, RuntimeError):
        return None


def _write_report(workspace: Path, relative: str, report: str) -> None:
    _safe_relative(relative)
    path = workspace / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(report, encoding="utf-8")


def _safe_relative(relative: str) -> None:
    pure = PurePosixPath(relative)
    win_pure = PureWindowsPath(relative)
    if (
        pure.is_absolute()
        or win_pure.is_absolute()
        or bool(win_pure.drive)
        or ".." in pure.parts
        or "\\" in relative
    ):
        raise ValueError(f"unsafe relative path: {relative!r}")


def _plan_rubric_source(plan):
    if plan.get("rubric") is not None:
        source = plan["rubric"]
        return source, "structured_object" if isinstance(source, dict) else "provided_text"
    path = plan.get("rubric_path")
    if not isinstance(path, str) or not path:
        raise InputError("RUBRIC_INVALID", "plan 缺少 rubric 或 rubric_path")
    return Path(path).read_bytes().decode("utf-8"), "file_bytes"


def _load_plan_rubric(plan):
    format = plan.get("rubric_format", "json")
    if plan.get("rubric") is not None:
        return load_rubric(plan["rubric"], format=format)
    path = plan.get("rubric_path")
    if not isinstance(path, str) or not path:
        raise InputError("RUBRIC_INVALID", "plan 缺少 rubric 或 rubric_path")
    data = Path(path).read_bytes()
    return replace(load_rubric(data.decode("utf-8"), format=format), source_kind="file_bytes")


def _version(
    label,
    call,
    score,
    *,
    version_id: str | None = None,
    round_num: int | None = None,
    operator: str | None = None,
    parent_version_id: str | None = None,
    parent_snapshot_sha256: str | None = None,
    edge_kind: str | None = None,
    round_status: str | None = None,
    patch_info: dict[str, Any] | None = None,
    candidate_workspace: str | None = None,
    trace_summary: dict[str, Any] | None = None,
    delivery_mode: str = "file",
):
    vid = version_id or ("b0" if label == "baseline" else "c1")
    rnd = round_num if round_num is not None else (0 if label == "baseline" else 1)
    op = operator or ("baseline" if label == "baseline" else "task_patch")
    gates_list = [dict(g) for g in getattr(score, "gates", ()) or ()]
    prog_list = [dict(c) for c in getattr(score, "programmatic_checks", ()) or ()]
    passed_cnt = sum(1 for g in gates_list if g.get("status") == "passed")
    failed_cnt = sum(1 for g in gates_list if g.get("status") == "failed")
    pending_cnt = sum(1 for g in gates_list if g.get("status") == "pending")
    changed_files = [
        str(f.get("path"))
        for f in ((patch_info or {}).get("files") or ())
        if isinstance(f, Mapping) and f.get("path")
    ]
    return {
        "version_id": vid,
        "label": label,
        "version_ref": call["call_id"],
        "round": rnd,
        "slot_index": None if rnd == 0 else 0,
        "operator": op,
        "parent_version_id": parent_version_id,
        "secondary_parent_version_id": None,
        "parent_snapshot_sha256": parent_snapshot_sha256,
        "edge_kind": edge_kind or ("baseline_compare" if rnd == 0 else "derived"),
        "round_status": round_status or "accepted",
        "rejection_reason": None,
        "retained_in_rounds": [],
        "report_sha256": call.get("report_sha256"),
        "deliverables": list(call.get("deliverables") or ()),
        "patch": patch_info,
        "candidate_workspace": candidate_workspace,
        "valid": score.valid,
        "total": score.total,
        "major_error": score.major_error,
        "gate_status": score.gate_status,
        "gates": gates_list,
        "programmatic_checks": prog_list,
        "dimensions": [asdict(item) for item in score.dimensions],
        "evaluation": asdict(score),
        "trace_summary": trace_summary,
        "decision_chain": {
            "operator": op,
            "parent_version_id": parent_version_id,
            "secondary_parent_version_id": None,
            "problem_evidence": None,
            "proposal_summary": (patch_info or {}).get("proposal_summary"),
            "proposed_rationale": (patch_info or {}).get("proposal_summary"),
            "expected_impact": (patch_info or {}).get("expected_impact"),
            "actual_change_summary": (", ".join(changed_files) if changed_files else None),
            "output_observation": f"mode={delivery_mode}, total={score.total}",
            "gate_summary": {
                "gate_status": score.gate_status,
                "passed_count": passed_cnt,
                "failed_count": failed_cnt,
                "pending_count": pending_cnt,
            },
            "selection_rationale": "baseline" if rnd == 0 else "evaluated",
            "rejection_reason": None,
        },
    }


def _target_evidence(baseline, candidate, *, native_events, requirements, calls):
    facts = []
    missing = []
    for label, call in (("baseline", baseline), ("candidate", candidate)):
        evidence = collect_evidence(
            native_events.get(call["call_id"], ()), requirements=requirements,
            call_id=call["call_id"], artifact_refs=call.get("artifact_refs") or (),
            call_records=calls,
        )
        facts.extend({**fact, "version": label} for fact in evidence["facts"])
        missing.extend(f"{label}:{kind}" for kind in evidence["missing"])
    return {"complete": not missing, "facts": facts, "missing": missing}


def _checks(
    *, calls, baseline_score, candidate_score, baseline_manifest,
    candidate_manifest, source_after_digest, editable, reports,
    evidence, historical=False, environment_comparable=True,
):
    executions_complete = bool(calls) and all(
        call["status"] == "completed" for call in calls
    ) and len(calls) == (4 if historical else 5)
    changed = {
        item.path
        for item in candidate_manifest.files
        if item.path not in baseline_manifest.by_path
        or item.sha256 != baseline_manifest.by_path[item.path].sha256
    }
    return {
        "executions_complete": executions_complete,
        "conditions_comparable": (not historical and environment_comparable and
            len([call for call in calls if call.get("role") == "judge" and call.get("judge_read_verified") is True]) == 2
            and len({call["judge_evidence_sha256"]["rubric"] for call in calls if call.get("role") == "judge" and call.get("judge_read_verified") is True}) == 1
            and
            baseline_score.rubric_normalized_sha256
            == candidate_score.rubric_normalized_sha256
            and baseline_score.rubric_source_sha256 == candidate_score.rubric_source_sha256
            and baseline_score.rubric_source_kind == candidate_score.rubric_source_kind
            and baseline_score.judge_config_digest == candidate_score.judge_config_digest
            and baseline_score.prompt_revision == candidate_score.prompt_revision
            and baseline_score.parser_revision == candidate_score.parser_revision
        ),
        "scope_valid": changed.issubset(set(editable)),
        "source_unchanged": baseline_manifest.digest == source_after_digest,
        "output_valid": bool(reports.get("baseline")) and bool(reports.get("candidate")),
        "evidence_complete": evidence["complete"],
    }


def _final_record(
    plan, *, rubric_digest, selected_ref, accepted, reasons, outcome,
    versions, comparison, checks, evidence, calls, limitations,
    candidate_workspace=None, rubric_ir=None, benchmark_reference=None,
    technical_errors=None,
):
    record: dict[str, Any] = {
        "schema_version": "workswarm.task-optimization-final.v1",
        "task_id": plan["task_id"],
        "experiment_id": plan["experiment_id"],
        "run_id": plan["run_id"],
        "selected_ref": selected_ref,
        "accepted": accepted,
        "reason_codes": list(reasons),
        "decision_owner": "flashrsi_task_patch_v1",
        "algorithm_ref": "flashrsi_task_patch_v1",
        "rubric_digest": rubric_digest,
        "outcome": outcome,
        "versions": versions,
        "comparison": comparison,
        "checks": checks,
        "evidence": evidence,
        "call_ids": [item["call_id"] for item in calls],
        "candidate_workspace": str(candidate_workspace) if candidate_workspace else None,
        "export_paths": list(plan.get("export_paths") or ()),
        "local_loaded": False,
        "limitations": list(limitations),
    }
    if rubric_ir is not None:
        record["rubric_ir"] = rubric_ir
    if benchmark_reference is not None:
        record["benchmark_reference"] = benchmark_reference
    if technical_errors:
        record["technical_errors"] = list(technical_errors)
    return record


def _finish(
    plan, store, *, rubric_digest, calls, decision, versions, comparison,
    checks, evidence, outcome, reports, limitations, candidate_workspace=None,
    rubric_ir=None, benchmark_reference=None, technical_errors=None,
):
    final = _final_record(
        plan, rubric_digest=rubric_digest,
        selected_ref=decision.selected_ref, accepted=decision.accepted,
        reasons=decision.reason_codes, outcome=outcome, versions=versions,
        comparison=comparison, checks=checks, evidence=evidence, calls=calls,
        limitations=limitations, candidate_workspace=candidate_workspace,
        rubric_ir=rubric_ir, benchmark_reference=benchmark_reference,
        technical_errors=technical_errors,
    )
    store.append_event(
        "run.completed", stage="selection",
        payload={"outcome": outcome, "selected_ref": decision.selected_ref,
                 "accepted": decision.accepted},
        version_ref=decision.selected_ref,
    )
    store.write_final(final)
    return final
