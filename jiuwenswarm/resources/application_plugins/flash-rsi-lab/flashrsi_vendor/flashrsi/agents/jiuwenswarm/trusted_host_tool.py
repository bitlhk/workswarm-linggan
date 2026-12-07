"""Bounded host callback for the JiuwenSwarm judge evidence reader."""
from .evidence_reader import EvidenceReadError


class ToolRequestError(ValueError):
    pass


class TrustedEvidenceHostTool:
    name = 'read_task_evidence'
    definition = {
        'name': name,
        'description': 'Read frozen task report or evaluation standard.',
        'input_schema': {'type':'object', 'properties':{'kind':{'type':'string',
            'enum':['report','rubric']}}, 'required':['kind'], 'additionalProperties':False},
    }

    def __init__(self, reader, *, request_id):
        if not isinstance(request_id, str) or not request_id:
            raise ToolRequestError('request identity required')
        self.reader = reader
        # Instance-local schema: only explicitly hash-bound files are exposed.
        from copy import deepcopy
        self.definition = deepcopy(type(self).definition)
        self.definition['input_schema']['properties']['kind']['enum'] = sorted(reader._expected)
        self.request_id = request_id
        self._session_id = None
        self._call_ids = set()
        self._reads = []

    async def invoke(self, event):
        payload = event.get('payload') if isinstance(event, dict) else None
        if (not isinstance(event, dict) or event.get('type') != 'event'
                or event.get('event_type') != 'host_tool.requested'
                or event.get('request_id') != self.request_id
                or not isinstance(event.get('session_id'), str) or not event['session_id']
                or not isinstance(payload, dict) or payload.get('name') != self.name
                or not isinstance(payload.get('call_id'), str) or not payload['call_id']
                or payload['call_id'] in self._call_ids
                or (self._session_id is not None and self._session_id != event['session_id'])):
            raise ToolRequestError('untrusted host tool request')
        self._session_id = event['session_id']
        self._call_ids.add(payload['call_id'])
        try:
            result = self.reader.read(payload.get('arguments'))
        except EvidenceReadError:
            raise ToolRequestError('evidence unavailable') from None
        self._reads.append({'kind':result['kind'], 'sha256':result['sha256'],
                            'request_id':self.request_id, 'session_id':event['session_id'],
                            'call_id':payload['call_id']})
        return result

    def receipt(self):
        return {'complete': self.reader.complete(), 'reads': [dict(x) for x in self._reads]}
