"""Discover explicitly structured rubric candidates in selected messages."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any


def discover_rubric(records: list[dict[str, Any]]) -> dict[str, Any]:
    candidates: dict[str, tuple[Any, str, dict[str, Any]]] = {}
    decoder = json.JSONDecoder()
    for row in records:
        if row.get('event_type') == 'chat.tool_result' and row.get('success') is True:
            content = row.get('rendered_result')
        elif row.get('role') in ('user', 'human') or row.get('event_type') == 'chat.final':
            content = row.get('content')
        else:
            continue
        if not isinstance(content, str) or len(content) > 1024 * 1024:
            continue
        if (re.search(r'(?m)^##\s+[^\n]*评价细则', content)
                and re.search(r'(?m)^##\s+[^\n]*门禁', content)
                and re.search(r'(?m)^###\s+\d+\.\s*[^\n]+[（(]\s*\d+(?:\.\d+)?\s*分\s*[）)]', content)
                and re.search(r'(?m)^\s*[-*]\s+\*\*[^*\n]*门禁\*\*', content)):
            digest = hashlib.sha256(content.encode('utf-8')).hexdigest()
            candidates[digest] = (content, 'business_markdown', {'request_id': row.get('request_id'), 'role': row.get('role'), 'event_type': row.get('event_type')})
        if 'workswarm.task-rubric.v1' not in content:
            continue
        starts = [index for index, char in enumerate(content) if char == '{'][:1000]
        for index in starts:
            try: value, _ = decoder.raw_decode(content[index:])
            except (ValueError, RecursionError): continue
            if not isinstance(value, dict) or value.get('schema_version') != 'workswarm.task-rubric.v1': continue
            if not isinstance(value.get('dimensions'), list) or not value['dimensions']: continue
            if not isinstance(value.get('major_error_rules'), list) or not value['major_error_rules']: continue
            if not isinstance(value.get('rubric_id'), str) or not isinstance(value.get('revision'), str): continue
            canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
            digest = hashlib.sha256(canonical.encode()).hexdigest()
            candidates[digest] = (value, 'json', {'request_id': row.get('request_id'), 'role': row.get('role'), 'event_type': row.get('event_type')})
        if (re.search(r'(?m)^\s*schema_version\s*[:：]\s*workswarm\.task-rubric\.v1\s*$', content)
                and re.search(r'(?m)^\s*rubric_id\s*[:：]\s*\S', content)
                and re.search(r'(?m)^\s*revision\s*[:：]\s*\S', content)
                and re.search(r'(?m)^\s*\|\s*维度\s*\|\s*满分\s*\|\s*评分规则\s*\|', content)
                and re.search(r'(?m)^\s*#+\s*重大错误规则', content)):
            digest = hashlib.sha256(content.encode('utf-8')).hexdigest()
            candidates[digest] = (content, 'markdown', {'request_id': row.get('request_id'), 'role': row.get('role'), 'event_type': row.get('event_type')})
    if not candidates: return {'status':'missing'}
    if len(candidates) != 1: return {'status':'ambiguous', 'count':len(candidates)}
    digest, (value, format_name, source) = next(iter(candidates.items()))
    return {'status':'found', 'format':format_name, 'sha256':digest, 'value':value, 'source':source,
            'validation':'candidate_requires_runner_validation'}
