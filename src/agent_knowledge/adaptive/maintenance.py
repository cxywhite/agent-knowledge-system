"""Local shadow maintenance. No automatic structure publish or network backend."""
from dataclasses import dataclass, asdict
import copy
import time
import uuid

from agent_knowledge.adaptive.contract import rule, scope, snapshot
from agent_knowledge.adaptive.projection import project
from agent_knowledge.records.model import logical_name
from agent_knowledge.storage.safeio import KBError, canonical, digest
from agent_knowledge.usage.contract import identifier, require, sha


@dataclass(frozen=True)
class AdaptivePolicy:
    knowledge_store_id: str
    node_id: str
    owner: str
    maintainer: str
    publisher: str
    authorization_revision: str
    authority_generation: int
    allowed_scope_ids: tuple
    model_binding: str
    max_tokens: int | None = None
    max_fee_units: int | None = None
    active: bool = True
    accounting_authorized: bool = False


@dataclass(frozen=True)
class TrustedObservationSource:
    get: object
    resolve_affected: object = None


@dataclass(frozen=True)
class TrustedMaintenanceBackend:
    model_binding: str
    submit: object
    query: object


@dataclass(frozen=True)
class MaintenanceReceipt:
    call_id: str
    packet_digest: str
    model_binding: str
    authority_generation: int
    state: str
    evidence_digest: str
    actual_tokens: int
    actual_fee_units: int


def policy_dict(value, *, accounting=False):
    require(type(value) is AdaptivePolicy, 'untrusted_policy')
    identifier(value.knowledge_store_id); identifier(value.node_id)
    for name in (value.owner, value.maintainer, value.publisher, value.model_binding):
        logical_name(name)
    sha(value.authorization_revision)
    require(type(value.active) is bool and type(value.accounting_authorized) is bool, 'invalid_policy')
    require(value.active or (accounting and value.accounting_authorized), 'authority_unavailable')
    require(type(value.authority_generation) is int and value.authority_generation >= 1,
            'invalid_authority_generation')
    require(type(value.allowed_scope_ids) is tuple and 0 <= len(value.allowed_scope_ids) <= 128
            and len(set(value.allowed_scope_ids)) == len(value.allowed_scope_ids), 'invalid_scope')
    for ident in value.allowed_scope_ids:
        sha(ident)
    for n in (value.max_tokens, value.max_fee_units):
        require(n is None or (type(n) is int and 0 <= n <= 10**12), 'invalid_budget')
    result = asdict(value)
    result['allowed_scope_ids'] = list(value.allowed_scope_ids)
    return result


class AdaptiveMaintenance:
    def __init__(self, ledger, policy_provider, source, *, backend=None, clock=None,
                 accounting_backends=None):
        require(ledger.purpose == 'maintenance', 'store_binding')
        require(callable(policy_provider) and type(source) is TrustedObservationSource
                and callable(source.get), 'trusted_source_required')
        require(backend is None or (type(backend) is TrustedMaintenanceBackend
                and callable(backend.submit) and callable(backend.query)), 'untrusted_backend')
        require(clock is None or callable(clock), 'invalid_clock')
        self.ledger, self.policy_provider, self.source = ledger, policy_provider, source
        self.backend, self.clock = backend, clock or time.time
        self.accounting_backends = dict(accounting_backends or {})
        if backend:
            self.accounting_backends.setdefault(backend.model_binding, backend)
        require(all(type(v) is TrustedMaintenanceBackend and k == v.model_binding and
                    callable(v.query) for k, v in self.accounting_backends.items()), 'untrusted_backend')

    def _policy(self, *, accounting=False):
        try:
            raw = self.policy_provider()
        except Exception:
            raise KBError('authority_unavailable') from None
        p = policy_dict(raw, accounting=accounting)
        require((p['knowledge_store_id'], p['node_id'], p['owner']) ==
                (self.ledger.knowledge_store_id, self.ledger.node_id, self.ledger.manifest['owner']),
                'store_binding')
        return p

    def _now(self, records):
        value = self.clock()
        valid = type(value) in (int, float) and 0 <= value <= 253402300799
        previous = max((r['payload'].get('at', 0) for r in records), default=0)
        if not valid:
            return previous, False
        return max(int(value), previous), value >= previous

    def _load(self, *, accounting=False):
        p, records = self._policy(accounting=accounting), self.ledger.records()
        generations = [r['payload']['policy']['authority_generation'] for r in records
                       if 'policy' in r['payload']]
        require(not generations or p['authority_generation'] >= max(generations), 'stale_authority')
        latest = next((r['payload']['policy'] for r in reversed(records) if 'policy' in r['payload']), None)
        if latest and p['authority_generation'] == latest['authority_generation']:
            require((p['maintainer'], p['publisher']) == (latest['maintainer'], latest['publisher']),
                    'authority_generation_required')
        observations, candidates, calls, settlements, rules = {}, {}, {}, {}, {}
        for row in records:
            x = row['payload']
            if row['kind'] == 'observe':
                observations[x['scope_id']] = x
                for candidate in x['candidate_updates']:
                    candidates[candidate['id']] = candidate
            elif row['kind'] == 'candidate_refresh':
                candidates[x['candidate']['id']] = x['candidate']
            elif row['kind'] == 'close':
                require(x['candidate_id'] in candidates, 'ledger_integrity')
                candidates[x['candidate_id']].update(state='closed', closed_at=x['at'],
                    closed_window_ids=x['closed_window_ids'], closed_through=x.get('closed_through'))
            elif row['kind'] in {'call', 'calibration_call'}:
                calls[row['operation_id']] = x
            elif row['kind'] in {'settle', 'calibration_settle', 'calibration_conflict'}:
                settlements[x['call_id']] = x
            elif row['kind'] == 'rule_activation':
                rules[x['scope_id']] = x
        return p, records, observations, candidates, calls, settlements, rules

    @staticmethod
    def _allow(p, scope_id):
        sha(scope_id)
        require(scope_id in p['allowed_scope_ids'], 'unavailable')

    def _replay(self, operation_id, kind, fingerprint):
        old = self.ledger.get(operation_id)
        if old:
            require(old['kind'] == kind and old['fingerprint'] == fingerprint, 'id_conflict')
            return copy.deepcopy(old['payload'])
        return None

    def _snapshot(self, scope_id):
        try:
            result = snapshot(self.source.get(scope_id))
        except KBError:
            raise
        except Exception:
            raise KBError('observation_unavailable') from None
        require(digest(canonical(result['scope'])) == scope_id, 'scope_binding')
        require(result['scope']['node_id'] == self.ledger.node_id, 'store_binding')
        return result

    def _visible_replay(self, operation_id, saved):
        with self.ledger.locked():
            p, *_ = self._load()
            self._allow(p, saved['scope_id'])
            if p != saved['policy']:
                return {'operation_id': operation_id, 'state': 'recorded',
                        'data_state': 'needs_refresh', 'replayed': True}
        try:
            current = self._snapshot(saved['scope_id'])
        except KBError:
            return {'operation_id': operation_id, 'state': 'recorded', 'data_state': 'unavailable', 'replayed': True}
        if current != saved['snapshot']:
            return {'operation_id': operation_id, 'state': 'recorded', 'data_state': 'needs_refresh', 'replayed': True}
        return saved

    @staticmethod
    def _target(snapshot_value, affected_ids):
        s = snapshot_value['scope']
        # Stable classification identity survives model/rule/structure changes.
        # Affecting a category overlaps even if callers list different leaves.
        return digest(canonical({'node': s['node_id'], 'space': s['knowledge_space'],
                                 'category': s['category_id']}))

    def tick(self, operation_id, scope_id, affected_ids=()):
        identifier(operation_id)
        require(type(affected_ids) is tuple and len(affected_ids) <= 128, 'invalid_refs')
        for ident in affected_ids:
            identifier(ident)
        require(len(set(affected_ids)) == len(affected_ids), 'invalid_refs')
        fingerprint = digest(canonical({'scope_id': scope_id, 'affected_ids': sorted(affected_ids)}))
        # Replays recheck current access without starting another operation.
        with self.ledger.locked():
            p, *_ = self._load(); self._allow(p, scope_id)
            old = self._replay(operation_id, 'observe', fingerprint)
        if old:
            return self._visible_replay(operation_id, old)
        value = self._snapshot(scope_id)
        if affected_ids:
            require(callable(self.source.resolve_affected), 'trusted_affected_resolver_required')
            require(tuple(sorted(self.source.resolve_affected(scope_id, affected_ids))) == tuple(sorted(affected_ids)),
                    'unavailable')
        with self.ledger.locked():
            p, records, observations, candidates, calls, settlements, rules = self._load()
            self._allow(p, scope_id)
            old = self._replay(operation_id, 'observe', fingerprint)
            if old:
                return {'operation_id': operation_id, 'state': 'recorded', 'data_state': 'needs_refresh',
                        'replayed': True}
            require(value['scope']['model_binding'] == p['model_binding'], 'measurement_binding')
            previous = observations.get(scope_id)
            if previous:
                old_rows = previous['snapshot']['rows']
                require(len(value['rows']) >= len(old_rows) and all(
                    (a['sequence'], a['task_id']) == (b['sequence'], b['task_id'])
                    for a, b in zip(old_rows, value['rows'])), 'observation_membership_changed')
            current = rules.get(scope_id)
            current_rule = current['rule'] if current else rule()
            start = current['start_sequence'] if current else 1
            same_epoch = previous and previous.get('start_sequence', 1) == start and (
                previous['projection']['rule_revision'] == digest(canonical(current_rule)))
            baseline = previous['projection']['baseline'] if same_epoch else None
            projection = project(value, current_rule, baseline, start_sequence=start)
            # Bounded checkpoint replay retains missed historical eligibility,
            # while actions always require the current full snapshot decision.
            cursor = previous.get('processed_sequence', start - 1) if same_epoch else start - 1
            replayed = []
            prior_checks = copy.deepcopy(previous.get('checkpoint_results', {})) if same_epoch else {}
            closed_windows = [w for w in projection['windows'] if w['closed'] and w['end_sequence'] > cursor]
            corrected_windows = []
            for w in projection['windows']:
                if not w['closed'] or w['end_sequence'] > cursor:
                    continue
                prefix_hash = digest(canonical(value['rows'][:w['end_sequence']]))
                if w['id'] in prior_checks and prior_checks[w['id']]['rows_digest'] != prefix_hash:
                    corrected_windows.append(w)
            queued = corrected_windows + closed_windows
            for window in queued[:16]:
                prefix = dict(value, rows=value['rows'][:window['end_sequence']])
                history = project(prefix, current_rule, projection['baseline'], start_sequence=start)
                check = {'window_id': window['id'], 'window_revision': window['revision'],
                    'end_sequence': window['end_sequence'], 'decision': history['decision'],
                    'data_status': history['data_status'], 'input_digest': history['input_digest'],
                    'rows_digest': digest(canonical(prefix['rows'])),
                    'recalculated': window['id'] in prior_checks}
                replayed.append(check); prior_checks[window['id']] = check
                cursor = max(cursor, window['end_sequence'])
            caught_up = len(queued) <= 16
            now, clock_ok = self._now(records)
            target = self._target(value, affected_ids)
            updates = []
            # Later fixes invalidate evidence, even when there is no new window.
            for candidate in candidates.values():
                if candidate['scope_id'] != scope_id or candidate['state'] == 'closed':
                    continue
                candidate_projection = project(value, candidate['rule'], candidate['projection']['baseline'],
                                               start_sequence=candidate['start_sequence'])
                current_windows = {w['id']: w['revision'] for w in candidate_projection['windows']}
                if (candidate['authorization_revision'] != p['authorization_revision'] or
                    candidate['authority_generation'] != p['authority_generation'] or
                    candidate['observation_authorization_revision'] != value['authorization_revision'] or
                    candidate['control_checkpoint'] != value['control_checkpoint'] or
                    candidate['knowledge_generation'] != value['knowledge_generation'] or
                    any(current_windows.get(k) != v for k, v in candidate['window_revisions'].items())):
                    candidate = copy.deepcopy(candidate)
                    candidate['state'] = 'needs_recheck'; updates.append(candidate)
                    candidates[candidate['id']] = candidate
            action, reason, linked = 'none', None, None
            if projection['decision'] == 'trigger':
                active = [c for c in candidates.values() if c['state'] != 'closed']
                overlap = [c for c in active if c['target'] == target or
                           set(c['affected_ids']) & set(affected_ids)]
                if overlap:
                    if overlap[0]['scope_id'] in p['allowed_scope_ids']:
                        action, linked = 'linked', overlap[0]['id']
                    else:
                        action, reason = 'deferred', 'unavailable_conflict'
                else:
                    action = 'deferred'
                    closed = [c for c in candidates.values() if c['target'] == target and c['state'] == 'closed']
                    last = max(closed, key=lambda c: c['closed_at']) if closed else None
                    unknown = any(k not in settlements for k in calls)
                    daily = any(c['target'] == target and c['created_at'] // 86400 == now // 86400
                                for c in candidates.values())
                    if not clock_ok:
                        reason = 'clock_unavailable_or_regressed'
                    elif not caught_up:
                        reason = 'replay_pending'
                    elif any(x['state'] == 'budget_violation' for x in settlements.values()):
                        reason = 'budget_violation'
                    elif p['max_tokens'] is None or p['max_fee_units'] is None:
                        reason = 'observation_only'
                    elif (self._budget(calls, settlements)['tokens_used_or_reserved'] >= p['max_tokens'] or
                          self._budget(calls, settlements)['fee_units_used_or_reserved'] >= p['max_fee_units']):
                        reason = 'model_budget'
                    elif unknown:
                        reason = 'unresolved_calls'
                    elif len(active) >= 3:
                        reason = 'node_candidate_budget'
                    elif daily:
                        reason = 'daily_candidate_budget'
                    elif last and last['scope_id'] != scope_id:
                        reason = 'cooldown_scope_mapping_required'
                    elif last and (now - last['closed_at'] < 86400 or
                        last.get('closed_through') is None or
                        sum(w['closed'] and w['qualified'] and w['start_sequence'] > last['closed_through']
                            for w in projection['windows']) < current_rule['cooldown_windows']):
                        reason = 'cooldown'
                    else:
                        linked = str(uuid.uuid5(uuid.UUID(operation_id), 'candidate'))
                        candidate = {'id': linked, 'scope_id': scope_id, 'target': target,
                            'affected_ids': sorted(affected_ids), 'state': 'candidate', 'created_at': now,
                            'closed_at': None, 'closed_window_ids': [], 'rule_revision': projection['rule_revision'],
                            'rule': current_rule, 'start_sequence': start, 'projection': projection,
                            'input_digest': projection['input_digest'], 'window_revisions': {
                                w['id']: w['revision'] for w in projection['windows'] if w['closed']},
                            'authorization_revision': p['authorization_revision'],
                            'observation_authorization_revision': value['authorization_revision'],
                            'control_checkpoint': value['control_checkpoint'],
                            'knowledge_generation': value['knowledge_generation'],
                            'authority_generation': p['authority_generation']}
                        updates.append(candidate); action = 'candidate'
            payload = {'at': now, 'policy': p, 'scope_id': scope_id, 'snapshot': value,
                'projection': projection, 'candidate_updates': updates, 'action_state': action,
                'action_reason': reason, 'candidate_id': linked, 'clock_valid': clock_ok,
                'processed_sequence': cursor, 'replayed_windows': replayed, 'replay_complete': caught_up,
                'checkpoint_results': prior_checks, 'start_sequence': start}
            self.ledger.append('observe', operation_id, fingerprint, payload)
            return copy.deepcopy(payload)

    def status(self):
        with self.ledger.locked():
            p, _, observations, _, _, _, _ = self._load()
            check_scopes = set(observations) & set(p['allowed_scope_ids'])
        visible = set()
        for ident in check_scopes:
            try:
                self._snapshot(ident)
                visible.add(ident)
            except KBError:
                pass
        with self.ledger.locked():
            p, records, observations, candidates, calls, settlements, rules = self._load()
            allowed = set(p['allowed_scope_ids']) & visible
            return {'state': 'shadow', 'observations': {k: v['projection'] for k, v in observations.items() if k in allowed},
                'candidates': [c for c in candidates.values() if c['scope_id'] in allowed],
                'calls': {k: {'state': settlements[k]['state'] if k in settlements else 'execution_unknown',
                             'candidate_id': v['candidate_id']} for k, v in calls.items() if v['scope_id'] in allowed},
                'budget': self._budget(calls, settlements), 'authority_generation': p['authority_generation'],
                'rule_activations': {k: v for k, v in rules.items() if k in allowed}}

    @staticmethod
    def _budget(calls, settlements):
        tokens = fees = pending = 0
        for ident, call in calls.items():
            receipt = settlements.get(ident)
            if receipt:
                tokens += receipt['receipt']['actual_tokens']; fees += receipt['receipt']['actual_fee_units']
            else:
                tokens += call['reserved_tokens']; fees += call['reserved_fee_units']; pending += 1
        return {'tokens_used_or_reserved': tokens, 'fee_units_used_or_reserved': fees, 'pending_calls': pending}

    def refresh(self, operation_id, candidate_id):
        """Rebuild one corrected candidate, retaining its call budget and identity.

        Baseline changes require a separately reviewed rule revision. This path
        handles current evidence corrections and authority handover only.
        """
        identifier(operation_id); identifier(candidate_id)
        fingerprint = digest(canonical({'candidate_id': candidate_id}))
        with self.ledger.locked():
            p, _, _, candidates, _, _, _ = self._load()
            require(candidate_id in candidates, 'unavailable')
            sid = candidates[candidate_id]['scope_id']; self._allow(p, sid)
            old = self._replay(operation_id, 'candidate_refresh', fingerprint)
            if old:
                return {'candidate_id': candidate_id, 'state': 'refreshed', 'replayed': True}
        current = self._snapshot(sid)
        with self.ledger.locked():
            p, records, observations, candidates, calls, settlements, _ = self._load()
            self._allow(p, sid)
            old = self._replay(operation_id, 'candidate_refresh', fingerprint)
            if old:
                return {'candidate_id': candidate_id, 'state': 'refreshed', 'replayed': True}
            candidate = candidates[candidate_id]
            require(candidate['state'] == 'needs_recheck', 'candidate_not_stale')
            require(not any(r['kind'] == 'candidate_refresh' and r['payload']['candidate']['id'] == candidate_id
                            for r in records), 'revision_budget')
            require(not any(c['candidate_id'] == candidate_id and (ident not in settlements or c['phase'] == 'review')
                            for ident, c in calls.items()), 'unresolved_or_reviewed_candidate')
            observed = observations[sid]
            require(current == observed['snapshot'], 'observation_needs_refresh')
            refreshed_projection = project(current, candidate['rule'], candidate['projection']['baseline'],
                                           start_sequence=candidate['start_sequence'])
            require(not refreshed_projection['baseline_changed'], 'baseline_recalibration_required')
            require(refreshed_projection['decision'] == 'trigger' and observed['replay_complete'],
                    'candidate_not_eligible')
            now, valid = self._now(records); require(valid, 'clock_unavailable_or_regressed')
            updated = dict(candidate, state='candidate', input_digest=refreshed_projection['input_digest'],
                projection=refreshed_projection,
                window_revisions={w['id']: w['revision'] for w in refreshed_projection['windows'] if w['closed']},
                authorization_revision=p['authorization_revision'], authority_generation=p['authority_generation'],
                observation_authorization_revision=current['authorization_revision'],
                control_checkpoint=current['control_checkpoint'], knowledge_generation=current['knowledge_generation'])
            payload = {'at': now, 'policy': p, 'candidate': updated,
                       'previous_input_digest': candidate['input_digest']}
            self.ledger.append('candidate_refresh', operation_id, fingerprint, payload)
            return {'candidate_id': candidate_id, 'state': 'refreshed', 'replayed': False}

    def close(self, operation_id, candidate_id):
        identifier(operation_id); identifier(candidate_id)
        fingerprint = digest(canonical({'candidate_id': candidate_id}))
        with self.ledger.locked():
            p, _, _, candidates, _, _, _ = self._load()
            require(candidate_id in candidates, 'unavailable')
            scope_id = candidates[candidate_id]['scope_id']; self._allow(p, scope_id)
            old = self._replay(operation_id, 'close', fingerprint)
            if old: return old
        current_snapshot = self._snapshot(scope_id)
        with self.ledger.locked():
            p, records, observations, candidates, calls, settlements, _ = self._load()
            require(candidate_id in candidates, 'unavailable')
            candidate = candidates[candidate_id]; self._allow(p, candidate['scope_id'])
            old = self._replay(operation_id, 'close', fingerprint)
            if old: return old
            require(candidate['state'] != 'closed', 'already_closed')
            require(not any(c['candidate_id'] == candidate_id and ident not in settlements
                            for ident, c in calls.items()), 'unresolved_calls')
            now, valid = self._now(records); require(valid, 'clock_unavailable_or_regressed')
            require(current_snapshot == observations[scope_id]['snapshot'], 'observation_needs_refresh')
            projection = project(current_snapshot, candidate['rule'], candidate['projection']['baseline'],
                                 start_sequence=candidate['start_sequence'])
            result = {'at': now, 'policy': p, 'candidate_id': candidate_id,
                      'closed_through': len(current_snapshot['rows']),
                      'closed_window_ids': [w['id'] for w in projection['windows'] if w['closed']]}
            self.ledger.append('close', operation_id, fingerprint, result)
            return result

    def dispatch(self, call_id, candidate_id, *, phase='proposal', reserve_tokens, reserve_fee_units):
        identifier(call_id); identifier(candidate_id)
        require(phase in {'proposal', 'revision', 'review'}, 'invalid_phase')
        require(type(reserve_tokens) is int and reserve_tokens > 0 and type(reserve_fee_units) is int
                and reserve_fee_units > 0, 'invalid_budget')
        fingerprint = digest(canonical({'candidate_id': candidate_id, 'phase': phase,
            'tokens': reserve_tokens, 'fees': reserve_fee_units}))
        with self.ledger.locked():
            p, _, _, candidates, _, settlements, _ = self._load()
            require(candidate_id in candidates, 'unavailable')
            scope_id = candidates[candidate_id]['scope_id']; self._allow(p, scope_id)
            old = self._replay(call_id, 'call', fingerprint)
            if old:
                return {'call_id': call_id, 'state': settlements[call_id]['state'] if call_id in settlements
                        else 'execution_unknown', 'replayed': True}
        current_snapshot = self._snapshot(scope_id)
        with self.ledger.locked():
            p, records, observations, candidates, calls, settlements, _ = self._load()
            require(candidate_id in candidates, 'unavailable')
            candidate = candidates[candidate_id]; self._allow(p, candidate['scope_id'])
            old = self._replay(call_id, 'call', fingerprint)
            if old:
                return {'call_id': call_id, 'state': settlements[call_id]['state'] if call_id in settlements
                        else 'execution_unknown', 'replayed': True}
            require(candidate['state'] == 'candidate', 'candidate_not_current')
            require(candidate['authority_generation'] == p['authority_generation'] and
                    candidate['authorization_revision'] == p['authorization_revision'], 'stale_authority')
            require(current_snapshot == observations[candidate['scope_id']]['snapshot'], 'observation_needs_refresh')
            require(self.backend is not None, 'backend_unavailable')
            require(self.backend.model_binding == p['model_binding'], 'backend_binding')
            require(not any(ident not in settlements for ident in calls), 'unresolved_calls')
            require(not any(x['state'] == 'budget_violation' for x in settlements.values()), 'budget_violation')
            previous = [c for c in calls.values() if c['candidate_id'] == candidate_id]
            require(not any(c['phase'] == phase for c in previous), 'phase_budget')
            require(phase == 'proposal' or any(c['phase'] == 'proposal' for c in previous), 'phase_order')
            budget = self._budget(calls, settlements)
            require(p['max_tokens'] is not None and p['max_fee_units'] is not None and
                budget['tokens_used_or_reserved'] + reserve_tokens <= p['max_tokens'] and
                budget['fee_units_used_or_reserved'] + reserve_fee_units <= p['max_fee_units'], 'budget_exceeded')
            now, valid = self._now(records); require(valid, 'clock_unavailable_or_regressed')
            packet = {'candidate': candidate, 'projection': candidate['projection'],
                      'phase': phase, 'execution_budget': {'max_tokens': reserve_tokens,
                      'max_fee_units': reserve_fee_units, 'unit': 'provider_fee_units',
                      'model_binding': p['model_binding'], 'authorization_revision': p['authorization_revision'],
                      'authority_generation': p['authority_generation']}}
            payload = {'at': now, 'policy': p, 'scope_id': candidate['scope_id'], 'candidate_id': candidate_id,
                'phase': phase, 'packet': packet, 'packet_digest': digest(canonical(packet)),
                'reserved_tokens': reserve_tokens, 'reserved_fee_units': reserve_fee_units}
            self.ledger.append('call', call_id, fingerprint, payload)
        try:
            receipt = self.backend.submit(call_id, copy.deepcopy(packet))
        except Exception:
            receipt = None
        return self._settle(call_id, receipt) if receipt is not None else {
            'call_id': call_id, 'state': 'execution_unknown'}

    def query(self, call_id):
        identifier(call_id)
        with self.ledger.locked():
            p, _, _, _, calls, settlements, _ = self._load(accounting=True)
            require(call_id in calls and calls[call_id]['phase'] != 'calibration', 'unavailable')
            if call_id in settlements:
                return copy.deepcopy(settlements[call_id])
            backend = self.accounting_backends.get(calls[call_id]['policy']['model_binding'])
            require(backend is not None, 'accounting_backend_unavailable')
        try:
            receipt = backend.query(call_id)
        except Exception:
            receipt = None
        return self._settle(call_id, receipt) if receipt is not None else {
            'call_id': call_id, 'state': 'execution_unknown'}

    def _settle(self, call_id, receipt):
        require(type(receipt) is MaintenanceReceipt, 'untrusted_receipt')
        sha(receipt.packet_digest); sha(receipt.evidence_digest)
        require(receipt.state in {'completed', 'rejected', 'failed'}, 'invalid_receipt')
        with self.ledger.locked():
            p, records, observations, candidates, calls, settlements, _ = self._load(accounting=True)
            require(call_id in calls, 'unavailable')
            call = calls[call_id]
            require(call['phase'] != 'calibration', 'unavailable')
            require((receipt.call_id, receipt.packet_digest, receipt.model_binding, receipt.authority_generation) ==
                    (call_id, call['packet_digest'], call['policy']['model_binding'],
                     call['policy']['authority_generation']), 'receipt_binding')
            for actual, cap in ((receipt.actual_tokens, call['reserved_tokens']),
                                (receipt.actual_fee_units, call['reserved_fee_units'])):
                require(type(actual) is int and 0 <= actual <= 10**12, 'invalid_receipt_cost')
            data = asdict(receipt)
            if call_id in settlements:
                require(settlements[call_id]['receipt'] == data, 'receipt_conflict')
                return copy.deepcopy(settlements[call_id])
            candidate = candidates[call['candidate_id']]
            stale = (p['authority_generation'] != call['policy']['authority_generation'] or
                     p['authorization_revision'] != call['policy']['authorization_revision'] or
                     candidate['state'] != 'candidate' or not p['active'] or
                     call['scope_id'] not in p['allowed_scope_ids'])
            now, _ = self._now(records)
            overspent = receipt.actual_tokens > call['reserved_tokens'] or receipt.actual_fee_units > call['reserved_fee_units']
            result = {'at': now, 'policy': p, 'call_id': call_id, 'receipt': data,
                      'state': 'budget_violation' if overspent else 'stale_recorded' if stale else receipt.state,
                      'applied': False}
            ident = str(uuid.uuid5(uuid.UUID(call_id), 'settlement'))
            self.ledger.append('settle', ident, digest(canonical(data)), result)
            return result
