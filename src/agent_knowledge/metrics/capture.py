"""Counter-only adapters for local, opt-in measurement. No log or browser access."""
from datetime import datetime, timezone
from decimal import Decimal
import re
from uuid import UUID, uuid5

from agent_knowledge.storage.safeio import canonical, digest
from agent_knowledge.storage.store import Store
from agent_knowledge.metrics.meter import check_day, check_model, count, fields, normalize
from agent_knowledge.usage.contract import identifier, require


def step_id(run_id, turn, step):
    """The owner generates one local UUID per run and keeps it across replay."""
    return str(uuid5(UUID(identifier(run_id)), f'dsh-step/{count(turn)}/{count(step)}'))


def capture_item(item):
    """Accept a projection from a trusted caller, never the full client stream."""
    fields(item, ('day', 'model', 'event'), ('run_id', 'attempt_id'))
    event = item['event']
    require(type(event) is dict, 'invalid_event')
    if event.get('type') == 'status':
        fields(item, ('day', 'model', 'run_id', 'event'))
        fields(event, ('type', 'phase', 'turn', 'step'), ('usage',))
        require(event['phase'] in ('step_start', 'step_end'), 'invalid_phase')
        require(event['phase'] == 'step_end' or 'usage' not in event, 'invalid_phase')
        key = step_id(item['run_id'], event['turn'], event['step'])
        source = 'dsh-step'
    else:
        fields(item, ('day', 'model', 'attempt_id', 'event'))
        fields(event, ('type',), ('usage',))
        require(event['type'] in ('response.created', 'response.completed',
                                  'response.incomplete', 'response.failed'), 'invalid_phase')
        require(event['type'] != 'response.created' or 'usage' not in event, 'invalid_phase')
        key = identifier(item['attempt_id'])
        source = 'codex'
    result = dict(source=source, day=item['day'], model=item['model'],
                  attempt_id=key, usage=event.get('usage'))
    normalize(result)
    return result


def capture(items):
    require(type(items) is list and 1 <= len(items) <= 500, 'invalid_batch')
    return [capture_item(item) for item in items]


def on_dsh_status(event, *, day, model, run_id):
    """Local callback. Read only the status and step counters, never text or tool data."""
    if event.get('type') != 'status' or event.get('phase') not in ('step_start', 'step_end'):
        return None
    status = {k: event[k] for k in ('type', 'phase', 'turn', 'step', 'usage') if k in event}
    return capture_item(dict(day=day, model=model, run_id=run_id, event=status))


def on_response(event, *, day, model, attempt_id):
    """Responses event callback. The caller pins a model and a stable attempt UUID."""
    phase = event.get('type')
    if phase not in ('response.created', 'response.completed', 'response.failed', 'response.incomplete'):
        return None
    body = event.get('response')
    require(type(body) is dict, 'invalid_event')
    require(body.get('model', model) == model, 'model_mismatch')
    projected = {'type': phase}
    if body.get('usage') is not None:
        projected['usage'] = body['usage']
    return capture_item(dict(day=day, model=model, attempt_id=attempt_id, event=projected))


def _integer(value):
    require(re.fullmatch(r'(?:0|[1-9][0-9]{0,15}|[1-9][0-9]{0,2}(?:,[0-9]{3}){1,5})',
                         value), 'invalid_integer')
    return count(int(value.replace(',', '')))


def model_table(text):
    """Selected model, requests, tokens columns only. No raw detail exports."""
    lines = text.strip().splitlines()
    require(1 <= len(lines) <= 100, 'invalid_table')
    models = {}
    approximate = False
    for line in lines:
        cells = line.split()
        require(len(cells) == 3, 'invalid_columns')
        model = check_model(cells[0])
        require(model not in models and model != 'unattributed', 'invalid_model')
        requests = _integer(cells[1])
        display = cells[2]
        if re.fullmatch(r'[0-9]{1,12}(?:[.][0-9]{1,3})?[KMB]', display):
            approximate = True
            scale = {'K': 1000, 'M': 1000000, 'B': 1000000000}[display[-1]]
            tokens = count(int(Decimal(display[:-1]) * scale))
        else:
            tokens = _integer(display)
        require(requests or not tokens, 'inconsistent_usage')
        models[model] = dict(model=model, requests=requests, tokens=tokens,
                             display=display.replace(',', ''))
    total = count(sum(g['tokens'] for g in models.values()))
    for row in models.values():
        row['share_pct'] = round(100 * row['tokens'] / total, 3) if total else None
    return {'precision': 'display_only' if approximate else 'integer',
            'requests': count(sum(g['requests'] for g in models.values())),
            'tokens': total,
            'models': [models[m] for m in sorted(models)]}


def daily_table(table, day, revision, requests, tokens):
    require(table['precision'] == 'integer', 'rounded_display')
    require(count(revision) > 0, 'invalid_revision')
    require((count(requests), count(tokens)) == (table['requests'], table['tokens']),
            'control_totals_mismatch')
    return [dict(source='relay', day=check_day(day), model=row['model'], revision=revision,
                 usage=dict(requests=row['requests'], total=row['tokens']))
            for row in table['models']]


def compare(groups, client_source='codex'):
    """Compare separately measured daily counts. Never fill gaps from another source."""
    require(client_source in ('codex', 'codex-turn'), 'invalid_source')
    pairs = {}
    for group in groups:
        if group['source'] in (client_source, 'relay'):
            pairs.setdefault(group['model'], {})[group['source']] = group
    result = []
    for model, pair in sorted(pairs.items()):
        client, relay = pair.get(client_source, {}), pair.get('relay', {})
        row = dict(model=model, missing_usage=client.get('missing_usage'))
        for field in ('requests', 'total'):
            a, b = client.get(field), relay.get(field)
            row[field] = dict(codex=a, relay=b, relay_minus_codex=(
                b - a if a is not None and b is not None else None))
        metrics = ('requests', 'total')
        if client_source == 'codex-turn':
            row['turns'] = client.get('turns')
            row['comparison'] = 'tokens_only'
            metrics = ('total',)
        deltas = [row[f]['relay_minus_codex'] for f in metrics]
        if model == 'unattributed' or None in deltas:
            row['state'] = 'insufficient_data'
        elif any(deltas):
            row['state'] = 'different'
        else:
            row['state'] = 'equal_counts'
        result.append(row)
    return result


class DisplayHistory:
    """Independent, bounded observation log. A repeated display is a replay."""
    SCHEMA = 'model-display/1'

    @classmethod
    def create(cls, root):
        store = Store.create(root, project='model-display', byte_limit=32 * 1024 * 1024,
                             file_limit=16384)
        with store.locked():
            store.append({'type': cls.SCHEMA})

    def __init__(self, root):
        self.store = Store(root)

    def _entries(self):
        snap = self.store.snapshot()
        require(not snap['incomplete'] and snap['events'], 'ledger_incomplete')
        self.store._verify_dependencies(full=True)
        entries = []
        for i, event in enumerate(snap['events']):
            row = event['event']
            require(row.get('type') == self.SCHEMA, 'ledger_integrity')
            if i:
                require(digest(canonical(row['window'])) == row['key'], 'ledger_integrity')
                entries.append(dict(number=i, saved_utc=row['saved_utc'], **row['window']))
        return entries

    def observe(self, text, first, last, trend):
        require(check_day(first) <= check_day(last) and trend in ('daily', 'hourly'),
                'invalid_window')
        window = dict(first_label=first, last_label=last, trend=trend, table=model_table(text))
        key = digest(canonical(window))
        with self.store.locked():
            entries = self._entries()
            for entry in reversed(entries):
                if all(entry[k] == v for k, v in window.items()):
                    return dict(state='replayed', number=entry['number'])
            self.store.append(dict(type=self.SCHEMA, window=window, key=key,
                                   saved_utc=datetime.now(timezone.utc).isoformat()))
            return dict(state='saved', number=len(entries) + 1)

    def recent(self, limit):
        require(1 <= count(limit) <= 20, 'invalid_limit')
        with self.store.locked():
            return self._entries()[-limit:][::-1]
