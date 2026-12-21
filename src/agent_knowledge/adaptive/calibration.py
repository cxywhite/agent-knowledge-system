"""Trusted, append-only rule calibration; no CLI grants or network implementation.

Installation supplies policy/backend/caller identities. Request evidence remains
data until an independent, packet-bound review. Accounting shares the maintenance
ledger, but only this controller can reconcile calibration reviews.

Local installation contract: serialize source mutation against the interval from
snapshot/evaluator lookup through claim or activation. Source/evaluator callbacks
run with no maintenance lock held; policy lookup under that lock must not acquire
knowledge/observer locks. This is not a cross-store atomic commit protocol.

Flow: freeze_evaluation -> propose -> review/query -> observe (pins the first
post-approval task boundary) -> three new qualified windows -> observe -> activate.
Every activation starts a new statistics epoch, even for same-parameter explicit
rebaseline. Old baselines, candidates, cooldowns and accounting remain in history.
"""
from dataclasses import asdict, dataclass
import copy
import json
import uuid

from agent_knowledge.adaptive.contract import rule
from agent_knowledge.adaptive.projection import project, quality
from agent_knowledge.records.model import logical_name
from agent_knowledge.catalog.review_contract import ReviewDecision, TrustedReviewBackend, checked_decision
from agent_knowledge.storage.safeio import KBError, canonical, digest
from agent_knowledge.usage.contract import identifier, require, sha

_BEFORE_FIELDS = {'case_id', 'role', 'before_cost', 'before_fallback'}


def _hash(value):
    return digest(canonical(value))


def _json(value):
    return json.loads(canonical(value))


@dataclass(frozen=True)
class CalibrationReviewPolicy:
    store_id: str
    node_id: str
    owner: str
    reviewer: str
    publisher: str
    authorization_revision: str
    publish_grant_revision: str
    model_binding: str
    scope_ids: tuple
    proposer_task_id: str
    active: bool = True
    allow_synthetic_reviews: bool = False
    recipient_id: str = 'local-reviewer'
    purpose: str = 'rule-calibration'
    max_packet_bytes: int = 262144


@dataclass(frozen=True)
class CalibrationReceipt:
    decision: ReviewDecision
    actual_tokens: int
    actual_fee_units: int


@dataclass(frozen=True)
class CalibrationCaseDefinitions:
    scope_id: str
    model_binding: str
    measurement_version: str
    cases: tuple


@dataclass(frozen=True)
class CalibrationEvaluationReceipt:
    evaluation_digest: str
    definition_digest: str
    dataset_digest: str
    rule_revision: str
    source_digest: str
    quality_digest: str
    model_binding: str
    measurement_version: str
    evidence_digest: str


@dataclass(frozen=True)
class TrustedCalibrationEvaluator:
    # Read-only lookups in installed definition and measurement registries.
    # Neither callback is a model dispatcher or a request-provided approval.
    definitions: object
    receipt: object


class AdaptiveCalibration:
    def __init__(self, controller, trusted_review_policy_provider=None, *, backend=None,
                 current_publisher=None, proposer_task_id=None, backend_registry=None,
                 evaluator=None):
        require(controller.ledger.purpose == 'maintenance', 'store_binding')
        require(trusted_review_policy_provider is None or callable(trusted_review_policy_provider),
                'untrusted_review_policy')
        if current_publisher is not None:
            logical_name(current_publisher)
        if proposer_task_id is not None:
            identifier(proposer_task_id)
        self.controller, self.ledger = controller, controller.ledger
        self.policy_provider = trusted_review_policy_provider
        self.current_publisher, self.proposer_task_id = current_publisher, proposer_task_id
        self.backend = backend
        require(evaluator is None or (type(evaluator) is TrustedCalibrationEvaluator
                and callable(evaluator.definitions) and callable(evaluator.receipt)), 'untrusted_evaluator')
        self.evaluator = evaluator
        self.backend_registry = dict(backend_registry or {})
        if backend is not None:
            self._backend_type(backend)
            self.backend_registry.setdefault(backend.model_binding, backend)
        for model, item in self.backend_registry.items():
            self._backend_type(item)
            require(model == item.model_binding, 'review_backend_binding')

    @staticmethod
    def _backend_type(backend):
        require(type(backend) is TrustedReviewBackend and callable(backend.submit)
                and callable(backend.query), 'untrusted_review_backend')

    @staticmethod
    def _backend_binding(backend, policy):
        require(backend is not None, 'review_backend_unavailable')
        AdaptiveCalibration._backend_type(backend)
        require((backend.reviewer, backend.model_binding, backend.recipient_id, backend.purpose) ==
                (policy.reviewer, policy.model_binding, policy.recipient_id, policy.purpose),
                'review_backend_binding')

    def _review_policy(self, p, sid):
        if self.policy_provider is None:
            return None
        try:
            value = self.policy_provider()
        except Exception:
            raise KBError('review_authority_unavailable') from None
        require(type(value) is CalibrationReviewPolicy, 'untrusted_review_policy')
        require(type(value.active) is bool and value.active, 'review_authority_unavailable')
        require((value.store_id, value.node_id, value.owner, value.publisher) ==
                (p['knowledge_store_id'], p['node_id'], p['owner'], p['publisher']), 'store_binding')
        for name in (value.owner, value.reviewer, value.publisher, value.model_binding, value.recipient_id):
            logical_name(name)
        require(value.reviewer not in {p['owner'], p['maintainer'], p['publisher']}
                and p['publisher'] != p['maintainer'], 'independent_reviewer_required')
        require(value.model_binding == p['model_binding'], 'review_backend_binding')
        sha(value.authorization_revision); sha(value.publish_grant_revision)
        require(type(value.scope_ids) is tuple and 1 <= len(value.scope_ids) <= 128
                and len(set(value.scope_ids)) == len(value.scope_ids), 'invalid_scope')
        for allowed in value.scope_ids:
            sha(allowed)
        require(sid in value.scope_ids, 'review_authority_unavailable')
        identifier(value.proposer_task_id)
        require(value.proposer_task_id == self.proposer_task_id, 'proposer_task_binding')
        require(type(value.allow_synthetic_reviews) is bool and value.purpose == 'rule-calibration'
                and type(value.max_packet_bytes) is int and 1024 <= value.max_packet_bytes <= 1048576,
                'invalid_review_policy')
        return value

    @staticmethod
    def _restore_policy(data):
        return CalibrationReviewPolicy(**dict(data, scope_ids=tuple(data['scope_ids'])))

    def _replay(self, ident, kind, fingerprint):
        old = self.ledger.get(ident)
        if old is not None:
            require((old['kind'], old['fingerprint']) == (kind, fingerprint), 'id_conflict')
            return copy.deepcopy(old['payload'])
        return None

    def _proposal(self, ident):
        row = self.ledger.get(ident)
        require(row is not None and row['kind'] == 'calibration_proposal', 'unavailable')
        return row['payload']

    def _source_for(self, proposal_id=None, scope_id=None):
        # Never nest knowledge/observer locks inside the maintenance lock.
        # Read routing/authority, release maintenance, fetch a detached source,
        # then revalidate the current maintenance authority under its lock.
        with self.ledger.locked():
            p, *_ = self.controller._load()
            sid = self._proposal(proposal_id)['scope_id'] if proposal_id else scope_id
            self.controller._allow(p, sid)
        return self.controller._snapshot(sid)

    def _definitions(self, sid, cases, scope):
        if self.evaluator is None:
            return None
        try:
            result = self.evaluator.definitions(sid)
        except Exception:
            raise KBError('evaluation_definitions_unavailable') from None
        require(type(result) is CalibrationCaseDefinitions, 'untrusted_evaluation_definitions')
        require((result.scope_id, result.model_binding, result.measurement_version) ==
                (sid, scope['model_binding'], scope['measurement_version']), 'evaluation_definition_binding')
        require(type(result.cases) is tuple and len(result.cases) == len(cases), 'evaluation_definition_binding')
        for item in result.cases:
            require(type(item) is dict and set(item) ==
                    {'case_id', 'query_digest', 'expected_digest', 'conditions_digest'}, 'invalid_case_definition')
            identifier(item['case_id'])
            for field in ('query_digest', 'expected_digest', 'conditions_digest'):
                sha(item[field])
        require(sorted(x['case_id'] for x in result.cases) == sorted(x['case_id'] for x in cases),
                'evaluation_definition_binding')
        value = _json(asdict(result))
        value['cases'].sort(key=lambda x: x['case_id'])
        return value

    def _quality_proof(self, frozen, proposed, evidence, source_digest):
        definitions = self._definitions(frozen['scope_id'], frozen['before_cases'], frozen['scope'])
        require(definitions == frozen['definitions'], 'evaluation_definition_drift')
        if self.evaluator is None or definitions is None:
            return None
        request = {'evaluation_digest': _hash(frozen), 'definition_digest': _hash(definitions),
            'dataset_digest': frozen['dataset_digest'], 'rule_revision': _hash(proposed),
            'source_digest': source_digest, 'quality_digest': _hash(evidence),
            'model_binding': frozen['scope']['model_binding'],
            'measurement_version': frozen['scope']['measurement_version']}
        try:
            result = self.evaluator.receipt(copy.deepcopy(request))
        except Exception:
            raise KBError('evaluation_receipt_unavailable') from None
        require(type(result) is CalibrationEvaluationReceipt, 'untrusted_evaluation_receipt')
        data = asdict(result)
        require(all(data[k] == v for k, v in request.items()), 'evaluation_receipt_binding')
        sha(result.evidence_digest)
        return data

    def _source_and_proof(self, proposal_id):
        source = self._source_for(proposal_id=proposal_id)
        with self.ledger.locked():
            packet = self._proposal(proposal_id)['packet']
            frozen = self.ledger.get(packet['evaluation_id'])['payload']
        proof = self._quality_proof(frozen, packet['rule'], packet['quality'], packet['evaluation_source_digest'])
        return source, proof

    def _minimal_replay(self, operation_id, kind, fingerprint, scope_id=None, proposal_id=None):
        with self.ledger.locked():
            p, *_ = self.controller._load()
            sid = self._proposal(proposal_id)['scope_id'] if proposal_id else scope_id
            self.controller._allow(p, sid)
            old = self._replay(operation_id, kind, fingerprint)
            if old is not None:
                return {'operation_id': operation_id, 'state': 'recorded', 'replayed': True}
        return None

    @staticmethod
    def _rule_base(rules, sid):
        value = rules.get(sid)
        return {'rule': rule(value['rule']) if value else rule(),
                'start_sequence': value['start_sequence'] if value else 1,
                'activation_digest': _hash(value) if value else None}

    @staticmethod
    def _members(rows):
        return _hash([[row['sequence'], row['task_id']] for row in rows])

    def _invalidate(self, proposal, p, records, reason):
        ident = str(uuid.uuid5(uuid.UUID(proposal['proposal_id']), 'calibration-invalidated'))
        if self.ledger.get(ident) is None:
            now, _ = self.controller._now(records)
            payload = {'proposal_id': proposal['proposal_id'], 'scope_id': proposal['scope_id'],
                       'reason': reason, 'at': now, 'policy': p}
            self.ledger.append('calibration_invalidated', ident, _hash(payload), payload)

    def _current(self, proposal, p, records, rules, source, proof):
        """Validate pinned checkpoints; append-only new rows are not source drift."""
        pid, sid, packet = proposal['proposal_id'], proposal['scope_id'], proposal['packet']
        require(not any(r['kind'] == 'calibration_invalidated' and
                        r['payload']['proposal_id'] == pid for r in records), 'calibration_needs_revision')
        require(not any(r['kind'] == 'calibration_conflict' and
                        r['payload']['proposal_id'] == pid for r in records), 'receipt_conflict')
        require(not any(r['kind'] == 'rule_activation' and
                        r['payload'].get('proposal_id') == pid for r in records), 'already_activated')
        try:
            self.controller._allow(p, sid)
            require(_hash(p) == _hash(packet['maintenance_policy']), 'maintenance_authority_drift')
            rp = self._review_policy(p, sid)
            require((_json(asdict(rp)) if rp else None) == packet['review_policy'], 'review_authority_drift')
            require(self._rule_base(rules, sid) == packet['base'], 'base_rule_drift')
            require(proof == packet['evaluation_receipt'], 'evaluation_receipt_drift')
            require(source['scope'] == packet['scope'], 'scope_drift')
            for field in ('authorization_revision', 'control_checkpoint', 'knowledge_generation'):
                require(source[field] == packet['source_checkpoints'][field], 'source_checkpoint_drift')
            count = packet['registered_count']
            require(len(source['rows']) >= count and _hash(source['rows'][:count]) ==
                    packet['registered_rows_digest'], 'source_rows_drift')
            previous = next((r['payload'] for r in reversed(records)
                             if r['kind'] == 'calibration_observe' and r['payload']['proposal_id'] == pid), None)
            if previous:
                n = previous['row_count']
                require(len(source['rows']) >= n and self._members(source['rows'][:n]) ==
                        previous['membership_digest'], 'source_membership_drift')
                end = previous['closed_through']
                require(_hash(source['rows'][:end]) == previous['closed_rows_digest'], 'shadow_revision_drift')
            # source_revision also advances on normal completion of an open tail.
            # Membership and fixed evidence prefixes, rather than revision equality,
            # distinguish that from changing already closed evidence.
            return source, rp
        except KBError as error:
            self._invalidate(proposal, p, records, error.code)
            raise

    @staticmethod
    def _before_cases(cases):
        require(type(cases) is list and 3 <= len(cases) <= 2000, 'invalid_evaluation')
        seen = set()
        for case in cases:
            require(type(case) is dict and set(case) == _BEFORE_FIELDS, 'invalid_evaluation_fields')
            identifier(case['case_id'])
            require(case['case_id'] not in seen, 'duplicate_quality_case')
            seen.add(case['case_id'])
            require(type(case['role']) is str and case['role'] in
                    {'tuning', 'holdout', 'rare', 'exception'}, 'invalid_evaluation_role')
            require(type(case['before_cost']) is int and case['before_cost'] >= 0
                    and type(case['before_fallback']) is bool, 'invalid_evaluation_metric')
        require({'holdout', 'rare', 'exception'} <= {c['role'] for c in cases}, 'evaluation_coverage')
        return sorted(copy.deepcopy(cases), key=lambda x: x['case_id'])

    def freeze_evaluation(self, operation_id, scope_id, before_cases):
        identifier(operation_id); sha(scope_id)
        cases = self._before_cases(before_cases)
        fingerprint = _hash({'scope_id': scope_id, 'before_cases': cases})
        old = self._minimal_replay(operation_id, 'calibration_evaluation', fingerprint, scope_id=scope_id)
        if old is not None:
            return old
        source = self._source_for(scope_id=scope_id)
        definitions = self._definitions(scope_id, cases, source['scope'])
        with self.ledger.locked():
            p, records, _, _, _, _, rules = self.controller._load()
            self.controller._allow(p, scope_id)
            old = self._replay(operation_id, 'calibration_evaluation', fingerprint)
            if old is not None:
                return {'operation_id': operation_id, 'state': 'recorded', 'replayed': True}
            base = self._rule_base(rules, scope_id)
            checkpoints = {k: source[k] for k in
                           ('authorization_revision', 'control_checkpoint', 'knowledge_generation')}
            context = _hash({'scope_id': scope_id, 'base': base, 'source_checkpoints': checkpoints})
            for r in records:
                if r['kind'] == 'calibration_evaluation' and r['payload']['context_digest'] == context:
                    require(r['payload']['dataset_digest'] == _hash(cases) and
                            r['payload']['definitions'] == definitions, 'evaluation_already_frozen')
            now, valid = self.controller._now(records)
            require(valid, 'clock_unavailable_or_regressed')
            payload = {'evaluation_id': operation_id, 'scope_id': scope_id, 'scope': source['scope'],
                'before_cases': cases, 'dataset_digest': _hash(cases), 'base': base,
                'context_digest': context, 'source_checkpoints': checkpoints,
                'definitions': definitions,
                'registered_count': len(source['rows']), 'registered_rows_digest': _hash(source['rows']),
                'policy': p, 'at': now}
            self.ledger.append('calibration_evaluation', operation_id, fingerprint, payload)
            return copy.deepcopy(payload)

    def propose(self, operation_id, scope_id, proposed_rule, quality_evidence, *, evaluation_id,
                rebaseline_reason=None):
        identifier(operation_id); sha(scope_id)
        identifier(evaluation_id)
        proposed = rule(proposed_rule)
        evidence = _json(quality_evidence)
        result = quality(evidence, statistical=True)
        require(rebaseline_reason is None or (type(rebaseline_reason) is str
                and 0 < len(rebaseline_reason.strip()) <= 1000), 'invalid_rebaseline_reason')
        fingerprint = _hash({'scope_id': scope_id, 'rule': proposed, 'quality': evidence,
                             'proposer_task_id': self.proposer_task_id, 'evaluation_id': evaluation_id,
                             'rebaseline_reason': rebaseline_reason})
        old = self._minimal_replay(operation_id, 'calibration_proposal', fingerprint, scope_id=scope_id)
        if old is not None:
            return old
        source = self._source_for(scope_id=scope_id)
        with self.ledger.locked():
            frozen_row = self.ledger.get(evaluation_id)
            require(frozen_row is not None and frozen_row['kind'] == 'calibration_evaluation', 'evaluation_required')
            frozen_value = frozen_row['payload']
        before_values = self._before_cases([{k: c[k] for k in _BEFORE_FIELDS} for c in evidence['cases']])
        require(before_values == frozen_value['before_cases'] and
                evidence['dataset_digest'] == frozen_value['dataset_digest'], 'evaluation_dataset_mismatch')
        proof = self._quality_proof(frozen_value, proposed, evidence, _hash(source))
        with self.ledger.locked():
            p, records, observations, _, _, _, rules = self.controller._load()
            self.controller._allow(p, scope_id)
            old = self._replay(operation_id, 'calibration_proposal', fingerprint)
            if old is not None:
                return {'operation_id': operation_id, 'state': 'recorded', 'replayed': True}
            require(self.proposer_task_id is not None, 'proposer_task_binding')
            require(source['scope']['model_binding'] == p['model_binding'], 'measurement_binding')
            rp = self._review_policy(p, scope_id)
            base = self._rule_base(rules, scope_id)
            frozen = self.ledger.get(evaluation_id)
            require(frozen is not None and frozen['kind'] == 'calibration_evaluation', 'evaluation_required')
            frozen = frozen['payload']
            require(frozen['scope_id'] == scope_id and frozen['scope'] == source['scope']
                    and frozen['base'] == base and _hash(frozen['policy']) == _hash(p)
                    and all(source[k] == v for k, v in frozen['source_checkpoints'].items()),
                    'evaluation_context_drift')
            n = frozen['registered_count']
            require(len(source['rows']) >= n and _hash(source['rows'][:n]) ==
                    frozen['registered_rows_digest'], 'evaluation_source_drift')
            before = self._before_cases([{k: c[k] for k in _BEFORE_FIELDS} for c in evidence['cases']])
            require(before == frozen['before_cases'] and evidence['dataset_digest'] == frozen['dataset_digest'],
                    'evaluation_dataset_mismatch')
            require(proposed != base['rule'] or rebaseline_reason is not None, 'unchanged_rule')
            now, valid = self.controller._now(records)
            require(valid, 'clock_unavailable_or_regressed')
            previous = observations.get(scope_id)
            baseline = previous['projection']['baseline'] if previous and (
                previous['projection']['rule_revision'] == _hash(base['rule'])) else None
            if baseline is not None and baseline['start_sequence'] != base['start_sequence']:
                baseline = None
            projection = project(source, base['rule'], baseline, start_sequence=base['start_sequence'])
            baseline_change = None
            if rebaseline_reason is not None:
                require(baseline is not None and projection['baseline_changed'], 'rebaseline_not_required')
                fresh = project(source, base['rule'], start_sequence=base['start_sequence'])
                require(fresh['baseline'] is not None, 'baseline_insufficient')
                baseline_change = {'reason': rebaseline_reason, 'previous': baseline,
                                   'proposed': fresh['baseline'], 'source_digest': _hash(source)}
                projection = fresh
            packet = {'schema': 'adaptive-calibration/1', 'proposal_id': operation_id,
                'scope_id': scope_id, 'scope': source['scope'], 'author': p['maintainer'],
                'proposer_task_id': self.proposer_task_id, 'base': base, 'rule': proposed,
                'rule_revision': _hash(proposed), 'maintenance_policy': p,
                'review_policy': _json(asdict(rp)) if rp else None,
                'source_checkpoints': {k: source[k] for k in ('authorization_revision',
                    'control_checkpoint', 'knowledge_generation', 'source_revision')},
                'registered_count': len(source['rows']), 'registered_rows_digest': _hash(source['rows']),
                'initial_projection': projection, 'quality': evidence, 'quality_result': result,
                'baseline_change': baseline_change,
                'evaluation_id': evaluation_id, 'evaluation_digest': _hash(frozen),
                'frozen_evaluation': frozen,
                'evaluation_source_digest': _hash(source), 'evaluation_receipt': proof,
                'quality_dataset_digest': evidence['dataset_digest']}
            payload = {'proposal_id': operation_id, 'scope_id': scope_id, 'at': now, 'policy': p,
                       'packet': packet, 'packet_digest': _hash(packet), 'state': 'proposed'}
            self.ledger.append('calibration_proposal', operation_id, fingerprint, payload)
            return copy.deepcopy(payload)

    @staticmethod
    def _budget_gate(p, calls, settlements, tokens=0, fees=0):
        require(not any(x['state'] == 'budget_violation' for x in settlements.values()), 'budget_violation')
        require(not any(ident not in settlements for ident in calls), 'unresolved_calls')
        used_tokens = sum(x['receipt']['actual_tokens'] for x in settlements.values())
        used_fees = sum(x['receipt']['actual_fee_units'] for x in settlements.values())
        require(p['max_tokens'] is not None and p['max_fee_units'] is not None
                and used_tokens + tokens <= p['max_tokens']
                and used_fees + fees <= p['max_fee_units'], 'budget_exceeded')

    @staticmethod
    def _call_for(records, pid):
        return next((r for r in records if r['kind'] == 'calibration_call'
                     and r['payload']['candidate_id'] == pid), None)

    def review(self, call_id, proposal_id, *, reserve_tokens, reserve_fee_units):
        identifier(call_id); identifier(proposal_id)
        for value in (reserve_tokens, reserve_fee_units):
            require(type(value) is int and 0 < value <= 10**12, 'invalid_budget')
        fingerprint = _hash({'proposal_id': proposal_id, 'tokens': reserve_tokens, 'fees': reserve_fee_units})
        old = self._minimal_replay(call_id, 'calibration_call', fingerprint, proposal_id=proposal_id)
        if old is not None:
            return old
        source, proof = self._source_and_proof(proposal_id)
        with self.ledger.locked():
            p, records, _, _, calls, settlements, rules = self.controller._load()
            proposal = self._proposal(proposal_id)
            self.controller._allow(p, proposal['scope_id'])
            old = self._replay(call_id, 'calibration_call', fingerprint)
            if old is not None:
                return {'call_id': call_id, 'state': settlements.get(call_id, {}).get('state', 'execution_unknown'),
                        'replayed': True}
            require(self._call_for(records, proposal_id) is None, 'review_already_requested')
            require(not any(r['kind'] == 'calibration_conflict' for r in records), 'budget_violation')
            source, rp = self._current(proposal, p, records, rules, source, proof)
            require(rp is not None, 'review_authority_unavailable')
            self._backend_binding(self.backend, rp)
            require(proof is not None, 'trusted_evaluation_required')
            require(quality(proposal['packet']['quality'], statistical=True)['passed'], 'quality_gate_failed')
            require(proposal['packet']['initial_projection']['baseline'] is not None and not
                    proposal['packet']['initial_projection']['baseline_changed'], 'baseline_insufficient')
            self._budget_gate(p, calls, settlements, reserve_tokens, reserve_fee_units)
            now, valid = self.controller._now(records)
            require(valid, 'clock_unavailable_or_regressed')
            packet = {'proposal': proposal['packet'], 'proposal_digest': proposal['packet_digest'],
                'review_registered_count': len(source['rows']),
                'review_source_digest': _hash(source),
                'execution_budget': {'max_tokens': reserve_tokens, 'max_fee_units': reserve_fee_units,
                    'unit': 'provider_fee_units', 'model_binding': p['model_binding'],
                    'authorization_revision': p['authorization_revision'],
                    'authority_generation': p['authority_generation']}}
            require(len(canonical(packet)) <= rp.max_packet_bytes, 'review_packet_too_large')
            payload = {'scope_id': proposal['scope_id'], 'candidate_id': proposal_id, 'phase': 'calibration',
                'packet': packet, 'packet_digest': _hash(packet), 'policy': p, 'reserved_tokens': reserve_tokens,
                'reserved_fee_units': reserve_fee_units, 'at': now}
            self.ledger.append('calibration_call', call_id, fingerprint, payload)
        try:
            receipt = self.backend.submit(call_id, copy.deepcopy(packet))
        except Exception:
            receipt = None
        return self._settle(call_id, receipt) if receipt is not None else {
            'call_id': call_id, 'state': 'execution_unknown'}

    def query(self, call_id):
        """Accounting only: original registry/ID, including after scope revocation."""
        identifier(call_id)
        with self.ledger.locked():
            self.controller._load(accounting=True)
            row = self.ledger.get(call_id)
            require(row is not None and row['kind'] == 'calibration_call', 'unavailable')
            call = row['payload']
            settled = next((r['payload'] for r in reversed(self.ledger.records()) if
                            r['kind'] in {'calibration_settle', 'calibration_conflict'}
                            and r['payload']['call_id'] == call_id), None)
            if settled is not None:
                return self._accounting_status(settled)
            rp = self._restore_policy(call['packet']['proposal']['review_policy'])
            backend = self.backend_registry.get(rp.model_binding)
            self._backend_binding(backend, rp)
        try:
            receipt = backend.query(call_id)
        except Exception:
            receipt = None
        return self._settle(call_id, receipt) if receipt is not None else {
            'call_id': call_id, 'state': 'execution_unknown'}

    @staticmethod
    def _accounting_status(value):
        return {'call_id': value['call_id'], 'state': value['state'], 'applied': False,
                'actual_tokens': value['receipt']['actual_tokens'],
                'actual_fee_units': value['receipt']['actual_fee_units']}

    def _settle(self, call_id, receipt):
        require(type(receipt) is CalibrationReceipt and type(receipt.decision) is ReviewDecision,
                'untrusted_review_receipt')
        for value in (receipt.actual_tokens, receipt.actual_fee_units):
            require(type(value) is int and 0 <= value <= 10**12, 'invalid_receipt_cost')
        with self.ledger.locked():
            p, records, *_ = self.controller._load(accounting=True)
            row = self.ledger.get(call_id)
            require(row is not None and row['kind'] == 'calibration_call', 'unavailable')
            call = row['payload']
            rp = self._restore_policy(call['packet']['proposal']['review_policy'])
            d = receipt.decision
            require((d.call_id, d.packet_digest, d.reviewer, d.model_binding) ==
                    (call_id, call['packet_digest'], rp.reviewer, rp.model_binding), 'review_decision_binding')
            sha(d.evidence_digest)
            data = {'actual_tokens': receipt.actual_tokens, 'actual_fee_units': receipt.actual_fee_units,
                    'packet_digest': d.packet_digest, 'model_binding': d.model_binding,
                    'evidence_digest': d.evidence_digest, 'response_digest': _hash(asdict(d))}
            old = next((r['payload'] for r in reversed(records) if r['kind'] in
                        {'calibration_settle', 'calibration_conflict'} and r['payload']['call_id'] == call_id), None)
            if old is not None:
                if old['receipt'] == data:
                    return self._accounting_status(old)
                ident = str(uuid.uuid5(uuid.UUID(call_id), 'calibration-conflict:' + _hash(data)))
                prior = self.ledger.get(ident)
                if prior is not None:
                    return self._accounting_status(old)
                now, _ = self.controller._now(records)
                conservative = dict(data, actual_tokens=max(data['actual_tokens'], old['receipt']['actual_tokens']),
                                    actual_fee_units=max(data['actual_fee_units'], old['receipt']['actual_fee_units']))
                conflict = {'call_id': call_id, 'proposal_id': call['candidate_id'], 'receipt': conservative,
                    'previous_receipt_digest': _hash(old['receipt']), 'incoming_receipt_digest': _hash(data),
                    'state': 'budget_violation', 'reason': 'receipt_conflict', 'applied': False, 'policy': p, 'at': now}
                self.ledger.append('calibration_conflict', ident, _hash(conflict), conflict)
                return self._accounting_status(conflict)
            decision, state = None, 'invalid_review'
            try:
                decision = checked_decision(d, call_id, call['packet_digest'], rp)
                require(d.review_task_id != rp.proposer_task_id, 'independent_review_task_required')
                require(d.source != 'synthetic' or
                        call['packet']['proposal']['scope']['data_kind'] == 'synthetic', 'synthetic_review_forbidden')
                state = d.decision
            except KBError:
                decision = None
            # Receipt settlement never calls the observation source. Revoked scopes
            # still settle costs; a late response cannot regain activation rights.
            try:
                require(p['active'], 'authority_unavailable')
                self.controller._allow(p, call['scope_id'])
                live_rp = self._review_policy(p, call['scope_id'])
                require(_hash(p) == _hash(call['policy']) and live_rp is not None and
                        _hash(asdict(live_rp)) == _hash(asdict(rp)), 'stale_authority')
                require(not any(r['kind'] == 'calibration_invalidated' and
                                r['payload']['proposal_id'] == call['candidate_id'] for r in records),
                        'calibration_needs_revision')
            except KBError:
                state = 'stale_recorded'
            if receipt.actual_tokens > call['reserved_tokens'] or receipt.actual_fee_units > call['reserved_fee_units']:
                state = 'budget_violation'
            if state != 'approved':
                decision = None
            elif decision is not None:
                # The backend retains its explanation; the side ledger needs only
                # bound provenance and a minimal review marker, never free text.
                decision['explanation'] = 'Trusted independent review approved the bound packet.'
            now, _ = self.controller._now(records)
            payload = {'call_id': call_id, 'receipt': data, 'decision': decision, 'state': state,
                       'applied': False, 'policy': p, 'at': now}
            ident = str(uuid.uuid5(uuid.UUID(call_id), 'calibration-settlement'))
            self.ledger.append('calibration_settle', ident, _hash(data), payload)
            return self._accounting_status(payload)

    def _shadow(self, proposal, source, records):
        packet, pid = proposal['packet'], proposal['proposal_id']
        previous = next((r['payload'] for r in reversed(records) if r['kind'] == 'calibration_observe'
                         and r['payload']['proposal_id'] == pid and
                         r['payload'].get('shadow_start_sequence') is not None), None)
        call = self._call_for(records, pid)
        settled = next((r['payload'] for r in reversed(records) if call is not None and
                        r['kind'] == 'calibration_settle' and r['payload']['call_id'] == call['operation_id']), None)
        approved = settled is not None and settled['state'] == 'approved'
        # Approval is reconciled without reading knowledge. The first authorized
        # observation AFTER approval fixes a conservative new-task boundary.
        start = previous['shadow_start_sequence'] if previous else len(source['rows']) + 1
        projected = project(source, packet['rule'], start_sequence=start)
        windows = [w for w in projected['windows'] if w['closed'] and w['qualified']
                   and approved][:3]
        replays = []
        for window in windows:
            prefix_rows = source['rows'][:window['end_sequence']]
            prefix = dict(source, rows=prefix_rows, source_revision=_hash(prefix_rows))
            old = project(prefix, packet['base']['rule'], packet['initial_projection']['baseline'],
                          start_sequence=packet['base']['start_sequence'])
            new = project(prefix, packet['rule'], start_sequence=packet['base']['start_sequence'])
            require(not old['baseline_changed'] and new['baseline'] is not None, 'shadow_baseline_drift')
            replays.append({'window_id': window['id'], 'window_revision': window['revision'],
                            'old': old, 'proposed': new})
        return projected, windows, replays, start if approved else None

    def observe(self, operation_id, proposal_id):
        identifier(operation_id); identifier(proposal_id)
        fingerprint = _hash({'proposal_id': proposal_id})
        old = self._minimal_replay(operation_id, 'calibration_observe', fingerprint, proposal_id=proposal_id)
        if old is not None:
            return old
        source, proof = self._source_and_proof(proposal_id)
        with self.ledger.locked():
            p, records, _, _, _, _, rules = self.controller._load()
            proposal = self._proposal(proposal_id)
            self.controller._allow(p, proposal['scope_id'])
            old = self._replay(operation_id, 'calibration_observe', fingerprint)
            if old is not None:
                return {'operation_id': operation_id, 'state': 'recorded', 'replayed': True}
            source, _ = self._current(proposal, p, records, rules, source, proof)
            projected, windows, replays, start = self._shadow(proposal, source, records)
            closed = [w['end_sequence'] for w in projected['windows'] if w['closed']]
            end = max(closed, default=(start - 1 if start is not None else proposal['packet']['registered_count']))
            now, valid = self.controller._now(records)
            require(valid, 'clock_unavailable_or_regressed')
            payload = {'proposal_id': proposal_id, 'scope_id': proposal['scope_id'], 'at': now, 'policy': p,
                'row_count': len(source['rows']), 'membership_digest': self._members(source['rows']),
                'closed_through': end, 'closed_rows_digest': _hash(source['rows'][:end]),
                'source_revision': source['source_revision'], 'windows': windows, 'replays': replays,
                'shadow_start_sequence': start,
                'state': 'shadow_ready' if len(windows) == 3 else 'shadow_pending'}
            self.ledger.append('calibration_observe', operation_id, fingerprint, payload)
            return copy.deepcopy(payload)

    def activate(self, operation_id, proposal_id):
        identifier(operation_id); identifier(proposal_id)
        fingerprint = _hash({'proposal_id': proposal_id})
        old = self._minimal_replay(operation_id, 'rule_activation', fingerprint, proposal_id=proposal_id)
        if old is not None:
            return old
        source, proof = self._source_and_proof(proposal_id)
        with self.ledger.locked():
            p, records, _, _, calls, settlements, rules = self.controller._load()
            proposal = self._proposal(proposal_id)
            self.controller._allow(p, proposal['scope_id'])
            require(self.current_publisher is not None and self.current_publisher == p['publisher']
                    and self.current_publisher != p['maintainer'], 'publisher_required')
            old = self._replay(operation_id, 'rule_activation', fingerprint)
            if old is not None:
                return {'operation_id': operation_id, 'state': 'recorded', 'replayed': True}
            source, rp = self._current(proposal, p, records, rules, source, proof)
            require(rp is not None, 'review_authority_unavailable')
            self._backend_binding(self.backend, rp)
            require(not any(r['kind'] == 'calibration_conflict' for r in records), 'budget_violation')
            self._budget_gate(p, calls, settlements)
            call = self._call_for(records, proposal_id)
            require(call is not None, 'review_required')
            settled = settlements.get(call['operation_id'])
            require(settled is not None and settled['state'] == 'approved' and
                    settled.get('decision') is not None, 'review_not_approved')
            checked_decision(ReviewDecision(**settled['decision']), call['operation_id'],
                             call['payload']['packet_digest'], rp)
            require(quality(proposal['packet']['quality'], statistical=True)['passed'], 'quality_gate_failed')
            _, windows, replays, _ = self._shadow(proposal, source, records)
            shadow = next((r['payload'] for r in reversed(records) if r['kind'] == 'calibration_observe'
                           and r['payload']['proposal_id'] == proposal_id), None)
            require(len(windows) == 3 and shadow is not None and shadow['state'] == 'shadow_ready'
                    and shadow['windows'] == windows and shadow['replays'] == replays, 'shadow_windows_required')
            now, valid = self.controller._now(records)
            require(valid, 'clock_unavailable_or_regressed')
            packet = proposal['packet']
            payload = {'scope_id': proposal['scope_id'], 'rule': packet['rule'],
                'start_sequence': max((r['sequence'] for r in source['rows']), default=0) + 1,
                'at': now, 'policy': p, 'proposal_id': proposal_id, 'review_call_id': call['operation_id'],
                'packet_digest': call['payload']['packet_digest'], 'base': packet['base'],
                'quality_dataset_digest': packet['quality_dataset_digest'],
                'shadow_windows': windows, 'publisher': self.current_publisher,
                'source_checkpoints': {k: source[k] for k in packet['source_checkpoints']},
                'baseline_change': packet['baseline_change'],
                'preserved_baseline': packet['initial_projection']['baseline']}
            self.ledger.append('rule_activation', operation_id, fingerprint, payload)
            return copy.deepcopy(payload)
