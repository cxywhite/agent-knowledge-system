"""Owner-installed read-only diagnostics; never admission or execution authority."""
from agent_knowledge.adaptive.contract import MAX_ROWS, snapshot
from agent_knowledge.adaptive.ledger import AdaptiveLedger
from agent_knowledge.adaptive.maintenance import AdaptiveMaintenance
from agent_knowledge.adaptive.observer import AdaptiveObserver, _result_id
from agent_knowledge.storage.safeio import canonical, digest, KBError
from agent_knowledge.usage.contract import require, sha

MAX_RECOVERY = 128


def _checkpoint(records):
    return digest(canonical(records))


def _capacity(ledger, records):
    ledger._held()
    manifest = ledger.manifest
    usage = ledger.store.stats()
    policy = ledger.store.initial_policy
    pending = {r['operation_id'] for r in records if r['kind'] in {'call', 'calibration_call'}}
    for r in records:
        if r['kind'] in {'settle', 'calibration_settle'}:
            pending.discard(r['payload']['call_id'])
    reserved = {'records': len(pending), 'bytes': len(pending) * 65536, 'files': len(pending) * 3}
    used = {'records': len(records), **usage}
    limits = {'records': manifest['max_records'], 'bytes': policy['byte_limit'], 'files': policy['file_limit']}
    # Store.reserve retains this margin in addition to the call settlement reserve.
    headroom = {'records': 0, 'bytes': 8192, 'files': 3}
    available = {k: max(0, limits[k] - used[k] - reserved[k] - headroom[k]) for k in limits}
    # Ledger.append additionally needs 4096 bytes and 3 files before payload.
    exhausted = available['records'] < 1 or available['files'] < 3 or available['bytes'] <= 4096
    near = any(available[k] * 10 <= limits[k] for k in limits)
    return {'state': 'capacity_exhausted' if exhausted else 'near_capacity' if near else 'within_limits',
        'limits': limits, 'used': used, 'pending_settlement_reserve': reserved,
        'store_headroom': headroom, 'available_after_reserve': available,
        'max_payload_bytes': manifest['max_payload_bytes'], 'pending_calls': len(pending),
        'covers': 'this_ledger_only', 'admission_reserved': False}


def ledger_capacity(ledger):
    """Trusted installation-owner API; no task content or IDs are exposed."""
    require(type(ledger) is AdaptiveLedger, 'untrusted_health_adapter')
    with ledger.locked():
        records = ledger.records()
        return dict(_capacity(ledger, records), checkpoint=_checkpoint(records))


def _recovery(items):
    return {'items': items[:MAX_RECOVERY], 'total': len(items), 'truncated': len(items) > MAX_RECOVERY}


def observer_health(observer, scope_id):
    require(type(observer) is AdaptiveObserver, 'untrusted_health_adapter')
    sha(scope_id)
    before = snapshot(observer.snapshot(scope_id))
    with observer._locked() as (state, cat):
        records, tasks = observer._events()
        selected = [r for r in records if r['payload']['scope_id'] == scope_id]
        for r in selected:
            if r['kind'] == 'observer_task':
                observer._task(r['payload']['task_id'], state, cat, tasks, scope_id)
        checkpoint = _checkpoint(records)
        capacity = _capacity(observer.ledger, records)
        by_id = {r['operation_id']: r for r in records}
        acknowledged = {r['payload']['intent_id'] for r in selected if r['kind'] == 'observer_ack'}
        recovery = []
        for r in selected:
            if r['kind'] != 'observer_browse' or r['operation_id'] in acknowledged:
                continue
            result = by_id.get(_result_id(r['operation_id']))
            action = ('resume_original_browse' if result is None else
                      'verify_delivery_then_ack_original' if result['payload']['status'] in {'prepared', 'delivered'}
                      else 'review_failed_original_browse')
            recovery.append({'operation_id': r['operation_id'], 'action': action})
    require(snapshot(observer.snapshot(scope_id)) == before, 'diagnostic_changed')
    with observer.ledger.locked():
        require(_checkpoint(observer.ledger.records()) == checkpoint, 'diagnostic_changed')
    count = len(before['rows'])
    complete = sum(row['complete'] for row in before['rows'])
    return {'schema': 'adaptive-health/1', 'kind': 'observer', 'read_only': True,
        'scope_id': scope_id, 'source_revision': before['source_revision'], 'checkpoint': checkpoint,
        'capacity': capacity, 'tasks': {'registered': count, 'complete': complete,
            'incomplete': count - complete, 'limit': MAX_ROWS, 'remaining': max(0, MAX_ROWS - count)},
        'recovery': _recovery(recovery), 'new_action_authorized': False}


def maintenance_health(controller):
    require(type(controller) is AdaptiveMaintenance, 'untrusted_health_adapter')
    with controller.ledger.locked():
        policy, records, observations, candidates, calls, settlements, rules = controller._load()
        checkpoint = _checkpoint(records)
        scopes = set(policy['allowed_scope_ids'])
    visible = {}
    source_unavailable = False
    for scope_id in sorted(scopes):
        try:
            visible[scope_id] = controller._snapshot(scope_id)
        except KBError as error:
            if error.code not in {'unavailable', 'context_unavailable',
                                  'authority_unavailable', 'observation_unavailable'}:
                raise
            source_unavailable = True
    with controller.ledger.locked():
        current, rows, observations, candidates, calls, settlements, rules = controller._load()
        require(current == policy and _checkpoint(rows) == checkpoint, 'diagnostic_changed')
        capacity = _capacity(controller.ledger, rows)
        budget = controller._budget(calls, settlements)
        _, clock_ok = controller._now(rows)
        blockers = []
        if source_unavailable:
            blockers.append('source_unavailable')
        if not clock_ok:
            blockers.append('clock_unavailable_or_regressed')
        if capacity['state'] == 'capacity_exhausted':
            blockers.append('ledger_capacity')
        if budget['pending_calls']:
            blockers.append('unresolved_calls')
        if any(s['state'] == 'budget_violation' for s in settlements.values()):
            blockers.append('budget_violation')
        if policy['max_tokens'] is None or policy['max_fee_units'] is None:
            blockers.append('budget_unconfigured')
        elif (budget['tokens_used_or_reserved'] >= policy['max_tokens'] or
              budget['fee_units_used_or_reserved'] >= policy['max_fee_units']):
            blockers.append('model_budget')
        if controller.backend is None:
            blockers.append('maintenance_backend_unconfigured')
        summaries, recovery = [], []
        for scope_id, value in visible.items():
            observed = observations.get(scope_id)
            fresh = observed is not None and observed['snapshot'] == value and observed['policy'] == policy
            summaries.append({'scope_id': scope_id, 'data_state': 'current' if fresh else 'needs_observe',
                'decision': observed['projection']['decision'] if fresh else None,
                'active_candidates': sum(c['scope_id'] == scope_id and c['state'] != 'closed' for c in candidates.values())})
        for call_id, call in calls.items():
            if call_id not in settlements and call['scope_id'] in visible:
                recovery.append({'operation_id': call_id,
                    'action': 'query_original_calibration_call' if call['phase'] == 'calibration' else 'query_original_maintenance_call'})
        configured = policy['max_tokens'] is not None and policy['max_fee_units'] is not None
        critical = set(blockers) - {'budget_unconfigured', 'maintenance_backend_unconfigured'}
        result = {'schema': 'adaptive-health/1', 'kind': 'maintenance', 'read_only': True,
            'checkpoint': checkpoint, 'capacity': capacity, 'scopes': summaries,
            'budget': dict(budget, max_tokens=policy['max_tokens'], max_fee_units=policy['max_fee_units'],
                           configured=configured), 'blockers': blockers, 'recovery': _recovery(recovery),
            'mode': 'observation_only' if not configured else 'blocked' if blockers else 'check_at_execution',
            'health_state': 'blocked' if critical else 'warning' if capacity['state'] == 'near_capacity' else 'ok',
            'new_action_authorized': False}
    for scope_id, value in visible.items():
        require(controller._snapshot(scope_id) == value, 'diagnostic_changed')
    with controller.ledger.locked():
        current, rows, *_ = controller._load()
        require(current == policy and _checkpoint(rows) == checkpoint, 'diagnostic_changed')
    return result


def combined_health(observer, controller, scope_id):
    # Single-scope owner registration; discard the whole response on drift.
    require(type(observer) is AdaptiveObserver and type(controller) is AdaptiveMaintenance,
            'untrusted_health_adapter')
    before = snapshot(observer.snapshot(scope_id))
    require(controller._snapshot(scope_id) == before, 'diagnostic_changed')
    with observer.ledger.locked():
        observer_checkpoint = _checkpoint(observer.ledger.records())
    with controller.ledger.locked():
        policy, records, *_ = controller._load()
        require(policy['allowed_scope_ids'] == [scope_id], 'diagnostic_scope_mismatch')
        maintenance_checkpoint = _checkpoint(records)
    observed = observer_health(observer, scope_id)
    maintained = maintenance_health(controller)
    require(snapshot(observer.snapshot(scope_id)) == before and
            controller._snapshot(scope_id) == before, 'diagnostic_changed')
    with observer.ledger.locked():
        require(_checkpoint(observer.ledger.records()) == observer_checkpoint ==
                observed['checkpoint'], 'diagnostic_changed')
    with controller.ledger.locked():
        current, records, *_ = controller._load()
        require(current == policy and _checkpoint(records) == maintenance_checkpoint ==
                maintained['checkpoint'], 'diagnostic_changed')
    return {'read_only': True, 'observer': observed, 'maintenance': maintained}
