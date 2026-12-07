"""Preview/create freezing for the Lab API (T09)."""

from __future__ import annotations

import hashlib
import json
import secrets
import shutil
import subprocess
from pathlib import Path
from typing import Any

from flash_lab_models import LabError
from flash_lab_historical_source import build_historical_source
from flash_lab_process import run_lock
from flash_lab_tasks import get_turns
import flash_lab_benchmark
from flash_lab_equivalence import check_preflight
from flash_lab_benchmark_job import start_research_job
from flash_lab_rubric_parse import (
    compute_applicable_dimension_ids,
    parse_rubric_deterministic,
    reallocate_active_dimensions_to_100,
)
import flash_lab_fresh_pair as fresh_pair
from vendor_compat import load_platform_fs, load_platform_proc

ALGORITHM_REF = "flashrsi_task_patch_v1"


def preview(body: dict, *, services: Any) -> dict[str, Any]:
    generated = []
    successful = False
    try:
        result = _preview(body, services=services, generated=generated)
        successful = result.get("valid") is True
        return result
    finally:
        if not successful:
            pfs = load_platform_fs()
            for path in generated:
                base = _data_root(services) / "sources"
                if (not path.is_symlink() and path.parent.resolve() == base.resolve()
                        and path.name.startswith(("historical_","fresh_")) and path.is_dir()):
                    pfs.rmtree_robust(path, ignore_errors=True)


def _preview(body: dict, *, services: Any, generated: list[Path]) -> dict[str, Any]:
    if any(key in body for key in ("native_command", "native_runtime", "role_configs", "source_root", "experimental_candidate_plugin", "benchmark_ref", "benchmark_candidate", "verified_benchmark_ref")):
        raise LabError("UNSUPPORTED_PARAMETER", "原生执行配置只能由宿主提供")
    data_root = _data_root(services)
    if body.get('baseline_strategy') == 'fresh_pair':
        if any(key in body for key in ('task_input','rubric_input','rubric_format','source_ref','export_paths','baseline_input','execution_profile_ref','edit_budget','goal')):
            raise LabError('UNSUPPORTED_PARAMETER','新批次任务和评价标准必须来自冻结材料')
        confirmed_rubric_ir=body.get('rubric_ir')
        if confirmed_rubric_ir is not None and not isinstance(confirmed_rubric_ir,dict):
            raise LabError('RUBRIC_INVALID','rubric_ir 必须是对象')
        reference=fresh_pair.load_fresh_reference(data_root,body.get('material_submission_id'),confirmed_rubric_ir=confirmed_rubric_ir)
        raw_target_plugin = body.get('target_plugin_id')
        if raw_target_plugin is not None and (not isinstance(raw_target_plugin, str) or not raw_target_plugin.strip()):
            raise LabError('UNSUPPORTED_PARAMETER', 'target_plugin_id 必须是非空字符串')
        staged=fresh_pair.stage_current_plugin(
            data_root,
            reference['task_input']['source_task']['session_id'],
            reference_equipment=reference.get('reference_equipment'),
            target_plugin_id=raw_target_plugin.strip() if isinstance(raw_target_plugin, str) else None,
        )
        try:
            all_editable=[f'skills/{name}/SKILL.md' for name in staged['skills']]
            req_editable=body.get('editable_paths')
            if req_editable is not None:
                if (not isinstance(req_editable,list) or not req_editable
                        or any(not isinstance(p,str) or p not in all_editable for p in req_editable)
                        or len(set(req_editable))!=len(req_editable)):
                    raise LabError('UNSUPPORTED_PARAMETER','editable_paths 必须是当前插件技能 SKILL.md 的非空子集')
                editable_paths=list(req_editable)
            else:
                editable_paths=all_editable
            missing=[]
            models=services.catalog().get('models',{})
            refs=body.get('model_refs') if isinstance(body.get('model_refs'),dict) else {}
            target=models.get(refs.get('target')) if isinstance(models,dict) else None
            if (not isinstance(target,dict) or target.get('configured') is not True
                    or target.get('model_name')!=reference['original_model_name']):
                missing.append('执行模型必须与原任务一致且在 WorkSwarm 中可用')
            provider=getattr(services,'_host_model_entries',None)
            entries=provider() if callable(provider) else []
            model_ref=refs.get('target');model_id=model_ref.removeprefix('workswarm:') if isinstance(model_ref,str) and model_ref.startswith('workswarm:') else None
            matches=[x for x in entries if isinstance(x,dict) and x.get('model_id')==model_id] if model_id else []
            if len(matches)!=1:missing.append('原执行模型的宿主配置无法唯一确认')
            runtime_resolver=getattr(services,'runtime_configuration',None)
            try:runtime=runtime_resolver() if callable(runtime_resolver) else {}
            except LabError:runtime={}
            template=runtime.get('native_source_template');runtime_python=(runtime.get('native_runtime') or {}).get('runtime_python')
            if not template or not runtime_python:missing.append('宿主原生执行模板或解释器未配置')
            if missing:
                return {'valid':False,'baseline_strategy':'fresh_pair','reference_material_submission_id':reference['reference_material_submission_id'],
                    'reference_report_sha256':reference['reference_report_sha256'],
                    'execution_environment':{'ready':False,'missing':missing},
                    'current_plugin':{'id':staged['plugin_id'],'version':staged['version'],'skills':staged['skills'],'status':'partial_untrusted'},
                    'plugin_selection':staged.get('plugin_selection'),
                    'missing':missing,
                    'unsupported':[],'errors':['FRESH_ENVIRONMENT_NOT_READY'],'code':'FRESH_ENVIRONMENT_NOT_READY',
                    'error':'当前插件已安全读取，但完整任务运行装备的冻结和加载尚未验证，不能创建实验'}
            source,environment=fresh_pair.build_fresh_source(data_root,template,staged,model_ref,
                runtime_python=runtime_python,target_model_entry=matches[0])
            generated.append(source)
            fresh_pair.verify_fresh_source(services.runner_python,source,environment)
            request=_runner_request(body, source_complexity=reference.get('source_complexity'), task_input=reference.get('task_input'))
            raw_rubric_in=body.get('rubric_ir') if isinstance(body.get('rubric_ir'),dict) else reference['rubric_input']
            raw_rubric_fmt='json' if isinstance(body.get('rubric_ir'),dict) else reference['rubric_format']
            rubric_raw_markdown=_extract_raw_rubric_markdown(body, reference)
            det_ir=parse_rubric_deterministic(raw_rubric_in,format=raw_rubric_fmt)
            rubric_ir=dict(body['rubric_ir']) if isinstance(body.get('rubric_ir'),dict) else (det_ir[0] if det_ir else None)
            output_mode=(reference['task_input'].get('output') or {}).get('mode') or ('file' if (reference['task_input'].get('output') or {}).get('relative_path') else 'chat_response')
            applicable_dimension_ids=(compute_applicable_dimension_ids(rubric_ir,output_mode=output_mode,target_skills=staged['skills']) if isinstance(rubric_ir,dict) else None)
            if isinstance(rubric_ir,dict) and isinstance(applicable_dimension_ids,list) and applicable_dimension_ids:
                rubric_ir=reallocate_active_dimensions_to_100(rubric_ir,applicable_dimension_ids)
            rubric_input=rubric_ir if isinstance(rubric_ir,dict) else raw_rubric_in
            rubric_format='json' if isinstance(rubric_ir,dict) else raw_rubric_fmt
            process=_run_prepare(services,rubric_input,rubric_format,request)
            if process.returncode!=0:
                payload=_json_or_empty(process.stdout);return _invalid(payload.get('code','RUBRIC_INVALID'),payload.get('error',''))
            prepared=json.loads(process.stdout)
            eff_edit_budget=int((prepared.get('effective_config') or {}).get('algorithm_params',{}).get('edit_budget',1))
            benchmark_mode=body.get('benchmark_mode') if body.get('benchmark_mode') in ('optional_reference','strict') else 'optional_reference'
            plugin_selection=staged.get('plugin_selection')
            draft_body={'baseline_strategy':'fresh_pair','reference_material_submission_id':reference['reference_material_submission_id'],
                        'reference_report_sha256':reference['reference_report_sha256'],'task_input':reference['task_input'],
                        'rubric_input':rubric_input,'rubric_format':rubric_format,
                        **({'rubric_raw_markdown':rubric_raw_markdown} if rubric_raw_markdown else {}),
                        **({'source_complexity':reference['source_complexity']} if isinstance(reference.get('source_complexity'),dict) else {}),
                        'source_root':str(source),'source_digest':_source_digest(source),'execution_environment':environment,
                        'plugin_id':staged['plugin_id'],'baseline_plugin_fingerprint':staged.get('baseline_plugin_fingerprint'),
                        'benchmark_mode':benchmark_mode,
                        **({'plugin_selection':plugin_selection} if plugin_selection is not None else {}),
                        **({'rubric_ir':rubric_ir} if rubric_ir is not None else {}),
                        **({'applicable_dimension_ids':applicable_dimension_ids} if applicable_dimension_ids is not None else {}),
                        'request':request,'editable_paths':editable_paths,
                        'export_paths':list(editable_paths),'edit_budget':eff_edit_budget,'goal':None}
            revision=_digest(draft_body);draft_id='draft_'+revision[:16]
            drafts=data_root/'drafts';drafts.mkdir(parents=True,exist_ok=True)
            draft_path=drafts/f'{draft_id}.json'
            draft_path.write_text(json.dumps({'draft_id':draft_id,'revision':revision,'body':draft_body,'prepared':prepared},ensure_ascii=False),encoding='utf-8')
            draft_path.chmod(0o600)
            limitations=['原报告仅供参考；新批次环境不声称与原任务环境相同。','基线和候选的原生加载回执在运行时核验。']
            if isinstance(plugin_selection,dict) and plugin_selection.get('mode')=='auto_narrowed_from_trace':
                equipped='、'.join(plugin_selection.get('equipped_plugins') or [])
                limitations.append(f'会话装备了多个插件（{equipped}），已根据轨迹实际调用技能自动收窄目标插件为 {staged["plugin_id"]}。')
            elif isinstance(plugin_selection,dict) and plugin_selection.get('mode')=='inferred_from_observed_skills':
                skills_txt='、'.join(plugin_selection.get('observed_skills') or [])
                limitations.append(f'所选轮次实际调用的技能（{skills_txt}）与当前会话装备不一致，已自动反查并绑定至已安装插件 {staged["plugin_id"]}。')
            return {'valid':True,'baseline_strategy':'fresh_pair','draft_id':draft_id,'revision':revision,
                    'execution_environment':{'ready':True,'missing':[],'scope':'新批次冻结配置静态校验通过；原生加载回执运行后核验'},
                    'current_plugin':{'id':staged['plugin_id'],'version':staged['version'],'skills':staged['skills']},
                    'plugin_selection':plugin_selection,
                    'reference_material_submission_id':reference['reference_material_submission_id'],'reference_report_sha256':reference['reference_report_sha256'],
                    'requested_config':prepared['requested_config'],'effective_config':prepared['effective_config'],
                    'field_sources':prepared['field_sources'],'digests':{'rubric':prepared['rubric_digest'],'rubric_normalized':prepared['rubric_normalized_sha256'],
                    'source':draft_body['source_digest'],'task':_digest(reference['task_input'])},'missing':[],'unsupported':[],'errors':[],
                    'limitations':limitations}
        finally:
            load_platform_fs().rmtree_robust(staged['snapshot_root'],ignore_errors=True)
    if body.get('baseline_strategy') not in (None,'historical'):
        raise LabError('UNSUPPORTED_PARAMETER','不支持的基线策略')
    historical = None
    submission_id = body.get("material_submission_id")
    if submission_id is not None:
        if any(key in body for key in ("task_input", "rubric_input", "rubric_format", "source_ref", "editable_paths", "export_paths", "baseline_input", "execution_profile_ref", "edit_budget", "goal")):
            raise LabError("UNSUPPORTED_PARAMETER", "历史材料必须由冻结包提供，不能覆盖任务或材料")
        runtime_resolver = getattr(services, "runtime_configuration", None)
        runtime = runtime_resolver() if runtime_resolver else {}
        template = runtime.get("native_source_template")
        if not isinstance(template, str) or not template:
            raise LabError("RUNTIME_NOT_READY", "宿主尚未配置历史任务运行模板")
        historical = build_historical_source(data_root, submission_id, template)
        generated.append(Path(historical["source_root"]))
        source = Path(historical["source_root"]).resolve()
        if not source.is_dir() or not source.is_relative_to((data_root / "sources").resolve()):
            raise LabError("MATERIAL_INVALID", "历史任务源材料不属于宿主登记目录")
        body = {**body, **historical}
    task_input = body.get("task_input")
    if not isinstance(task_input, dict):
        raise LabError("TASK_REQUIRED", "缺少 task_input")
    source_task = task_input.get("source_task")
    if source_task is not None and historical is None:
        if not isinstance(source_task, dict) or set(source_task) != {"session_id", "request_id"}:
            raise LabError("TASK_SOURCE_CHANGED", "任务来源无效，请重新选择")
        matches = [row for row in get_turns(source_task.get("session_id"))
                   if row.get("request_id") == source_task.get("request_id")]
        if len(matches) != 1 or str(task_input.get("prompt") or "").strip() != matches[0]["prompt"].strip():
            raise LabError("TASK_SOURCE_CHANGED", "任务来源或任务文字已变化，请重新选择；如需自行改写，请清除来源选择")
        task_input = {**task_input, "source_task": {**source_task,
            "prompt_sha256": hashlib.sha256(matches[0]["prompt"].encode("utf-8")).hexdigest(),
            "has_prior_context": bool(matches[0].get("has_prior_context"))}}
    rubric = body.get("rubric_input")
    if rubric is None:
        raise LabError("RUBRIC_REQUIRED", "缺少 rubric_input")
    source_ref = body.get("source_ref")
    source_root = Path(historical['source_root']).resolve() if historical is not None else services.resolve_source(source_ref)

    request = _runner_request(body)
    process = _run_prepare(services, rubric, body.get("rubric_format", "json"), request)
    if process.returncode != 0:
        payload = _json_or_empty(process.stdout)
        return _invalid(payload.get("code", "RUBRIC_INVALID"), payload.get("error", ""))
    prepared = json.loads(process.stdout)
    benchmark_candidate = (flash_lab_benchmark.inspect_candidate(data_root,submission_id,task_input['prompt'],prepared['rubric_source_sha256'])
                           if historical is not None else None)
    environment_equivalence = (check_preflight(services,data_root,submission_id,task_input.get('source_task'))
                               if historical is not None else None)
    research_job = None
    if historical is not None and getattr(services,'benchmark_auto_collection_enabled',True):
        judge_ref=request['model_refs'].get('judge')
        try:
            research_job=start_research_job(services,data_root,submission_id,model_ref=judge_ref,report_sha256=historical['baseline_input']['sha256'],
                timeout_seconds=prepared['effective_config']['budget']['per_call_timeout_seconds'])
        except Exception:
            research_job={'material_submission_id':submission_id,'model_ref':judge_ref,'status':'failed','official_ready':False}

    draft_body = {
        "task_input": task_input,
        "rubric_input": rubric,
        "rubric_format": body.get("rubric_format", "json"),
        "source_ref": source_ref,
        "source_root": str(source_root),
        "source_digest": _source_digest(source_root),
        "execution_profile_ref": body.get("execution_profile_ref"),
        "request": request,
        "export_paths": list(body.get("export_paths") or ()),
        "editable_paths": list(body.get("editable_paths") or ()),
        "edit_budget": int(body.get("edit_budget", 1)),
        "goal": body.get("goal"),
        **({'benchmark_candidate':benchmark_candidate} if benchmark_candidate is not None else {}),
        **({"material_submission_id": submission_id, "baseline_input": historical["baseline_input"],
            "component_mapping": historical.get("component_mapping")} if historical is not None else {}),
        **({"experimental_candidate_plugin":historical['experimental_candidate_plugin']}
           if historical is not None and 'experimental_candidate_plugin' in historical else {}),
    }
    revision = _digest(draft_body)
    draft_id = "draft_" + _digest(
        {"task": task_input.get("name"), "rubric": prepared["rubric_digest"],
         "source": str(source_root)}
    )[:16]
    drafts = data_root / "drafts"
    drafts.mkdir(parents=True, exist_ok=True)
    (drafts / f"{draft_id}.json").write_text(
        json.dumps({"draft_id": draft_id, "revision": revision, "body": draft_body,
                    "prepared": prepared}, ensure_ascii=False),
        encoding="utf-8",
    )
    return {
        "valid": True,
        "draft_id": draft_id,
        "revision": revision,
        "requested_config": prepared["requested_config"],
        "effective_config": prepared["effective_config"],
        "field_sources": prepared["field_sources"],
        "digests": {
            "rubric": prepared["rubric_digest"],
            "rubric_normalized": prepared["rubric_normalized_sha256"],
            "source": draft_body["source_digest"],
            "task": _digest(task_input),
        },
        "missing": [],
        "unsupported": [],
        "errors": [],
        **({'benchmark_candidate':benchmark_candidate} if benchmark_candidate is not None else {}),
        **({'research_job':research_job} if research_job is not None else {}),
        **({"environment_equivalence": environment_equivalence} if historical is not None else {}),
        **({"component_mapping": historical.get("component_mapping"),
            "limitations": ["历史报告与当前插件快照的任务时版本尚未核实，执行装备等价未证明；候选不能自动采纳。", "仅运行已观察技能副本，插件包不能直接发布。"]} if historical is not None else {}),
    }


def create(body: dict, *, services: Any) -> dict[str, Any]:
    data_root = _data_root(services)
    with run_lock(data_root, "preparation.lock"):
        return _create(body, services=services, data_root=data_root)


def _create(body: dict, *, services: Any, data_root: Path) -> dict[str, Any]:
    if any(key in body for key in ("native_command", "native_runtime", "role_configs", "source_root", "experimental_candidate_plugin", "benchmark_ref", "benchmark_candidate", "verified_benchmark_ref")):
        raise LabError("UNSUPPORTED_PARAMETER", "原生执行配置只能由宿主提供")
    draft_id = body.get("draft_id")
    if (not isinstance(draft_id, str) or not draft_id or "/" in draft_id
            or "\\" in draft_id or ".." in draft_id):
        raise LabError("DRAFT_REQUIRED", "缺少 draft_id")
    path = data_root / "drafts" / f"{draft_id}.json"
    if not path.resolve().is_relative_to(data_root.resolve()) or not path.is_file():
        raise LabError("DRAFT_REQUIRED", "草稿不存在")
    draft = json.loads(path.read_text(encoding="utf-8"))
    if (body.get("expected_revision") != draft.get("revision")
            or not isinstance(draft.get('body'),dict) or _digest(draft['body'])!=draft.get('revision')):
        raise LabError("DRAFT_CHANGED", "草稿 revision 已变化")

    # The preview currently has no authoritative environment-equivalence
    # receipt. Mirror the UI and start gate even for direct API callers;
    # neither a draft field nor a previously stored idempotency key proves it.
    if draft.get("body", {}).get("material_submission_id") or draft.get("body", {}).get("baseline_input"):
        historical=draft['body'];preflight=check_preflight(services,data_root,historical.get('material_submission_id'),
                                                           historical.get('task_input',{}).get('source_task'))
        missing='、'.join(preflight.get('missing',[])[:12])
        raise LabError("ENVIRONMENT_NOT_VERIFIED", "原任务运行环境尚未证明可等价恢复，不能创建实验" + ('；缺少：'+missing if missing else ''))

    idempotency_key = body.get("idempotency_key")
    if not isinstance(idempotency_key, str) or not idempotency_key:
        raise LabError("IDEMPOTENCY_REQUIRED", "缺少 idempotency_key")
    prepared = draft["prepared"]
    input_digest = _digest({"draft_id": draft_id, "revision": draft["revision"],
                            "body": draft["body"]})

    ledger_path = data_root / "idempotency.json"
    ledger = _json_or_empty(ledger_path.read_text(encoding="utf-8")) if ledger_path.is_file() else {}
    previous = ledger.get(idempotency_key)
    if previous:
        if previous.get("input_digest") != input_digest:
            raise LabError("IDEMPOTENCY_CONFLICT", "同一幂等键对应不同输入")
        return previous

    source = Path(draft["body"]["source_root"]).resolve()
    if (not source.is_relative_to((data_root / "sources").resolve())
            or not source.is_dir() or _source_digest(source) != draft["body"].get("source_digest")):
        raise LabError("SOURCE_CHANGED", "源材料自预览后已变化，请重新预览")
    fresh_environment=draft['body'].get('execution_environment') if draft['body'].get('baseline_strategy')=='fresh_pair' else None
    if fresh_environment is not None:
        fresh_pair.verify_fresh_source(services.runner_python,source,fresh_environment)
    runtime_resolver = getattr(services, "runtime_configuration", None)
    runtime = runtime_resolver() if runtime_resolver else {}
    runtime = {key: value for key, value in runtime.items() if key != "native_source_template"}
    plan = {**_build_plan(draft, prepared), **runtime}
    run_root = data_root / "runs" / plan["run_id"]
    run_root.mkdir(parents=True, exist_ok=False)
    if fresh_environment is not None:
        target=run_root/'inputs/execution-environment';target.mkdir(mode=0o700,parents=True)
        raw=json.dumps(fresh_environment,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
        (target/'manifest.json').write_bytes(raw);(target/'manifest.json').chmod(0o600)
        plan['execution_environment_ref']={'relative_path':'inputs/execution-environment/manifest.json','sha256':hashlib.sha256(raw).hexdigest()}
    candidate=draft['body'].get('benchmark_candidate')
    if candidate is not None:
        try:
            plan['benchmark_ref']=flash_lab_benchmark.stage_candidate(data_root,run_root,draft['body']['material_submission_id'],
                candidate,draft['body']['task_input']['prompt'],prepared['rubric_source_sha256'])
        except Exception:
            load_platform_fs().rmtree_robust(run_root, ignore_errors=True)
            raise
    plan_digest = _digest(plan)
    load_platform_fs().write_utf8_lf(
        run_root / "plan.json",
        json.dumps(plan, ensure_ascii=False, indent=2),
    )
    record = {
        "task_id": plan["task_id"],
        "experiment_id": plan["experiment_id"],
        "run_id": plan["run_id"],
        "status": "created",
        "plan_digest": plan_digest,
        "input_digest": input_digest,
    }
    ledger[idempotency_key] = record
    pfs = load_platform_fs()
    tmp_ledger = ledger_path.with_suffix(".json.tmp")
    pfs.write_utf8_lf(tmp_ledger, json.dumps(ledger, ensure_ascii=False, indent=2))
    pfs._replace_with_retry(tmp_ledger, ledger_path)
    if body.get("remember_defaults") is True:
        _remember(data_root, draft)
    return record


def _build_plan(draft: dict, prepared: dict) -> dict[str, Any]:
    body = draft["body"]
    return {
        "task_id": "task_" + secrets.token_hex(8),
        "experiment_id": "exp_" + secrets.token_hex(8),
        "run_id": "run_" + secrets.token_hex(8),
        "task_input": body["task_input"],
        "rubric": body["rubric_input"],
        "source_root": body["source_root"],
        "source_digest": body["source_digest"],
        "rubric_format": body.get("rubric_format", "json"),
        "editable_paths": list(body.get("editable_paths") or ()),
        "edit_budget": int(body.get("edit_budget", 1)),
        "export_paths": body["export_paths"],
        "effective_config": prepared["effective_config"],
        "goal": body.get("goal"),
        **({'baseline_strategy':'fresh_pair','reference_material_submission_id':body['reference_material_submission_id'],
            'reference_report_sha256':body.get('reference_report_sha256'),
            'plugin_id':body.get('plugin_id'),
            'baseline_plugin_fingerprint':body.get('baseline_plugin_fingerprint'),
            'benchmark_mode':body.get('benchmark_mode') or 'optional_reference'} if body.get('baseline_strategy')=='fresh_pair' else {}),
        **({'rubric_raw_markdown':body['rubric_raw_markdown']} if isinstance(body.get('rubric_raw_markdown'),str) and body['rubric_raw_markdown'].strip() else {}),
        **({'source_complexity':body['source_complexity']} if isinstance(body.get('source_complexity'),dict) else {}),
        **({'rubric_ir':body['rubric_ir']} if body.get('rubric_ir') is not None else {}),
        **({'applicable_dimension_ids':body['applicable_dimension_ids']} if body.get('applicable_dimension_ids') is not None else {}),
        **({"baseline_input": body["baseline_input"], "material_submission_id": body["material_submission_id"],
            "component_mapping": body.get("component_mapping")} if body.get("material_submission_id") else {}),
        **({"experimental_candidate_plugin":body['experimental_candidate_plugin']}
           if body.get('material_submission_id') and 'experimental_candidate_plugin' in body else {}),
        "plan_digest": None,
    }


def _remember(data_root: Path, draft: dict) -> None:
    body = draft["body"]
    prefs = {
        "model_refs": body["request"].get("model_refs"),
        "sampling": body["request"].get("sampling"),
    }
    (data_root / "preferences.json").write_text(
        json.dumps(prefs, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _extract_raw_rubric_markdown(body: dict, reference: dict | None = None) -> str | None:
    if isinstance(reference, dict):
        ref_raw = reference.get("rubric_raw_markdown")
        if isinstance(ref_raw, str) and ref_raw.strip():
            return ref_raw
    for key in ("rubric_raw_markdown", "rubric_text", "rubric_markdown"):
        val = body.get(key)
        if isinstance(val, str) and val.strip():
            return val
    ir = body.get("rubric_ir")
    if isinstance(ir, dict):
        ir_raw = ir.get("raw_markdown")
        if isinstance(ir_raw, str) and ir_raw.strip():
            return ir_raw
    return None


def _adaptive_budget_for_request(
    budget: dict[str, Any],
    *,
    source_complexity: dict[str, Any] | None = None,
    task_input: dict[str, Any] | None = None,
) -> dict[str, Any]:
    import math

    out = dict(budget)
    raw_turns = out.get("target_max_turns")
    raw_per_call = out.get("per_call_timeout_seconds")
    raw_wall = out.get("max_wall_seconds")

    observed = 0
    if isinstance(source_complexity, dict):
        observed = max(
            int(source_complexity.get("observed_tool_calls") or 0),
            int(source_complexity.get("observed_assistant_steps") or 0),
        )
    output_cfg = (task_input.get("output") or {}) if isinstance(task_input, dict) else {}
    is_file = output_cfg.get("mode") == "file" or bool(output_cfg.get("relative_path"))

    recommended = 100
    if observed > 0:
        recommended = min(400, max(100, math.ceil(observed * 1.8) + 40))
    if is_file and observed >= 40:
        recommended = max(recommended, 160)
    if isinstance(raw_per_call, int) and not isinstance(raw_per_call, bool) and raw_per_call >= 1800:
        recommended = max(recommended, 300)

    # Apply adaptive lift only when omitted or still at UI/config default (100)
    if raw_turns is None or (isinstance(raw_turns, int) and not isinstance(raw_turns, bool) and raw_turns == 100):
        if recommended > 100:
            out["target_max_turns"] = recommended
        elif raw_turns is None:
            out["target_max_turns"] = 100

    eff_turns = out.get("target_max_turns")
    if isinstance(raw_per_call, int) and not isinstance(raw_per_call, bool) and raw_per_call > 0:
        min_wall = raw_per_call * 4 if (raw_per_call >= 1800 or (isinstance(eff_turns, int) and eff_turns > 160)) else raw_per_call
        if raw_wall is None or (isinstance(raw_wall, int) and not isinstance(raw_wall, bool) and raw_wall <= 4800 and min_wall > raw_wall):
            out["max_wall_seconds"] = min(14400, max(int(raw_wall or 4800), min_wall))
    return out


def _runner_request(
    body: dict,
    *,
    source_complexity: dict[str, Any] | None = None,
    task_input: dict[str, Any] | None = None,
) -> dict[str, Any]:
    algo_ref = body.get("algorithm_ref") or ALGORITHM_REF
    if isinstance(body.get("algorithm_params"), dict):
        algo_params = body["algorithm_params"]
    elif algo_ref == "flashrsi_shared_beam_v1":
        algo_params = {}
    else:
        algo_params = {"max_attempts": 1, "candidate_limit": 1, "edit_budget": 1}
    raw_budget = body.get("budget") if isinstance(body.get("budget"), dict) else {}
    budget = (
        _adaptive_budget_for_request(raw_budget, source_complexity=source_complexity, task_input=task_input)
        if (source_complexity is not None or task_input is not None)
        else raw_budget
    )
    return {
        "model_refs": body.get("model_refs") or {},
        "algorithm_ref": algo_ref,
        "algorithm_params": algo_params,
        "verification": body.get("verification") or {
            "executions_per_version": 1, "judgments_per_version": 1
        },
        "budget": budget,
        "sampling": body.get("sampling") or {},
    }


def _run_prepare(services: Any, rubric: Any, format: str, request: dict) -> subprocess.CompletedProcess:
    python = getattr(services, "runner_python", None)
    if python is None:
        raise LabError("RUNTIME_NOT_READY", "runtime manifest 缺少解释器")
    payload = {
        "rubric": rubric,
        "format": format,
        "request": request,
        "catalog": services.catalog(),
    }
    subcmd_builder = getattr(services, "runner_subcommand", None)
    if callable(subcmd_builder):
        cmd = subcmd_builder("prepare")
    else:
        cmd = [str(python), "-m", "workswarm_rsi_flash", "prepare"]
    pproc = load_platform_proc()
    env_builder = getattr(services, "runner_env", None)
    env = env_builder() if callable(env_builder) else pproc.utf8_env()
    extra_kw = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)} if pproc.is_windows() else {}
    return subprocess.run(
        cmd,
        input=json.dumps(payload, ensure_ascii=False),
        capture_output=True, text=True, encoding="utf-8", timeout=120, env=env,
        **extra_kw,
    )


def _invalid(code: str, error: str) -> dict[str, Any]:
    return {
        "valid": False, "missing": [], "unsupported": [], "errors": [code],
        "code": code, "error": error or code,
    }


def _data_root(services: Any) -> Path:
    root = getattr(services, "data_root", None)
    if root is None:
        raise LabError("RUNTIME_NOT_READY", "未配置 lab_data_root")
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    return root


def _source_digest(path: Path) -> str:
    digest = hashlib.sha256()
    for item in sorted(path.rglob("*")):
        if item.is_file():
            rel = item.relative_to(path)
            if (
                "__pycache__" in rel.parts
                or ".pytest_cache" in rel.parts
                or rel.name == ".DS_Store"
                or rel.suffix.lower() in (".pyc", ".pyo")
            ):
                continue
            digest.update(rel.as_posix().encode())
            digest.update(item.read_bytes())
    return digest.hexdigest()


def _digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True,
                   separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _json_or_empty(text: str) -> dict:
    try:
        parsed = json.loads(text or "{}")
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}
