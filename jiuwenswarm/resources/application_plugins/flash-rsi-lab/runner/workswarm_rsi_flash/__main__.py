"""CLI entry: run, doctor and export (T07)."""

from __future__ import annotations

import argparse
import asyncio
import json
import signal
import sys
import threading
from importlib.metadata import PackageNotFoundError, version as pkg_version
from pathlib import Path

from ._platform_compat import platform_proc as _platform_proc
from .contracts import InputError
from .engine import run_plan
from .export import export_candidate
from .native import ProcessNative
from .store import RunStore

CONTROL_SCHEMA_VERSION = 1


def main(argv: list[str] | None = None) -> int:
    _platform_proc.reconfigure_utf8_stdio()
    parser = argparse.ArgumentParser(prog="workswarm-rsi-flash")
    sub = parser.add_subparsers(dest="command", required=True)
    run_parser = sub.add_parser("run")
    run_parser.add_argument("--plan", required=True)
    doctor_parser = sub.add_parser("doctor")
    doctor_parser.add_argument("--runtime-manifest", required=True)
    doctor_parser.add_argument("--json", action="store_true")
    export_parser = sub.add_parser("export")
    export_parser.add_argument("--run", required=True)
    export_parser.add_argument("--output", required=True)
    sub.add_parser("prepare")
    sub.add_parser("benchmark-collect")
    sub.add_parser("benchmark-research")
    sub.add_parser("benchmark-research-verify")
    sub.add_parser("benchmark-generic-research")
    equivalence_parser=sub.add_parser('equivalence')
    equivalence_parser.add_argument('--material',required=True)
    equivalence_parser.add_argument('--session-id',required=True)
    equivalence_parser.add_argument('--request-id',required=True)
    equivalence_parser.add_argument('--stage',choices=('preflight','postrun'),default='preflight')
    equivalence_parser.add_argument('--call-root')
    args = parser.parse_args(argv)

    try:
        if args.command == "run":
            return _run(Path(args.plan))
        if args.command == "doctor":
            return _doctor(Path(args.runtime_manifest))
        if args.command == "prepare":
            return _prepare()
        if args.command == "benchmark-collect":
            return _benchmark_collect()
        if args.command == "benchmark-research":
            return _benchmark_research()
        if args.command == "benchmark-research-verify":
            return _benchmark_research_verify()
        if args.command == "benchmark-generic-research":
            return _benchmark_generic_research()
        if args.command == 'equivalence':
            from .equivalence import verify_preflight,verify_postrun
            if args.stage=='postrun':
                if not args.call_root:raise InputError('INPUT_INVALID','postrun 缺少 call-root')
                report=verify_postrun(Path(args.material),session_id=args.session_id,request_id=args.request_id,call_root=Path(args.call_root))
            else:
                report=verify_preflight(Path(args.material),session_id=args.session_id,request_id=args.request_id)
            print(json.dumps(report,ensure_ascii=False))
            return 0
        return _export(Path(args.run), Path(args.output))
    except InputError as error:
        print(json.dumps({"success": False, "code": error.code,
                          "error": error.message}, ensure_ascii=False))
        return 2
    except (ValueError, OSError, json.JSONDecodeError) as error:
        print(json.dumps({"success": False, "code": "INPUT_INVALID",
                          "error": str(error)}, ensure_ascii=False))
        return 2


def _read_initialize(run_id: str) -> dict:
    line = sys.stdin.readline()
    if not line.strip():
        raise InputError("INITIALIZE_REQUIRED", "缺少 initialize 帧")
    frame = json.loads(line)
    if frame.get("type") != "initialize":
        raise InputError("INITIALIZE_REQUIRED", "首帧必须是 initialize")
    if frame.get("schema_version") != CONTROL_SCHEMA_VERSION:
        raise InputError("INITIALIZE_REQUIRED", "initialize.schema_version 必须为 1")
    if frame.get("run_id") != run_id:
        raise InputError("RUN_NOT_FOUND", "initialize.run_id 与 plan 不一致")
    return frame


def _run(plan_path: Path) -> int:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    initialize = _read_initialize(plan["run_id"])
    role_configs = initialize.get("role_configs") or {}
    if not isinstance(role_configs, dict) or any(
        role not in ("target", "optimizer", "judge") or not isinstance(config, dict)
        for role, config in role_configs.items()
    ):
        raise InputError("MODEL_REQUIRED", "role_configs 必须是已登记的角色配置")
    command = plan.get("native_command")
    if not isinstance(command, list) or not command:
        raise InputError("RUNTIME_NOT_READY", "plan 缺少 native_command")
    run_root = Path(plan.get("run_root") or plan_path.parent)
    private_values = tuple(
        value for config in role_configs.values() for key, value in config.items()
        if key in ("api_key", "token", "secret") and isinstance(value, str) and value
    )
    store = RunStore(run_root, secret_values=private_values)
    cancel = asyncio.Event()

    async def stream_events(seen: int) -> int:
        page = store.read_events(after_seq=seen)
        for event in page["events"]:
            print(json.dumps(event, ensure_ascii=False), flush=True)
        return page["next_seq"]

    async def drive() -> dict:
        native = ProcessNative(command, cancel=cancel, role_configs=role_configs,
                               runtime_config=plan.get("native_runtime") or {})
        from .beam_engine import resolve_adaptive_budget
        from .fresh_research import FreshResearch
        research=FreshResearch(native) if plan.get('baseline_strategy')=='fresh_pair' else None
        eff_budget = resolve_adaptive_budget(plan, run_root)
        wall = eff_budget.get("max_wall_seconds")
        algo_ref = (plan.get("effective_config") or {}).get("algorithm_ref")
        outer_wall = (float(wall) + 15.0) if (wall is not None and algo_ref == "flashrsi_shared_beam_v1") else (float(wall) if wall is not None else None)
        async with asyncio.timeout(outer_wall):
            if research is not None:return await run_plan(plan, native=native, store=store, research=research)
            return await run_plan(plan, native=native, store=store)

    async def orchestrate() -> tuple[str, int]:
        loop = asyncio.get_running_loop()
        previous_handlers = {}
        sig_candidates = [signal.SIGINT]
        if hasattr(signal, "SIGTERM"):
            sig_candidates.append(signal.SIGTERM)
        if hasattr(signal, "SIGBREAK"):
            sig_candidates.append(signal.SIGBREAK)
        for sig in sig_candidates:
            previous_handlers[sig] = signal.getsignal(sig)
        _platform_proc.install_cancel_handlers(loop, cancel)

        def read_controls() -> None:
            for line in sys.stdin:
                try:
                    frame = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if frame.get("type") == "cancel" and frame.get("run_id") == plan["run_id"]:
                    loop.call_soon_threadsafe(cancel.set)
                    return

        threading.Thread(target=read_controls, daemon=True).start()
        task = asyncio.create_task(drive())
        seen = 0
        try:
            while not task.done():
                seen = await stream_events(seen)
                await asyncio.sleep(0.05)
            final = await task
            await stream_events(seen)
            return ("failed", 1) if final.get("execution_failed") else ("ok", 0)
        except TimeoutError:
            final = store.read_final() or {
                "schema_version": "workswarm.runtime.native-result.v1",
                "task_id": plan["task_id"], "experiment_id": plan["experiment_id"],
                "run_id": plan["run_id"],
            }
            final.update(selected_ref=None, accepted=False, outcome="inconclusive",
                         execution_failed=True, reason_codes=["WALL_TIMEOUT"])
            store.write_final(final)
            store.append_event("run.failed", stage="selection",
                               payload={"reason": "WALL_TIMEOUT"})
            await stream_events(seen)
            return "failed", 1
        except asyncio.CancelledError:
            await stream_events(seen)
            return "cancelled", 130
        except InputError as error:
            if error.code == "RUBRIC_INVALID" and store.final_path.is_file():
                await stream_events(seen)
            raise
        finally:
            for sig, handler in previous_handlers.items():
                try:
                    loop.remove_signal_handler(sig)
                except (NotImplementedError, RuntimeError, ValueError, OSError):
                    pass
                try:
                    signal.signal(sig, handler)
                except (ValueError, OSError):
                    pass

    status, code = asyncio.run(orchestrate())
    return code


def _prepare() -> int:
    from .config import resolve_effective_config
    from .rubric import load_rubric

    payload = json.loads(sys.stdin.read() or "{}")
    rubric = load_rubric(payload["rubric"], format=payload.get("format", "json"))
    resolved = resolve_effective_config(
        payload.get("request") or {},
        payload.get("local_defaults") or {},
        payload.get("catalog") or {},
    )
    print(json.dumps({
        "success": True,
        "rubric_digest": rubric.digest,
        "rubric_source_sha256": rubric.raw_source_sha256,
        "rubric_source_kind": rubric.source_kind,
        "rubric_normalized_sha256": rubric.normalized_sha256,
        "max_total": rubric.max_total,
        "requested_config": resolved["requested_config"],
        "effective_config": resolved["effective_config"],
        "field_sources": resolved["field_sources"],
    }, ensure_ascii=False))
    return 0


def _benchmark_collect() -> int:
    from .automatic_collection import collect_sources_only
    payload=json.loads(sys.stdin.read() or '{}')
    if not isinstance(payload,dict) or set(payload)!={'request','workspace'}:
        raise InputError('BENCHMARK_INVALID','采集请求无效')
    result=collect_sources_only(payload['request'],payload['workspace'])
    print(json.dumps(result,ensure_ascii=False))
    return 0


def _benchmark_research() -> int:
    from .research_session import run_research
    payload=json.loads(sys.stdin.read() or '{}')
    keys={'host_request','workspace','report_path','native_python','runtime_roots','model'}
    if not isinstance(payload,dict) or set(payload)!=keys:
        raise InputError('BENCHMARK_INVALID','独立研究请求无效')
    try:
        result=run_research(payload['host_request'],workspace=payload['workspace'],report_path=payload['report_path'],native_python=payload['native_python'],runtime_roots=payload['runtime_roots'],model=payload['model'])
    except Exception:
        raise InputError('BENCHMARK_RESEARCH_FAILED','独立研究未完成，请检查来源、时点、隔离或模型配置') from None
    print(json.dumps(result,ensure_ascii=False))
    return 0


def _benchmark_research_verify() -> int:
    import base64
    from .research_session import verify_research_output
    payload=json.loads(sys.stdin.read() or '{}')
    if not isinstance(payload,dict) or set(payload)!={'host_request','workspace','rubric_base64'}:
        raise InputError('BENCHMARK_INVALID','研究核验请求无效')
    try:
        rubric=base64.b64decode(payload['rubric_base64'],validate=True)
        if len(rubric)>4*1024*1024:raise ValueError('rubric too large')
        result=verify_research_output(workspace=payload['workspace'],host_request=payload['host_request'],rubric_bytes=rubric)
    except Exception:
        raise InputError('BENCHMARK_RESEARCH_VERIFY_FAILED','独立研究证据或适用性尚未核验') from None
    print(json.dumps(result,ensure_ascii=False));return 0


def _benchmark_generic_research() -> int:
    from .research_session import run_generic_research
    payload=json.loads(sys.stdin.read() or '{}')
    keys={'run_id','task_prompt','rubric_text','task_started_at','task_timezone','timeout_seconds','workspace','report_path','native_python','runtime_roots','model'}
    if not isinstance(payload,dict) or set(payload)!=keys:raise InputError('BENCHMARK_INVALID','独立研究请求无效')
    try:result=run_generic_research(**payload)
    except Exception:raise InputError('BENCHMARK_RESEARCH_FAILED','独立研究未完成，来源或证据待核') from None
    print(json.dumps({'denominator':result['sample']['denominator'],'benchmark_sha256':result['benchmark_sha256'],'pending_count':result['pending_count']},ensure_ascii=False));return 0


def _doctor(manifest_path: Path) -> int:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    missing: list[str] = []
    python = manifest.get("python")
    if not isinstance(python, str) or not Path(python).is_file():
        missing.append("python")
    packages = manifest.get("packages") or {}
    if not isinstance(packages, dict):
        missing.append("packages")
        packages = {}
    for name, expected in packages.items():
        try:
            actual = pkg_version(name)
        except PackageNotFoundError:
            missing.append(name)
            continue
        if expected is not None and actual != expected:
            missing.append(f"{name}=={actual} (expected {expected})")
    result = {
        "success": not missing,
        "schema_version": 1,
        "ready": not missing,
        "missing": missing,
        "python": python,
        "packages": packages,
    }
    print(json.dumps(result, ensure_ascii=False))
    return 0 if not missing else 2


def _export(run_root: Path, output: Path) -> int:
    receipt = export_candidate(run_root, output)
    print(json.dumps(receipt, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
