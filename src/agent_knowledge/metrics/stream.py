"""Opt-in live usage projections. No process launch, session files or network."""
import json
import re
from uuid import UUID, uuid5

from agent_knowledge.storage.safeio import KBError
from agent_knowledge.metrics.capture import on_dsh_status
from agent_knowledge.metrics.meter import check_day, check_model, count, fields, normalize, summarize
from agent_knowledge.usage.contract import identifier, require

CLI = {'input_tokens': 'input', 'cached_input_tokens': 'cache_read',
       'cache_write_input_tokens': 'cache_write', 'output_tokens': 'output',
       'reasoning_output_tokens': 'reasoning'}
APP = {'inputTokens': 'input', 'cachedInputTokens': 'cache_read',
       'cacheWriteInputTokens': 'cache_write', 'outputTokens': 'output',
       'reasoningOutputTokens': 'reasoning'}


def turn_id(series, number):
    require(1 <= count(number) <= 10000, 'invalid_turn')
    return str(uuid5(UUID(identifier(series)), f'codex-turn/{number}'))


def counters(raw, names):
    optional = 'cache_write_input_tokens' if names is CLI else 'cacheWriteInputTokens'
    fields(raw, set(names) - {optional}, (optional, 'totalTokens') if names is APP else (optional,))
    values = {name: count(raw[k]) for k, name in names.items() if k in raw}
    if 'totalTokens' in raw:
        require(count(raw['totalTokens']) == values['input'] + values['output'], 'inconsistent_usage')
    require(values['reasoning'] <= values['output'] and
            values['cache_read'] + values.get('cache_write', 0) <= values['input'],
            'inconsistent_usage')
    return values


def delta(current, previous):
    if previous:
        require(current.keys() == previous.keys(), 'counter_schema_changed')
    diff = {k: v - previous.get(k, 0) for k, v in current.items()}
    require(all(v >= 0 for v in diff.values()), 'counter_regression')
    return diff


class CodexTurn:
    """One local series per newly observed thread, consecutive local ordinals."""
    def __init__(self, meter, *, series, number, day, model, fresh):
        key = turn_id(series, number)
        require(type(fresh) is bool and fresh == (number == 1), 'baseline_required')
        self.item = dict(source='codex-turn', day=check_day(day), model=check_model(model),
                         attempt_id=key, usage=None)
        self.previous = {}
        self.latest = None
        if number > 1:
            history = meter.lookup_many('codex-turn',
                                        (turn_id(series, n) for n in range(1, number)))
            for row in history:
                require(row['state'] == 'recorded', 'baseline_gap')
                require(row['day'] <= day, 'invalid_day')
                usage = row['usage']
                keys = set(usage) - {'total', 'basis'}
                require(not self.previous or keys == self.previous.keys(), 'counter_schema_changed')
                for k in keys:
                    self.previous[k] = count(self.previous.get(k, 0) + usage[k])

    def update(self, totals):
        if not any(totals.values()):
            return  # CLI defaults to all zeros when no usage was reported.
        delta(totals, self.latest or self.previous)
        self.latest = totals

    def finish(self, completed):
        if completed and self.latest:
            usage = delta(self.latest, self.previous)
            if any(usage.values()):
                result = dict(self.item, usage=usage)
                normalize(result)
                return result
        return dict(self.item)


class AppTurn:
    """Bind on the client side. Route exactly one thread/turn; never persist its IDs."""
    def __init__(self, turn, thread_id, turn_id):
        require(all(type(v) is str and v for v in (thread_id, turn_id)), 'invalid_binding')
        self.turn, self._binding = turn, (thread_id, turn_id)
        self._closed = False
        self._invalid = False

    def notify(self, event):
        require(not self._closed and not self._invalid, 'turn_closed')
        if event.get('method') != 'thread/tokenUsage/updated':
            return False
        params = event.get('params')
        require(type(params) is dict, 'invalid_event')
        if (params.get('threadId'), params.get('turnId')) != self._binding:
            return False
        self._invalid = True
        usage = params.get('tokenUsage')
        require(type(usage) is dict, 'invalid_event')
        self.turn.update(counters(usage.get('total'), APP))
        self._invalid = False
        return True

    def finish(self, *, completed):
        require(not self._closed and type(completed) is bool, 'turn_closed')
        self._closed = True
        return self.turn.finish(completed and not self._invalid)


def _events(stream):
    """Only live JSONL from one invocation. Drop text/tool frames at the boundary."""
    def unique(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs), 'duplicate_field')
        return obj

    for _ in range(100000):
        line = stream.readline(1048577)
        if not line:
            return
        require(len(line) <= 1048576, 'event_too_large')
        if not line.strip():
            continue
        # Native clients emit the discriminator first. Do not decode content,
        # tool output, session metadata or error messages from their frames.
        match = re.match(rb'\s*\{\s*"type"\s*:\s*"([a-z._]+)"\s*[,}]',
                         line.removeprefix(b'\xef\xbb\xbf'))
        require(match is not None, 'invalid_stream')
        name = match[1].decode('ascii')
        if name not in ('status', 'turn.completed'):
            yield {'type': name}
            continue
        try:
            event = json.loads(line.decode('utf-8-sig'), object_pairs_hook=unique)
        except (ValueError, RecursionError):
            raise KBError('invalid_stream') from None
        require(type(event) is dict and event.get('type') == name, 'invalid_event')
        yield event
    raise KBError('stream_limit')


def _codex(events, turn):
    thread_seen = started = closed = completed = False
    for event in events:
        kind = event['type']
        if kind == 'thread.started':
            require(not started and not thread_seen, 'multiple_threads')
            thread_seen = True
        elif kind == 'turn.started':
            require(not started and not closed, 'multiple_turns')
            started = True
        elif kind in ('turn.completed', 'turn.failed'):
            require(started and not closed, 'invalid_sequence')
            closed = True
            completed = kind == 'turn.completed'
            if completed and event.get('usage') is not None:
                turn.update(counters(event['usage'], CLI))
        elif kind not in ('item.started', 'item.updated', 'item.completed', 'error'):
            raise KBError('unsupported_event')
    require(started, 'no_measurements')
    return [turn.finish(completed)]


def _dsh(events, *, series, day, model):
    rows = {}
    open_steps = set()
    session_seen = finished = False
    for event in events:
        kind = event['type']
        require(not finished, 'multiple_runs')
        if kind == 'session':
            require(not session_seen and not rows, 'multiple_runs')
            session_seen = True
            continue
        if kind == 'final':
            finished = True
            continue
        if kind in ('text', 'thinking', 'tool_call', 'tool_result'):
            continue
        require(kind == 'status', 'unsupported_event')
        if event.get('phase') in ('turn_start', 'turn_end'):
            continue
        item = on_dsh_status(event, day=day, model=model, run_id=series)
        require(item is not None, 'invalid_phase')
        key = item['attempt_id']
        if event['phase'] == 'step_start':
            require(key not in rows, 'invalid_sequence')
            open_steps.add(key)
        else:
            require(key in open_steps, 'invalid_sequence')
            open_steps.remove(key)
        rows[key] = item
        require(len(rows) <= 500, 'batch_limit')
    require(rows, 'no_measurements')
    return list(rows.values())


def consume(meter, stream, *, client, series, day, model, number=None, fresh=False, commit=False):
    """One bounded batch per CLI invocation, committed only after complete validation."""
    identifier(series)
    check_day(day)
    check_model(model)
    if client == 'codex':
        turn = CodexTurn(meter, series=series, number=number, day=day, model=model, fresh=fresh)
        rows = _codex(_events(stream), turn)
    else:
        require(client == 'dsh' and number is None and not fresh, 'invalid_arguments')
        rows = _dsh(_events(stream), series=series, day=day, model=model)
    result = summarize([normalize(item) for item in rows], day)
    result['state'] = ('partial' if any(r['known_totals'] < r['records'] for r in result['groups'])
                       else 'counted')
    result['commit'] = meter.record(rows) if commit else None
    return result
