"""Offline bridge candidate. No I/O, launcher, task control or self-reported usage."""
from uuid import UUID, uuid5

SCHEMA = 'dsh-step-counters/1'
NAMES = ('inputTokens', 'outputTokens', 'cacheReadTokens', 'cacheWriteTokens',
         'reasoningTokens', 'totalTokens')


def _valid(value):
    return type(value) is int and 0 <= value < 2**53


def _check(condition):
    if not condition:
        raise ValueError('invalid_worker_counters')


def _usage(data):
    if data is None:
        return None
    _check(type(data) is dict and set(NAMES[:2]) <= data.keys() <= set(NAMES))
    _check(all(_valid(v) for v in data.values()))
    _check(data.get('reasoningTokens', 0) <= data['outputTokens'])
    minimum = sum(data.get(k, 0) for k in NAMES[:4])
    if 'totalTokens' in data:
        _check(data['totalTokens'] >= minimum)
        if 'cacheReadTokens' in data and 'cacheWriteTokens' in data:
            _check(data['totalTokens'] == minimum)
    return dict(data)


class CountedReply(tuple):
    """Keep (session, answer) unpacking intact even with an older engine."""
    def __new__(cls, session, answer, receipt):
        reply = super().__new__(cls, (session, answer))
        reply.usage_receipt = receipt
        return reply


class WorkerCounters:
    """Optional one-operation observer for a trusted receiver's parsed DSH events."""
    def __init__(self):
        self._steps = {}
        self._pending = set()
        self._invalid = False

    def observe(self, event):
        if self._invalid or type(event) is not dict or event.get('type') != 'status':
            return
        phase = event.get('phase')
        if phase in ('turn_start', 'turn_end'):
            return
        try:
            _check(phase in ('step_start', 'step_end') and not event.get('truncated'))
            key = (event.get('turn'), event.get('step'))
            _check(all(_valid(k) for k in key))
            if phase == 'step_start':
                _check(key not in self._steps and len(self._steps) < 500 and 'usage' not in event)
                self._steps[key] = None
                self._pending.add(key)
            else:
                _check(key in self._pending)
                self._steps[key] = _usage(event.get('usage'))
                self._pending.remove(key)
        except (ValueError, TypeError):
            self._invalid = True

    def receipt(self):
        if self._invalid or not self._steps:
            return dict(schema=SCHEMA, state='unavailable', steps=[])
        steps = [dict(turn=t, step=s, usage=dict(u) if u is not None else None)
                 for (t, s), u in self._steps.items()]
        return dict(schema=SCHEMA, state='observed', steps=steps)

    def reply(self, session, answer):
        # A bad observation must not change the business result.
        try:
            return CountedReply(session, answer, self.receipt())
        except Exception:
            return session, answer


def settle(meter, receipt, *, pair_namespace, operation, day, model='unattributed', inspect_only=False):
    """Windows side only. Binding comes from verified transport, never an Agent answer."""
    from agent_knowledge.metrics.capture import step_id
    from agent_knowledge.metrics.meter import check_day, check_model, count, fields, normalize, summarize
    from agent_knowledge.usage.contract import identifier, require

    fields(receipt, ('schema', 'state', 'steps'))
    require(receipt['schema'] == SCHEMA and receipt['state'] in ('observed', 'unavailable'),
            'invalid_receipt')
    steps = receipt['steps']
    require(type(steps) is list and len(steps) <= 500, 'invalid_receipt')
    if receipt['state'] == 'unavailable':
        require(not steps, 'invalid_receipt')
        return dict(state='unavailable', commit=None)
    require(steps, 'invalid_receipt')
    series = str(uuid5(UUID(identifier(pair_namespace)), 'operation/' + identifier(operation)))
    items, seen = [], set()
    for entry in steps:
        fields(entry, ('turn', 'step', 'usage'))
        key = step_id(series, count(entry['turn']), count(entry['step']))
        require(key not in seen, 'duplicate_step')
        seen.add(key)
        items.append(dict(source='dsh-step', attempt_id=key, usage=entry['usage'],
                          day=check_day(day), model=check_model(model)))
    normalized = [normalize(item) for item in items]
    group, = summarize(normalized)['groups']
    state = 'partial' if group['total'] is None else 'counted'
    if inspect_only:
        prior = meter.lookup_many('dsh-step', (item['attempt_id'] for item in items))
        missing = 0
        for old, row in zip(prior, normalized):
            if old['state'] == 'not_recorded':
                missing += 1
                continue
            require(old['model'] == row['model'] and old['day'] == row['day'], 'usage_conflict')
            if old['usage'] is None and row['usage'] is not None:
                missing += 1
            elif row['usage'] is not None:
                require(old['usage'] == row['usage'], 'usage_conflict')
        return dict(state='not_settled' if missing else state, missing_rows=missing, commit=None)
    return dict(state=state, receipt_counts=group, commit=meter.record(items))
