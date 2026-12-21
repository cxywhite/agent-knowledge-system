"""Local token measurements. No client sessions, HTTP payloads or prices."""
from datetime import date
from decimal import Decimal
import re

from agent_knowledge.storage.safeio import KBError, canonical, digest
from agent_knowledge.storage.store import Store
from agent_knowledge.usage.contract import identifier, require

SCHEMA = 'model-tokens/1'
CLIENTS = ('codex', 'codex-turn', 'dsh', 'dsh-step')
SOURCES = ('relay', 'relay-hour', *CLIENTS)
FIELDS = ('input', 'output', 'cache_read', 'cache_write', 'reasoning', 'total')
MAX_COUNT = 2**53 - 1


def check_day(day):
    try:
        require(type(day) is str and date.fromisoformat(day).isoformat() == day, 'invalid_day')
    except ValueError:
        raise KBError('invalid_day') from None
    return day


def fields(obj, required, optional=()):
    require(type(obj) is dict and set(required) <= obj.keys() <= set(required) | set(optional),
            'invalid_fields')


def count(n):
    require(type(n) is int and 0 <= n <= MAX_COUNT, 'invalid_count')
    return n


def check_model(model):
    require(type(model) is str and re.fullmatch(
        r'(?:unattributed|model-[0-9]{1,4}|(?:gpt-|deepseek-|o[134]-)[a-z0-9][a-z0-9._-]{0,47}|o[134])',
        model), 'invalid_model')
    return model


def distribution(report):
    """One dashboard window. Never add overlapping day/hour displays."""
    fields(report, ('first_label', 'last_label', 'trend', 'models'))
    require(report['trend'] in ('daily', 'hourly') and
            check_day(report['first_label']) <= check_day(report['last_label']), 'invalid_window')
    rows = report['models']
    require(type(rows) is list and 1 <= len(rows) <= 100, 'invalid_window')
    seen, groups = set(), []
    for row in rows:
        fields(row, ('model', 'requests', 'display'))
        model = check_model(row['model'])
        require(model not in seen and model != 'unattributed', 'invalid_model')
        seen.add(model)
        requests = count(row['requests'])
        text = row['display']
        require(type(text) is str and re.fullmatch(r'[0-9]{1,12}(?:[.][0-9]{1,3})?[KM]', text),
                'invalid_display')
        estimate = count(int(Decimal(text[:-1]) * (1000 if text[-1] == 'K' else 1000000)))
        groups.append(dict(row, approx_tokens=estimate,
                           approx_per_request=round(estimate / requests) if requests else None))
    total = sum(g['approx_tokens'] for g in groups)
    for g in groups:
        g['share_pct'] = round(100 * g['approx_tokens'] / total, 3) if total else None
    return dict(report, models=groups, approx_tokens=total, requests=sum(g['requests'] for g in groups),
                scope='displayed_models_only', timezone=None)


def _buckets(raw, source):
    if source in ('relay', 'relay-hour'):
        if type(raw) is dict and 'total' in raw:
            fields(raw, ('total', 'requests'))
            return {'basis': 'reported_total', 'total': count(raw['total']),
                    'requests': count(raw['requests'])}
        fields(raw, ('input', 'output', 'basis'), ('cache_read', 'cache_write', 'hit_rate_bp'))
        require(raw['basis'] in ('unknown', 'inclusive', 'exclusive'), 'invalid_basis')
        if 'hit_rate_bp' in raw:
            require(count(raw['hit_rate_bp']) <= 10000, 'invalid_count')
        return dict(raw)
    if source in ('dsh', 'dsh-step'):
        fields(raw, ('inputTokens', 'outputTokens'),
               ('totalTokens', 'cacheReadTokens', 'cacheWriteTokens', 'reasoningTokens'))
        names = ('inputTokens', 'outputTokens', 'cacheReadTokens', 'cacheWriteTokens',
                 'reasoningTokens', 'totalTokens')
        return dict({k: raw[name] for k, name in zip(FIELDS, names) if name in raw}, basis='exclusive')
    if source == 'codex-turn':
        fields(raw, ('input', 'output', 'cache_read', 'reasoning'), ('cache_write',))
        return dict(raw, basis='inclusive')
    # One completed Responses API usage object. Never ingest thread lifetime counters.
    fields(raw, ('input_tokens', 'output_tokens'), ('input_tokens_details', 'output_tokens_details', 'total_tokens'))
    values = dict(input=raw['input_tokens'], output=raw['output_tokens'], basis='inclusive')
    for section, key, column in [('input_tokens_details', 'cached_tokens', 'cache_read'),
                                 ('output_tokens_details', 'reasoning_tokens', 'reasoning')]:
        details = raw.get(section, {})
        fields(details, (), (key,))
        if key in details:
            values[column] = details[key]
    if 'total_tokens' in raw:
        values['total'] = raw['total_tokens']
    return values


def normalize(item):
    require(type(item) is dict and item.get('source') in SOURCES, 'invalid_source')
    source = item['source']
    relay = source in ('relay', 'relay-hour')
    required = ['source', 'day', 'model', 'usage', 'revision' if relay else 'attempt_id']
    if source == 'relay-hour':
        required.append('hour')
    fields(item, required)
    model = check_model(item['model'])
    day = check_day(item['day'])
    if relay:
        require(count(item['revision']) > 0, 'invalid_revision')
        if source == 'relay-hour':
            require(count(item['hour']) < 24, 'invalid_hour')
        key = digest(canonical([source, day, model, item.get('hour')]))
    else:
        key = digest(canonical([source, identifier(item['attempt_id'])]))
    record = {'source': source, 'model': model, 'day': day, 'key': key,
              'revision': item.get('revision', 1 if item['usage'] is None else 2)}
    if source == 'relay-hour':
        record['hour'] = item['hour']
    if item['usage'] is None:
        require(not relay, 'invalid_fields')
        return dict(record, usage=None)
    raw = _buckets(item['usage'], source)
    if raw['basis'] == 'reported_total':
        return dict(record, usage=raw)
    for k in FIELDS:
        if k in raw:
            count(raw[k])
    prompt, output = raw['input'], raw['output']
    require(raw.get('reasoning', 0) <= output, 'inconsistent_usage')
    caches = raw.get('cache_read', 0) + raw.get('cache_write', 0)
    if raw['basis'] == 'inclusive':
        require(caches <= prompt, 'inconsistent_usage')
        exact = prompt + output
    elif raw['basis'] == 'exclusive':
        minimum = prompt + caches + output
        if 'cache_read' in raw and 'cache_write' in raw:
            exact = minimum
        else:
            exact = raw.get('total')
            require(exact is None or exact >= minimum, 'inconsistent_usage')
    else:
        exact = None
    require('total' not in raw or raw['total'] == exact, 'inconsistent_usage')
    if exact is not None:
        raw['total'] = count(exact)
    return dict(record, usage=raw)


def _merge(index, row):
    revisions = index.setdefault(row['key'], {})
    old = revisions.get(row['revision'])
    if old is not None:
        require(old == row, 'usage_conflict')
        return False
    if row['source'] in CLIENTS and revisions:
        settled = revisions.get(2)
        if (settled and row['usage'] is None and settled['model'] == row['model']
                and settled['day'] == row['day']):
            return False  # A late start cannot reopen a settled measurement.
        pending = revisions.get(1)
        require(pending and pending['usage'] is None and row['revision'] == 2 and
                pending['model'] == row['model'] and pending['day'] == row['day'], 'usage_conflict')
    require(not revisions or row['revision'] > max(revisions), 'stale_revision')
    revisions[row['revision']] = row
    return True


def summarize(rows, day=None, source=None, hour=None):
    if day is not None:
        check_day(day)
    require(source is None or source in SOURCES, 'invalid_source')
    if hour is not None:
        require(source == 'relay-hour' and day and count(hour) < 24, 'invalid_hour')
    groups = {}
    for row in rows:
        if ((day and row['day'] != day) or (source and row['source'] != source)
                or (hour is not None and row.get('hour') != hour)):
            continue
        key = (row['source'], row['model'])
        groups.setdefault(key, []).append(row)
    result = []
    for (origin, model), items in sorted(groups.items()):
        samples = [item['usage'] for item in items if item['usage'] is not None]
        bases = {u['basis'] for u in samples}
        group = {'source': origin, 'model': model, 'records': len(items),
                 'days': len({r['day'] for r in items}), 'missing_usage': len(items) - len(samples),
                 'basis': next(iter(bases)) if len(bases) == 1 else 'mixed' if bases else 'unknown'}
        for field in (*FIELDS, 'requests'):
            present = [u[field] for u in samples if field in u]
            group[field] = sum(present) if len(present) == len(items) else None
        if len(bases) != 1:
            group['input'] = None
        if origin in ('codex', 'dsh'):
            group['requests'] = len(items)
        if origin == 'dsh-step':
            group['steps'] = len(items)
        if origin == 'codex-turn':
            group['turns'] = len(items)
        if origin == 'relay-hour':
            group['hours_reported'] = len(items)
        if group['total'] is not None and group['output'] is not None:
            group['input_including_cache'] = group['total'] - group['output']
        group['known_totals'] = sum('total' in u for u in samples)
        if group['total'] is None and group['known_totals']:
            group['partial_total'] = sum(u['total'] for u in samples if 'total' in u)
        if origin in ('relay', 'relay-hour') and len(samples) == 1 and 'hit_rate_bp' in samples[0]:
            group['hit_rate_bp'] = samples[0]['hit_rate_bp']
        result.append(group)
    return {'state': 'observed' if result else 'no_data', 'day': day, 'hour': hour, 'groups': result}


class TokenMeter:
    """Single local owner. A batch commits once, replay preserves prior versions."""
    @classmethod
    def create(cls, root):
        store = Store.create(root, project='model-tokens', byte_limit=64 * 1024 * 1024, file_limit=16384)
        with store.locked():
            store.append({'type': SCHEMA, 'rows': []})
        return cls(root)

    def __init__(self, root):
        self.store = Store(root)

    def _index(self):
        snap = self.store.snapshot()
        require(not snap['incomplete'] and snap['events'], 'ledger_incomplete')
        self.store._verify_dependencies(full=True)
        index = {}
        for position, event in enumerate(snap['events']):
            payload = event['event']
            require(payload.get('type') == SCHEMA and type(payload.get('rows')) is list and
                    bool(payload['rows']) == bool(position), 'ledger_integrity')
            for row in payload['rows']:
                require(_merge(index, row), 'ledger_integrity')
        return index

    def record(self, items, *, complete_day=False):
        require(type(items) is list and 1 <= len(items) <= 500, 'invalid_batch')
        rows = [normalize(item) for item in items]
        with self.store.locked():
            index = self._index()
            if complete_day:
                day = rows[0]['day']
                revision = rows[0]['revision']
                keys = {row['key'] for row in rows}
                require(len(keys) == len(rows) and all(
                    row['source'] == 'relay' and row['day'] == day and
                    row['revision'] == revision for row in rows), 'invalid_day_table')
                for key, versions in index.items():
                    latest = versions[max(versions)]
                    if latest['source'] == 'relay' and latest['day'] == day:
                        require(key in keys, 'omitted_existing_model')
                        require(latest['revision'] <= revision, 'stale_revision')
            added = [row for row in rows if _merge(index, row)]
            if added:
                self.store.append({'type': SCHEMA, 'rows': added})
            return {'added': len(added), 'replayed': len(rows) - len(added)}

    def summary(self, day=None, source=None, hour=None):
        with self.store.locked():
            index = self._index()
        return summarize((v[max(v)] for v in index.values()), day, source, hour)

    def lookup_many(self, source, attempt_ids):
        require(source in CLIENTS, 'invalid_source')
        keys = [digest(canonical([source, identifier(i)])) for i in attempt_ids]
        with self.store.locked():
            index = self._index()
        results = []
        for key in keys:
            versions = index.get(key, {})
            if not versions:
                results.append({'state': 'not_recorded'})
                continue
            row = versions[max(versions)]
            results.append({'state': 'missing_usage' if row['usage'] is None else 'recorded',
                            'day': row['day'], 'model': row['model'], 'usage': row['usage']})
        return results

    def lookup(self, source, attempt_id):
        return self.lookup_many(source, [attempt_id])[0]
