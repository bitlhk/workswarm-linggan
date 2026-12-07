"""Read completed local WorkSwarm turns without claiming full task replay."""
from __future__ import annotations

from typing import Any


def task_turns(session_id: str, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from jiuwenswarm.server.runtime.session.session_history import project_completed_session_prefix

    turns = []
    prefix = project_completed_session_prefix(session_id, records, allow_gaps=True)
    if prefix is None:
        return turns
    groups: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    for index, row in enumerate(records):
        if isinstance(row, dict) and row.get('request_id'):
            groups.setdefault(str(row['request_id']), []).append((index, row))
    for request_id in prefix.completed_request_ids:
        group = groups[request_id]
        boundary_ordinal, boundary = group[-1]
        if boundary.get('status') != 'success':
            continue
        matching = [(index, row) for index, row in group
                    if row.get('role') in ('user', 'human') and not row.get('is_goal_objective_message')]
        if len(matching) != 1:
            continue
        ordinal, user = matching[0]
        prompt = user.get('content')
        if not isinstance(prompt, str) or not prompt.strip():
            continue
        answers = [row['content'] for index, row in group
                   if ordinal < index < boundary_ordinal and row.get('event_type') == 'chat.final' and isinstance(row.get('content'), str)
                   and row['content'].strip()]
        if not answers:
            continue
        model_names = {row['model'].strip() for _index, row in group
                       if row.get('event_type') == 'chat.usage_summary'
                       and isinstance(row.get('model'), str) and row['model'].strip()}
        execution_model = {'name': next(iter(model_names)), 'source': 'request_usage_summary'} if len(model_names) == 1 else {
            'name': None, 'source': 'ambiguous' if model_names else 'missing'}
        turns.append({'request_id': request_id, 'prompt': prompt,
                      'answer_excerpt': answers[-1][:500],
                      'execution_model': execution_model,
                      'completed_at': boundary['timestamp'],
                      'has_prior_context': any(isinstance(row, dict) and row.get('role') in ('user', 'human')
                                               for row in records[:ordinal])})
    return turns


def list_sessions() -> list[dict[str, Any]]:
    from jiuwenswarm.server.runtime.session.session_metadata import get_all_sessions_metadata

    rows, _ = get_all_sessions_metadata(limit=100, offset=0)
    return [{'session_id': row.get('session_id'), 'title': row.get('title') or '未命名会话',
             'last_message_at': row.get('last_message_at')}
            for row in rows if isinstance(row, dict) and isinstance(row.get('session_id'), str)]


def get_turns(session_id: str) -> list[dict[str, Any]]:
    return task_turns(session_id, session_records(session_id))


def session_records(session_id: str) -> list[dict[str, Any]]:
    from jiuwenswarm.server.runtime.session.lifecycle import guard, resolve_session, validate_id
    from jiuwenswarm.server.runtime.session.session_history import load_history_records
    from jiuwenswarm.common.utils import get_agent_sessions_dir
    from flash_lab_models import LabError

    if not isinstance(session_id, str) or not session_id:
        raise LabError('TASK_REQUIRED', '请选择本机会话')
    try:
        validate_id(session_id)
        guard(session_id)
        path = resolve_session(session_id)
        if path.parent.resolve() != get_agent_sessions_dir().resolve():
            raise ValueError('not an active session')
        records = load_history_records(session_id)
    except Exception as exc:
        raise LabError('TASK_NOT_FOUND', '会话不可用或已归档') from exc
    return records
