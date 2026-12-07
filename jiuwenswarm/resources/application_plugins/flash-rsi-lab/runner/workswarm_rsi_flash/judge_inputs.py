"""Prepare exact frozen inputs for a bounded read-only scoring session."""
from __future__ import annotations

import hashlib
import json


class JudgeInputsError(ValueError):
    pass


def freeze_judge_inputs(rubric, report, *, source=None, source_format='json', raw_document=None, benchmark=None, benchmark_sha256=None, trace=None, trace_sha256=None):
    raw = getattr(rubric, 'source_document', None)
    source_kind = 'provided_text'
    if source is not None:
        from .rubric import load_rubric, _canonical_bytes
        try:
            parsed = load_rubric(source, format=source_format)
        except Exception:
            raise JudgeInputsError('rubric source invalid') from None
        if (parsed.normalized_sha256 != rubric.normalized_sha256
                or parsed.raw_source_sha256 != rubric.raw_source_sha256):
            raise JudgeInputsError('rubric source identity changed')
        if isinstance(source, dict):
            if source_format != 'json':
                raise JudgeInputsError('structured rubric format invalid')
            canonical_json = _canonical_bytes(source).decode('utf-8')
            doc_text = raw_document if isinstance(raw_document, str) and raw_document.strip() else None
            if doc_text is None and isinstance(source.get('raw_markdown'), str) and source['raw_markdown'].strip():
                doc_text = source['raw_markdown']
            if doc_text is not None:
                raw = (
                    doc_text.strip()
                    + "\n\n---\n## 结构化评分维度与门禁清单（系统解析参考）\n```json\n"
                    + canonical_json
                    + "\n```\n"
                )
                source_kind = 'raw_markdown_with_ir'
            else:
                raw = canonical_json
                source_kind = 'structured_object'
        elif isinstance(source, str):
            raw = source
        else:
            raise JudgeInputsError('rubric source unsupported')
    if not isinstance(raw, str) or not raw or not isinstance(report, str):
        raise JudgeInputsError('original rubric or report unavailable')
    standard = raw.encode('utf-8')
    result = report.encode('utf-8')
    hashes = {'rubric': hashlib.sha256(standard).hexdigest(),
              'report': hashlib.sha256(result).hexdigest()}
    if source is None and hashes['rubric'] != getattr(rubric, 'raw_source_sha256', None):
        raise JudgeInputsError('original rubric byte identity not proven')
    output={'rubric': standard, 'report': result, 'hashes': hashes, 'source_kind': source_kind}
    if benchmark is not None or benchmark_sha256 is not None:
        if (not isinstance(benchmark,bytes) or not benchmark or len(benchmark)>16*1024*1024
                or not isinstance(benchmark_sha256,str) or hashlib.sha256(benchmark).hexdigest()!=benchmark_sha256):
            raise JudgeInputsError('benchmark byte identity not proven')
        try:benchmark.decode('utf-8')
        except UnicodeDecodeError:raise JudgeInputsError('benchmark is not UTF-8') from None
        hashes['benchmark']=benchmark_sha256
        output['benchmark']=benchmark
    if trace is not None or trace_sha256 is not None:
        if (not isinstance(trace,bytes) or not trace or len(trace)>8*1024*1024
                or not isinstance(trace_sha256,str) or hashlib.sha256(trace).hexdigest()!=trace_sha256):
            raise JudgeInputsError('trace byte identity not proven')
        try:trace.decode('utf-8')
        except UnicodeDecodeError:raise JudgeInputsError('trace is not UTF-8') from None
        hashes['trace']=trace_sha256
        output['trace']=trace
    return output


def verify_judge_receipt(receipt, events, expected):
    if (not isinstance(expected,dict)
            or not {'report','rubric'}.issubset(set(expected))
            or not set(expected).issubset({'report','rubric','benchmark','trace'})):
        return False
    if not isinstance(receipt, dict) or receipt.get('complete') is not True:
        return False
    reads = receipt.get('reads')
    if not isinstance(reads, list) or {r.get('kind') for r in reads if isinstance(r, dict)} != set(expected):
        return False
    if (any(not isinstance(r, dict) or any(not isinstance(r.get(k), str) or not r[k] for k in ('request_id', 'session_id', 'call_id')) for r in reads)
            or len({(r['request_id'], r['session_id']) for r in reads}) != 1
            or len({r['call_id'] for r in reads}) != len(reads)):
        return False
    for read in reads:
        if not isinstance(read, dict) or expected.get(read.get('kind')) != read.get('sha256'):
            return False
        found = [e for e in events if isinstance(e, dict) and e.get('type') == 'event'
                 and e.get('event_type') == 'host_tool.requested'
                 and e.get('request_id') == read.get('request_id')
                 and e.get('session_id') == read.get('session_id')
                 and isinstance(e.get('payload'), dict)
                 and e['payload'].get('call_id') == read.get('call_id')
                 and e['payload'].get('name') == 'read_task_evidence'
                 and e['payload'].get('arguments') == {'kind': read.get('kind')}]
        if len(found) != 1:
            return False
    return True
