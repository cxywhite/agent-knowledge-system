"""Bounded local adaptive side ledger; exclusive commits, retained history."""
from contextlib import contextmanager
import copy
import json
import math
from pathlib import Path
import re
import threading

from agent_knowledge.storage.safeio import canonical, check_local, digest, read_bytes
from agent_knowledge.storage.store import Store
from agent_knowledge.usage.contract import identifier, require, sha

SCHEMA = 'adaptive-operation-ledger/1'
MAX_RECORDS = 4096
MAX_PAYLOAD = 4 * 1024 * 1024
BASE_FILES = {'identity.json', 'policy.json', 'ready.json', 'writer.lock'}
PATTERNS = {'objects': r'[0-9a-f]{64}-[0-9a-f]{24}\.bin',
            'manifests': r'[0-9]{12}-[0-9a-f]{32}\.json',
            'commits': r'[0-9]{12}-[0-9a-f]{32}\.json'}


def _payload(value, limit):
    require(type(value) is dict, 'invalid_payload')
    pending, count, strings = [(value, 0)], 0, 0
    while pending:
        item, depth = pending.pop(); count += 1
        require(depth <= 32 and count <= 300000, 'size_limit')
        if type(item) is dict:
            require(len(item) <= 10000 and all(type(k) is str for k in item), 'invalid_payload')
            for key, child in item.items():
                pending.extend(((key, depth + 1), (child, depth + 1)))
        elif type(item) is list:
            require(len(item) <= 10000, 'size_limit')
            pending.extend((child, depth + 1) for child in item)
        elif type(item) is str:
            strings += len(item.encode('utf-8')); require(strings <= limit, 'size_limit')
        elif type(item) is int:
            require(item.bit_length() <= 64, 'invalid_payload')
        elif type(item) is float:
            require(math.isfinite(item), 'invalid_payload')
        else:
            require(item is None or type(item) is bool, 'invalid_payload')
    data = canonical(value); require(len(data) <= limit, 'size_limit')
    return json.loads(data)


class AdaptiveLedger:
    @classmethod
    def create(cls, root, knowledge_store_id, node_id, *, purpose='maintenance', owner='owner',
               max_records=MAX_RECORDS, max_payload_bytes=MAX_PAYLOAD):
        identifier(knowledge_store_id); identifier(node_id)
        require(purpose in {'maintenance', 'observer'}, 'invalid_purpose')
        require(type(max_records) is int and 1 <= max_records <= MAX_RECORDS, 'invalid_budget')
        require(type(max_payload_bytes) is int and 1024 <= max_payload_bytes <= MAX_PAYLOAD,
                'invalid_budget')
        store = Store.create(Path(root), owner=owner, project='adaptive',
                             byte_limit=128 * 1024 * 1024, file_limit=max(20, 3 * (max_records + 1) + 7))
        with store.locked():
            store.append({'type': 'adaptive_init', 'schema': SCHEMA,
                'knowledge_store_id': knowledge_store_id, 'node_id': node_id,
                'purpose': purpose, 'owner': owner, 'max_records': max_records,
                'max_payload_bytes': max_payload_bytes})
        return cls(root, knowledge_store_id, node_id, purpose=purpose)

    def __init__(self, root, knowledge_store_id, node_id, *, purpose='maintenance'):
        self.store = Store(Path(root))
        self.root = self.store.root
        self.knowledge_store_id = identifier(knowledge_store_id)
        self.node_id = identifier(node_id)
        require(purpose in {'maintenance', 'observer'}, 'invalid_purpose')
        self.purpose = purpose
        self._owner = None
        self._records = None
        self._manifest = None
        self._base = {name: digest(read_bytes(self.root, name, 65536))
                      for name in BASE_FILES - {'writer.lock'}}
        with self.locked():
            pass

    @property
    def manifest(self):
        return copy.deepcopy(self._manifest)

    @contextmanager
    def locked(self):
        with self.store.locked():
            self._owner = threading.get_ident()
            try:
                self._read()
                yield self
            finally:
                self._owner = None
                self._records = None

    def _held(self):
        require(self.store._held and self._owner == threading.get_ident(), 'writer_lock_required')

    def _read(self):
        self._held()
        require(all(digest(read_bytes(self.root, name, 65536)) == value
                    for name, value in self._base.items()), 'ledger_integrity')
        snap = self.store.snapshot()
        require(not snap['incomplete'], 'ledger_incomplete')
        self.store._verify_dependencies(full=True)
        allowed = set(BASE_FILES) | set(self.store._dependencies) | {
            'commits/' + name for name in self.store._files}
        found, total = set(), 0
        for path in self.root.iterdir():
            check_local(path)
            if path.name in BASE_FILES:
                require(path.is_file(), 'ledger_integrity')
                if path.name == 'writer.lock':
                    require(path.stat().st_size == 1, 'ledger_integrity')
                found.add(path.name); total += path.stat().st_size
                continue
            require(path.name in PATTERNS and path.is_dir(), 'ledger_incomplete')
            for child in path.iterdir():
                check_local(child)
                require(child.is_file() and re.fullmatch(PATTERNS[path.name], child.name),
                        'ledger_incomplete')
                found.add(path.name + '/' + child.name); total += child.stat().st_size
                require(len(found) <= 3 * (MAX_RECORDS + 1) + 4 and total <= 128 * 1024 * 1024,
                        'budget_exceeded')
        require(found == allowed, 'ledger_incomplete')
        events = []
        for row in snap['events']:
            require(row['event'].get('_objects') == {}, 'ledger_integrity')
            events.append({k: v for k, v in row['event'].items() if k != '_objects'})
        require(events and len(events) <= MAX_RECORDS + 1, 'ledger_integrity')
        init = events[0]
        require(set(init) == {'type', 'schema', 'knowledge_store_id', 'node_id', 'purpose',
                             'owner', 'max_records', 'max_payload_bytes'}, 'ledger_integrity')
        require(init['type'] == 'adaptive_init' and init['schema'] == SCHEMA
                and init['knowledge_store_id'] == self.knowledge_store_id
                and init['node_id'] == self.node_id and init['purpose'] == self.purpose
                and init['owner'] == self.store.initial_policy['owner'], 'store_binding')
        require(type(init['max_records']) is int and 1 <= init['max_records'] <= MAX_RECORDS
                and type(init['max_payload_bytes']) is int
                and 1024 <= init['max_payload_bytes'] <= MAX_PAYLOAD, 'ledger_integrity')
        require(len(events) - 1 <= init['max_records'], 'budget_exceeded')
        records = {}
        for event in events[1:]:
            require(set(event) == {'type', 'schema', 'record'} and event['type'] == 'adaptive_operation'
                    and event['schema'] == SCHEMA, 'ledger_integrity')
            record = event['record']
            require(type(record) is dict and set(record) == {'kind', 'operation_id', 'fingerprint', 'payload'},
                    'ledger_integrity')
            require(type(record['kind']) is str and re.fullmatch(r'[a-z][a-z_]{0,47}', record['kind']),
                    'ledger_integrity')
            ident = identifier(record['operation_id']); sha(record['fingerprint'])
            _payload(record['payload'], init['max_payload_bytes'])
            require(ident not in records, 'ledger_integrity')
            records[ident] = record
        self._manifest, self._records = init, records

    def records(self):
        self._held()
        return copy.deepcopy(list(self._records.values()))

    def get(self, operation_id):
        self._held(); identifier(operation_id)
        return copy.deepcopy(self._records.get(operation_id))

    def append(self, kind, operation_id, fingerprint, payload):
        self._held()
        require(type(kind) is str and re.fullmatch(r'[a-z][a-z_]{0,47}', kind), 'invalid_kind')
        identifier(operation_id); sha(fingerprint)
        self._read()
        record = {'kind': kind, 'operation_id': operation_id, 'fingerprint': fingerprint,
                  'payload': _payload(payload, self._manifest['max_payload_bytes'])}
        old = self._records.get(operation_id)
        if old:
            require(old == record, 'id_conflict')
            return copy.deepcopy(old)
        require(len(self._records) < self._manifest['max_records'], 'budget_exceeded')
        # Unresolved calls retain room for a terminal minimal accounting receipt.
        pending = {k for k, r in self._records.items() if r['kind'] in {'call', 'calibration_call'}}
        for r in self._records.values():
            if r['kind'] in {'settle', 'calibration_settle'}:
                pending.discard(r['payload']['call_id'])
        if kind in {'call', 'calibration_call'}:
            pending.add(operation_id)
        if kind in {'settle', 'calibration_settle'}:
            require(payload.get('call_id') in pending, 'settlement_binding')
            require(len(canonical(record)) <= 60 * 1024, 'settlement_size_limit')
            pending.discard(payload['call_id'])
        require(len(self._records) + 1 + len(pending) <= self._manifest['max_records'], 'budget_exceeded')
        self.store.reserve(len(canonical(record)) + 4096 + len(pending) * 65536,
                           3 + len(pending) * 3)
        self.store.append({'type': 'adaptive_operation', 'schema': SCHEMA, 'record': record})
        self._read()
        require(self._records.get(operation_id) == record, 'ledger_integrity')
        return copy.deepcopy(record)
